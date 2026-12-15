from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import pytest
from pydantic import SecretStr

from app.agent.errors import (
    ProviderBusyError,
    ProviderError,
    ProviderOutputError,
)
from app.agent.grounding import (
    GENERAL_BASIS_REF_SET,
    GroundingPacket,
    PROCEDURE_BASIS_REFS,
    statute_context_refs,
)
from app.agent.guidance import GuidanceBuilder
from app.agent.models import CoverageResult, UsageInfo
from app.agent.routing import SafetySignalGate
from app.config import Settings
from app.deps import (
    initialize_custom_llm_executor,
    initialize_execution_dependencies,
    initialize_trial_dependencies,
)
from app.execution.bounded import BoundedExecutor
from app.health.service import ProviderHealthService
from app.jobs.cleanup import CleanupJob
from app.limits.quota import QuotaExceededError
from app.limits.reservations import (
    InMemoryQuotaStore,
    QuotaService,
    token_quota_scope,
)
from app.main import create_app
from app.providers.catalog import ProviderResolver
from app.providers.content_review import (
    ContentReviewRequired,
    ContentReviewUnavailable,
    build_review_packet,
    parse_review,
    review_payload,
)
from app.providers.deepseek import (
    DeepSeekProvider,
    MAX_PROVIDER_RESPONSE_BYTES,
)
from app.providers.fake import FakeProvider
from app.providers.health import InMemoryProviderHealthStore
from app.providers.material_crosscheck import CrossCheckPacket, CrossCheckProse
from app.providers.qwen import QwenProvider
from app.providers.structured_output import load_json_object
from app.providers.zhipu import ZhipuProvider
from tests.test_cleanup_jobs import RecordingCleanupStore
from tests.test_config import production_values
from tests.test_pipeline import make_pipeline, run
from tests.test_providers import deepseek_response


# ---------------------------------------------------------------------------
# B-P0-3: Token Quota Refund, Stale Recovery, USD Cap Guard & CleanupJob
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "failure_mode",
    ["network", "server_500_retry", "rate_limit_429", "client_400", "timeout", "missing_usage"],
)
def test_deepseek_request_refunds_user_and_platform_quota_on_errors_and_retries(
    failure_mode: str,
) -> None:
    quota = QuotaService(
        InMemoryQuotaStore(),
        registered_daily_token_limit=50_000,
        platform_daily_token_limit=50_000,
    )
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if failure_mode == "network":
            raise httpx.ConnectError("boom", request=request)
        if failure_mode == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if failure_mode == "server_500_retry":
            return httpx.Response(500, json={"error": "server"})
        if failure_mode == "rate_limit_429":
            return httpx.Response(429, json={"error": "limited"})
        if failure_mode == "client_400":
            return httpx.Response(400, json={"error": "bad"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "{}"}}]},
        )

    async def exercise() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = DeepSeekProvider(
                api_key="synthetic",
                client=client,
                max_retries=1 if failure_mode == "server_500_retry" else 0,
                platform_quota=quota,
            )
            with token_quota_scope(quota, "user-1"):
                if failure_mode == "missing_usage":
                    _, usage, _ = await provider._request({"messages": [], "max_tokens": 128})
                    assert not usage.accounting_complete
                else:
                    with pytest.raises(ProviderError):
                        await provider._request({"messages": [], "max_tokens": 128})

    run(exercise())
    assert attempts == (2 if failure_mode == "server_500_retry" else 1)
    user_status = quota.registered_status("user-1")
    assert user_status.used_tokens == 0
    assert user_status.reserved_tokens == 0
    assert user_status.remaining_tokens == 50_000
    if failure_mode == "network":
        assert quota.platform_reconcile_pending_tokens() == 0
        assert quota.platform_remaining_tokens() == 50_000
    else:
        held = quota.platform_reconcile_pending_tokens()
        assert held > 0
        assert quota.platform_remaining_tokens() == 50_000 - held
        for pending in quota.list_reconcile_pending():
            quota.reconcile_unknown_cost(pending.id, actual_tokens=0)
        assert quota.platform_reconcile_pending_tokens() == 0
        assert quota.platform_remaining_tokens() == 50_000


def test_deepseek_request_refunds_user_and_platform_quota_on_cancelled_error() -> None:
    quota = QuotaService(
        InMemoryQuotaStore(),
        registered_daily_token_limit=50_000,
        platform_daily_token_limit=50_000,
    )
    started = asyncio.Event()

    class HangingClient:
        async def post(self, *args, **kwargs):
            del args, kwargs
            started.set()
            await asyncio.sleep(10)

    async def exercise() -> None:
        provider = DeepSeekProvider(
            api_key="synthetic",
            client=HangingClient(),  # type: ignore[arg-type]
            max_retries=0,
            platform_quota=quota,
        )

        async def call() -> None:
            with token_quota_scope(quota, "user-cancel"):
                await provider._request({"messages": [], "max_tokens": 128})

        task = asyncio.create_task(call())
        await started.wait()
        assert quota.registered_status("user-cancel").reserved_tokens > 0
        assert quota.platform_remaining_tokens() < 50_000
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(exercise())
    status = quota.registered_status("user-cancel")
    assert status.used_tokens == 0
    assert status.reserved_tokens == 0
    assert status.remaining_tokens == 50_000
    held = quota.platform_reconcile_pending_tokens()
    assert held > 0
    assert quota.platform_remaining_tokens() == 50_000 - held
    for pending in quota.list_reconcile_pending():
        quota.reconcile_unknown_cost(pending.id, actual_tokens=0)
    assert quota.platform_remaining_tokens() == 50_000


def test_cleanup_job_recovers_stale_token_and_trial_reservations() -> None:
    now = datetime(2026, 8, 10, 9, 0, tzinfo=UTC)
    store = InMemoryQuotaStore()
    quota = QuotaService(
        store,
        platform_daily_token_limit=100_000,
        now=lambda: now,
    )
    token_res = quota.reserve_tokens(user_id="user-stale", tokens=15_000)
    trial_res = quota.reserve_trial(
        identity_id="11111111-1111-4111-8111-111111111111",
        logical_call_id="22222222-2222-4222-8222-222222222222",
    )
    job = CleanupJob(
        store=RecordingCleanupStore(),
        quota_service=quota,
        now=lambda: now + timedelta(minutes=10),
    )

    report = job.run_once(limit=10)

    assert report.stale_quota_reservations == 2
    assert store.get_reservation(token_res.id).status == "refunded"
    assert store.get_reservation(trial_res.id).status == "refunded"
    assert quota.registered_status("user-stale").remaining_tokens == 10_000_000
    assert quota.platform_remaining_tokens() == 100_000


def test_deps_platform_daily_token_limit_never_truncates_positive_usd_cap_to_zero(
    tmp_path: Path,
) -> None:
    values = production_values(tmp_path)
    values.update(
        platform_daily_token_quota=1_000_000,
        daily_spend_limit_usd=0.0001,
        platform_max_usd_per_million_tokens=1000.0,
    )
    settings = Settings(**values)
    app = create_app(settings)
    with patch("app.deps.create_database_engine", return_value=object()):
        with patch("app.auth.dependencies.initialize_auth_dependencies") as init_auth:
            init_auth.return_value.captcha = object()
            _, quota = initialize_trial_dependencies(app)
    assert quota.platform_daily_token_limit == 1


# ---------------------------------------------------------------------------
# B-P0-5: BoundedExecutor Atomicity, Orphan Cancellation & CancelledError Health
# ---------------------------------------------------------------------------


def test_bounded_executor_cancelling_outer_task_cancels_inner_before_slot_release() -> None:
    async def exercise() -> None:
        executor = BoundedExecutor(
            name="deepseek",
            max_concurrency=1,
            max_waiting=0,
        )
        started = asyncio.Event()
        inner_cleaned = asyncio.Event()

        async def slow() -> None:
            started.set()
            try:
                await asyncio.sleep(10)
            finally:
                await asyncio.sleep(0.01)
                inner_cleaned.set()

        outer = asyncio.create_task(
            executor.run(slow, total_timeout_seconds=5.0)
        )
        await started.wait()
        outer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await outer
        assert inner_cleaned.is_set()
        assert executor.snapshot().running == 0
        assert executor.snapshot().waiting == 0

    run(exercise())


def test_bounded_executor_waiter_timeout_and_cancel_race_never_leaks_slots() -> None:
    async def exercise() -> None:
        executor = BoundedExecutor(
            name="ocr",
            max_concurrency=1,
            max_waiting=4,
            wait_timeout_seconds=0.002,
        )

        for _ in range(30):
            gate = asyncio.Event()

            async def holder() -> str:
                await gate.wait()
                return "ok"

            first = asyncio.create_task(executor.run(holder))
            await asyncio.sleep(0)
            waiters = [
                asyncio.create_task(
                    executor.run(
                        lambda: asyncio.sleep(0.001, result="done"),
                        wait_timeout_seconds=0.001,
                    )
                )
                for _ in range(3)
            ]
            await asyncio.sleep(0)
            gate.set()
            waiters[0].cancel()
            await asyncio.gather(first, *waiters, return_exceptions=True)
            snap = executor.snapshot()
            assert snap.running == 0
            assert snap.waiting == 0

        assert await executor.run(lambda: asyncio.sleep(0, result="healthy")) == "healthy"

    run(exercise())


def test_deepseek_cancelled_error_preserves_usage_and_skips_provider_error_health() -> None:
    health = ProviderHealthService(InMemoryProviderHealthStore())
    measured = [UsageInfo(input_tokens=11, output_tokens=7, total_tokens=18)]
    started = asyncio.Event()

    async def exercise() -> None:
        provider = DeepSeekProvider(
            api_key="synthetic",
            health_service=health,
            health_provider_id="deepseek",
        )

        async def slow_op() -> str:
            started.set()
            await asyncio.sleep(10)
            return "never"

        task = asyncio.create_task(
            provider._run_provider_call(
                slow_op,
                timeout_seconds=5.0,
                measured_usage=measured,
            )
        )
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError) as caught:
            await task
        assert getattr(caught.value, "usage", None) == measured[-1]

    run(exercise())
    state = health.status("deepseek")
    assert state.sample_count == 0
    assert state.status == "unknown"


# ---------------------------------------------------------------------------
# B-P0-4 & B-P1-11a: Emergency Short-Circuit & SafetySignalGate Negation
# ---------------------------------------------------------------------------


def test_emergency_short_circuit_delivers_guidance_even_when_reviewed_provider_is_down(
    tmp_path: Path,
) -> None:
    provider = FakeProvider(error=ProviderError("provider_timeout"))
    provider.content_review_enabled = True
    pipeline, _ = make_pipeline(tmp_path, provider=provider)

    result = run(pipeline.consult(message="他现在拿刀威胁我，我还在现场"))

    assert result.turn_kind == "emergency_guidance"
    assert result.status == "escalate"
    assert result.coverage is not None
    assert "immediate_danger" in result.coverage.risk_flags
    assert result.guidance is not None
    assert provider.extraction_calls == 0


@pytest.mark.parametrize(
    "message",
    [
        "没有任何人身危险，就是房东不退押金",
        "不是转账被骗，只是退押金纠纷",
        "并非被骗转账，我只是网购退货被拒",
        "不存在人身危险，也不需要急救",
        "没有老师殴打学生，只是培训退费问题",
        "如果房东拿刀威胁我怎么办",
        "假设监控今晚就会覆盖该怎么处理",
        "去年转账被骗了，现在想问民事起诉流程",
        "昨天有人拿刀威胁我，今天已经报警安全了，想咨询赔偿",
        "人身危险已经解除，现在想问押金怎么要回",
    ],
)
def test_safety_signal_gate_blocks_negations_hypotheticals_and_past(
    message: str,
) -> None:
    assert SafetySignalGate().detect(message) == ()


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("房东没有退押金还拿刀威胁我", "immediate_danger"),
        ("房东无故拿刀威胁我", "immediate_danger"),
        ("我现在正在被打，无法离开现场", "immediate_danger"),
        ("孩子正在学校被老师殴打", "minor_harm"),
        ("人已经昏迷并且大量出血", "urgent_medical"),
        ("刚给骗子转账，银行卡里的钱被转走了", "fraud_loss"),
        ("监控今晚就会覆盖，证据马上消失", "evidence_loss"),
    ],
)
def test_safety_signal_gate_still_detects_real_ongoing_emergencies(
    message: str,
    expected: str,
) -> None:
    assert expected in SafetySignalGate().detect(message)


# ---------------------------------------------------------------------------
# B-P1-10 & #24 Blind Spot: Error Masking & platform_token_quota_exceeded
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("exc_factory", "expected_code"),
    [
        (lambda: ProviderError("provider_timeout", retryable=True), "provider_timeout"),
        (lambda: ProviderBusyError(), "provider_busy"),
        (lambda: ProviderError("provider_server_error", retryable=True), "provider_server_error"),
        (lambda: ProviderOutputError(), "provider_invalid_output"),
        (lambda: QuotaExceededError("platform_token_quota_exceeded"), "platform_token_quota_exceeded"),
    ],
)
@pytest.mark.parametrize("stage", ["extract", "compose"])
def test_pipeline_preserves_non_review_and_platform_quota_errors_with_content_review(
    tmp_path: Path,
    exc_factory,
    expected_code: str,
    stage: str,
) -> None:
    class FailingProvider(FakeProvider):
        content_review_enabled = True

        async def extract_facts(self, *args, **kwargs):
            if stage == "extract":
                raise exc_factory()
            return await super().extract_facts(*args, **kwargs)

        async def compose_grounded_answer(self, *args, **kwargs):
            if stage == "compose":
                raise exc_factory()
            return await super().compose_grounded_answer(*args, **kwargs)

    pipeline, _ = make_pipeline(tmp_path, provider=FailingProvider())
    with pytest.raises((ProviderError, QuotaExceededError)) as caught:
        run(
            pipeline.consult(
                message="押金2000元，房东扣2000元，没理由，而且合同没写可以扣。",
                jurisdiction="CN",
            )
        )
    assert caught.value.code == expected_code
    assert not isinstance(caught.value, ContentReviewUnavailable)


# ---------------------------------------------------------------------------
# B-P1-11b: Length Bounds & GENERAL_BASIS_REF_SET Completeness
# ---------------------------------------------------------------------------


def test_long_request_and_facts_do_not_crash_guidance_or_grounding_packet() -> None:
    long_request = "请对方书面说明全部扣费明细、计算依据与退款方案，" + ("核对项目" * 180)
    coverage = CoverageResult(
        mode="unverified_guidance",
        topic_id="service_contract",
        topic_label="服务合同",
        notice="一般指导",
    )
    guide = GuidanceBuilder().build(
        coverage,
        facts={
            "request": long_request,
            "harm": "损失说明" * 400,
            "evidence_status": "聊天记录和付款凭证" * 300,
        },
        message=long_request,
    )
    assert 1 <= len(guide.communication_guide.objective) <= 500
    assert 1 <= len(guide.communication_guide.message) <= 3000

    packet = GroundingPacket(
        current_message="测试长诉求",
        turn_intent="stated_goal",
        case_summary="摘要",
        coverage_mode="unverified_guidance",
        topic_id="service_contract",
        topic_label="服务合同",
        allowed_actions=["核对明细"],
        evidence_targets=["保留沟通记录"],
        letter_recipient=guide.communication_guide.recipient,
        letter_objective=guide.communication_guide.objective,
        letter_draft=guide.communication_guide.message[:1500],
    )
    assert len(packet.letter_objective or "") <= 500
    assert len(packet.letter_draft or "") <= 1500


def test_general_basis_ref_set_covers_borrowed_vehicle_procedure_and_context_refs() -> None:
    assert "民法典.第一千二百零九条" in GENERAL_BASIS_REF_SET
    assert set(PROCEDURE_BASIS_REFS) <= GENERAL_BASIS_REF_SET
    assert set(statute_context_refs("住房租赁条例.第十条")) <= GENERAL_BASIS_REF_SET
    assert set(statute_context_refs("民法典.第一千一百九十九条")) <= GENERAL_BASIS_REF_SET


# ---------------------------------------------------------------------------
# B-P1-12: Structured Output & Content Review Fixes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        '```json {"ok": true}```',
        '```{"ok": true}```',
        '```json\n{"ok": true}```',
        '```json {"ok": true}\n```',
        '```json\n{"ok": true}\n```',
    ],
)
def test_load_json_object_parses_one_two_and_multiline_fenced_json(raw: str) -> None:
    assert load_json_object(raw) == {"ok": True}


@pytest.mark.parametrize("raw", ['{"v": NaN}', '{"v": Infinity}', '{"v": -Infinity}'])
def test_load_json_object_rejects_non_finite_json_constants(raw: str) -> None:
    with pytest.raises(ProviderOutputError):
        load_json_object(raw)


def test_content_review_accepts_fenced_json_rejects_nan_and_keeps_relation_mismatch_with_negative() -> None:
    original = CrossCheckPacket(
        sources=[
            {"source_id": "m0", "name": "材料1", "paragraphs": [{"index": 1, "text": "客服称申请已提交。"}]},
            {"source_id": "m1", "name": "材料2", "paragraphs": [{"index": 1, "text": "财务尚未打款。"}]},
        ]
    )
    candidate = CrossCheckProse(
        summary="请核对申请和打款记录。",
        next_steps=[],
        issues=[
            {
                "kind": "support",
                "title": "环节衔接",
                "explanation": "申请已提交与财务尚未打款同时存在。",
                "question": "",
                "suggestion": "",
                "references": [
                    {"source_id": "m0", "paragraph": 1},
                    {"source_id": "m1", "paragraph": 1},
                ],
            }
        ],
    )
    packet = build_review_packet("crosscheck", original, candidate)
    payload = review_payload(packet)
    assert payload["temperature"] == 0

    sources = {source.source_id: source for source in packet.sources}
    refs = [
        {"source_id": sid, "quote": sources[sid].text}
        for sid in sources
        if sources[sid].role == "material_statement"
    ]
    valid_units = [
        {
            "unit_id": unit.unit_id,
            "status": "supported",
            "category": None,
            "references": [r for r in refs if r["source_id"] in unit.allowed_source_ids],
        }
        for unit in packet.units
    ]
    same_axis = {"status": "same", "references": refs}
    valid_comparisons = [
        {
            "comparison_id": row.comparison_id,
            "asserted_relation": "support" if row.declared_kind == "support" else "none",
            "subject": same_axis if row.declared_kind == "support" else None,
            "object": same_axis if row.declared_kind == "support" else None,
            "stage": same_axis if row.declared_kind == "support" else None,
            "time": same_axis if row.declared_kind == "support" else None,
        }
        for row in packet.comparisons
    ]

    fenced = '```json ' + json.dumps(
        {"units": valid_units, "comparisons": valid_comparisons, "unresolved_needs": []},
        ensure_ascii=False,
    ) + '```'
    assert parse_review(fenced, packet) is None

    with pytest.raises(ContentReviewUnavailable):
        parse_review('{"units": [], "bad": NaN}', packet)

    # Trigger candidate_relation_mismatch AND a negative unit simultaneously
    # (the previously unreachable dead branch in content_review.py:1028-1031).
    bad_units = json.loads(json.dumps(valid_units))
    bad_units[0]["status"] = "unsupported"
    bad_units[0]["category"] = "unsupported_fact"
    bad_comparisons = [
        {
            "comparison_id": row.comparison_id,
            "asserted_relation": "none",
            "subject": None,
            "object": None,
            "stage": None,
            "time": None,
        }
        for row in packet.comparisons
    ]
    with pytest.raises(ContentReviewRequired) as caught:
        parse_review(
            json.dumps(
                {"units": bad_units, "comparisons": bad_comparisons, "unresolved_needs": []},
                ensure_ascii=False,
            ),
            packet,
        )
    categories = [item["category"] for item in caught.value.review_issues]
    assert "unsupported_fact" in categories
    assert "source_conflict" in categories
    assert caught.value.repair_feedback["reason"] == "candidate_relation_mismatch"


# ---------------------------------------------------------------------------
# B-P1-13: Pooling, Response Bound, Deadline Clamping, CORS PUT, BYOK & Parity
# ---------------------------------------------------------------------------


def test_lifespan_pools_and_closes_llm_http_client_and_allows_cors_put(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        db_path=tmp_path / "app.db",
        cors_origins="http://127.0.0.1:5173",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        http_client = app.state.llm_http_client
        assert isinstance(http_client, httpx.AsyncClient)
        assert not http_client.is_closed
        assert http_client._trust_env is False

        preflight = client.options(
            "/api/sessions/test/workbench",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "PUT",
            },
        )
        assert preflight.status_code == 200
        assert "PUT" in preflight.headers.get("access-control-allow-methods", "")
    assert http_client.is_closed


def test_deepseek_clamps_per_call_timeout_and_rejects_oversized_response() -> None:
    observed_timeouts: list[object] = []

    class CapturingClient:
        async def post(self, url, *, headers, json, timeout):
            del url, headers, json
            observed_timeouts.append(timeout)
            return deepseek_response('{"ok": true}')

    async def exercise_timeout() -> None:
        provider = DeepSeekProvider(
            api_key="synthetic",
            timeout_seconds=45.0,
            total_timeout_seconds=1.5,
            client=CapturingClient(),  # type: ignore[arg-type]
        )

        async def op():
            await asyncio.sleep(0.2)
            return await provider._request({"messages": [], "max_tokens": 64})

        await provider._run_provider_call(op, timeout_seconds=1.0)

    run(exercise_timeout())
    assert len(observed_timeouts) == 1
    assert isinstance(observed_timeouts[0], float)
    assert 0 < observed_timeouts[0] <= 0.9

    async def exercise_oversize() -> None:
        oversized = b"x" * (MAX_PROVIDER_RESPONSE_BYTES + 1024)

        def handler(request: httpx.Request) -> httpx.Response:
            del request
            return httpx.Response(200, content=oversized)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = DeepSeekProvider(api_key="synthetic", client=client, max_retries=0)
            with pytest.raises(ProviderOutputError, match="上限"):
                await provider._request({"messages": [], "max_tokens": 64})

    run(exercise_oversize())


def test_byok_uses_isolated_executor_and_rate_limits_custom_test(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline, _ = make_pipeline(tmp_path)
    app = create_app(pipeline.settings, pipeline=pipeline)
    _, platform_executor, _ = initialize_execution_dependencies(app)
    custom_executor = initialize_custom_llm_executor(app)
    assert custom_executor is not platform_executor
    assert custom_executor.name == "custom_llm"

    captured_executors: list[object] = []

    class QuickCustom(FakeProvider):
        name = "custom"
        model = "gpt-6.1-sol"

        async def test_connection(self) -> bool:
            return True

    def fake_build(profile, settings, *, executor=None, client=None):
        del profile, settings, client
        captured_executors.append(executor)
        return QuickCustom()

    monkeypatch.setattr("app.api.providers.build_custom_provider", fake_build)
    profile = {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-6.1-sol",
        "api_key": "private-user-api-sentinel",
        "data_processing_accepted": True,
    }
    with TestClient(app) as client:
        for _ in range(10):
            resp = client.post("/api/providers/custom/test", json=profile)
            assert resp.status_code == 200
        limited = client.post("/api/providers/custom/test", json=profile)
        assert limited.status_code == 429
        assert limited.json()["detail"]["code"] == "rate_limit_exceeded"
    assert captured_executors and all(ex is custom_executor for ex in captured_executors)


def test_qwen_and_zhipu_honor_retries_temperature_and_catalog_health_keys() -> None:
    settings = Settings(
        _env_file=None,
        qwen_api_key="synthetic-qwen",
        zhipu_api_key="synthetic-zhipu",
        llm_max_retries=1,
    )
    health = ProviderHealthService(InMemoryProviderHealthStore())
    calls: list[dict] = []
    fail_flash = True

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if body["model"] == "qwen3.8-flash" and fail_flash:
            return httpx.Response(500, json={"error": "flash-down"})
        if body["model"] == "glm-4.7-flash" and len([c for c in calls if c["model"] == "glm-4.7-flash"]) == 1:
            return httpx.Response(500, json={"error": "transient"})
        return deepseek_response('{"ok": true}')

    async def exercise() -> None:
        nonlocal fail_flash
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            resolver = ProviderResolver.from_settings(
                settings,
                client=client,
                health_service=health,
            )
            qwen_main = resolver.resolve("qwen")
            qwen_flash = resolver.resolve("qwen_flash")
            qwen_kimi = resolver.resolve("qwen_kimi")
            zhipu = resolver.resolve("zhipu")

            assert isinstance(qwen_main, QwenProvider)
            assert isinstance(qwen_flash, QwenProvider)
            assert isinstance(zhipu, ZhipuProvider)
            assert qwen_main._max_retries == 1
            assert qwen_flash._max_retries == 1
            assert zhipu._max_retries == 1

            # qwen3.8-27b, qwen3.8-flash, and glm-4.7-flash preserve temperature=0;
            # kimi-k3 omits unsupported temperature.
            assert qwen_main._prepare_request_payload({"model": qwen_main.model, "temperature": 0})["temperature"] == 0
            assert qwen_flash._prepare_request_payload({"model": qwen_flash.model, "temperature": 0})["temperature"] == 0
            assert zhipu._prepare_request_payload({"model": zhipu.model, "temperature": 0})["temperature"] == 0
            assert "temperature" not in qwen_kimi._prepare_request_payload({"model": qwen_kimi.model, "temperature": 0})

            # Zhipu retries transient 500 once and succeeds.
            assert await zhipu.test_connection() is True

            # Qwen main succeeds; Qwen flash fails 3 times -> only qwen_flash degrades!
            assert await qwen_main.test_connection() is True
            for _ in range(3):
                with pytest.raises(ProviderError):
                    await qwen_flash.test_connection()

    run(exercise())
    assert health.status("qwen").status == "healthy"
    assert health.status("qwen_flash").status == "degraded"
    assert health.status("zhipu").status == "healthy"
    assert len([c for c in calls if c["model"] == "glm-4.7-flash"]) == 2
