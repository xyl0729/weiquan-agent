"""Focused Tier 3 unit tests for async offloading, lifespan drain, singletons,
config/header hygiene, pagination, and regeneration/jurisdiction/playbook/retrieval/pipeline fixes.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
import sqlite3
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
import yaml

from app.agent.errors import ProviderError, StorageUnavailableError
from app.agent.models import UsageInfo
from app.agent.regeneration import CLAIM_TTL_SECONDS, RegenerationService
from app.api import streaming
from app.auth.dependencies import get_auth_service, require_write_principal
from app.auth.principal import RegisteredPrincipal
from app.config import PROJECT_ROOT, Settings
from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID
from app.deps import get_consultation_pipeline, get_quota_service, get_session_store
from app.jurisdiction.rules import JurisdictionRegistry, evaluate_jurisdiction
from app.limits.reservations import InMemoryQuotaStore, QuotaService
from app.main import create_app, probe_ocr_readiness
from app.playbooks.evaluator import evaluate_condition, evaluate_playbook
from app.playbooks.schema import Condition, Playbook, TimeLimitDefinition
from app.providers.document_drafting import DocumentComposition
from app.providers.fake import FakeProvider
from app.retrieval.consultation import (
    MAX_FTS_OR_TOKENS,
    build_bounded_match_query,
    retrieve_expanded_statutes,
)
from app.retrieval.database import rebuild_database
from app.retrieval.schema import SeedBundle, StatuteSeed
from tests.test_config import production_values
from tests.test_pipeline import make_pipeline, run


# ---------------------------------------------------------------------------
# 1. Shared AI-tool runner & async offloading off the event loop thread
# ---------------------------------------------------------------------------


def test_ai_tool_runner_offloads_sync_checks_and_accounting_off_event_loop(tmp_path: Path) -> None:
    pipeline, _ = make_pipeline(tmp_path)
    loop_thread_ids: list[int] = []
    privacy_thread_ids: list[int] = []
    quota_thread_ids: list[int] = []

    class RecordingProvider(FakeProvider):
        name = "qwen"
        model = "fixture-qwen"

        async def generate_document(self, packet, **kwargs):
            loop_thread_ids.append(threading.get_ident())
            return DocumentComposition(
                facts="已付款，尚未交付。",
                request="",
                usage=UsageInfo(input_tokens=4, output_tokens=6),
            )

    pipeline.provider = RecordingProvider()
    quota = QuotaService(InMemoryQuotaStore())
    real_status = quota.registered_status

    def tracked_status(user_id: str):
        quota_thread_ids.append(threading.get_ident())
        return real_status(user_id)

    quota.registered_status = tracked_status  # type: ignore[method-assign]

    def tracked_privacy(*, user_id: str, context: str) -> bool:
        del user_id, context
        privacy_thread_ids.append(threading.get_ident())
        return False

    app = create_app(pipeline.settings, pipeline=pipeline)
    app.dependency_overrides[require_write_principal] = lambda: RegisteredPrincipal("user-offload", "sess", "user")
    app.dependency_overrides[get_auth_service] = lambda: SimpleNamespace(requires_privacy_acceptance=tracked_privacy)
    app.dependency_overrides[get_quota_service] = lambda: quota

    with TestClient(app) as client:
        response = client.post(
            "/api/tools/documents/generate",
            json={"kind": "refund_request", "facts": "已付款，尚未交付。"},
        )
    assert response.status_code == 200, response.text
    assert loop_thread_ids and privacy_thread_ids and quota_thread_ids
    assert privacy_thread_ids[0] != loop_thread_ids[0]
    assert quota_thread_ids[0] != loop_thread_ids[0]


def test_consult_offloads_privacy_and_quota_status_off_event_loop(tmp_path: Path) -> None:
    pipeline, _ = make_pipeline(tmp_path)
    loop_thread_ids: list[int] = []
    privacy_thread_ids: list[int] = []
    quota_thread_ids: list[int] = []

    real_consult = pipeline.consult

    async def tracked_consult(*args, **kwargs):
        loop_thread_ids.append(threading.get_ident())
        return await real_consult(*args, **kwargs)

    pipeline.consult = tracked_consult  # type: ignore[method-assign]
    quota = QuotaService(InMemoryQuotaStore())
    real_status = quota.registered_status

    def tracked_status(user_id: str):
        quota_thread_ids.append(threading.get_ident())
        return real_status(user_id)

    quota.registered_status = tracked_status  # type: ignore[method-assign]

    def tracked_privacy(*, user_id: str, context: str) -> bool:
        del user_id, context
        privacy_thread_ids.append(threading.get_ident())
        return False

    app = create_app(pipeline.settings, pipeline=pipeline)
    app.dependency_overrides[require_write_principal] = lambda: RegisteredPrincipal(
        LOCAL_DEVELOPMENT_OWNER_ID, "sess", "user"
    )
    app.dependency_overrides[get_auth_service] = lambda: SimpleNamespace(requires_privacy_acceptance=tracked_privacy)
    app.dependency_overrides[get_quota_service] = lambda: quota

    with TestClient(app) as client:
        response = client.post("/api/consult", json={"message": "房东不退押金"})
    assert response.status_code == 200, response.text
    assert loop_thread_ids and privacy_thread_ids and quota_thread_ids
    assert privacy_thread_ids[0] != loop_thread_ids[0]
    assert quota_thread_ids[0] != loop_thread_ids[0]


# ---------------------------------------------------------------------------
# 2. Lifespan shutdown drain, OCR probe hygiene, thread-safe singletons, config & sessions
# ---------------------------------------------------------------------------


def test_drain_background_consults_waits_then_cancels_stragglers() -> None:
    async def scenario() -> tuple[bool, bool]:
        finished = False
        cancelled = False

        async def fast() -> None:
            nonlocal finished
            await asyncio.sleep(0.01)
            finished = True

        async def slow() -> None:
            nonlocal cancelled
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancelled = True
                raise

        t_fast = asyncio.create_task(fast())
        t_slow = asyncio.create_task(slow())
        streaming._BACKGROUND_CONSULTS.add(t_fast)
        streaming._BACKGROUND_CONSULTS.add(t_slow)
        t_fast.add_done_callback(streaming._BACKGROUND_CONSULTS.discard)
        t_slow.add_done_callback(streaming._BACKGROUND_CONSULTS.discard)

        await streaming.drain_background_consults(timeout=0.08)
        return finished, cancelled

    finished, cancelled = run(scenario())
    assert finished is True
    assert cancelled is True


def test_lifespan_drains_background_consults_before_engine_dispose(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline, _ = make_pipeline(tmp_path)
    events: list[str] = []

    async def fake_drain(timeout: float) -> None:
        events.append(f"drain:{timeout}")

    class FakeEngine:
        def dispose(self) -> None:
            events.append("dispose")

    monkeypatch.setattr("app.main.drain_background_consults", fake_drain)
    monkeypatch.setattr("app.main.probe_ocr_readiness", lambda: True)
    app = create_app(pipeline.settings, pipeline=pipeline)
    app.state.database_engine = FakeEngine()

    with TestClient(app):
        pass

    assert events == [f"drain:{pipeline.settings.shutdown_drain_timeout_seconds}", "dispose"]


def test_probe_ocr_readiness_does_not_construct_rapid_ocr_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args, **kwargs):
        raise AssertionError("RapidOcrEngine must not be constructed during startup probe")

    monkeypatch.setattr("app.attachments.extractors.RapidOcrEngine", boom)
    result = probe_ocr_readiness()
    assert isinstance(result, bool)


def test_deps_singleton_initialization_is_thread_safe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None, db_path=tmp_path / "concurrent.db")
    application = FastAPI()
    application.state.settings = settings
    created: list[object] = []

    real_init = get_session_store
    from app.db.session import SessionStore

    real_store_init = SessionStore.initialize

    def slow_initialize(self) -> None:
        time.sleep(0.03)
        created.append(self)
        real_store_init(self)

    monkeypatch.setattr(SessionStore, "initialize", slow_initialize)

    def worker(_index: int):
        req = Request({"type": "http", "app": application})
        return real_init(req)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(worker, range(6)))

    assert len(created) == 1
    assert len({id(item) for item in results}) == 1


def test_get_consultation_pipeline_does_not_swallow_programming_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None, db_path=tmp_path / "err.db")
    application = FastAPI()
    application.state.settings = settings
    req = Request({"type": "http", "app": application})

    monkeypatch.setattr("app.deps.get_session_store", lambda _r: (_ for _ in ()).throw(TypeError("bug")))
    with pytest.raises(TypeError, match="bug"):
        get_consultation_pipeline(req)

    monkeypatch.setattr(
        "app.deps.get_session_store",
        lambda _r: (_ for _ in ()).throw(sqlite3.OperationalError("db locked")),
    )
    with pytest.raises(StorageUnavailableError):
        get_consultation_pipeline(req)


@pytest.mark.parametrize(
    "bad_path",
    [
        PROJECT_ROOT / "app" / "web-v2",
        PROJECT_ROOT / "app" / "web-v2" / "uploads",
    ],
)
def test_config_rejects_web_v2_as_attachment_or_private_dir(tmp_path: Path, bad_path: Path) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, attachment_temp_dir=bad_path)

    for field_name in ("attachment_temp_dir", "log_dir", "backup_staging_dir"):
        values = production_values(tmp_path)
        values[field_name] = bad_path
        with pytest.raises(ValidationError) as caught:
            Settings(**values)
        if field_name == "attachment_temp_dir":
            assert "静态资源目录" in str(caught.value)
        else:
            assert field_name.upper() in str(caught.value)


def test_sessions_cache_control_not_duplicated_and_optional_pagination(tmp_path: Path) -> None:
    pipeline, _ = make_pipeline(tmp_path)
    app = create_app(pipeline.settings, pipeline=pipeline)
    with TestClient(app) as client:
        session_ids: list[str] = []
        for idx in range(3):
            res = client.post("/api/consult", json={"message": f"押金2000元，房东扣{500 + idx}元，理由是正常损耗，合同没有约定扣款。"})
            assert res.status_code == 200
            session_ids.append(res.json()["session_id"])

        sid = session_ids[0]
        for path in (f"/api/sessions/{sid}/letter", f"/api/sessions/{sid}/actions", f"/api/sessions/{sid}/export"):
            resp = client.get(path)
            assert resp.status_code == 200
            directives = [part.strip().lower() for part in resp.headers["cache-control"].split(",")]
            assert directives.count("no-store") == 1, resp.headers["cache-control"]

        all_sessions = client.get("/api/sessions").json()["sessions"]
        assert len(all_sessions) == 3

        page_one = client.get("/api/sessions", params={"limit": 2, "offset": 0}).json()["sessions"]
        page_two = client.get("/api/sessions", params={"limit": 2, "offset": 2}).json()["sessions"]
        assert [item["session_id"] for item in page_one] == [item["session_id"] for item in all_sessions[:2]]
        assert [item["session_id"] for item in page_two] == [item["session_id"] for item in all_sessions[2:]]


# ---------------------------------------------------------------------------
# 3. Regeneration plan_update + rendered_text, jurisdiction, playbook, retrieval, pipeline
# ---------------------------------------------------------------------------


def test_regeneration_plan_update_refreshes_reply_summary_and_rendered_text(tmp_path: Path) -> None:
    assert CLAIM_TTL_SECONDS >= 260
    pipeline, store = make_pipeline(tmp_path)
    first = run(
        pipeline.consult(
            message="押金2000元，房东扣2000元，理由是正常损耗，合同没有约定扣款。",
            jurisdiction="CN",
        )
    )
    assert first.turn_kind == "initial_plan"

    # Trigger a degraded plan_update turn where both `reply` and `plan` are present.
    pipeline.provider = FakeProvider(composition_error=ProviderError("provider_timeout"))
    second = run(
        pipeline.consult(
            session_id=first.session_id,
            message="补充事实：退房时已拍视频留证，实际被扣押金改为1500元。",
            jurisdiction="CN",
        )
    )
    assert second.turn_kind == "plan_update"
    assert second.degraded is True

    updated_direct = "经核对最新事实，正常损耗扣押金缺乏合同与法律依据。"
    long_explanation = "补充说明：" + ("请保留完整退房视频与沟通记录。" * 100)
    updated_letter = "您好，退房视频可证明房屋属正常损耗，请三日内退还押金1500元。"

    merged = SimpleNamespace(
        direct_reply=updated_direct,
        legal_explanation=[long_explanation],
        letter_body=updated_letter,
    )
    pipeline.provider = FakeProvider()
    with patch("app.agent.grounding.merge_grounded_answer", return_value=merged):
        regenerated = run(
            RegenerationService(pipeline).regenerate(
                second.session_id,
                second.turn_id,
                owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
                client_identifier="test",
            )
        )

    assert regenerated["degraded"] is False
    assert regenerated["reply"]["text"] == updated_direct  # long explanation skipped to keep <= 1200
    assert len(regenerated["reply"]["text"]) <= 1200
    assert updated_direct in regenerated["plan"]["summary"]
    assert regenerated["plan"]["communication_text"] == updated_letter
    assert regenerated["plan"]["rendered_text"] is not None
    assert updated_direct in regenerated["plan"]["rendered_text"]
    assert updated_letter in regenerated["plan"]["rendered_text"]
    saved = store.list_turns(second.session_id)[-1].response
    assert saved["plan"]["summary"] == regenerated["plan"]["summary"]
    assert saved["plan"]["rendered_text"] == regenerated["plan"]["rendered_text"]


def test_unknown_city_still_computes_national_time_limit() -> None:
    registry = JurisdictionRegistry.from_path(PROJECT_ROOT / "app" / "jurisdiction" / "data.yaml")
    playbook_path = PROJECT_ROOT / "app" / "playbooks" / "deposit_deduction.yaml"
    playbook = Playbook.model_validate(yaml.safe_load(playbook_path.read_text(encoding="utf-8"))).model_copy(
        update={
            "time_limit": TimeLimitDefinition(
                label="民事诉讼时效参考",
                start_slot="lease_end_date",
                amount=3,
                unit="years",
                legal_ref="民法典.第七百三十三条",
                reminder="中断或中止情形请结合具体证据另行核对。",
            )
        }
    )

    outcome = evaluate_jurisdiction(
        playbook,
        registry,
        jurisdiction="未登记城市",
        facts={"lease_end_date": "2025-01-10"},
        today=date(2026, 1, 10),
    )

    assert outcome.status == "escalate"
    assert outcome.jurisdiction.status == "unknown"
    assert outcome.time_limit is not None
    assert outcome.time_limit.status == "active"
    assert outcome.time_limit.deadline == date(2028, 1, 10)


def test_playbook_evaluator_any_branch_and_not_on_missing_slots() -> None:
    # `not:` on a missing optional slot must not falsely evaluate to True.
    not_eq = Condition.model_validate({"not": {"eq": {"slot": "reason", "value": "damage"}}})
    assert evaluate_condition(not_eq, {}).matched is False
    assert evaluate_condition(not_eq, {"reason": None}).matched is False
    assert evaluate_condition(not_eq, {"reason": "normal_wear"}).matched is True

    # `not: {exists: ...}` on a missing optional slot explicitly checks absence -> True.
    not_exists = Condition.model_validate({"not": {"exists": "reason"}})
    assert evaluate_condition(not_exists, {}).matched is True
    assert evaluate_condition(not_exists, {"reason": "normal_wear"}).matched is False

    # `any:` branch with one satisfied known slot and one missing required sibling slot.
    playbook_doc = yaml.safe_load(
        (PROJECT_ROOT / "app" / "playbooks" / "deposit_deduction.yaml").read_text(encoding="utf-8")
    )
    playbook_doc["rules"] = [
        {
            "id": "any_known_branch",
            "when": {
                "any": [
                    {"eq": {"slot": "landlord_reason", "value": "normal_wear"}},
                    {"gte": {"slot": "withheld_amount", "value": 5000}},
                ]
            },
            "verdict": "normal_wear_not_compensable",
            "key_point": "正常损耗不得扣押金。",
        },
        playbook_doc["rules"][-1],
    ]
    playbook = Playbook.model_validate(playbook_doc)

    # `withheld_amount` is missing, but `landlord_reason == normal_wear` is known and True.
    result = evaluate_playbook(
        playbook,
        {"landlord_reason": "normal_wear"},
        allow_missing=True,
    )
    assert result.selected_rule_id == "any_known_branch"
    assert result.verdict == "normal_wear_not_compensable"

    # When known branch is False and sibling is missing, `any` is unknown -> conservative default.
    fallback = evaluate_playbook(
        playbook,
        {"landlord_reason": "minor_scuff"},
        allow_missing=True,
    )
    assert fallback.selected_rule_id == "default_conservative"


def test_consultation_retrieval_caps_fts_tokens_and_supports_cn_article_variants(tmp_path: Path) -> None:
    long_message = " ".join(f"争议条款{idx}赔偿责任违约金合同解除通知" for idx in range(120))
    match_query = build_bounded_match_query(long_message)
    or_terms = [part.strip() for part in match_query.split(" OR ") if part.strip()]
    assert 1 <= len(or_terms) <= MAX_FTS_OR_TOKENS

    bundle = SeedBundle(
        statutes=[
            StatuteSeed(
                law_name="中华人民共和国测试法",
                law_short="测试法",
                article_no="第二百条",
                article_num=200,
                content="第二百条 当事人应当全面履行自己的义务。",
                effective_date=date(2021, 1, 1),
                source_url="https://flk.npc.gov.cn/detail2.html?id=200",
            ),
            StatuteSeed(
                law_name="中华人民共和国测试法",
                law_short="测试法",
                article_no="第一百三十三条之一",
                article_num=133,
                content="第一百三十三条之一 在道路上驾驶机动车追逐竞驶，情节恶劣的，依法处罚。",
                effective_date=date(2021, 1, 1),
                source_url="https://flk.npc.gov.cn/detail2.html?id=1331",
            ),
        ]
    )
    db_path = tmp_path / "articles.db"
    rebuild_database(bundle, db_path)

    hits_200 = retrieve_expanded_statutes(db_path, "请问测试法第两百条怎么规定？", require_machine_verification=False)
    assert [item.ref for item in hits_200] == ["测试法.第二百条"]

    hits_133_1 = retrieve_expanded_statutes(db_path, "测试法第133条之1规定了什么？", require_machine_verification=False)
    assert [item.ref for item in hits_133_1] == ["测试法.第一百三十三条之一"]


def test_pipeline_does_not_emit_duplicate_followup_audit_stages(tmp_path: Path) -> None:
    pipeline, store = make_pipeline(tmp_path)

    # 1. Formal fact_collection turn
    first = run(pipeline.consult(message="房东不退押金"))
    first_stages = [
        rec.stage
        for rec in store.list_audit_records(audit_id=first.audit_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)
    ]
    assert first_stages.count("followup") == 1
    assert first_stages.index("followup") < first_stages.index("composition")

    # 2. Complete plan, then followup_answer turn
    plan = run(
        pipeline.consult(
            session_id=first.session_id,
            message="押金2000元，房东扣2000元，理由是正常损耗，合同没有约定扣款。",
            jurisdiction="CN",
        )
    )
    assert plan.turn_kind == "initial_plan"
    followup = run(
        pipeline.consult(
            session_id=first.session_id,
            message="接下来我该怎么和房东沟通？",
            jurisdiction="CN",
        )
    )
    assert followup.turn_kind == "followup_answer"
    followup_stages = [
        rec.stage
        for rec in store.list_audit_records(audit_id=followup.audit_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)
    ]
    assert followup_stages.count("followup") == 1
    assert followup_stages.index("followup") < followup_stages.index("composition")

    # 3. Unverified guidance turn
    guidance = run(pipeline.consult(message="邻居家装修噪音太大影响休息怎么办？"))
    guidance_stages = [
        rec.stage
        for rec in store.list_audit_records(audit_id=guidance.audit_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)
    ]
    assert guidance_stages.count("followup") == 1
    assert guidance_stages.index("followup") < guidance_stages.index("retrieval")
