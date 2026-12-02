"""Stage 0 S0-4 tests: async event-loop non-blocking, graceful drain, timeout ladder,
25h backup RPO alert, systemd OnFailure alert unit, and public E2E smoke.sh.
"""

from __future__ import annotations

import ast
import asyncio
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from typing import Any
from uuid import uuid4

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from app.agent.grounding import GroundedAnswerComposition, GroundingPacket
from app.api import attachments as attachments_api
from app.api import providers as providers_api
from app.api import streaming
from app.attachments.models import ExtractionBlock, ExtractionResult
from app.auth.dependencies import require_write_principal
from app.auth.principal import RegisteredPrincipal
from app.config import Settings
from app.deps import initialize_attachment_dependencies
from app.health.drain import begin_drain, is_draining, reset_drain
from app.main import _lifespan, create_app
from app.providers.fake import FakeProvider
from tests.test_monitoring_contract import _base_metrics, _run_monitor_harness
from tests.test_pipeline import make_pipeline, run


ROOT = Path(__file__).resolve().parents[1]
DEPLOY_DIR = ROOT / "deploy"
COMPOSE_PATH = DEPLOY_DIR / "compose.production.yml"
DOCKERFILE_PATH = ROOT / "Dockerfile"
MONITOR_SCRIPT = DEPLOY_DIR / "monitoring" / "check-services.sh"
ALERT_SCRIPT = DEPLOY_DIR / "monitoring" / "send-alert.sh"
SMOKE_SCRIPT = DEPLOY_DIR / "scripts" / "smoke.sh"
SYSTEMD_DIR = DEPLOY_DIR / "systemd"
ORIGIN = "http://testserver"

BASH_EXECUTABLE = shutil.which("bash")
if BASH_EXECUTABLE is None and os.name == "nt":
    git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
    if git_bash.is_file():
        BASH_EXECUTABLE = str(git_bash)


def _bash_path(path: Path) -> str:
    resolved = path.resolve()
    if os.name != "nt":
        return resolved.as_posix()
    drive = resolved.drive.rstrip(":").lower()
    return f"/{drive}{resolved.as_posix()[2:]}"


def _write_fake_command(directory: Path, name: str, source: str) -> None:
    path = directory / name
    path.write_text(
        f"#!/usr/bin/env bash\nset -Eeuo pipefail\n{source}",
        encoding="utf-8",
        newline="\n",
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _multipart_pdf(filename: str = "contract.pdf") -> tuple[dict[str, str], bytes]:
    boundary = "s04-upload-boundary"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
        "%PDF-1.4\n%fake-pdf-content\n"
        f"\r\n--{boundary}--\r\n"
    ).encode("utf-8")
    return {"Content-Type": f"multipart/form-data; boundary={boundary}"}, body


class _FastFakeWorker:
    async def extract(
        self,
        source_path: Path,
        *,
        declared_media_type: str | None,
        limits: Any,
        job_path: Path,
        result_path: Path,
    ) -> ExtractionResult:
        del source_path, declared_media_type, limits, job_path, result_path
        return ExtractionResult(
            media_type="application/pdf",
            page_count=1,
            extraction_method="direct_text",
            blocks=(
                ExtractionBlock(
                    page_number=1,
                    block_index=0,
                    text="合同约定押金2000元",
                    confidence=1.0,
                ),
            ),
        )


class _GatedFakeProvider(FakeProvider):
    def __init__(self) -> None:
        super().__init__()
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.completed = False

    async def compose_grounded_answer(
        self,
        packet: GroundingPacket,
        *,
        timeout_seconds: float | None = None,
    ) -> GroundedAnswerComposition:
        self.entered.set()
        await self.release.wait()
        self.completed = True
        return await super().compose_grounded_answer(
            packet,
            timeout_seconds=timeout_seconds,
        )


# ---------------------------------------------------------------------------
# Task 1: Single-worker event-loop unblocking
# ---------------------------------------------------------------------------


def test_upload_attachment_slow_capacity_and_purge_do_not_block_event_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        pipeline, _ = make_pipeline(tmp_path)
        app = create_app(pipeline.settings, pipeline=pipeline)
        app.state.ocr_ready = True
        _, service = initialize_attachment_dependencies(app)
        service.worker = _FastFakeWorker()

        loop_tid = threading.get_ident()
        observed_tids: dict[str, int] = {}

        def slow_capacity(settings: Settings) -> None:
            del settings
            observed_tids["capacity"] = threading.get_ident()
            time.sleep(0.25)

        def slow_purge(*, owner_id: str, limit: int = 100) -> int:
            del owner_id, limit
            observed_tids["purge"] = threading.get_ident()
            time.sleep(0.25)
            return 0

        monkeypatch.setattr(attachments_api, "require_new_work_capacity", slow_capacity)
        monkeypatch.setattr(service, "purge_expired", slow_purge)

        headers, body = _multipart_pdf()
        tick_gaps: list[float] = []
        stop_ticks = asyncio.Event()

        async def heartbeat() -> None:
            last = time.perf_counter()
            while not stop_ticks.is_set():
                await asyncio.sleep(0.02)
                now = time.perf_counter()
                tick_gaps.append(now - last)
                last = now

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=ORIGIN,
        ) as client:
            hb_task = asyncio.create_task(heartbeat())
            try:
                upload_task = asyncio.create_task(
                    client.post("/api/attachments", headers=headers, content=body)
                )
                await asyncio.sleep(0.05)
                live_started = time.perf_counter()
                live_resp = await client.get("/live")
                live_elapsed = time.perf_counter() - live_started
                upload_resp = await upload_task
            finally:
                stop_ticks.set()
                await hb_task

        assert live_resp.status_code == 200
        assert live_resp.json() == {"status": "alive"}
        # Live probe must finish quickly without waiting for the 0.50s sync I/O.
        assert live_elapsed < 0.20, f"/live blocked for {live_elapsed:.3f}s"
        assert upload_resp.status_code == 200
        assert observed_tids["capacity"] != loop_tid
        assert observed_tids["purge"] != loop_tid
        assert tick_gaps, "heartbeat never ticked"
        assert max(tick_gaps) < 0.20, f"event loop stalled for {max(tick_gaps):.3f}s"

    run(scenario())


def test_upload_attachment_slow_store_persistence_does_not_block_event_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        pipeline, _ = make_pipeline(tmp_path)
        app = create_app(pipeline.settings, pipeline=pipeline)
        app.state.ocr_ready = True
        _, service = initialize_attachment_dependencies(app)
        service.worker = _FastFakeWorker()

        loop_tid = threading.get_ident()
        persisted_tids: dict[str, int] = {}
        orig_create = service.store.create_processing
        orig_save = service.store.save_extraction

        def slow_create(*args: Any, **kwargs: Any) -> Any:
            persisted_tids["create_processing"] = threading.get_ident()
            time.sleep(0.20)
            return orig_create(*args, **kwargs)

        def slow_save(*args: Any, **kwargs: Any) -> Any:
            persisted_tids["save_extraction"] = threading.get_ident()
            time.sleep(0.20)
            return orig_save(*args, **kwargs)

        monkeypatch.setattr(service.store, "create_processing", slow_create)
        monkeypatch.setattr(service.store, "save_extraction", slow_save)

        headers, body = _multipart_pdf("evidence.pdf")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=ORIGIN,
        ) as client:
            upload_task = asyncio.create_task(
                client.post("/api/attachments", headers=headers, content=body)
            )
            await asyncio.sleep(0.05)
            started = time.perf_counter()
            live = await client.get("/live")
            elapsed = time.perf_counter() - started
            resp = await upload_task

        assert live.status_code == 200
        assert elapsed < 0.18, f"/live blocked during store write for {elapsed:.3f}s"
        assert resp.status_code == 200
        assert persisted_tids["create_processing"] != loop_tid
        assert persisted_tids["save_extraction"] != loop_tid

    run(scenario())


def test_custom_provider_test_offloads_capacity_and_privacy_checks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        pipeline, _ = make_pipeline(tmp_path)
        app = create_app(pipeline.settings, pipeline=pipeline)
        user_id = str(uuid4())
        app.dependency_overrides[require_write_principal] = lambda: RegisteredPrincipal(
            user_id=user_id,
            session_id=str(uuid4()),
            role="user",
        )

        loop_tid = threading.get_ident()
        observed: dict[str, int] = {}

        def slow_capacity(settings: Settings) -> None:
            del settings
            observed["capacity"] = threading.get_ident()
            time.sleep(0.20)

        monkeypatch.setattr(providers_api, "require_new_work_capacity", slow_capacity)

        from app.auth.dependencies import initialize_auth_dependencies

        auth_service = initialize_auth_dependencies(app)

        def slow_privacy(*, user_id: str, context: str) -> bool:
            del user_id, context
            observed["privacy"] = threading.get_ident()
            time.sleep(0.20)
            return False

        monkeypatch.setattr(auth_service, "requires_privacy_acceptance", slow_privacy)

        class _FakeCustomProvider:
            model = "deepseek-flash"

            async def test_connection(self) -> None:
                return None

        monkeypatch.setattr(
            providers_api,
            "resolve_custom_provider",
            lambda profile, request, settings: _FakeCustomProvider(),
        )

        payload = {
            "base_url": "https://api.deepseek.com",
            "api_key": "sk-test-nonblocking-0001",
            "model": "deepseek-flash",
            "data_processing_accepted": True,
            "reasoning_enabled": False,
        }
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=ORIGIN,
        ) as client:
            req_task = asyncio.create_task(
                client.post("/api/providers/custom/test", json=payload)
            )
            await asyncio.sleep(0.05)
            started = time.perf_counter()
            live = await client.get("/live")
            elapsed = time.perf_counter() - started
            resp = await req_task

        assert live.status_code == 200
        assert elapsed < 0.18
        assert resp.status_code == 200
        assert observed["capacity"] != loop_tid
        assert observed["privacy"] != loop_tid

    run(scenario())


def test_async_api_routes_do_not_call_sync_blocking_helpers_directly() -> None:
    forbidden_direct_calls = {
        "require_new_work_capacity",
        "purge_expired",
        "requires_privacy_acceptance",
    }
    for rel_path in (
        "app/api/attachments.py",
        "app/api/providers.py",
        "app/api/consult.py",
        "app/api/trial.py",
        "app/api/regeneration.py",
        "app/api/_ai_tool_runner.py",
    ):
        tree = ast.parse((ROOT / rel_path).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            for child in ast.walk(node):
                if not isinstance(child, ast.Call):
                    continue
                func = child.func
                name = (
                    func.id
                    if isinstance(func, ast.Name)
                    else func.attr
                    if isinstance(func, ast.Attribute)
                    else ""
                )
                assert name not in forbidden_direct_calls, (
                    f"Direct sync call {name}() found inside async def "
                    f"{node.name} in {rel_path}:{child.lineno}"
                )


# ---------------------------------------------------------------------------
# Task 2: Graceful drain & timeout ladder
# ---------------------------------------------------------------------------


def _assert_draining_503(resp: httpx.Response, expected_retry_after: int) -> None:
    assert resp.status_code == 503, f"expected 503, got {resp.status_code}: {resp.text}"
    assert resp.headers.get("retry-after") == str(expected_retry_after)
    body = resp.json()
    assert body["detail"]["code"] == "service_draining"
    assert "维护" in body["detail"]["message"] or "稍后" in body["detail"]["message"]


def test_draining_rejects_all_new_work_entrypoints_with_503_and_retry_after(
    tmp_path: Path,
) -> None:
    pipeline, _ = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(
        update={
            "shutdown_retry_after_seconds": 17,
            "anonymous_trial_enabled": True,
        }
    )
    app = create_app(settings, pipeline=pipeline)
    app.state.ocr_ready = True
    begin_drain(app, reason="deploy")

    client = TestClient(app)
    sid, tid = str(uuid4()), str(uuid4())
    headers, pdf_body = _multipart_pdf()

    # 1. Main consult JSON & SSE
    _assert_draining_503(
        client.post("/api/consult", json={"message": "房东不退押金"}),
        17,
    )
    _assert_draining_503(
        client.post("/api/consult/stream", json={"message": "房东不退押金"}),
        17,
    )

    # 2. Anonymous trial consult JSON & SSE
    origin_headers = {"Origin": ORIGIN}
    _assert_draining_503(
        client.post(
            "/api/trial/consult",
            json={"message": "房东不退押金"},
            headers=origin_headers,
        ),
        17,
    )
    _assert_draining_503(
        client.post(
            "/api/trial/consult/stream",
            json={"message": "房东不退押金"},
            headers=origin_headers,
        ),
        17,
    )

    # 3. Regeneration
    _assert_draining_503(
        client.post(f"/api/sessions/{sid}/turns/{tid}/regenerate"),
        17,
    )

    # 4. All AI tools (via prepare_ai_tool_provider)
    _assert_draining_503(
        client.post(
            "/api/tools/documents/generate",
            json={
                "kind": "refund_request",
                "facts": "房东拖欠押金2000元超过一个月未退还。",
                "request": "要求7日内退还押金2000元。",
            },
        ),
        17,
    )
    _assert_draining_503(
        client.post(
            "/api/tools/materials/analyze",
            json={"text": "押金收据：2026年1月1日收到租客押金2000元。"},
        ),
        17,
    )
    _assert_draining_503(
        client.post(
            "/api/tools/contracts/analyze",
            json={"text": "租房合同：押金2000元，退租验收无损坏后7日内退还。"},
        ),
        17,
    )
    _assert_draining_503(
        client.post(
            "/api/tools/materials/crosscheck",
            json={
                "sources": [
                    {"name": "合同", "text": "约定退租7日内退还押金2000元。"},
                    {"name": "聊天记录", "text": "房东表示不退押金。"},
                ]
            },
        ),
        17,
    )
    _assert_draining_503(
        client.post(
            "/api/skills/analyze",
            json={
                "skill_id": "evidence-gaps",
                "sources": [{"name": "说明", "text": "房东扣押金2000元。"}],
            },
        ),
        17,
    )

    # 5. Attachment upload
    _assert_draining_503(
        client.post("/api/attachments", headers=headers, content=pdf_body),
        17,
    )

    # 6. Custom provider test
    _assert_draining_503(
        client.post(
            "/api/providers/custom/test",
            json={
                "base_url": "https://api.deepseek.com",
                "api_key": "sk-test-draining-0001",
                "model": "deepseek-flash",
                "data_processing_accepted": True,
            },
        ),
        17,
    )

    # 7. /ready returns 503 draining + Retry-After, /health reports lifecycle=draining
    ready_resp = client.get("/ready")
    assert ready_resp.status_code == 503
    assert ready_resp.headers.get("retry-after") == "17"
    assert ready_resp.json()["status"] == "draining"
    assert ready_resp.json()["checks"]["lifecycle"] == "draining"

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "degraded"
    assert health_resp.json()["checks"]["lifecycle"] == "draining"


def test_draining_preserves_live_readonly_and_delete_endpoints(
    tmp_path: Path,
) -> None:
    pipeline, _ = make_pipeline(tmp_path)
    app = create_app(pipeline.settings, pipeline=pipeline)
    client = TestClient(app)

    req_key = str(uuid4())
    created = client.post(
        "/api/consult",
        json={"message": "房东不退押金"},
        headers={"Idempotency-Key": req_key},
    )
    assert created.status_code == 200
    session_id = created.json()["session_id"]

    begin_drain(app, reason="maintenance")

    live = client.get("/live")
    assert live.status_code == 200
    assert live.json() == {"status": "alive"}

    cfg = client.get("/api/runtime-config")
    assert cfg.status_code == 200

    sessions = client.get("/api/sessions")
    assert sessions.status_code == 200
    assert any(item["session_id"] == session_id for item in sessions.json()["sessions"])

    detail = client.get(f"/api/sessions/{session_id}")
    assert detail.status_code == 200

    consult_res = client.get(f"/api/consult/result/{req_key}")
    assert consult_res.status_code == 200
    assert consult_res.json()["session_id"] == session_id

    deleted = client.delete(f"/api/sessions/{session_id}")
    assert deleted.status_code == 204

    reset_drain(app)
    assert client.get("/ready").status_code == 200


def test_inflight_sse_stream_finishes_while_new_requests_get_503(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        provider = _GatedFakeProvider()
        pipeline, _ = make_pipeline(tmp_path, provider=provider)
        app = create_app(pipeline.settings, pipeline=pipeline)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=ORIGIN,
        ) as client:
            stream_task = asyncio.create_task(
                client.post(
                    "/api/consult/stream",
                    json={"message": "押金2000元，房东无故扣押金2000元，合同未约定可扣。"},
                )
            )
            await asyncio.wait_for(provider.entered.wait(), timeout=5.0)

            # Flip drain while the first SSE consultation is in flight.
            begin_drain(app, reason="rolling_restart")

            # New consult must be rejected immediately with 503 + Retry-After.
            rejected = await client.post(
                "/api/consult/stream",
                json={"message": "房东不退押金"},
            )
            _assert_draining_503(rejected, app.state.settings.shutdown_retry_after_seconds)
            assert (await client.get("/ready")).status_code == 503
            assert (await client.get("/live")).status_code == 200

            # Allow the in-flight SSE consult to finish normally.
            provider.release.set()
            inflight_resp = await asyncio.wait_for(stream_task, timeout=5.0)

        assert inflight_resp.status_code == 200
        assert "event: result" in inflight_resp.text
        assert provider.completed is True

    run(scenario())


def test_lifespan_shutdown_drains_background_consults_before_closing_clients(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        events: list[str] = []
        pipeline, _ = make_pipeline(tmp_path)
        settings = pipeline.settings.model_copy(
            update={"shutdown_drain_timeout_seconds": 3.0}
        )
        app = create_app(settings, pipeline=pipeline)

        class _TrackedAsyncClient(httpx.AsyncClient):
            async def aclose(self) -> None:
                events.append("http_closed")
                await super().aclose()

        class _TrackedEngine:
            def __init__(self) -> None:
                self.disposed = False

            def dispose(self) -> None:
                self.disposed = True
                events.append("db_disposed")

        tracked_engine = _TrackedEngine()

        async with _lifespan(app):
            assert not is_draining(app)
            tracked_client = _TrackedAsyncClient()
            app.state.llm_http_client = tracked_client
            app.state.database_engine = tracked_engine

            started = asyncio.Event()
            release = asyncio.Event()

            async def detached_consult() -> None:
                started.set()
                await release.wait()
                # Resources must remain open until detached consult finishes.
                assert not tracked_client.is_closed
                assert not tracked_engine.disposed
                events.append("consult_completed")

            bg_task = asyncio.create_task(detached_consult())
            streaming._BACKGROUND_CONSULTS.add(bg_task)
            bg_task.add_done_callback(streaming._BACKGROUND_CONSULTS.discard)
            await asyncio.wait_for(started.wait(), timeout=2.0)

            async def release_after_drain_starts() -> None:
                while not is_draining(app):
                    await asyncio.sleep(0.01)
                events.append("drain_marked")
                await asyncio.sleep(0.05)
                release.set()

            releaser = asyncio.create_task(release_after_drain_starts())
        await releaser

        assert is_draining(app) is True
        assert events == [
            "drain_marked",
            "consult_completed",
            "http_closed",
            "db_disposed",
        ]

    run(scenario())


def test_shutdown_timeout_ladder_aligned_across_settings_compose_and_dockerfile() -> None:
    settings = Settings(_env_file=None)
    drain_timeout = settings.shutdown_drain_timeout_seconds
    assert drain_timeout == 25.0

    compose = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    app_service = compose["services"]["app"]
    command = app_service["command"]
    assert "--timeout-graceful-shutdown" in command
    uvicorn_graceful = float(
        command[command.index("--timeout-graceful-shutdown") + 1]
    )

    stop_grace = str(app_service["stop_grace_period"])
    match = re.fullmatch(r"(\d+)s", stop_grace)
    assert match is not None, f"Unexpected stop_grace_period format: {stop_grace}"
    compose_stop_grace = float(match.group(1))

    assert drain_timeout < uvicorn_graceful < compose_stop_grace, (
        f"Timeout ladder misaligned: drain={drain_timeout}, "
        f"uvicorn={uvicorn_graceful}, compose={compose_stop_grace}"
    )

    dockerfile = DOCKERFILE_PATH.read_text(encoding="utf-8")
    assert '"--timeout-graceful-shutdown", "30"' in dockerfile


# ---------------------------------------------------------------------------
# Task 3: 25h Backup RPO, systemd OnFailure, public smoke.sh, strict LF
# ---------------------------------------------------------------------------


def test_backup_stale_threshold_matches_25h_rpo_window(tmp_path: Path) -> None:
    source = MONITOR_SCRIPT.read_text(encoding="utf-8")
    assert 'BACKUP_MAX_AGE_SECONDS="${BACKUP_MAX_AGE_SECONDS:-90000}"' in source
    assert "129600" not in source

    runbook = (ROOT / "docs" / "runbooks" / "monitoring-and-alerts.md").read_text(
        encoding="utf-8"
    )
    assert "25 小时" in runbook
    assert "36 小时" not in runbook

    if BASH_EXECUTABLE is None:
        pytest.skip("bash unavailable")

    # 24h30m old -> within 25h window -> succeeds
    ok_dir = tmp_path / "within_25h"
    ok_dir.mkdir()
    ok_marker = ok_dir / "custom-last-success.json"
    ok_marker.write_text(
        json.dumps(
            {
                "completed_at": (
                    datetime.now(UTC) - timedelta(hours=24, minutes=30)
                ).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "ok",
            }
        ),
        encoding="utf-8",
        newline="\n",
    )
    res_ok = _run_monitor_harness(
        ok_dir,
        metrics_payload=_base_metrics(),
        extra_env={"BACKUP_SUCCESS_MARKER": _bash_path(ok_marker)},
    )
    assert res_ok.returncode == 0, res_ok.stderr

    # 25h30m old -> exceeds 25h default window -> fails with backup_stale
    stale_dir = tmp_path / "beyond_25h"
    stale_dir.mkdir()
    stale_marker = stale_dir / "custom-last-success.json"
    stale_marker.write_text(
        json.dumps(
            {
                "completed_at": (
                    datetime.now(UTC) - timedelta(hours=25, minutes=30)
                ).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "ok",
            }
        ),
        encoding="utf-8",
        newline="\n",
    )
    res_stale = _run_monitor_harness(
        stale_dir,
        metrics_payload=_base_metrics(),
        extra_env={"BACKUP_SUCCESS_MARKER": _bash_path(stale_marker)},
    )
    assert res_stale.returncode == 1
    assert "backup_stale" in res_stale.stderr


def test_systemd_onfailure_alert_template_and_bindings(tmp_path: Path) -> None:
    alert_unit = SYSTEMD_DIR / "weiquan-alert@.service"
    assert alert_unit.is_file()
    alert_source = alert_unit.read_text(encoding="utf-8")

    assert "Type=oneshot" in alert_source
    assert "EnvironmentFile=-/etc/weiquan/alert.env" in alert_source
    assert "DynamicUser=true" in alert_source
    assert "NoNewPrivileges=true" in alert_source
    assert "ProtectSystem=strict" in alert_source
    assert "StartLimitIntervalSec=" in alert_source
    assert "StartLimitBurst=" in alert_source
    assert "OnFailure=" not in alert_source  # anti-loop
    assert "https://" not in alert_source  # no hardcoded webhook URL
    assert "send-alert.sh %i" in alert_source

    for unit_name in (
        "weiquan-backup.service",
        "weiquan-cleanup.service",
        "weiquan-monitor.service",
    ):
        unit_text = (SYSTEMD_DIR / unit_name).read_text(encoding="utf-8")
        unit_section = unit_text.split("[Service]", 1)[0]
        assert "OnFailure=weiquan-alert@%n.service" in unit_section, (
            f"{unit_name} missing OnFailure=weiquan-alert@%n.service in [Unit]"
        )

    if BASH_EXECUTABLE is None:
        pytest.skip("bash unavailable")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    curl_log = tmp_path / "curl.log"
    _write_fake_command(
        fake_bin,
        "curl",
        f"""
printf '%s\\n' "$*" > "{_bash_path(curl_log)}"
exit 0
""",
    )
    _write_fake_command(fake_bin, "logger", "exit 0\n")

    def run_alert(unit_arg: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env.pop("ALERT_WEBHOOK_URL", None)
        env.pop("ALERT_WEBHOOK_TOKEN", None)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [
                BASH_EXECUTABLE,
                "-c",
                'export PATH="$1:/usr/bin:/bin:$PATH"; exec /bin/bash "$2" "$3"',
                "bash",
                _bash_path(fake_bin),
                _bash_path(ALERT_SCRIPT),
                unit_arg,
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    # 1. Safe degraded fallback when webhook is unconfigured
    res_degraded = run_alert("weiquan-backup.service")
    assert res_degraded.returncode == 0
    assert "alert_degraded" in res_degraded.stderr
    assert "webhook_unconfigured" in res_degraded.stderr
    assert not curl_log.exists()

    # 2. Anti-loop guard skips recursive alert units
    res_loop = run_alert(
        "weiquan-alert@weiquan-backup.service",
        extra_env={"ALERT_WEBHOOK_URL": "https://alerts.example.com/hook"},
    )
    assert res_loop.returncode == 0
    assert not curl_log.exists()

    # 3. Configured webhook uses private --config (never puts token/URL in argv)
    res_sent = run_alert(
        "weiquan-monitor.service",
        extra_env={
            "ALERT_WEBHOOK_URL": "https://alerts.example.com/secret-hook",
            "ALERT_WEBHOOK_TOKEN": "super-secret-token-xyz",
        },
    )
    assert res_sent.returncode == 0, res_sent.stderr
    assert "alert_sent unit=weiquan-monitor.service" in res_sent.stdout
    assert "super-secret-token-xyz" not in res_sent.stdout
    assert "super-secret-token-xyz" not in res_sent.stderr
    assert "secret-hook" not in res_sent.stdout
    curl_args = curl_log.read_text(encoding="utf-8")
    assert "--config" in curl_args
    assert "super-secret-token-xyz" not in curl_args
    assert "secret-hook" not in curl_args


def _run_smoke_harness(
    tmp_path: Path,
    *,
    extra_env: dict[str, str] | None = None,
    home_headers: str | None = None,
    internal_public_status: int = 404,
    untrusted_cors_header: str = "",
    sse_extra_headers: str = "X-Accel-Buffering: no\r\n",
) -> subprocess.CompletedProcess[str]:
    assert BASH_EXECUTABLE is not None
    tmp_path.mkdir(parents=True, exist_ok=True)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)

    default_home_headers = (
        "HTTP/1.1 200 OK\r\n"
        "Content-Security-Policy: default-src 'self'\r\n"
        "X-Content-Type-Options: nosniff\r\n"
        "X-Frame-Options: DENY\r\n"
        "Strict-Transport-Security: max-age=31536000\r\n"
        "\r\n"
    )
    home_hdr_file = tmp_path / "home.hdr"
    home_hdr_file.write_bytes((home_headers if home_headers is not None else default_home_headers).encode("utf-8"))

    runtime_body_file = tmp_path / "runtime.json"
    runtime_body_file.write_text(
        json.dumps({"identity_mode": "account", "anonymous_trial_enabled": False}),
        encoding="utf-8",
        newline="\n",
    )
    ready_body_file = tmp_path / "ready.json"
    ready_body_file.write_text(
        json.dumps({"status": "ready", "checks": {"session_database": "ok"}}),
        encoding="utf-8",
        newline="\n",
    )

    curl_script = f"""
method="GET"
dump_hdr=""
out_file=""
write_out=""
origin=""
url=""
while (($# > 0)); do
    case "$1" in
        --request|-X) method="$2"; shift 2 ;;
        --dump-header|-D) dump_hdr="$2"; shift 2 ;;
        --output|-o) out_file="$2"; shift 2 ;;
        --write-out|-w) write_out="$2"; shift 2 ;;
        -H|--header)
            case "$2" in
                Origin:*|origin:*) origin="${{2#*: }}" ;;
            esac
            shift 2
            ;;
        --max-time) shift 2 ;;
        --fail|--silent|--show-error) shift ;;
        *) url="$1"; shift ;;
    esac
done

emit_status() {{
    if [[ "$write_out" == *"%{{http_code}}"* ]]; then
        printf '%s' "$1"
    fi
}}

case "$url" in
    http://127.0.0.1:8001/live|http://127.0.0.1:8001/ready|http://127.0.0.1:8001/internal/metrics)
        exit 0
        ;;
    https://weiquan.072988.xyz/)
        [[ -n "$dump_hdr" ]] && cp "{_bash_path(home_hdr_file)}" "$dump_hdr"
        [[ -n "$out_file" && "$out_file" != "/dev/null" ]] && printf '<!doctype html>' > "$out_file"
        emit_status "200"
        exit 0
        ;;
    https://weiquan.072988.xyz/api/runtime-config)
        if [[ -n "$dump_hdr" ]]; then
            {{
                printf 'HTTP/1.1 200 OK\\r\\n'
                printf 'Cache-Control: no-store\\r\\n'
                if [[ "$origin" == "https://weiquan.072988.xyz" ]]; then
                    printf 'Access-Control-Allow-Origin: https://weiquan.072988.xyz\\r\\n'
                elif [[ -n "$origin" && -n "{untrusted_cors_header}" ]]; then
                    printf 'Access-Control-Allow-Origin: {untrusted_cors_header}\\r\\n'
                fi
                printf '\\r\\n'
            }} > "$dump_hdr"
        fi
        [[ -n "$out_file" && "$out_file" != "/dev/null" ]] && cp "{_bash_path(runtime_body_file)}" "$out_file"
        emit_status "200"
        exit 0
        ;;
    https://weiquan.072988.xyz/ready)
        if [[ -n "$dump_hdr" ]]; then
            printf 'HTTP/1.1 200 OK\\r\\n\\r\\n' > "$dump_hdr"
        fi
        [[ -n "$out_file" && "$out_file" != "/dev/null" ]] && cp "{_bash_path(ready_body_file)}" "$out_file"
        emit_status "200"
        exit 0
        ;;
    https://weiquan.072988.xyz/internal/metrics)
        emit_status "{internal_public_status}"
        exit 0
        ;;
    https://weiquan.072988.xyz/api/trial/consult/stream)
        [[ "$method" == "OPTIONS" ]] || exit 22
        if [[ -n "$dump_hdr" ]]; then
            {{
                printf 'HTTP/1.1 200 OK\\r\\n'
                printf 'Access-Control-Allow-Origin: https://weiquan.072988.xyz\\r\\n'
                printf 'Access-Control-Allow-Methods: GET, POST, PUT, PATCH, DELETE\\r\\n'
                printf '{sse_extra_headers}'
                printf '\\r\\n'
            }} > "$dump_hdr"
        fi
        emit_status "200"
        exit 0
        ;;
    *)
        exit 22
        ;;
esac
"""
    _write_fake_command(fake_bin, "curl", curl_script)

    env = os.environ.copy()
    env.pop("PUBLIC_BASE_URL", None)
    env.pop("SMOKE_SKIP_LOCAL", None)
    env.update(
        {
            "APP_BASE_URL": "http://127.0.0.1:8001",
            "SMOKE_ATTEMPTS": "1",
            "SMOKE_INTERVAL_SECONDS": "0",
            "PYTHON_BIN": _bash_path(Path(sys.executable)),
        }
    )
    if extra_env:
        env.update(extra_env)

    return subprocess.run(
        [
            BASH_EXECUTABLE,
            "-c",
            'export PATH="$1:/usr/bin:/bin:$PATH"; exec /bin/bash "$2"',
            "bash",
            _bash_path(fake_bin),
            _bash_path(SMOKE_SCRIPT),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.skipif(BASH_EXECUTABLE is None, reason="bash unavailable")
def test_smoke_script_supports_loopback_and_public_e2e_checks(tmp_path: Path) -> None:
    # 1. Backward-compatible loopback mode (PUBLIC_BASE_URL unset)
    loopback = _run_smoke_harness(tmp_path / "loopback")
    assert loopback.returncode == 0, loopback.stderr
    assert "smoke_succeeded" in loopback.stdout

    # 2. Full loopback + public E2E mode
    public_ok = _run_smoke_harness(
        tmp_path / "public_ok",
        extra_env={"PUBLIC_BASE_URL": "https://weiquan.072988.xyz"},
    )
    assert public_ok.returncode == 0, public_ok.stderr
    assert "smoke_succeeded" in public_ok.stdout


@pytest.mark.skipif(BASH_EXECUTABLE is None, reason="bash unavailable")
@pytest.mark.parametrize(
    ("case_name", "kwargs", "expected_category"),
    (
        (
            "missing_hsts",
            {
                "extra_env": {
                    "SMOKE_SKIP_LOCAL": "1",
                    "PUBLIC_BASE_URL": "https://weiquan.072988.xyz",
                },
                "home_headers": (
                    "HTTP/1.1 200 OK\r\n"
                    "Content-Security-Policy: default-src 'self'\r\n"
                    "X-Content-Type-Options: nosniff\r\n"
                    "X-Frame-Options: DENY\r\n\r\n"
                ),
            },
            "public_missing_hsts",
        ),
        (
            "internal_exposed",
            {
                "extra_env": {
                    "SMOKE_SKIP_LOCAL": "1",
                    "PUBLIC_BASE_URL": "https://weiquan.072988.xyz",
                },
                "internal_public_status": 200,
            },
            "public_internal_exposed",
        ),
        (
            "bad_cors",
            {
                "extra_env": {
                    "SMOKE_SKIP_LOCAL": "1",
                    "PUBLIC_BASE_URL": "https://weiquan.072988.xyz",
                },
                "untrusted_cors_header": "https://untrusted.example.invalid",
            },
            "public_cors_untrusted_allowed",
        ),
        (
            "sse_gzip",
            {
                "extra_env": {
                    "SMOKE_SKIP_LOCAL": "1",
                    "PUBLIC_BASE_URL": "https://weiquan.072988.xyz",
                },
                "sse_extra_headers": "Content-Encoding: gzip\r\n",
            },
            "public_sse_gzip_buffered",
        ),
        (
            "bad_url",
            {
                "extra_env": {
                    "SMOKE_SKIP_LOCAL": "1",
                    "PUBLIC_BASE_URL": "http://weiquan.072988.xyz",
                },
            },
            "public_url_invalid",
        ),
    ),
)
def test_smoke_script_public_e2e_rejects_security_and_sse_regressions(
    tmp_path: Path,
    case_name: str,
    kwargs: dict[str, Any],
    expected_category: str,
) -> None:
    result = _run_smoke_harness(tmp_path / case_name, **kwargs)
    assert result.returncode == 1
    assert expected_category in result.stderr


def test_all_deploy_files_use_strict_lf_and_parse_with_bash() -> None:
    deploy_files = sorted(path for path in DEPLOY_DIR.rglob("*") if path.is_file())
    assert deploy_files
    crlf_files = [
        path.relative_to(ROOT).as_posix()
        for path in deploy_files
        if b"\r" in path.read_bytes()
    ]
    assert crlf_files == [], f"CR bytes detected in deploy/: {crlf_files}"

    if BASH_EXECUTABLE is None:
        pytest.skip("bash unavailable")

    shell_scripts = sorted(DEPLOY_DIR.rglob("*.sh"))
    assert shell_scripts
    for script in shell_scripts:
        result = subprocess.run(
            [BASH_EXECUTABLE, "-n", _bash_path(script)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, f"{script}: {result.stderr}"
