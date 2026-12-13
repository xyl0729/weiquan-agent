from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import json
import logging
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.agent.errors import (
    ProviderBusyError,
    ProviderError,
    ProviderOutputError,
)
from app.agent.grounding import GroundedAnswerComposition, GroundingPacket
from app.agent.models import UsageInfo
from app.api.errors import safe_error_detail
from app.api.streaming import consult_events
from app.execution.bounded import BoundedExecutor
from app.limits.reservations import (
    InMemoryQuotaStore,
    QuotaService,
    token_quota_scope,
)
from app.main import create_app
from app.observability.logging import SAFE_LOG_FIELDS, SafeJsonFormatter
from app.providers.content_review import ContentReviewRequired, build_review_packet
from app.providers.custom import OpenAICompatibleProvider
from app.providers.deepseek import (
    DeepSeekProvider,
    MAX_PROVIDER_STREAM_CONTENT_CHARS,
)
from app.providers.failover import FailoverProvider
from app.providers.qwen import QwenProvider
from tests.test_consult_stream import parse_events, stage_steps
from tests.test_pipeline import make_pipeline, run


class _TrackingAsyncByteStream(httpx.AsyncByteStream):
    """Async byte stream that yields chunks with optional delays and tracks aclose()."""

    def __init__(self, iterator_factory) -> None:
        self._iterator_factory = iterator_factory
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._iterator_factory():
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


def _sse_data(payload: dict[str, Any]) -> bytes:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")


def _sample_packet(*, with_letter: bool = False) -> GroundingPacket:
    message = (
        "商家没有按约定交付服务，帮我写两句微信发给对方要求说明原因。"
        if with_letter
        else "商家没有按约定交付服务，我想先核对后续怎么沟通。"
    )
    return GroundingPacket(
        coverage_mode="unverified_guidance",
        turn_intent="question",
        topic_id="service_contract",
        topic_label="服务合同纠纷",
        current_message=message,
        case_summary="商家未按约定交付服务。",
        current_goal="请对方说明未交付原因",
        confirmed_facts={},
        completed_actions=[],
        allowed_actions=["先向商家书面确认交付延迟原因及预计时间"],
        evidence_targets=["保留下单记录与沟通截图"],
        limitations=["以下内容基于你的陈述整理，具体处理仍需结合合同与证据核对。"],
        one_allowed_next_question=None,
        verified_statutes=[],
        letter_draft="你好，请说明未按约定交付服务的原因及预计处理时间。" if with_letter else None,
        review_sources=[f"用户原话：{message}"],
    )


def _sample_composition_payload(*, with_letter: bool = False) -> dict[str, Any]:
    return {
        "direct_reply": "可以先向商家书面询问未按约定交付服务的原因，并保留相关下单和沟通记录。",
        "actions": ["先向商家书面确认交付延迟原因及预计时间"],
        "evidence": ["保留下单记录与沟通截图"],
        "next_question": None,
        "used_statute_ids": [],
        "letter_body": (
            "你好，你方尚未按约定交付服务。请书面说明未交付原因及预计处理时间。"
            if with_letter
            else None
        ),
    }


def _approve_review_json(packet: GroundingPacket, payload: dict[str, Any]) -> str:
    candidate = GroundedAnswerComposition(
        direct_reply=payload["direct_reply"],
        actions=payload["actions"],
        evidence=payload["evidence"],
        legal_explanation=[],
        limitations=list(packet.limitations),
        next_question=payload["next_question"],
        used_statute_ids=payload["used_statute_ids"],
        letter_body=payload["letter_body"],
        provider="deepseek",
        model="deepseek-flash",
        usage=UsageInfo(input_tokens=10, output_tokens=5, total_tokens=15),
    )
    review = build_review_packet("consultation", packet, candidate)
    units_payload = []
    for unit in review.units:
        source_id = (
            unit.required_source_groups[0][0]
            if unit.required_source_groups
            else unit.allowed_source_ids[0]
        )
        source = next(s for s in review.sources if s.source_id == source_id)
        units_payload.append(
            {
                "unit_id": unit.unit_id,
                "status": "supported",
                "references": [
                    {
                        "source_id": source.source_id,
                        "quote": source.text[:20],
                        "excerpt_id": None,
                    }
                ],
                "category": None,
                "explanation": "",
            }
        )
    return json.dumps(
        {"units": units_payload, "unresolved_needs": [], "comparisons": []},
        ensure_ascii=False,
    )


def _capture_provider_logs() -> tuple[logging.Handler, list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    formatter = SafeJsonFormatter()

    class _ListHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            formatted = json.loads(formatter.format(record))
            assert set(formatted) <= SAFE_LOG_FIELDS
            records.append(formatted)

    handler = _ListHandler()
    logger = logging.getLogger("weiquan.provider")
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    return handler, records


# ---------------------------------------------------------------------------
# 1. Upstream True SSE Streaming Scoped Only to compose_grounded_answer
# ---------------------------------------------------------------------------


def test_only_compose_grounded_answer_enables_upstream_sse_and_reuses_merge_and_review() -> None:
    packet = _sample_packet(with_letter=True)
    composition_dict = _sample_composition_payload(with_letter=True)
    composition_json = json.dumps(composition_dict, ensure_ascii=False)
    review_json = _approve_review_json(packet, composition_dict)
    seen_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen_payloads.append(body)
        if body.get("stream") is True:
            # Split JSON across chunks, including mid-UTF-8 byte boundaries,
            # interleaved with SSE keep-alive comments and empty delta frames.
            raw_frames = (
                b": keep-alive\n\n"
                + _sse_data({"id": "sse-compose-1", "choices": [{"index": 0, "delta": {"role": "assistant"}}]})
                + _sse_data({"id": "sse-compose-1", "choices": [{"index": 0, "delta": {"content": composition_json[:25]}}]})
                + _sse_data({"id": "sse-compose-1", "choices": [{"index": 0, "delta": {"content": ""}}]})
                + _sse_data({"id": "sse-compose-1", "choices": [{"index": 0, "delta": {"content": composition_json[25:]}}]})
                + _sse_data({"id": "sse-compose-1", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
                + _sse_data(
                    {
                        "id": "sse-compose-1",
                        "choices": [],
                        "usage": {"prompt_tokens": 110, "completion_tokens": 45, "total_tokens": 155},
                    }
                )
                + b"data: [DONE]\n\n"
            )

            async def iter_bytes() -> AsyncIterator[bytes]:
                # Deliberately slice at 7-byte boundaries to split multi-byte UTF-8 chars.
                for idx in range(0, len(raw_frames), 7):
                    yield raw_frames[idx : idx + 7]

            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream; charset=utf-8"},
                stream=_TrackingAsyncByteStream(iter_bytes),
            )

        # Non-streaming calls: extract_facts or content_review.
        system_prompt = body["messages"][0]["content"]
        if "内容核对" in system_prompt or "units" in system_prompt or "审核" in system_prompt:
            return httpx.Response(
                200,
                json={
                    "id": "review-1",
                    "choices": [{"message": {"content": review_json}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100},
                },
            )
        return httpx.Response(
            200,
            json={
                "id": "extract-1",
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "scenario_id": "unsupported",
                                    "facts": {},
                                    "unknown_slots": [],
                                    "confidence": 0.8,
                                },
                                ensure_ascii=False,
                            )
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60},
            },
        )

    async def exercise() -> GroundedAnswerComposition:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = DeepSeekProvider(
                api_key="synthetic-key",
                client=client,
                content_review_enabled=True,
                max_retries=0,
            )
            await provider.extract_facts("商家未按约定交付服务", {"allowed_scenario_ids": ["deposit_deduction"]})
            return await provider.compose_grounded_answer(packet)

    result = run(exercise())

    assert len(seen_payloads) == 3
    extract_payload, compose_payload, review_payload = seen_payloads
    # Only compose_grounded_answer enables streaming + include_usage.
    assert "stream" not in extract_payload
    assert "stream_options" not in extract_payload
    assert compose_payload["stream"] is True
    assert compose_payload["stream_options"] == {"include_usage": True}
    assert "stream" not in review_payload
    assert "stream_options" not in review_payload

    # Reused JSON parsing, merge_grounded_answer (including letter_body), and review usage merge.
    assert result.request_id == "sse-compose-1"
    assert result.letter_body is not None and "说明未交付原因" in result.letter_body
    assert result.usage.input_tokens == 190
    assert result.usage.output_tokens == 65
    assert result.usage.total_tokens == 255
    assert result.usage.accounting_complete is True


def test_openai_compatible_sse_stream_still_blocks_api_key_echo() -> None:
    packet = _sample_packet()
    secret = "sk-live-secret-token-999"
    leaked_payload = _sample_composition_payload()
    leaked_payload["direct_reply"] = f"请联系客服 {secret} 处理。"

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        frames = (
            _sse_data({"id": "sse-leak", "choices": [{"index": 0, "delta": {"content": json.dumps(leaked_payload, ensure_ascii=False)}}]})
            + _sse_data({"id": "sse-leak", "choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}})
            + b"data: [DONE]\n\n"
        )

        async def iter_bytes() -> AsyncIterator[bytes]:
            yield frames

        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=_TrackingAsyncByteStream(iter_bytes),
        )

    async def exercise() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                api_key=secret,
                model="qwen3.8-27b",
                base_url="https://maas.qianwenaiapi.com/compatible-mode/v1",
                client=client,
                max_retries=0,
            )
            with pytest.raises(ProviderOutputError, match="安全校验") as caught:
                await provider.compose_grounded_answer(packet)
            assert caught.value.usage.total_tokens == 30

    run(exercise())


def test_sse_stream_enforces_content_char_limit_and_closes_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.providers.deepseek.MAX_PROVIDER_STREAM_CONTENT_CHARS", 64)
    packet = _sample_packet()
    streams: list[_TrackingAsyncByteStream] = []

    def handler(request: httpx.Request) -> httpx.Response:
        del request

        async def iter_bytes() -> AsyncIterator[bytes]:
            for _ in range(10):
                yield _sse_data({"id": "sse-big", "choices": [{"index": 0, "delta": {"content": "A" * 20}}]})
                await asyncio.sleep(0)

        stream = _TrackingAsyncByteStream(iter_bytes)
        streams.append(stream)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)

    async def exercise() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = DeepSeekProvider(api_key="synthetic", client=client, max_retries=0)
            with pytest.raises(ProviderOutputError, match="上限"):
                await provider.compose_grounded_answer(packet)

    run(exercise())
    assert len(streams) == 1
    assert streams[0].closed is True
    assert MAX_PROVIDER_STREAM_CONTENT_CHARS > 64


# ---------------------------------------------------------------------------
# 2. Three-Layer Liveness Timeouts (Heartbeats / Empty Deltas Never Reset Timers)
# ---------------------------------------------------------------------------


def test_first_content_timeout_triggers_despite_continuous_heartbeats_and_empty_deltas() -> None:
    packet = _sample_packet()
    streams: list[_TrackingAsyncByteStream] = []

    def handler(request: httpx.Request) -> httpx.Response:
        del request

        async def iter_bytes() -> AsyncIterator[bytes]:
            while True:
                yield b": keep-alive\n\n"
                await asyncio.sleep(0.01)
                yield _sse_data({"id": "sse-empty", "choices": [{"index": 0, "delta": {"content": ""}}]})
                await asyncio.sleep(0.01)
                yield _sse_data({"id": "sse-empty", "choices": [{"index": 0, "delta": {}}]})
                await asyncio.sleep(0.01)

        stream = _TrackingAsyncByteStream(iter_bytes)
        streams.append(stream)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)

    async def exercise() -> ProviderError:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = DeepSeekProvider(
                api_key="synthetic",
                client=client,
                max_retries=0,
                timeout_seconds=5.0,
                total_timeout_seconds=5.0,
                first_content_timeout_seconds=0.06,
                content_idle_timeout_seconds=1.0,
            )
            with pytest.raises(ProviderError) as caught:
                await provider.compose_grounded_answer(packet)
            return caught.value

    err = run(asyncio.wait_for(exercise(), timeout=2.0))
    assert err.category == "provider_timeout"
    assert getattr(err, "billing_state", None) == "cost_unknown"
    assert len(streams) == 1
    assert streams[0].closed is True


def test_content_idle_timeout_triggers_after_first_token_despite_heartbeats_and_empty_deltas() -> None:
    packet = _sample_packet()
    streams: list[_TrackingAsyncByteStream] = []

    def handler(request: httpx.Request) -> httpx.Response:
        del request

        async def iter_bytes() -> AsyncIterator[bytes]:
            # First real content arrives immediately, satisfying first_content_timeout.
            yield _sse_data({"id": "sse-idle", "choices": [{"index": 0, "delta": {"content": "{\"direct_reply\":"}}]})
            # Afterwards only empty heartbeats and empty deltas arrive forever.
            while True:
                await asyncio.sleep(0.01)
                yield b": keep-alive\n\n"
                await asyncio.sleep(0.01)
                yield _sse_data({"id": "sse-idle", "choices": [{"index": 0, "delta": {"content": None}}]})
                await asyncio.sleep(0.01)
                yield _sse_data({"id": "sse-idle", "choices": [{"index": 0, "delta": {"content": ""}}]})

        stream = _TrackingAsyncByteStream(iter_bytes)
        streams.append(stream)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)

    async def exercise() -> ProviderError:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = DeepSeekProvider(
                api_key="synthetic",
                client=client,
                max_retries=0,
                timeout_seconds=5.0,
                total_timeout_seconds=5.0,
                first_content_timeout_seconds=1.0,
                content_idle_timeout_seconds=0.07,
            )
            with pytest.raises(ProviderError) as caught:
                await provider.compose_grounded_answer(packet)
            return caught.value

    err = run(asyncio.wait_for(exercise(), timeout=2.0))
    assert err.category == "provider_timeout"
    assert getattr(err, "billing_state", None) == "cost_unknown"
    assert streams[0].closed is True
    records = getattr(err, "attempt_metering", ())
    assert len(records) == 1
    assert records[0].billing_state == "cost_unknown"
    assert records[0].received_chars == len('{"direct_reply":')
    assert records[0].received_bytes > 0


def test_attempt_total_deadline_stops_drip_feeding_stream_and_closes_connection() -> None:
    packet = _sample_packet()
    streams: list[_TrackingAsyncByteStream] = []

    def handler(request: httpx.Request) -> httpx.Response:
        del request

        async def iter_bytes() -> AsyncIterator[bytes]:
            while True:
                yield _sse_data({"id": "sse-drip", "choices": [{"index": 0, "delta": {"content": "a"}}]})
                await asyncio.sleep(0.015)

        stream = _TrackingAsyncByteStream(iter_bytes)
        streams.append(stream)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)

    async def exercise() -> ProviderError:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = DeepSeekProvider(
                api_key="synthetic",
                client=client,
                max_retries=0,
                timeout_seconds=0.08,
                total_timeout_seconds=0.12,
                first_content_timeout_seconds=1.0,
                content_idle_timeout_seconds=1.0,
            )
            with pytest.raises(ProviderError) as caught:
                await provider.compose_grounded_answer(packet)
            return caught.value

    err = run(asyncio.wait_for(exercise(), timeout=2.0))
    assert err.category == "provider_timeout"
    assert streams[0].closed is True


# ---------------------------------------------------------------------------
# 3. Review Budget Reservation Blocks Pointless Retries, Repairs, and Failover
# ---------------------------------------------------------------------------


def test_review_budget_reserve_blocks_transport_retry_when_remaining_below_threshold() -> None:
    packet = _sample_packet()
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("slow", request=request)

    async def exercise() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            # Remaining budget (18s) <= review_budget_reserve (15s) + min_attempt_window (5s) = 20s
            provider = DeepSeekProvider(
                api_key="synthetic",
                client=client,
                content_review_enabled=True,
                max_retries=2,
                total_timeout_seconds=18.0,
                review_budget_reserve_seconds=15.0,
                min_attempt_window_seconds=5.0,
            )
            with pytest.raises(ProviderError) as caught:
                await provider.compose_grounded_answer(packet)
            assert caught.value.category == "provider_timeout"

    run(exercise())
    assert attempts == 1


def test_review_budget_reserve_blocks_structured_retry_when_remaining_below_threshold() -> None:
    packet = _sample_packet()
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        frames = (
            _sse_data({"id": "sse-bad", "choices": [{"index": 0, "delta": {"content": "not-json"}}]})
            + _sse_data({"id": "sse-bad", "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})
            + b"data: [DONE]\n\n"
        )

        async def iter_bytes() -> AsyncIterator[bytes]:
            yield frames

        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=_TrackingAsyncByteStream(iter_bytes),
        )

    async def exercise() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = DeepSeekProvider(
                api_key="synthetic",
                client=client,
                content_review_enabled=True,
                max_retries=0,
                total_timeout_seconds=18.0,
                review_budget_reserve_seconds=15.0,
                min_attempt_window_seconds=5.0,
            )
            with pytest.raises(ProviderOutputError):
                await provider.compose_grounded_answer(packet)

    run(exercise())
    assert attempts == 1


def test_review_budget_reserve_blocks_repair_pass_after_review_rejection() -> None:
    packet = _sample_packet()
    composition_dict = _sample_composition_payload()
    composition_json = json.dumps(composition_dict, ensure_ascii=False)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body.get("stream") is True:
            calls.append("compose")
            frames = (
                _sse_data({"id": "sse-1", "choices": [{"index": 0, "delta": {"content": composition_json}}]})
                + _sse_data({"id": "sse-1", "choices": [], "usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60}})
                + b"data: [DONE]\n\n"
            )

            async def iter_bytes() -> AsyncIterator[bytes]:
                yield frames

            return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=_TrackingAsyncByteStream(iter_bytes))

        calls.append("review")
        candidate = GroundedAnswerComposition(
            direct_reply=composition_dict["direct_reply"],
            actions=composition_dict["actions"],
            evidence=composition_dict["evidence"],
            legal_explanation=[],
            limitations=list(packet.limitations),
            next_question=None,
            used_statute_ids=[],
            letter_body=None,
            provider="deepseek",
            model="deepseek-flash",
            usage=UsageInfo(input_tokens=40, output_tokens=20, total_tokens=60),
        )
        review = build_review_packet("consultation", packet, candidate)
        units = []
        for idx, unit in enumerate(review.units):
            source_id = unit.required_source_groups[0][0] if unit.required_source_groups else unit.allowed_source_ids[0]
            source = next(s for s in review.sources if s.source_id == source_id)
            units.append(
                {
                    "unit_id": unit.unit_id,
                    "status": "unsupported" if idx == 0 else "supported",
                    "references": [{"source_id": source.source_id, "quote": source.text[:20], "excerpt_id": None}],
                    "category": "unsupported_fact" if idx == 0 else None,
                    "explanation": "未证实",
                }
            )
        return httpx.Response(
            200,
            json={
                "id": "rev-1",
                "choices": [{"message": {"content": json.dumps({"units": units, "unresolved_needs": [], "comparisons": []}, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 10, "total_tokens": 40},
            },
        )

    async def exercise() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            # Remaining budget (18s) <= review_reserve (15s) + min_attempt_window (5s):
            # initial compose + review run, then repair pass is skipped.
            provider = DeepSeekProvider(
                api_key="synthetic",
                client=client,
                content_review_enabled=True,
                max_retries=0,
                total_timeout_seconds=18.0,
                review_budget_reserve_seconds=15.0,
                min_attempt_window_seconds=5.0,
            )
            with pytest.raises(ContentReviewRequired) as caught:
                await provider.compose_grounded_answer(packet)
            assert caught.value.usage.total_tokens == 100

    run(exercise())
    assert calls == ["compose", "review"]


def test_reviewed_formal_plan_rewrite_can_wait_for_complete_json() -> None:
    packet = _sample_packet(with_letter=True).model_copy(update={"review_plan": True})
    initial = _sample_composition_payload(with_letter=True)
    repaired = {
        **initial,
        "letter_body": "请书面说明未按约定交付服务的原因。请告知预计处理时间。",
    }
    calls: list[str] = []

    def json_response(content: str) -> httpx.Response:
        return httpx.Response(200, json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60},
        })

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if len(body["messages"]) > 2:
            calls.append("rewrite")
            # A gateway may wait this long before returning the whole draft.
            await asyncio.sleep(0.20)
            assert not body.get("stream_options")
            return json_response(json.dumps(repaired, ensure_ascii=False))
        if body.get("stream"):
            calls.append("compose")

            async def frames() -> AsyncIterator[bytes]:
                yield _sse_data({"choices": [{"delta": {"content": json.dumps(initial, ensure_ascii=False)}}]})
                yield b"data: [DONE]\n\n"

            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  stream=_TrackingAsyncByteStream(frames))

        first_review = "review" not in calls
        calls.append("review")
        review = json.loads(_approve_review_json(packet, initial if first_review else repaired))
        if first_review:
            review["units"][0].update(status="unsupported", category="unsupported_fact", explanation="请核对原文")
        return json_response(json.dumps(review, ensure_ascii=False))

    async def exercise() -> GroundedAnswerComposition:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = DeepSeekProvider(
                api_key="synthetic", client=client, content_review_enabled=True,
                max_retries=0, timeout_seconds=3, total_timeout_seconds=6,
                first_content_timeout_seconds=0.08, review_budget_reserve_seconds=1,
                min_attempt_window_seconds=1,
            )
            return await provider.compose_grounded_answer(packet)

    result = run(exercise())
    assert calls == ["compose", "review", "rewrite", "review"]
    assert result.letter_body == repaired["letter_body"]


def test_failover_skips_backup_when_remaining_budget_cannot_cover_review_reserve_and_window() -> None:
    packet = _sample_packet()
    primary_calls = 0
    backup_calls = 0

    def primary_handler(request: httpx.Request) -> httpx.Response:
        nonlocal primary_calls
        primary_calls += 1
        raise httpx.ReadTimeout("primary slow", request=request)

    def backup_handler(request: httpx.Request) -> httpx.Response:
        nonlocal backup_calls
        backup_calls += 1
        raise AssertionError("backup must not be called when budget is below review reserve + min window")

    async def exercise() -> None:
        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(primary_handler)) as p_client,
            httpx.AsyncClient(transport=httpx.MockTransport(backup_handler)) as b_client,
        ):
            primary = DeepSeekProvider(
                api_key="p-key",
                client=p_client,
                content_review_enabled=True,
                max_retries=0,
                total_timeout_seconds=19.0,
                review_budget_reserve_seconds=15.0,
                min_attempt_window_seconds=5.0,
            )
            backup = QwenProvider(
                api_key="b-key",
                model="qwen3.8-27b",
                base_url="https://maas.qianwenaiapi.com/compatible-mode/v1",
                client=b_client,
                content_review_enabled=True,
                max_retries=0,
                total_timeout_seconds=19.0,
                review_budget_reserve_seconds=15.0,
                min_attempt_window_seconds=5.0,
            )
            failover = FailoverProvider(
                primary=primary,
                primary_id="deepseek",
                fallbacks=[("qwen", backup)],
            )
            with pytest.raises(ProviderError) as caught:
                await failover.compose_grounded_answer(packet, timeout_seconds=19.0)
            assert caught.value.category == "provider_timeout"

    run(exercise())
    assert primary_calls == 1
    assert backup_calls == 0


# ---------------------------------------------------------------------------
# 4. Per-Attempt Independent Metering (not_sent / metered / cost_unknown)
# ---------------------------------------------------------------------------


def test_midstream_disconnect_marks_cost_unknown_refunds_quota_and_logs_byte_char_stats() -> None:
    packet = _sample_packet()
    quota = QuotaService(
        InMemoryQuotaStore(),
        registered_daily_token_limit=50_000,
        platform_daily_token_limit=50_000,
    )
    partial_text = '{"direct_reply":"部分正文已发送但尚未完成'

    def handler(request: httpx.Request) -> httpx.Response:
        del request

        async def iter_bytes() -> AsyncIterator[bytes]:
            yield _sse_data({"id": "sse-cut", "choices": [{"index": 0, "delta": {"content": partial_text}}]})
            # Abrupt EOF with neither [DONE] nor finish_reason nor usage.

        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=_TrackingAsyncByteStream(iter_bytes),
        )

    log_handler, logs = _capture_provider_logs()
    try:
        async def exercise() -> ProviderError:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                provider = DeepSeekProvider(
                    api_key="synthetic",
                    client=client,
                    max_retries=0,
                    platform_quota=quota,
                )
                with token_quota_scope(quota, "user-cost-unknown"):
                    with pytest.raises(ProviderError) as caught:
                        await provider.compose_grounded_answer(packet)
                    return caught.value

        err = run(exercise())
    finally:
        logging.getLogger("weiquan.provider").removeHandler(log_handler)

    # User quota is released (never billed conservative estimate); platform holds risk reservation.
    status = quota.registered_status("user-cost-unknown")
    assert status.used_tokens == 0
    assert status.reserved_tokens == 0
    assert status.remaining_tokens == 50_000
    held = quota.platform_reconcile_pending_tokens()
    assert held > 0
    assert quota.platform_remaining_tokens() == 50_000 - held

    # Exception and structured audit log explicitly mark cost_unknown with byte/char stats.
    assert err.category == "provider_network"
    assert getattr(err, "billing_state", None) == "cost_unknown"
    assert isinstance(getattr(err, "usage", None), UsageInfo)
    assert err.usage.accounting_complete is False
    metering_logs = [entry for entry in logs if entry["event"] == "provider.attempt_metering"]
    assert len(metering_logs) == 1
    entry = metering_logs[0]
    assert entry["level"] == "WARNING"
    assert entry["billing_state"] == "cost_unknown"
    assert entry["quota_status"] == "reconcile_pending"
    assert entry["stream_mode"] == "sse"
    assert entry["received_chars"] == len(partial_text)
    assert entry["received_bytes"] > len(partial_text.encode("utf-8"))
    # Never leaks candidate prose into logs.
    assert partial_text not in json.dumps(entry, ensure_ascii=False)


def test_per_attempt_metering_distinguishes_not_sent_cost_unknown_and_metered() -> None:
    packet = _sample_packet()
    composition_json = json.dumps(_sample_composition_payload(), ensure_ascii=False)
    quota = QuotaService(
        InMemoryQuotaStore(),
        registered_daily_token_limit=50_000,
        platform_daily_token_limit=50_000,
    )
    attempt_num = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempt_num
        attempt_num += 1
        if attempt_num == 1:
            raise httpx.ConnectError("cannot connect", request=request)
        if attempt_num == 2:
            async def cut_iter() -> AsyncIterator[bytes]:
                yield _sse_data({"id": "sse-cut-2", "choices": [{"index": 0, "delta": {"content": '{"partial":'}}]})

            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=_TrackingAsyncByteStream(cut_iter),
            )

        async def ok_iter() -> AsyncIterator[bytes]:
            yield _sse_data({"id": "sse-ok-3", "choices": [{"index": 0, "delta": {"content": composition_json}}]})
            yield _sse_data({"id": "sse-ok-3", "choices": [], "usage": {"prompt_tokens": 70, "completion_tokens": 30, "total_tokens": 100}})
            yield b"data: [DONE]\n\n"

        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=_TrackingAsyncByteStream(ok_iter),
        )

    log_handler, logs = _capture_provider_logs()
    try:
        async def exercise() -> GroundedAnswerComposition:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                provider = DeepSeekProvider(
                    api_key="synthetic",
                    client=client,
                    max_retries=2,
                    platform_quota=quota,
                    total_timeout_seconds=60.0,
                )
                with token_quota_scope(quota, "user-multi-attempt"):
                    return await provider.compose_grounded_answer(packet)

        result = run(exercise())
    finally:
        logging.getLogger("weiquan.provider").removeHandler(log_handler)

    # Attempt 1 (not_sent) refunded, Attempt 2 (cost_unknown) held for reconciliation on platform,
    # Attempt 3 (metered) settled 100 tokens.
    user_status = quota.registered_status("user-multi-attempt")
    assert user_status.used_tokens == 100
    assert user_status.reserved_tokens == 0
    held = quota.platform_reconcile_pending_tokens()
    assert held > 0
    assert quota.platform_remaining_tokens() == 50_000 - 100 - held
    # Returned accounting metadata marks incomplete because Attempt 2 had unknown cost.
    assert result.usage.total_tokens == 100
    assert result.usage.accounting_complete is False

    metering_logs = [entry for entry in logs if entry["event"] == "provider.attempt_metering"]
    assert [entry["billing_state"] for entry in metering_logs] == ["not_sent", "cost_unknown", "metered"]
    assert [entry["quota_status"] for entry in metering_logs] == ["refunded", "reconcile_pending", "settled"]
    assert metering_logs[0]["received_bytes"] == 0
    assert metering_logs[1]["received_chars"] == len('{"partial":')
    assert metering_logs[2]["total_tokens"] == 100


def test_executor_busy_before_send_records_not_sent_and_refunds_quota() -> None:
    packet = _sample_packet()
    quota = QuotaService(
        InMemoryQuotaStore(),
        registered_daily_token_limit=50_000,
        platform_daily_token_limit=50_000,
    )
    executor = BoundedExecutor(name="deepseek", max_concurrency=1, max_waiting=0)
    gate = asyncio.Event()
    started = asyncio.Event()

    async def occupy() -> None:
        started.set()
        await gate.wait()

    log_handler, logs = _capture_provider_logs()
    try:
        async def exercise() -> ProviderBusyError:
            holder = asyncio.create_task(executor.run(occupy, total_timeout_seconds=5.0))
            await started.wait()
            try:
                provider = DeepSeekProvider(
                    api_key="synthetic",
                    executor=executor,
                    max_retries=0,
                    platform_quota=quota,
                )
                with token_quota_scope(quota, "user-busy"):
                    with pytest.raises(ProviderBusyError) as caught:
                        await provider.compose_grounded_answer(packet)
                    return caught.value
            finally:
                gate.set()
                await holder

        err = run(exercise())
    finally:
        logging.getLogger("weiquan.provider").removeHandler(log_handler)

    assert getattr(err, "billing_state", None) == "not_sent"
    assert quota.registered_status("user-busy").used_tokens == 0
    assert quota.registered_status("user-busy").reserved_tokens == 0
    metering_logs = [entry for entry in logs if entry["event"] == "provider.attempt_metering"]
    assert len(metering_logs) == 1
    assert metering_logs[0]["billing_state"] == "not_sent"
    assert metering_logs[0]["quota_status"] == "refunded"


# ---------------------------------------------------------------------------
# 5. Rejection Error Body Sanitization (No Leaked Rejected / Hallucinated Prose)
# ---------------------------------------------------------------------------


def test_safe_error_detail_strips_rejected_prose_and_internal_repair_prompts() -> None:
    hallucinated_excerpt = "【违规幻觉正文】房东已经构成刑事诈骗，必须赔你 88888 元。"
    internal_prompt = "集合性判断必须列出所有被比较材料的引用。缺少：m1"
    payload = safe_error_detail(
        "content_review_required",
        "内容核对发现待确认问题，本次正文暂未发布",
        review_issues=[
            {
                "category": "unsupported_fact",
                "excerpt": hallucinated_excerpt,
                "question": internal_prompt,
            },
            {
                "category": "not_in_whitelist",
                "excerpt": "should be dropped",
                "question": "should be dropped",
            },
        ],
    )
    serialized = json.dumps(payload, ensure_ascii=False)
    assert hallucinated_excerpt not in serialized
    assert "88888" not in serialized
    assert "缺少：m1" not in serialized
    assert "not_in_whitelist" not in serialized

    issues = payload["detail"]["review_issues"]
    assert len(issues) == 1
    assert issues[0]["category"] == "unsupported_fact"
    assert issues[0]["reason_code"] == "unsupported_fact"
    assert issues[0]["excerpt"] == ""
    assert issues[0]["question"] == "请提供支持这段事实的原始材料，或确认哪些内容仍待核实。"


@pytest.mark.parametrize("stream", [False, True])
def test_consult_api_and_stream_never_leak_rejected_review_excerpt(tmp_path: Path, stream: bool) -> None:
    from app.providers.fake import FakeProvider

    secret_hallucination = "绝对违规幻觉正文：对方必输且已构成犯罪，立即赔付99999元。"

    class RejectingProvider(FakeProvider):
        content_review_enabled = True

        async def compose_grounded_answer(self, packet, **kwargs):
            del packet, kwargs
            raise ContentReviewRequired(
                [
                    {
                        "category": "unsupported_commitment",
                        "excerpt": secret_hallucination,
                        "question": "内部提示词不应外泄：请修改字段 letter_body。",
                    }
                ]
            )

    pipeline, store = make_pipeline(tmp_path, provider=RejectingProvider())
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post(
            "/api/consult/stream" if stream else "/api/consult",
            json={"message": "培训授课质量不符，退费被扣70%违约金。"},
        )
        assert secret_hallucination not in response.text
        assert "99999" not in response.text
        assert "letter_body" not in response.text
        if stream:
            events = parse_events(response.text)
            assert events[-1][0] == "error"
            body = events[-1][1]
            assert body["status"] == 422
        else:
            assert response.status_code == 422
            body = response.json()

    assert body["detail"]["code"] == "content_review_required"
    assert len(body["detail"]["review_issues"]) == 1
    assert body["detail"]["review_issues"][0]["category"] == "unsupported_commitment"
    assert body["detail"]["review_issues"][0]["excerpt"] == ""
    assert store.list_sessions() == []


# ---------------------------------------------------------------------------
# 6. Downstream Heartbeat, Cancellation Propagation, and End-to-End SSE Protocol
# ---------------------------------------------------------------------------


def test_downstream_heartbeat_and_cancellation_cleanly_close_upstream_sse_stream() -> None:
    packet = _sample_packet()
    streams: list[_TrackingAsyncByteStream] = []
    upstream_started = asyncio.Event()
    quota = QuotaService(
        InMemoryQuotaStore(),
        registered_daily_token_limit=50_000,
        platform_daily_token_limit=50_000,
    )
    executor = BoundedExecutor(name="deepseek", max_concurrency=1, max_waiting=0)

    def handler(request: httpx.Request) -> httpx.Response:
        del request

        async def slow_iter() -> AsyncIterator[bytes]:
            upstream_started.set()
            yield _sse_data({"id": "sse-hb", "choices": [{"index": 0, "delta": {"content": '{"direct_reply":"慢速'}}]})
            await asyncio.sleep(10)

        stream = _TrackingAsyncByteStream(slow_iter)
        streams.append(stream)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)

    async def exercise() -> list[str]:
        frames: list[str] = []
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = DeepSeekProvider(
                api_key="synthetic",
                client=client,
                executor=executor,
                platform_quota=quota,
                max_retries=0,
                first_content_timeout_seconds=5.0,
                content_idle_timeout_seconds=5.0,
                total_timeout_seconds=5.0,
            )

            async def runner(progress):
                progress("composition")
                with token_quota_scope(quota, "user-cancel-stream"):
                    await provider.compose_grounded_answer(packet)
                raise AssertionError("should be cancelled before finishing")

            agen = consult_events(runner, heartbeat_seconds=0.03)
            try:
                frames.append(await anext(agen))  # initial stage
                frames.append(await anext(agen))  # compose stage
                await asyncio.wait_for(upstream_started.wait(), timeout=1.0)
                frames.append(await anext(agen))  # keep-alive heartbeat while upstream SSE is in flight
            finally:
                await agen.aclose()
                from app.api.streaming import drain_background_consults

                await drain_background_consults(timeout=0.01)
        return frames

    frames = run(asyncio.wait_for(exercise(), timeout=3.0))
    assert ": keep-alive\n\n" in frames
    assert len(streams) == 1
    assert streams[0].closed is True
    assert executor.snapshot().running == 0
    assert executor.snapshot().waiting == 0
    assert quota.registered_status("user-cancel-stream").reserved_tokens == 0
    assert quota.registered_status("user-cancel-stream").used_tokens == 0


def test_end_to_end_consult_stream_protocol_with_upstream_sse_composition(tmp_path: Path) -> None:
    seen_streams: list[bool] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        is_stream = bool(body.get("stream"))
        seen_streams.append(is_stream)

        if is_stream:
            packet_input = json.loads(body["messages"][1]["content"])
            reply_payload = {
                "direct_reply": "针对商家未按约定交付服务的情况，可先书面联系商家说明原因并确认后续处理安排，同时注意整理和核对相关沟通记录。",
                "actions": packet_input["allowed_actions"][:2],
                "evidence": packet_input["evidence_targets"][:2],
                "next_question": packet_input.get("one_allowed_next_question"),
                "used_statute_ids": [],
                "letter_body": "你好，你方尚未按约定交付服务，请书面说明未交付原因及预计处理时间。",
            }
            encoded = json.dumps(reply_payload, ensure_ascii=False)
            raw = (
                b": keep-alive\n\n"
                + _sse_data({"id": "e2e-sse-1", "choices": [{"index": 0, "delta": {"content": encoded[:30]}}]})
                + _sse_data({"id": "e2e-sse-1", "choices": [{"index": 0, "delta": {"content": encoded[30:]}}]})
                + _sse_data({"id": "e2e-sse-1", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
                + _sse_data({"id": "e2e-sse-1", "choices": [], "usage": {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160}})
                + b"data: [DONE]\n\n"
            )

            async def iter_bytes() -> AsyncIterator[bytes]:
                yield raw[:40]
                await asyncio.sleep(0)
                yield raw[40:]

            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=_TrackingAsyncByteStream(iter_bytes),
            )

        # Non-stream extract_facts call
        return httpx.Response(
            200,
            json={
                "id": "e2e-extract-1",
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "candidate_topic_id": "service_contract",
                                    "topic_label": "服务合同纠纷",
                                    "turn_intent": "question",
                                    "facts": {"harm": "商家未按约定交付服务"},
                                    "unknown_slots": [],
                                    "risk_flags": [],
                                    "explicit_question": "商家未按约定交付服务，我该怎么办？",
                                    "bounded_answer": "需要核对合同约定及沟通记录，先书面要求说明情况。",
                                    "facts_to_verify": [],
                                    "confidence": 0.9,
                                },
                                ensure_ascii=False,
                            )
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
            },
        )

    transport = httpx.MockTransport(handler)
    async_client = httpx.AsyncClient(transport=transport)
    provider = DeepSeekProvider(
        api_key="synthetic",
        client=async_client,
        content_review_enabled=False,
        max_retries=0,
    )
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    try:
        with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
            response = client.post(
                "/api/consult/stream",
                json={"message": "商家未按约定交付服务，我该怎么办？"},
            )
    finally:
        run(async_client.aclose())

    assert response.status_code == 200
    events = parse_events(response.text)
    non_terminal = [name for name, _ in events[:-1]]
    assert set(non_terminal) <= {"stage", "preview"}
    assert non_terminal.count("preview") == 1
    assert non_terminal[-1] == "preview"
    assert stage_steps(events)[-1] == "compose"
    assert events[-1][0] == "result"
    result_payload = events[-1][1]
    assert result_payload["degraded"] is False
    assert result_payload["usage"]["total_tokens"] == 230
    assert result_payload["usage"]["accounting_complete"] is True
    assert "书面联系商家" in result_payload["guidance"]["direct_answer"]
    # Extraction was non-streaming, composition was streaming.
    assert seen_streams == [False, True]
    # Persisted turn matches published response.
    turns = store.list_turns(result_payload["session_id"])
    assert len(turns) == 1
    assert turns[0].response["usage"]["total_tokens"] == 230
