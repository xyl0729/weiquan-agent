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


def test_cross_model_independent_reviewer_uses_separate_provider_and_executor() -> None:
    packet = _sample_grounding_packet()
    candidate = _sample_candidate()
    review_json = _approve_all_units_json(packet, candidate)
    seen_requests: list[dict[str, Any]] = []
    health = ProviderHealthService(InMemoryProviderHealthStore())

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen_requests.append(
            {
                "url": str(request.url),
                "model": body["model"],
                "auth": request.headers.get("authorization"),
            }
        )
        if "deepseek" in str(request.url):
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
        # Reviewer call on Qwen endpoint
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
        # Author executor has max_concurrency=1 and max_waiting=0: if the
        # reviewer tried to acquire the author's executor slot it would fail
        # immediately with ProviderBusyError!
        author_executor = BoundedExecutor(
            name="deepseek",
            max_concurrency=1,
            max_waiting=0,
        )
        reviewer_executor = BoundedExecutor(
            name="content_review",
            max_concurrency=1,
            max_waiting=0,
        )
        settings = Settings(
            _env_file=None,
            llm_provider="deepseek",
            deepseek_api_key="sk-deepseek-author",
            qwen_api_key="sk-qwen-reviewer",
            content_review_provider="qwen",
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            resolver = ProviderResolver.from_settings(
                settings,
                client=client,
                executor=author_executor,
                reviewer_executor=reviewer_executor,
                health_service=health,
            )
            author = resolver.resolve("deepseek")
            assert isinstance(author, DeepSeekProvider)
            assert isinstance(author.reviewer_provider, QwenProvider)
            assert author.reviewer_provider._executor is reviewer_executor
            assert author.reviewer_provider._executor is not author._executor
            # Same-provider entry preserves self-review (no redundant wrapper).
            qwen_author = resolver.resolve("qwen")
            assert isinstance(qwen_author, QwenProvider)
            assert qwen_author.reviewer_provider is None
            return await author.compose_grounded_answer(packet)

    result = asyncio.run(exercise())

    assert len(seen_requests) == 2
    assert seen_requests[0]["model"] == "deepseek-flash"
    assert seen_requests[0]["auth"] == "Bearer sk-deepseek-author"
    assert seen_requests[1]["model"] == "qwen3.8-27b"
    assert seen_requests[1]["auth"] == "Bearer sk-qwen-reviewer"
    assert result.usage.total_tokens == 225
    assert health.status("deepseek").status == "healthy"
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
