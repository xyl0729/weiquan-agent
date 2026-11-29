"""Tests for multi-provider circuit-breaker failover and cross-model review."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json
from typing import Any

import httpx
import pytest

from app.agent.errors import ProviderBusyError, ProviderError, ProviderOutputError
from app.agent.grounding import GroundedAnswerComposition, GroundingPacket
from app.agent.models import ExtractionResult, UsageInfo
from app.config import Settings
from app.execution.bounded import BoundedExecutor
from app.health.service import ProviderHealthService
from app.providers.catalog import ProviderResolver
from app.providers.content_review import (
    ContentReviewRequired,
    ContentReviewUnavailable,
    build_review_packet,
)
from app.providers.deepseek import DeepSeekProvider
from app.providers.failover import FailoverProvider
from app.providers.health import InMemoryProviderHealthStore
from app.providers.qwen import QwenProvider


BASE = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


class _Clock:
    def __init__(self, current: datetime = BASE) -> None:
        self.current = current

    def __call__(self) -> datetime:
        return self.current


class _StubProvider:
    def __init__(
        self,
        name: str,
        model: str,
        *,
        health_key: str | None = None,
        error: Exception | None = None,
        health_service: ProviderHealthService | None = None,
        clock: _Clock | None = None,
    ) -> None:
        self.name = name
        self.model = model
        self.health_key = health_key or name
        self.content_review_enabled = True
        self.error = error
        self.calls: list[tuple[str, float | None]] = []
        self._health_service = health_service
        self._clock = clock

    async def extract_facts(
        self,
        message: str,
        context: dict[str, object],
        evidence: tuple[Any, ...] = (),
        *,
        timeout_seconds: float | None = None,
    ) -> ExtractionResult:
        del message, context, evidence
        self.calls.append(("extract_facts", timeout_seconds))
        if self.error is not None:
            if self._health_service is not None:
                self._health_service.record(
                    provider=self.health_key,
                    model=self.model,
                    outcome="timeout",
                    duration_ms=100,
                    occurred_at=self._clock() if self._clock else None,
                )
            raise self.error
        if self._health_service is not None:
            self._health_service.record(
                provider=self.health_key,
                model=self.model,
                outcome="success",
                duration_ms=50,
                occurred_at=self._clock() if self._clock else None,
            )
        return ExtractionResult(
            candidate_topic_id="unknown",
            facts={},
            unknown_slots=[],
            risk_flags=[],
            provider=self.name,
            model=self.model,
            usage=UsageInfo(input_tokens=10, output_tokens=5, total_tokens=15),
        )


def test_backup_result_passes_pipeline_identity_check(tmp_path) -> None:
    from tests.test_pipeline import make_pipeline

    primary = _StubProvider("deepseek", "primary", error=ProviderError("provider_timeout"))
    backup = _StubProvider("qwen", "backup")
    provider = FailoverProvider(primary=primary, fallbacks=[("qwen", backup)])
    pipeline, _ = make_pipeline(tmp_path)
    result = asyncio.run(provider.extract_facts("房东扣押金", {}))

    pipeline._verify_provider_identity(result, provider)
    assert (result.provider, result.model) == ("qwen", "backup")


def test_backup_cannot_claim_primary_identity() -> None:
    class Backup(_StubProvider):
        async def extract_facts(self, *args, **kwargs):
            result = await super().extract_facts(*args, **kwargs)
            return result.model_copy(update={"provider": "deepseek", "model": "primary"})

    primary = _StubProvider("deepseek", "primary", error=ProviderError("provider_network"))
    provider = FailoverProvider(primary=primary, fallbacks=[("qwen", Backup("qwen", "backup"))])
    with pytest.raises(ProviderOutputError):
        asyncio.run(provider.extract_facts("房东扣押金", {}))


def test_composition_failover_exposes_backup_in_response_and_storage(tmp_path) -> None:
    from app.providers.fake import FakeProvider
    from tests.test_pipeline import make_pipeline

    class Primary(FakeProvider):
        async def compose_grounded_answer(self, *args, **kwargs):
            raise ProviderError("provider_network", retryable=True)

    class Backup(FakeProvider):
        name = "backup"
        model = "backup-model"

    provider = FailoverProvider(primary=Primary(), fallbacks=[("backup", Backup())])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    result = asyncio.run(pipeline.consult(message="房东不退押金"))
    assert (result.provider_name, result.provider_model) == ("backup", "backup-model")
    saved = store.list_turns(result.session_id)[0]
    assert (saved.provider_name, saved.provider_model) == ("backup", "backup-model")


def test_failover_skips_backup_without_required_review() -> None:
    primary = _StubProvider("deepseek", "primary", error=ProviderError("provider_server_error"))
    backup = _StubProvider("qwen", "backup")
    backup.content_review_enabled = False
    provider = FailoverProvider(primary=primary, fallbacks=[("qwen", backup)])
    with pytest.raises(ProviderError) as caught:
        asyncio.run(provider.extract_facts("房东扣押金", {}))
    assert caught.value.code == "provider_server_error"
    assert not backup.calls


@pytest.mark.parametrize("cause", ["provider_timeout", "provider_server_error", "provider_invalid_output"])
def test_review_failure_is_classified_by_upstream_cause(cause) -> None:
    error = ContentReviewUnavailable()
    error.__cause__ = ProviderError(cause)
    primary = _StubProvider("deepseek", "primary", error=error)
    backup = _StubProvider("qwen", "backup")
    provider = FailoverProvider(primary=primary, fallbacks=[("qwen", backup)])
    if cause == "provider_invalid_output":
        with pytest.raises(ContentReviewUnavailable):
            asyncio.run(provider.extract_facts("房东扣押金", {}))
        assert not backup.calls
    else:
        result = asyncio.run(provider.extract_facts("房东扣押金", {}))
        assert result.provider == "qwen"


@pytest.mark.parametrize(
    ("transport_error", "code"),
    [(httpx.RemoteProtocolError("upstream disconnected"), "provider_network"),
     (httpx.StreamClosed(), "provider_network"),
     (httpx.ReadTimeout("upstream stalled"), "provider_timeout")],
)
def test_stream_transport_errors_use_failover_classification(transport_error, code):
    from app.providers.failover import is_failover_error

    class BrokenStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"{"
            raise transport_error

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, stream=BrokenStream()),
        )) as client:
            provider = DeepSeekProvider(api_key="test", client=client, max_retries=0)
            with pytest.raises(ProviderError) as caught:
                await provider._post(headers={}, payload={})
            assert caught.value.code == code
            assert is_failover_error(caught.value)

    asyncio.run(exercise())


def test_two_compositions_leave_capacity_for_fact_extraction(monkeypatch) -> None:
    async def exercise():
        packet = _sample_grounding_packet()
        author_gate = asyncio.Event()
        author_started = asyncio.Event()
        reviewer_started = asyncio.Event()
        reviewer_gate = asyncio.Event()
        executor = BoundedExecutor(name="author", max_concurrency=2, max_waiting=4)
        reviewer = DeepSeekProvider(api_key="reviewer", model="reviewer")
        author = DeepSeekProvider(
            api_key="author", model="deepseek-flash", executor=executor,
            reviewer_provider=reviewer, content_review_enabled=True,
        )
        requests = 0
        candidate = _sample_candidate()

        async def post(**kwargs):
            nonlocal requests
            if kwargs["payload"]["temperature"] == 0.1:
                requests += 1
                author_started.set()
                await author_gate.wait()
                content = candidate.model_dump_json(include={"direct_reply", "actions", "evidence",
                                                             "next_question", "used_statute_ids", "letter_body"})
            else:
                content = json.dumps({"scenario_id": "unsupported", "candidate_topic_id": "unknown",
                                      "facts": {}, "unknown_slots": [], "risk_flags": []})
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

        async def review(*args, **kwargs):
            reviewer_started.set()
            await reviewer_gate.wait()
            return _approve_all_units_json(packet, candidate), UsageInfo(), None

        monkeypatch.setattr(author, "_post", post)
        monkeypatch.setattr(reviewer, "execute_review_request", review)
        tasks = [asyncio.create_task(author.compose_grounded_answer(packet)) for _ in range(2)]
        try:
            await asyncio.wait_for(author_started.wait(), 2)
            await asyncio.sleep(0)
            assert executor.snapshot().running == 1
            await asyncio.wait_for(author.extract_facts("商家未交付", {}), 2)
            assert requests == 1
            author_gate.set()
            await asyncio.wait_for(reviewer_started.wait(), 2)
            while executor.snapshot().running or executor.snapshot().waiting:
                await asyncio.sleep(0.001)
                if all(task.done() for task in tasks):
                    break
            assert requests == 2
            assert executor.snapshot().running == 0
            reviewer_gate.set()
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(asyncio.wait_for(exercise(), 5))


def _degrade(
    health: ProviderHealthService,
    provider_id: str,
    *,
    model: str,
    at: datetime,
) -> None:
    for offset in range(3):
        health.record(
            provider=provider_id,
            model=model,
            outcome="rate_limited",
            duration_ms=200,
            occurred_at=at - timedelta(seconds=20 - offset * 5),
        )


def test_failover_skips_circuit_open_primary_to_healthy_fallback() -> None:
    clock = _Clock(BASE)
    health = ProviderHealthService(InMemoryProviderHealthStore(), now=clock)
    _degrade(health, "deepseek", model="deepseek-flash", at=BASE)

    primary = _StubProvider("deepseek", "deepseek-flash", health_service=health, clock=clock)
    backup = _StubProvider("qwen", "qwen3.8-27b", health_service=health, clock=clock)
    failover = FailoverProvider(
        primary=primary,
        primary_id="deepseek",
        fallbacks=[("qwen", backup)],
        health_service=health,
        circuit_half_open_seconds=60,
        now=clock,
    )

    result = asyncio.run(failover.extract_facts("房东扣押金", {}))

    assert result.provider == "qwen"
    assert primary.calls == []
    assert len(backup.calls) == 1


def test_failover_half_open_probe_after_window_and_recovery() -> None:
    clock = _Clock(BASE)
    health = ProviderHealthService(InMemoryProviderHealthStore(), now=clock)
    _degrade(health, "deepseek", model="deepseek-flash", at=BASE)

    primary = _StubProvider("deepseek", "deepseek-flash", health_service=health, clock=clock)
    backup = _StubProvider("qwen", "qwen3.8-27b", health_service=health, clock=clock)
    failover = FailoverProvider(
        primary=primary,
        primary_id="deepseek",
        fallbacks=[("qwen", backup)],
        health_service=health,
        circuit_half_open_seconds=60,
        now=clock,
    )

    # Still inside the 60s open window -> primary skipped.
    clock.current = BASE + timedelta(seconds=30)
    first = asyncio.run(failover.extract_facts("房东扣押金", {}))
    assert first.provider == "qwen"
    assert len(primary.calls) == 0

    # After 60s -> half-open allows primary probe, and consecutive successes recover it.
    clock.current = BASE + timedelta(seconds=65)
    probe_1 = asyncio.run(failover.extract_facts("房东扣押金", {}))
    assert probe_1.provider == "deepseek"
    assert len(primary.calls) == 1

    # Consecutive success recovery continues without re-opening the circuit.
    # 3 failures + 4 successes => 3/7 < 50% failure ratio => recovers to healthy.
    clock.current = BASE + timedelta(seconds=66)
    probe_2 = asyncio.run(failover.extract_facts("房东扣押金", {}))
    clock.current = BASE + timedelta(seconds=67)
    probe_3 = asyncio.run(failover.extract_facts("房东扣押金", {}))
    clock.current = BASE + timedelta(seconds=68)
    probe_4 = asyncio.run(failover.extract_facts("房东扣押金", {}))
    assert probe_2.provider == "deepseek"
    assert probe_3.provider == "deepseek"
    assert probe_4.provider == "deepseek"
    assert health.status("deepseek", now=clock.current).status == "healthy"


def test_failover_falls_back_to_primary_when_all_providers_degraded() -> None:
    clock = _Clock(BASE)
    health = ProviderHealthService(InMemoryProviderHealthStore(), now=clock)
    _degrade(health, "deepseek", model="deepseek-flash", at=BASE)
    _degrade(health, "qwen", model="qwen3.8-27b", at=BASE)

    primary = _StubProvider("deepseek", "deepseek-flash", health_service=health, clock=clock)
    backup = _StubProvider("qwen", "qwen3.8-27b", health_service=health, clock=clock)
    failover = FailoverProvider(
        primary=primary,
        primary_id="deepseek",
        fallbacks=[("qwen", backup)],
        health_service=health,
        circuit_half_open_seconds=60,
        now=clock,
    )

    result = asyncio.run(failover.extract_facts("房东扣押金", {}))

    assert result.provider == "deepseek"
    assert len(primary.calls) == 1
    assert backup.calls == []


@pytest.mark.parametrize(
    "error",
    [
        ProviderError("provider_rate_limited", retryable=True),
        ProviderError("provider_timeout", retryable=True),
        ProviderError("provider_network", retryable=True),
        ProviderError("provider_server_error", retryable=True),
        ProviderBusyError(),
    ],
)
def test_failover_switches_on_retryable_upstream_errors(error: ProviderError) -> None:
    primary = _StubProvider("deepseek", "deepseek-flash", error=error)
    backup = _StubProvider("qwen", "qwen3.8-27b")
    failover = FailoverProvider(
        primary=primary,
        primary_id="deepseek",
        fallbacks=[("qwen", backup)],
    )

    result = asyncio.run(
        failover.extract_facts("房东扣押金", {}, timeout_seconds=30.0)
    )

    assert result.provider == "qwen"
    assert len(primary.calls) == 1
    assert len(backup.calls) == 1
    assert backup.calls[0][1] is not None and backup.calls[0][1] <= 30.0


@pytest.mark.parametrize(
    "error",
    [
        ProviderError("provider_rejected"),
        ProviderOutputError(),
        ContentReviewRequired([{"category": "unsupported_fact", "excerpt": "x", "question": "q"}]),
    ],
)
def test_failover_does_not_mask_non_retryable_errors(error: ProviderError) -> None:
    primary = _StubProvider("deepseek", "deepseek-flash", error=error)
    backup = _StubProvider("qwen", "qwen3.8-27b")
    failover = FailoverProvider(
        primary=primary,
        primary_id="deepseek",
        fallbacks=[("qwen", backup)],
    )

    with pytest.raises(ProviderError) as caught:
        asyncio.run(failover.extract_facts("房东扣押金", {}))

    assert caught.value.code == error.code
    assert len(primary.calls) == 1
    assert backup.calls == []


def test_provider_resolver_wires_failover_only_when_configured() -> None:
    health = ProviderHealthService(InMemoryProviderHealthStore())
    default_settings = Settings(
        _env_file=None,
        llm_provider="deepseek",
        deepseek_api_key="dk-key",
        qwen_api_key="qw-key",
    )
    plain_resolver = ProviderResolver.from_settings(
        default_settings,
        health_service=health,
    )
    assert isinstance(plain_resolver.resolve("deepseek"), DeepSeekProvider)
    assert not isinstance(plain_resolver.resolve("deepseek"), FailoverProvider)

    failover_settings = default_settings.model_copy(
        update={
            "llm_fallback_providers": "qwen,zhipu",
            "provider_circuit_half_open_seconds": 45,
        }
    )
    failover_resolver = ProviderResolver.from_settings(
        failover_settings,
        health_service=health,
    )
    wrapped = failover_resolver.resolve("deepseek")
    assert isinstance(wrapped, FailoverProvider)
    assert [pid for pid, _ in wrapped.provider_chain] == ["deepseek", "qwen"]
    assert failover_resolver.resolve("fake").name == "fake"


def _sample_grounding_packet() -> GroundingPacket:
    return GroundingPacket(
        coverage_mode="unverified_guidance",
        turn_intent="question",
        topic_id="service_contract",
        topic_label="服务合同纠纷",
        current_message="商家没有按约定交付服务，我想先发消息请对方说明原因。",
        case_summary="商家未按约定交付服务。",
        current_goal="请对方说明未交付原因",
        confirmed_facts={},
        completed_actions=[],
        allowed_actions=["先向商家书面确认交付延迟原因及预计时间"],
        evidence_targets=["保留下单记录与沟通截图"],
        limitations=["以下内容基于你的陈述整理，具体处理仍需结合合同与证据核对。"],
        one_allowed_next_question=None,
        verified_statutes=[],
        review_sources=["用户原话：商家没有按约定交付服务，我想先发消息请对方说明原因。"],
    )


def _sample_candidate() -> GroundedAnswerComposition:
    return GroundedAnswerComposition(
        direct_reply="可以先向商家书面询问未按约定交付服务的原因，并保留相关下单和沟通记录。",
        actions=["先向商家书面确认交付延迟原因及预计时间"],
        evidence=["保留下单记录与沟通截图"],
        legal_explanation=[],
        limitations=["以下内容基于你的陈述整理，具体处理仍需结合合同与证据核对。"],
        next_question=None,
        used_statute_ids=[],
        letter_body=None,
        provider="deepseek",
        model="deepseek-flash",
        usage=UsageInfo(input_tokens=100, output_tokens=40, total_tokens=140),
    )


def _approve_all_units_json(packet: GroundingPacket, candidate: GroundedAnswerComposition) -> str:
    review = build_review_packet("consultation", packet, candidate)
    s1_quote = review.sources[0].text[:20]
    units_payload = []
    for unit in review.units:
        source_id = unit.required_source_groups[0][0] if unit.required_source_groups else unit.allowed_source_ids[0]
        source = next(s for s in review.sources if s.source_id == source_id)
        units_payload.append(
            {
                "unit_id": unit.unit_id,
                "status": "supported",
                "references": [
                    {
                        "source_id": source.source_id,
                        "quote": source.text[:20] if source.text else s1_quote,
                        "excerpt_id": None,
                    }
                ],
                "category": None,
                "explanation": "",
            }
        )
    return json.dumps(
        {
            "units": units_payload,
            "unresolved_needs": [],
            "comparisons": [],
        },
        ensure_ascii=False,
    )


def test_cross_model_review_and_platform_qwen_requests_share_upstream_limit() -> None:
    from tests.test_providers import deepseek_response

    async def exercise():
        packet = _sample_grounding_packet()
        candidate = _sample_candidate()
        executor = BoundedExecutor(name="platform", max_concurrency=2, max_waiting=4)
        review_started = asyncio.Event()
        release = asyncio.Event()
        qwen_requests = []
        in_flight = peak = 0

        async def handler(request):
            nonlocal in_flight, peak
            if request.url.host == "api.deepseek.com":
                return deepseek_response(candidate.model_dump_json(include={
                    "direct_reply", "actions", "evidence", "next_question", "used_statute_ids", "letter_body",
                }))
            body = json.loads(request.content)
            is_review = not qwen_requests
            qwen_requests.append((request.url, body["model"], request.headers["Authorization"]))
            in_flight += 1
            peak = max(peak, in_flight)
            if is_review:
                review_started.set()
            try:
                await release.wait()
                if is_review:
                    return deepseek_response(_approve_all_units_json(packet, candidate))
                return deepseek_response(json.dumps({
                    "scenario_id": "unsupported", "candidate_topic_id": "unknown",
                    "facts": {}, "unknown_slots": [], "risk_flags": [],
                }))
            finally:
                in_flight -= 1

        settings = Settings(
            _env_file=None,
            llm_provider="deepseek",
            deepseek_api_key="fixture-author",
            qwen_api_key="fixture-reviewer",
            qwen_model="qwen3.8-flash",
            content_review_provider="qwen",
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            resolver = ProviderResolver.from_settings(settings, client=client, executor=executor)
            tasks = [asyncio.create_task(resolver.resolve("deepseek").compose_grounded_answer(packet))]
            try:
                await review_started.wait()
                for provider_id in ("qwen", "qwen_flash"):
                    tasks.append(asyncio.create_task(resolver.resolve(provider_id).extract_facts("商家未交付", {})))
                while len(qwen_requests) + executor.snapshot().waiting < 3:
                    await asyncio.sleep(0)
                assert peak == executor.max_concurrency
                release.set()
                await asyncio.gather(*tasks)
                assert peak == executor.max_concurrency
                assert len(qwen_requests) == 3 and len(set(qwen_requests)) == 1
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(asyncio.wait_for(exercise(), 5))


@pytest.mark.parametrize("cross_model", [True, False])
def test_composition_reviewer_uses_only_its_own_request_slot(cross_model) -> None:
    packet = _sample_grounding_packet()
    candidate = _sample_candidate()
    review_json = _approve_all_units_json(packet, candidate)
    seen_requests: list[dict[str, Any]] = []
    health = ProviderHealthService(InMemoryProviderHealthStore())
    author_executor = BoundedExecutor(name="deepseek", max_concurrency=1, max_waiting=0)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen_requests.append(
            {
                "url": str(request.url),
                "model": body["model"],
                "auth": request.headers.get("authorization"),
            }
        )
        if len(seen_requests) == 1:
            # Author call: compose grounded answer
            return httpx.Response(
                200,
                json={
                    "id": "author-1",
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "direct_reply": candidate.direct_reply,
                                        "actions": candidate.actions,
                                        "evidence": candidate.evidence,
                                        "next_question": None,
                                        "used_statute_ids": [],
                                        "letter_body": None,
                                    },
                                    ensure_ascii=False,
                                )
                            }
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 100,
                        "completion_tokens": 40,
                        "total_tokens": 140,
                    },
                },
            )
        assert author_executor.snapshot().running == 1
        return httpx.Response(
            200,
            json={
                "id": "reviewer-1",
                "choices": [{"message": {"content": review_json}}],
                "usage": {
                    "prompt_tokens": 60,
                    "completion_tokens": 25,
                    "total_tokens": 85,
                },
            },
        )

    async def exercise() -> GroundedAnswerComposition:
        settings = Settings(
            _env_file=None,
            llm_provider="deepseek",
            deepseek_api_key="sk-deepseek-author",
            qwen_api_key="sk-qwen-reviewer",
            content_review_provider="qwen" if cross_model else None,
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            resolver = ProviderResolver.from_settings(
                settings,
                client=client,
                executor=author_executor,
                health_service=health,
            )
            author = resolver.resolve("deepseek")
            assert isinstance(author, DeepSeekProvider)
            if cross_model:
                assert isinstance(author.reviewer_provider, QwenProvider)
                assert author.reviewer_provider._executor is author_executor
            else:
                assert author.reviewer_provider is None
            # Same-provider entry preserves self-review (no redundant wrapper).
            qwen_author = resolver.resolve("qwen")
            assert isinstance(qwen_author, QwenProvider)
            assert qwen_author.reviewer_provider is None
            return await author.compose_grounded_answer(packet)

    result = asyncio.run(asyncio.wait_for(exercise(), 5))

    assert len(seen_requests) == 2
    assert seen_requests[0]["model"] == "deepseek-flash"
    assert seen_requests[0]["auth"] == "Bearer sk-deepseek-author"
    assert seen_requests[1]["model"] == ("qwen3.8-27b" if cross_model else "deepseek-flash")
    assert seen_requests[1]["auth"] == ("Bearer sk-qwen-reviewer" if cross_model else "Bearer sk-deepseek-author")
    assert result.usage.total_tokens == 225
    assert health.status("deepseek").status == "healthy"
    if cross_model:
        assert health.status("qwen").status == "healthy"


def test_self_review_is_preserved_when_content_review_provider_unset() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="deepseek",
        deepseek_api_key="sk-deepseek-only",
        qwen_api_key="sk-qwen-unused",
    )
    resolver = ProviderResolver.from_settings(settings)
    author = resolver.resolve("deepseek")
    assert isinstance(author, DeepSeekProvider)
    assert author.reviewer_provider is None


def test_same_upstream_reviewer_alias_uses_author_executor() -> None:
    executor = BoundedExecutor(name="author", max_concurrency=2, max_waiting=4)
    settings = Settings(
        _env_file=None,
        llm_provider="qwen",
        qwen_api_key="qwen-test",
        qwen_model="qwen3.8-flash",
        content_review_provider="qwen_flash",
    )
    provider = ProviderResolver.from_settings(settings, executor=executor).resolve()
    assert provider.reviewer_provider is None
