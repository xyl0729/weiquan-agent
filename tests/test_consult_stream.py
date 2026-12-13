"""咨询进度流：步骤顺序、与 JSON 接口一致的结果、错误与断开处理。"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient
import pytest

from app.agent.errors import ConsultationConflictError, ProviderError
from app.agent.grounding import GroundedAnswerComposition, GroundingPacket
from app.agent.pipeline import PIPELINE_STAGES
from app.api import streaming
from app.api.schemas import ConsultResponse
from app.limits.reservations import (
    InMemoryQuotaStore,
    QuotaCallController,
    QuotaService,
)
from app.main import create_app
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run


ORIGIN = "http://testserver"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIRST_MESSAGE = "房东不退押金"
FACTS_MESSAGE = "押金2000元，房东扣2000元，没理由，合同没写可以扣。"


def test_keyed_stream_result_recovers_without_resubmission(tmp_path):
    from uuid import uuid4

    from app.auth.dependencies import require_read_principal
    from app.auth.principal import LocalPrincipal

    client, store = local_client(tmp_path)
    key = str(uuid4())
    headers = {"Idempotency-Key": key}
    first = client.post("/api/consult/stream", json={"message": FIRST_MESSAGE}, headers=headers)
    event, result = parse_events(first.text)[-1]
    assert event == "result"
    recovered = client.get(f"/api/consult/result/{key}")
    assert recovered.status_code == 200
    assert recovered.json() == result
    retry = client.post("/api/consult", json={"message": FIRST_MESSAGE}, headers=headers)
    assert retry.json() == result
    assert len(store.list_turns(result["session_id"])) == 1
    assert client.get(f"/api/consult/result/{uuid4()}").status_code == 404

    client.app.dependency_overrides[require_read_principal] = lambda: LocalPrincipal(user_id=str(uuid4()))
    assert client.get(f"/api/consult/result/{key}", params={"session_id": result["session_id"]}).status_code == 404
    del client.app.dependency_overrides[require_read_principal]

    followup_key = str(uuid4())
    followup = client.post("/api/consult", json={"message": FACTS_MESSAGE,
                          "session_id": result["session_id"]}, headers={"Idempotency-Key": followup_key})
    assert followup.status_code == 200
    assert client.get(f"/api/consult/result/{followup_key}").status_code == 404
    replay = client.get(f"/api/consult/result/{followup_key}", params={"session_id": result["session_id"]})
    assert replay.json() == followup.json()


def test_two_calls_from_empty_snapshot_cannot_both_commit(tmp_path):
    async def scenario():
        provider = GatedProvider(fail=False)
        pipeline, store = make_pipeline(tmp_path, provider=provider)
        session = store.create_session()
        arrived = [asyncio.Event(), asyncio.Event()]
        tasks = [
            asyncio.create_task(pipeline.consult(
                message=FIRST_MESSAGE, session_id=session.id,
                progress=lambda stage, event=event: event.set() if stage == "composition" else None,
            ))
            for event in arrived
        ]
        try:
            await asyncio.wait_for(asyncio.gather(*(event.wait() for event in arrived)), 2)
            provider.gate.set()
            outcomes = await asyncio.gather(*tasks, return_exceptions=True)
            assert sum(isinstance(item, ConsultationConflictError) for item in outcomes) == 1
            assert len(store.list_turns(session.id)) == 1
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    run(scenario())


def test_concurrent_keyed_requests_replay_one_terminal_result(tmp_path):
    from uuid import uuid4

    async def scenario():
        first_generating = asyncio.Event()
        compose_calls = 0

        class Provider(GatedProvider):
            async def compose_grounded_answer(self, *args, **kwargs):
                nonlocal compose_calls
                compose_calls += 1
                first_generating.set()
                return await super().compose_grounded_answer(*args, **kwargs)

        provider = Provider(fail=False)
        pipeline, store = make_pipeline(tmp_path, provider=provider)
        app = create_app(pipeline.settings, pipeline=pipeline)
        headers = {"Idempotency-Key": str(uuid4())}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            first_task = asyncio.create_task(
                client.post("/api/consult", json={"message": FIRST_MESSAGE}, headers=headers)
            )
            try:
                await asyncio.wait_for(first_generating.wait(), 2)
                # Second concurrent request with the same Idempotency-Key must be rejected
                # before invoking the upstream model (preventing double spend).
                conflict = await client.post("/api/consult", json={"message": FIRST_MESSAGE}, headers=headers)
                assert conflict.status_code == 409
                assert conflict.json()["detail"]["code"] == "consultation_in_progress"
                provider.gate.set()
                first = await first_task
            finally:
                first_task.cancel()
                await asyncio.gather(first_task, return_exceptions=True)
            replay = await client.post("/api/consult", json={"message": FIRST_MESSAGE}, headers=headers)
        assert compose_calls == 1
        assert first.status_code == replay.status_code == 200
        assert first.json() == replay.json()
        sessions = store.list_sessions()
        assert len(sessions) == 1
        assert len(store.list_turns(sessions[0].id)) == 1

    run(scenario())


def test_disconnect_while_send_is_blocked_releases_subscription(monkeypatch):
    async def scenario():
        class Queue(asyncio.Queue):
            pass

        queues = []

        def make_queue(*args, **kwargs):
            queue = Queue(*args, **kwargs)
            queues.append(queue)
            return queue

        monkeypatch.setattr(streaming.asyncio, "Queue", make_queue)
        release = asyncio.Event()
        sent = asyncio.Event()

        async def runner(progress):
            progress("facts_validation")
            await release.wait()
            progress("composition")
            raise ConsultationConflictError()

        async def send(message):
            if message["type"] == "http.response.body":
                sent.set()
                await asyncio.Event().wait()

        async def receive():
            await sent.wait()
            return {"type": "http.disconnect"}

        response = streaming.consult_event_stream(runner)
        await asyncio.wait_for(response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send), 1)
        assert queues and queues[0].empty()
        release.set()
        await streaming.drain_background_consults()
        assert queues[0].empty()

    run(scenario())


def parse_events(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.split("\n\n"):
        lines = [
            line
            for line in block.split("\n")
            if line and not line.startswith(":")
        ]
        if not lines:
            continue
        fields = dict(line.split(": ", 1) for line in lines)
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def stage_steps(events: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [data["step"] for event, data in events if event == "stage"]


def stable(payload: dict[str, Any]) -> dict[str, Any]:
    """去掉每次请求都不同的标识，只比较答复内容。"""
    normalized = {
        key: value
        for key, value in payload.items()
        if key not in {"session_id", "turn_id", "audit_id"}
    }
    normalized["usage"] = {
        key: value
        for key, value in payload["usage"].items()
        if key != "request_id"
    }
    return normalized


def local_client(tmp_path: Path) -> tuple[TestClient, Any]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    pipeline, store = make_pipeline(tmp_path)
    return (
        TestClient(create_app(pipeline.settings, pipeline=pipeline)),
        store,
    )


@pytest.mark.parametrize('budget,expected', [(60, '75000'), (240, '255000')])
def test_stream_advertises_configured_wait_budget(tmp_path, budget, expected):
    pipeline, _ = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(update={'llm_total_timeout_seconds': budget})
    client = TestClient(create_app(settings, pipeline=pipeline))
    response = client.post('/api/consult/stream', json={'message': FIRST_MESSAGE})
    assert response.headers.get('x-consult-timeout-ms') == expected
    assert parse_events(response.text)[-1][0] == 'result'


def test_stream_reports_steps_in_order_then_same_result_as_json(
    tmp_path: Path,
) -> None:
    stream_client, _ = local_client(tmp_path / "stream")
    json_client, _ = local_client(tmp_path / "json")

    first = stream_client.post(
        "/api/consult/stream",
        json={"message": FIRST_MESSAGE},
    )
    first_events = parse_events(first.text)
    second = stream_client.post(
        "/api/consult/stream",
        json={
            "session_id": first_events[-1][1]["session_id"],
            "message": FACTS_MESSAGE,
            "jurisdiction": "CN",
        },
    )
    second_events = parse_events(second.text)
    first_json = json_client.post(
        "/api/consult",
        json={"message": FIRST_MESSAGE},
    ).json()
    second_json = json_client.post(
        "/api/consult",
        json={
            "session_id": first_json["session_id"],
            "message": FACTS_MESSAGE,
            "jurisdiction": "CN",
        },
    ).json()

    assert first.status_code == second.status_code == 200
    assert first.headers["content-type"].startswith("text/event-stream")
    assert {"no-store", "no-transform"} <= set(first.headers["cache-control"].split(", "))
    assert first.headers["x-accel-buffering"] == "no"
    assert "content-security-policy" in first.headers
    assert stage_steps(first_events) == ["understand", "facts", "compose"]
    assert stage_steps(second_events) == [
        "understand",
        "facts",
        "retrieval",
        "rules",
        "compose",
    ]
    for events, expected in (
        (first_events, first_json),
        (second_events, second_json),
    ):
        non_terminal = [event for event, _ in events[:-1]]
        assert set(non_terminal) <= {"stage", "preview"}
        assert non_terminal.count("preview") <= 1
        if "preview" in non_terminal:
            assert non_terminal[-1] == "preview"
        assert events[-1][0] == "result"
        assert all(
            data["total"] == len(streaming.PROGRESS_STEPS)
            for event, data in events
            if event == "stage"
        )
        ConsultResponse.model_validate(events[-1][1])
        assert stable(events[-1][1]) == stable(expected)
    assert second_events[-1][1]["turn_kind"] == "initial_plan"


def test_stream_error_event_matches_json_error_body(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline, _ = make_pipeline(tmp_path)

    async def reject_consultation(**kwargs: Any) -> None:
        del kwargs
        raise ConsultationConflictError()

    monkeypatch.setattr(pipeline, "consult", reject_consultation)
    client = TestClient(create_app(pipeline.settings, pipeline=pipeline))

    plain = client.post("/api/consult", json={"message": FIRST_MESSAGE})
    streamed = client.post(
        "/api/consult/stream",
        json={"message": FIRST_MESSAGE},
    )
    events = parse_events(streamed.text)

    assert streamed.status_code == 200
    assert [event for event, _ in events] == ["stage", "error"]
    assert events[-1][1]["status"] == plain.status_code == 409
    assert events[-1][1]["detail"] == plain.json()["detail"]


def test_stream_hides_unexpected_failure_details(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline, _ = make_pipeline(tmp_path)

    async def explode(**kwargs: Any) -> None:
        del kwargs
        raise RuntimeError("内部细节 sk-live-secret")

    monkeypatch.setattr(pipeline, "consult", explode)
    client = TestClient(create_app(pipeline.settings, pipeline=pipeline))

    streamed = client.post(
        "/api/consult/stream",
        json={"message": FIRST_MESSAGE},
    )

    assert parse_events(streamed.text)[-1] == (
        "error",
        {
            "status": 500,
            "detail": {
                "code": "consult_stream_failed",
                "message": "咨询暂时无法完成，请稍后重试",
            },
        },
    )
    assert "sk-live-secret" not in streamed.text
    assert "内部细节" not in streamed.text


def test_stream_rejects_invalid_requests_before_streaming(
    tmp_path: Path,
) -> None:
    pipeline, store = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(
        update={"max_message_length": 8}
    )
    client = TestClient(create_app(settings, pipeline=pipeline))

    too_long = client.post(
        "/api/consult/stream",
        json={"message": "房东不退押金，已经三个月了"},
    )
    malformed = client.post("/api/consult/stream", json={})

    assert too_long.status_code == 422
    assert too_long.headers["content-type"] == "application/json"
    assert too_long.json()["detail"]["code"] == "request_validation"
    assert malformed.status_code == 422
    assert malformed.json()["detail"]["code"] == "request_validation"
    assert store.list_sessions() == []


def _trial_client(tmp_path: Path) -> tuple[TestClient, Any]:
    pipeline, store = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(
        update={
            "public_base_url": ORIGIN,
            "cors_origins": ORIGIN,
            "privacy_policy_version": "2026-08-10",
        }
    )
    pipeline.settings = settings
    return TestClient(create_app(settings, pipeline=pipeline)), store


def test_trial_stream_uses_trial_identity_quota_and_memory_only(
    tmp_path: Path,
) -> None:
    client, store = _trial_client(tmp_path)

    anonymous = client.post(
        "/api/trial/consult/stream",
        headers={"Origin": ORIGIN},
        json={"message": FIRST_MESSAGE},
    )
    started = client.post(
        "/api/trial/start",
        headers={"Origin": ORIGIN},
        json={
            "captcha_token": "captcha-ok",
            "privacy_version": "2026-08-10",
            "privacy_accepted": True,
        },
    )
    cross_site = client.post(
        "/api/trial/consult/stream",
        headers={"Origin": "https://evil.example"},
        json={"message": FIRST_MESSAGE},
    )
    first = parse_events(
        client.post(
            "/api/trial/consult/stream",
            headers={"Origin": ORIGIN},
            json={"message": FIRST_MESSAGE},
        ).text
    )
    second = parse_events(
        client.post(
            "/api/trial/consult/stream",
            headers={"Origin": ORIGIN},
            json={
                "session_id": first[-1][1]["session_id"],
                "message": FACTS_MESSAGE,
                "jurisdiction": "CN",
            },
        ).text
    )

    assert anonymous.status_code == 401
    assert anonymous.json()["detail"]["code"] == "trial_identity_required"
    assert started.status_code == 200
    assert cross_site.status_code == 403
    assert cross_site.headers["content-type"] == "application/json"
    assert first[-1][0] == second[-1][0] == "result"
    assert first[-1][1]["quota"]["remaining_total"] == 4
    assert second[-1][1]["quota"]["remaining_total"] == 3
    assert second[-1][1]["session_id"] == first[-1][1]["session_id"]
    assert second[-1][1]["turn_kind"] == "initial_plan"
    assert store.list_sessions() == []


class GatedProvider(FakeProvider):
    """成文前停在闸门处，模拟模型还在生成时浏览器已经关闭。"""

    def __init__(self, *, fail: bool = False) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.fail = fail

    async def compose_grounded_answer(
        self,
        packet: GroundingPacket,
        *,
        timeout_seconds: float | None = None,
    ) -> GroundedAnswerComposition:
        await self.gate.wait()
        if self.fail:
            raise ProviderError("provider_timeout", retryable=True)
        return await super().compose_grounded_answer(
            packet,
            timeout_seconds=timeout_seconds,
        )


@pytest.mark.parametrize(
    ("fail", "remaining_total", "degraded"),
    [(False, 4, False), (True, 5, True)],
)
def test_client_disconnect_does_not_interrupt_consultation(
    tmp_path: Path,
    fail: bool,
    remaining_total: int,
    degraded: bool,
) -> None:
    provider = GatedProvider(fail=fail)
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    quota = QuotaService(InMemoryQuotaStore())
    quota_call = QuotaCallController(
        quota,
        kind="trial",
        subject_id="user-1",
        logical_call_id="call-1",
    )

    async def runner(
        progress: streaming.ProgressCallback | None,
    ) -> ConsultResponse:
        result = await pipeline.consult(
            message=FIRST_MESSAGE,
            quota_call=quota_call,
            progress=progress,
        )
        return ConsultResponse.model_validate(result.public_payload())

    async def scenario() -> list[str]:
        events = streaming.consult_events(runner, heartbeat_seconds=60)
        frames = [await anext(events), await anext(events)]
        # 浏览器关闭：流被关闭，此时模型还没有成文。
        await events.aclose()
        loop = asyncio.get_running_loop()
        background = [
            task
            for task in streaming._BACKGROUND_CONSULTS
            if task.get_loop() is loop
        ]
        assert len(background) == 1
        assert not background[0].done()
        provider.gate.set()
        await asyncio.gather(*background)
        return frames

    frames = run(scenario())

    assert [frame.split("\n", 1)[0] for frame in frames] == [
        "event: stage",
        "event: stage",
    ]
    sessions = store.list_sessions()
    assert len(sessions) == 1
    turns = store.list_turns(sessions[0].id)
    assert len(turns) == 1
    assert turns[0].response["degraded"] is degraded
    assert quota.trial_status("user-1").remaining_total == (
        remaining_total
    )


def test_stream_sends_keepalive_comments_while_waiting() -> None:
    async def scenario() -> list[str]:
        release = asyncio.Event()

        async def runner(
            progress: streaming.ProgressCallback | None,
        ) -> ConsultResponse:
            del progress
            await release.wait()
            raise ConsultationConflictError()

        events = streaming.consult_events(runner, heartbeat_seconds=0.01)
        frames = [await anext(events), await anext(events)]
        release.set()
        frames.extend([frame async for frame in events])
        return frames

    frames = run(scenario())

    assert frames[0].startswith("event: stage\n")
    assert frames[1] == ": keep-alive\n\n"
    assert parse_events(frames[-1])[0][0] == "error"
    assert parse_events(frames[-1])[0][1]["status"] == 409


def test_interrupted_consultation_ends_stream_with_error() -> None:
    async def scenario() -> list[str]:
        started = asyncio.Event()

        async def runner(
            progress: streaming.ProgressCallback | None,
        ) -> ConsultResponse:
            del progress
            started.set()
            await asyncio.sleep(3600)
            raise AssertionError("unreachable")

        events = streaming.consult_events(runner, heartbeat_seconds=60)
        frames = [await anext(events)]
        await started.wait()
        loop = asyncio.get_running_loop()
        for task in list(streaming._BACKGROUND_CONSULTS):
            if task.get_loop() is loop:
                task.cancel()
        frames.extend([frame async for frame in events])
        return frames

    frames = run(scenario())

    assert len(frames) == 2
    assert parse_events(frames[-1]) == [
        (
            "error",
            {
                "status": 503,
                "detail": {
                    "code": "consult_interrupted",
                    "message": "咨询被中断，请重新提交",
                },
            },
        )
    ]


def test_progress_reports_every_formal_stage_in_order(
    tmp_path: Path,
) -> None:
    pipeline, _ = make_pipeline(tmp_path)
    seen: list[str] = []

    first = run(pipeline.consult(message=FIRST_MESSAGE))
    run(
        pipeline.consult(
            session_id=first.session_id,
            message=FACTS_MESSAGE,
            jurisdiction="CN",
            progress=seen.append,
        )
    )

    # request_validation 是每次咨询的起点，不需要单独通知。
    assert seen == list(PIPELINE_STAGES[1:])


def test_progress_callback_failure_never_breaks_consultation(
    tmp_path: Path,
) -> None:
    pipeline, _ = make_pipeline(tmp_path)
    calls: list[str] = []

    def broken(stage: str) -> None:
        calls.append(stage)
        raise RuntimeError("display failed")

    result = run(pipeline.consult(message=FIRST_MESSAGE, progress=broken))

    assert result.turn_kind == "fact_collection"
    assert calls == ["session"]


def test_every_pipeline_stage_maps_to_a_visible_step() -> None:
    source = (PROJECT_ROOT / "app" / "agent" / "pipeline.py").read_text(
        encoding="utf-8"
    )
    stages = set(re.findall(r'begin\("([a-z_]+)"\)', source))

    assert stages
    assert stages | set(PIPELINE_STAGES) <= set(streaming._STAGE_STEP)

def test_stream_records_failure_even_when_http_status_is_ok():
    from app.observability.metrics import OperationalMetrics

    async def reject(_progress):
        raise RuntimeError("synthetic failure")

    metrics = OperationalMetrics()

    async def events():
        return [frame async for frame in streaming.consult_events(reject, metrics=metrics)]

    assert any(frame.startswith("event: error") for frame in run(events()))
    assert metrics.snapshot("consult_stream").failure == 1
