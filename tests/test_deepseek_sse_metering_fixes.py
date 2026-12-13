from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import logging
import threading

import httpx
import pytest

from app.agent.errors import ProviderError, ProviderOutputError
from app.agent.models import UsageInfo
from app.execution.bounded import BoundedExecutor
from app.limits.reservations import InMemoryQuotaStore, QuotaService, token_quota_scope
from app.providers import deepseek
from app.providers.custom import OpenAICompatibleProvider
from tests.test_upstream_streaming_phase1b import (
    _approve_review_json,
    _sample_composition_payload,
    _sample_packet,
)


LIMIT = 200_000
DONE = b"data: [DONE]\n\n"
BAD_FRAME = b"data: {bad}\n\n"


def event(payload):
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()


def usage_frame(total):
    return event({"choices": [], "usage": {
        "prompt_tokens": total - total // 3,
        "completion_tokens": total // 3,
        "total_tokens": total,
    }})


def composition_frame(content=None):
    if content is None:
        content = json.dumps(_sample_composition_payload(), ensure_ascii=False)
    return event({"choices": [{"delta": {"content": content}}]})


class Stream(httpx.AsyncByteStream):
    def __init__(self, *chunks, tail=None, close_error=None):
        self.chunks = chunks
        self.tail = tail
        self.close_error = close_error
        self.close_count = 0

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk
        if self.tail is not None:
            await self.tail()

    async def aclose(self):
        self.close_count += 1
        if self.close_error is not None:
            raise self.close_error


@pytest.fixture
def quota(caplog):
    caplog.set_level(logging.INFO, logger="weiquan.provider")
    return QuotaService(InMemoryQuotaStore(), registered_daily_token_limit=LIMIT,
                        platform_daily_token_limit=LIMIT)


@asynccontextmanager
async def upstream(quota, *streams, provider_type=deepseek.DeepSeekProvider, **options):
    pending = iter(streams)

    def handle(request):
        assert json.loads(request.content)["stream"] is True
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              stream=next(pending))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False) as client:
        provider = provider_type(api_key="dummy-test", base_url="https://example.invalid",
                                 client=client, max_retries=options.pop("max_retries", 0), **options)
        with token_quota_scope(quota, "sse-test-user"):
            yield provider


def assert_ledger(quota, caplog, amounts):
    logs = [record for record in caplog.records if record.msg == "provider.attempt_metering"]
    assert len(logs) == len(amounts)
    assert len({record.reservation_id for record in logs}) == len(amounts)
    unknown_held = 0
    for record, amount in zip(logs, amounts, strict=True):
        reservation = quota.store.get_reservation(record.reservation_id)
        if amount == "not_sent":
            assert (record.billing_state, record.quota_status) == ("not_sent", "refunded")
            assert (reservation.status, reservation.amount) == ("refunded", 0)
        elif amount is None:
            assert (record.billing_state, record.quota_status) == ("cost_unknown", "reconcile_pending")
            assert reservation.status == "reconcile_pending"
            assert reservation.amount > 0
            unknown_held += reservation.amount
        else:
            assert (record.billing_state, record.quota_status) == ("metered", "settled")
            assert record.total_tokens == amount
            assert (reservation.status, reservation.amount) == ("succeeded", amount)
    total = sum(amount for amount in amounts if isinstance(amount, int))
    status = quota.registered_status("sse-test-user")
    assert (status.used_tokens, status.reserved_tokens) == (total, 0)
    assert quota.platform_reconcile_pending_tokens() == unknown_held
    assert quota.platform_remaining_tokens() == LIMIT - total - unknown_held
    return logs


async def disconnect():
    raise httpx.ReadError("dummy disconnect")


async def wait_forever():
    await asyncio.Event().wait()


@pytest.mark.parametrize("end,category", [
    ("bad", "provider_invalid_output"), ("read", "provider_network"),
    ("eof", "provider_network"), ("idle", "provider_timeout"),
    ("first-content", "provider_timeout"),
])
def test_interrupted_stream_settles_usage_already_received(quota, caplog, end, category):
    frames = [usage_frame(30)] if end == "first-content" else [composition_frame(), usage_frame(30)]
    if end == "bad":
        frames.append(BAD_FRAME)
    tail = {"read": disconnect, "idle": wait_forever, "first-content": wait_forever}.get(end)
    stream = Stream(*frames, tail=tail)

    async def exercise():
        async with upstream(quota, stream, first_content_timeout_seconds=0.1,
                            content_idle_timeout_seconds=0.1) as provider:
            with pytest.raises(ProviderError) as caught:
                await provider._request({"stream": True})
            assert caught.value.category == category
            assert caught.value.usage.total_tokens == 30
            assert caught.value.usage.accounting_complete

    asyncio.run(exercise())
    assert stream.close_count == 1
    assert_ledger(quota, caplog, [30])


@pytest.mark.parametrize("first,expected,complete", [("bad", 130, True),
    ("invalid-composition", 130, True), ("unknown", 100, False)])
def test_public_composition_repair_preserves_usage(quota, caplog, first, expected, complete):
    if first == "bad":
        failed = Stream(usage_frame(30), BAD_FRAME)
    elif first == "invalid-composition":
        failed = Stream(composition_frame("{}"), usage_frame(30), DONE)
    else:
        failed = Stream(BAD_FRAME)
    succeeded = Stream(composition_frame(), usage_frame(100), DONE)

    async def exercise():
        async with upstream(quota, failed, succeeded) as provider:
            return await provider.compose_grounded_answer(_sample_packet())

    result = asyncio.run(exercise())
    assert (result.usage.total_tokens, result.usage.accounting_complete) == (expected, complete)
    assert_ledger(quota, caplog, [30 if complete else None, 100])


@pytest.mark.parametrize("last", ["success", "bad-frame", "invalid-composition"])
def test_nested_http_and_structure_retries_count_each_attempt_once(quota, caplog, last):
    final = {
        "success": Stream(composition_frame(), usage_frame(100), DONE),
        "bad-frame": Stream(usage_frame(100), BAD_FRAME),
        "invalid-composition": Stream(composition_frame("{}"), usage_frame(100), DONE),
    }[last]
    streams = [Stream(usage_frame(10), tail=disconnect), Stream(usage_frame(30), BAD_FRAME),
               Stream(usage_frame(20), tail=disconnect), final]

    async def exercise():
        async with upstream(quota, *streams, max_retries=1) as provider:
            if last == "success":
                return (await provider.compose_grounded_answer(_sample_packet())).usage
            with pytest.raises(ProviderOutputError) as caught:
                await provider.compose_grounded_answer(_sample_packet())
            return caught.value.usage

    result = asyncio.run(exercise())
    assert (result.input_tokens, result.output_tokens, result.total_tokens) == (108, 52, 160)
    assert result.accounting_complete
    assert_ledger(quota, caplog, [10, 30, 20, 100])


@pytest.mark.parametrize("with_executor", [False, True])
@pytest.mark.parametrize("public", [False, True])
def test_external_read_cancellation_survives_failing_close(quota, caplog, with_executor, public):
    async def exercise():
        reading = asyncio.Event()

        async def block_read():
            reading.set()
            await wait_forever()

        stream = Stream(composition_frame(), usage_frame(30), tail=block_read,
                        close_error=RuntimeError("dummy close failed"))
        executor = (BoundedExecutor(name="sse-test", max_concurrency=1, max_waiting=0)
                    if with_executor else None)
        async with upstream(quota, stream, executor=executor) as provider:
            operation = (provider.compose_grounded_answer(_sample_packet()) if public
                         else provider._request({"stream": True}))
            task = asyncio.create_task(operation)
            await asyncio.wait_for(reading.wait(), 2)
            task.cancel("caller interrupted reading")
            with pytest.raises(asyncio.CancelledError, match="caller interrupted reading") as caught:
                await task
            assert caught.value.usage.total_tokens == 30
            assert caught.value.usage.accounting_complete
            assert stream.close_count == 1
        if executor is not None:
            assert executor.snapshot().running == 0

    asyncio.run(exercise())
    logs = assert_ledger(quota, caplog, [30])
    assert logs[0].category == "cancelled"


def test_close_failure_still_raises_and_carries_usage(quota, caplog):
    close_error = RuntimeError("dummy close failed")
    stream = Stream(composition_frame(), usage_frame(30), DONE, close_error=close_error)

    async def exercise():
        async with upstream(quota, stream) as provider:
            with pytest.raises(RuntimeError) as caught:
                await provider.compose_grounded_answer(_sample_packet())
            assert caught.value is close_error
            assert caught.value.usage.total_tokens == 30

    asyncio.run(exercise())
    assert stream.close_count == 1
    assert_ledger(quota, caplog, [30])


def test_connection_error_during_close_leaves_sent_usage_unknown(quota, caplog):
    stream = Stream(composition_frame(), DONE, close_error=httpx.ConnectError("dummy close failed"))

    async def exercise():
        async with upstream(quota, stream) as provider:
            with pytest.raises(ProviderError) as caught:
                await provider._request({"stream": True})
            assert caught.value.category == "provider_network"
            assert not caught.value.usage.accounting_complete

    asyncio.run(exercise())
    assert stream.close_count == 1
    assert_ledger(quota, caplog, [None])


def test_public_deadline_keeps_usage_from_cancelled_read(quota, caplog):
    stream = Stream(composition_frame(), usage_frame(30), tail=wait_forever,
                    close_error=RuntimeError("dummy close failed"))

    async def exercise():
        async with upstream(quota, stream) as provider:
            with pytest.raises(ProviderError) as caught:
                await provider.compose_grounded_answer(_sample_packet(), timeout_seconds=0.8)
            assert caught.value.category == "provider_timeout"
            assert caught.value.usage.total_tokens == 30
            assert caught.value.usage.accounting_complete

    asyncio.run(exercise())
    assert stream.close_count == 1
    assert_ledger(quota, caplog, [30])


def test_public_cancel_after_deadline_settlement_retains_usage(quota, caplog):
    async def exercise():
        loop = asyncio.get_running_loop()
        health_started = asyncio.Event()
        release_health = threading.Event()
        release_close = asyncio.Event()
        timeout = 0.2
        outcomes = []

        class Health:
            def record(self, *, outcome, **kwargs):
                outcomes.append(outcome)
                loop.call_soon_threadsafe(health_started.set)
                release_health.wait(5)

        class DelayedClose(Stream):
            async def aclose(self):
                await release_close.wait()
                await super().aclose()

        stream = DelayedClose(composition_frame(), usage_frame(30), tail=wait_forever)
        async with upstream(quota, stream, health_service=Health()) as provider:
            task = asyncio.create_task(
                provider.compose_grounded_answer(_sample_packet(), timeout_seconds=timeout)
            )
            try:
                # Keep cleanup pending until the public call's deadline has elapsed.
                await asyncio.sleep(timeout + 0.05)
                release_close.set()
                await asyncio.wait_for(health_started.wait(), 2)
                assert outcomes == ["timeout"]
                assert_ledger(quota, caplog, [30])
                task.cancel("caller cancelled after settlement")
                with pytest.raises(asyncio.CancelledError, match="caller cancelled after settlement") as caught:
                    await task
                assert (caught.value.usage.total_tokens, caught.value.usage.accounting_complete) == (30, True)
            finally:
                release_close.set()
                release_health.set()
        assert stream.close_count == 1

    asyncio.run(exercise())
    assert_ledger(quota, caplog, [30])


@pytest.mark.parametrize("cancel", [False, True], ids=["completed", "cancelled"])
@pytest.mark.parametrize("path,outcome", [
    ("success", "success"), ("deadline", "timeout"),
    ("network", "network_error"), ("close", "provider_error"),
])
def test_public_health_recording_retains_usage_and_outcome(quota, caplog, cancel, path, outcome):
    async def exercise():
        loop = asyncio.get_running_loop()
        health_started = asyncio.Event()
        release_health = threading.Event()
        release_close = asyncio.Event()
        timeout = 0.2
        records = []

        class Health:
            def record(self, **entry):
                records.append(entry)
                loop.call_soon_threadsafe(health_started.set)
                release_health.wait(5)

        class DelayedClose(Stream):
            async def aclose(self):
                await release_close.wait()
                await super().aclose()

        partial = path == "network"
        frame = event({"usage": {"prompt_tokens": 12}}) if partial else usage_frame(30)
        usage = (UsageInfo(input_tokens=12, accounting_complete=False) if partial
                 else UsageInfo(input_tokens=20, output_tokens=10))
        charge = None if partial else 30
        close_error = RuntimeError("dummy close failed") if path == "close" else None
        if path == "deadline":
            stream = DelayedClose(composition_frame(), frame, tail=wait_forever)
        elif partial:
            stream = Stream(composition_frame(), frame, tail=disconnect)
        else:
            stream = Stream(composition_frame(), frame, DONE, close_error=close_error)

        async with upstream(quota, stream, health_service=Health()) as provider:
            task = asyncio.create_task(provider.compose_grounded_answer(
                _sample_packet(), timeout_seconds=timeout if path == "deadline" else None,
            ))
            try:
                if path == "deadline":
                    # Force the total deadline path while the stream is closing.
                    await asyncio.sleep(timeout + 0.05)
                    release_close.set()
                await asyncio.wait_for(health_started.wait(), 2)
                assert len(records) == 1
                assert records[0]["outcome"] == outcome
                assert records[0]["usage"] == (usage if path in {"success", "network"} else None)
                assert stream.close_count == 1
                assert_ledger(quota, caplog, [charge])
                if cancel:
                    task.cancel("caller cancelled during health recording")
                    with pytest.raises(asyncio.CancelledError, match="^caller cancelled during health recording$") as caught:
                        await task
                    assert caught.value.usage == usage
                else:
                    release_health.set()
                    if path == "success":
                        assert (await task).usage == usage
                    elif path == "close":
                        with pytest.raises(RuntimeError) as caught:
                            await task
                        assert caught.value is close_error
                        assert caught.value.usage == usage
                    else:
                        with pytest.raises(ProviderError) as caught:
                            await task
                        category = "provider_timeout" if path == "deadline" else "provider_network"
                        assert (caught.value.category, caught.value.usage) == (category, usage)
            finally:
                release_close.set()
                release_health.set()
            assert_ledger(quota, caplog, [charge])
            assert stream.close_count == 1

    asyncio.run(exercise())


@pytest.mark.parametrize("provided", ["missing", "invalid", "verified"])
@pytest.mark.parametrize("family", ["provider", "unexpected"])
def test_health_cancellation_prefers_error_usage_then_latest_measurement(monkeypatch, provided, family):
    initial = UsageInfo(input_tokens=10)
    latest = UsageInfo(accounting_complete=False)
    verified = UsageInfo(output_tokens=12, accounting_complete=False)
    error = ProviderError("provider_rejected") if family == "provider" else RuntimeError("dummy failure")
    if provided == "invalid":
        error.usage = {"total_tokens": 99}
    elif provided == "verified":
        error.usage = verified

    async def exercise():
        started = asyncio.Event()
        provider = deepseek.DeepSeekProvider(api_key="dummy-test")
        measured_usage = []

        async def operation():
            measured_usage.extend([initial, latest])
            raise error

        async def record_health(*, outcome, usage=None, **kwargs):
            started.set()
            assert outcome == ("rejected" if family == "provider" else "provider_error")
            assert usage == (verified if family == "provider" and provided == "verified" else None)
            await wait_forever()

        monkeypatch.setattr(provider, "_record_health", record_health)
        task = asyncio.create_task(provider._run_provider_call(operation, measured_usage=measured_usage))
        await asyncio.wait_for(started.wait(), 2)
        task.cancel("caller cancelled")
        with pytest.raises(asyncio.CancelledError, match="^caller cancelled$") as caught:
            await task
        assert caught.value.usage is (verified if provided == "verified" else latest)

    asyncio.run(exercise())


def test_public_read_cancel_during_failing_close_preserves_first_cancellation(quota, caplog):
    async def exercise():
        reading = asyncio.Event()
        closing = asyncio.Event()
        release_close = asyncio.Event()

        async def block_read():
            reading.set()
            await wait_forever()

        class DelayedClose(Stream):
            async def aclose(self):
                closing.set()
                await release_close.wait()
                await super().aclose()

        stream = DelayedClose(composition_frame(), usage_frame(30), tail=block_read,
                              close_error=RuntimeError("dummy close failed"))
        async with upstream(quota, stream) as provider:
            task = asyncio.create_task(provider.compose_grounded_answer(_sample_packet()))
            try:
                await asyncio.wait_for(reading.wait(), 2)
                task.cancel("first cancellation")
                await asyncio.wait_for(closing.wait(), 2)
                task.cancel("second cancellation")
            finally:
                release_close.set()
            with pytest.raises(asyncio.CancelledError, match="^first cancellation$") as caught:
                await task
            assert (caught.value.usage.total_tokens, caught.value.usage.accounting_complete) == (30, True)
            assert stream.close_count == 1
            assert_ledger(quota, caplog, [30])

    asyncio.run(exercise())


@pytest.mark.parametrize("outcome", ["cancel", "confirmation-error"])
def test_committed_settlement_keeps_terminal_status(quota, caplog, monkeypatch, outcome):
    settle = quota.settle_tokens
    stream = Stream(composition_frame(), usage_frame(30), DONE)

    async def exercise():
        loop = asyncio.get_running_loop()
        task = asyncio.current_task()

        def settle_then_interrupt(*args):
            result = settle(*args)
            if outcome == "confirmation-error":
                raise RuntimeError("dummy confirmation failure")
            loop.call_soon_threadsafe(task.cancel, "settlement already committed")
            return result

        monkeypatch.setattr(quota, "settle_tokens", settle_then_interrupt)
        async with upstream(quota, stream) as provider:
            error = asyncio.CancelledError if outcome == "cancel" else RuntimeError
            with pytest.raises(error) as caught:
                await provider._request({"stream": True})
            assert caught.value.usage.total_tokens == 30
            assert caught.value.usage.accounting_complete

    asyncio.run(exercise())
    assert_ledger(quota, caplog, [30])


@pytest.mark.parametrize("ending", [b"\r", b"\r\n", b"\n"])
def test_incremental_sse_line_endings_and_split_utf8(quota, caplog, ending):
    body = (composition_frame() + b": heartbeat\n\n" + usage_frame(30) + DONE).replace(b"\n", ending)
    stream = Stream(*(bytes([byte]) for byte in body))

    async def exercise():
        async with upstream(quota, stream) as provider:
            return await provider.compose_grounded_answer(_sample_packet())

    result = asyncio.run(exercise())
    assert result.direct_reply == _sample_composition_payload()["direct_reply"]
    assert result.usage.total_tokens == 30
    assert_ledger(quota, caplog, [30])


@pytest.mark.parametrize("limit", ["line", "body"])
def test_stream_size_limit_preserves_earlier_usage_in_same_chunk(quota, caplog, monkeypatch, limit):
    frame = usage_frame(30).replace(b"\n", b"\r")
    if limit == "line":
        monkeypatch.setattr(deepseek, "MAX_PROVIDER_STREAM_LINE_BYTES", len(frame))
    else:
        monkeypatch.setattr(deepseek, "MAX_PROVIDER_RESPONSE_BYTES", len(frame))
    stream = Stream(frame + b":" + b"x" * len(frame))

    async def exercise():
        async with upstream(quota, stream) as provider:
            with pytest.raises(ProviderOutputError, match="模型响应体积超过上限") as caught:
                await provider._request({"stream": True})
            assert caught.value.usage.total_tokens == 30

    asyncio.run(exercise())
    assert_ledger(quota, caplog, [30])


@pytest.mark.parametrize("ending", [b"\r", b"\r\n", b"\n"])
def test_stream_limits_accept_exact_byte_boundaries(quota, caplog, monkeypatch, ending):
    lines = [composition_frame().rstrip(b"\n"), usage_frame(30).rstrip(b"\n"), b"data: [DONE]"]
    body = (ending * 2).join(lines) + ending * 2
    monkeypatch.setattr(deepseek, "MAX_PROVIDER_STREAM_LINE_BYTES", max(map(len, lines)))
    monkeypatch.setattr(deepseek, "MAX_PROVIDER_RESPONSE_BYTES", len(body))

    async def exercise():
        async with upstream(quota, Stream(body)) as provider:
            return (await provider._request({"stream": True}))[1]

    assert asyncio.run(exercise()).total_tokens == 30
    assert_ledger(quota, caplog, [30])


@pytest.mark.parametrize("usage_key,counts", [
    ("prompt_tokens", (12, 0)),
    ("completion_tokens", (0, 12)),
])
def test_public_sse_keeps_validated_partial_usage(quota, caplog, usage_key, counts):
    partial = event({"choices": [], "usage": {usage_key: 12}})
    stream = Stream(composition_frame(), partial, DONE)

    async def exercise():
        async with upstream(quota, stream) as provider:
            return (await provider.compose_grounded_answer(_sample_packet())).usage

    usage = asyncio.run(exercise())
    assert_ledger(quota, caplog, [None])
    assert (usage.input_tokens, usage.output_tokens) == counts
    assert (usage.total_tokens, usage.accounting_complete) == (12, False)


@pytest.mark.parametrize("snapshots,expected,settled", [
    ([{"total_tokens": 30}, {"total_tokens": 0}], (0, 0, 0, True), 0),
    ([{"total_tokens": 30}, {"prompt_tokens": 5}], (0, 0, 30, True), 30),
    ([{"total_tokens": 30}, {"total_tokens": -1}], (0, 0, 30, True), 30),
    ([{"prompt_tokens": 12}, {"prompt_tokens": 10, "completion_tokens": 20}], (10, 20, 30, True), 30),
    ([{"prompt_tokens": 12}, {"completion_tokens": 7}, {"completion_tokens": 7}], (0, 7, 7, False), None),
    ([{"prompt_tokens": 12, "completion_tokens": "7"}, {"total_tokens": "30"}], (12, 0, 12, False), None),
])
def test_sse_usage_snapshot_priority(quota, caplog, snapshots, expected, settled):
    frames = [event({"usage": snapshot}) for snapshot in snapshots]
    stream = Stream(composition_frame(), *frames, DONE)

    async def exercise():
        async with upstream(quota, stream) as provider:
            return (await provider._request({"stream": True}))[1]

    usage = asyncio.run(exercise())
    assert (usage.input_tokens, usage.output_tokens, usage.total_tokens, usage.accounting_complete) == expected
    assert_ledger(quota, caplog, [settled])


@pytest.mark.parametrize("outcome", ["read-failure", "http-retry", "structure-retry"])
def test_partial_sse_usage_survives_failure_and_retries_once(quota, caplog, outcome):
    partial = event({"choices": [], "usage": {"prompt_tokens": 12}})
    failed = (Stream(partial, BAD_FRAME) if outcome == "structure-retry"
              else Stream(partial, tail=disconnect))
    succeeded = Stream(composition_frame(), usage_frame(100), DONE)

    async def exercise():
        retries = 1 if outcome == "http-retry" else 0
        async with upstream(quota, failed, succeeded, max_retries=retries) as provider:
            if outcome == "read-failure":
                with pytest.raises(ProviderError) as caught:
                    await provider.compose_grounded_answer(_sample_packet())
                assert caught.value.category == "provider_network"
                return caught.value.usage
            return (await provider.compose_grounded_answer(_sample_packet())).usage

    usage = asyncio.run(exercise())
    assert failed.close_count == 1
    assert not usage.accounting_complete
    if outcome == "read-failure":
        assert (usage.input_tokens, usage.output_tokens, usage.total_tokens) == (12, 0, 12)
        assert_ledger(quota, caplog, [None])
    else:
        assert (usage.input_tokens, usage.output_tokens, usage.total_tokens) == (79, 33, 112)
        assert_ledger(quota, caplog, [None, 100])


@pytest.mark.parametrize("last_invalid", [False, True])
def test_inconsistent_usage_snapshot_keeps_last_verified_usage(quota, caplog, last_invalid):
    invalid = event({"usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 1}})
    frames = [usage_frame(30), invalid] if last_invalid else [invalid, usage_frame(30)]

    async def exercise():
        async with upstream(quota, Stream(composition_frame(), *frames, DONE)) as provider:
            if last_invalid:
                with pytest.raises(ProviderOutputError) as caught:
                    await provider._request({"stream": True})
                return caught.value.usage
            return (await provider._request({"stream": True}))[1]

    usage = asyncio.run(exercise())
    assert (usage.total_tokens, usage.accounting_complete) == (30, True)
    assert_ledger(quota, caplog, [30])


def test_sse_safety_rejection_stops_structure_retry(quota, caplog):
    rejected = Stream(composition_frame("dummy-test"), usage_frame(30), DONE)
    unused = Stream(composition_frame(), usage_frame(100), DONE)

    async def exercise():
        async with upstream(quota, rejected, unused, provider_type=OpenAICompatibleProvider) as provider:
            with pytest.raises(ProviderOutputError, match="安全校验") as caught:
                await provider.compose_grounded_answer(_sample_packet())
            assert caught.value.usage.total_tokens == 30

    asyncio.run(exercise())
    assert unused.close_count == 0
    assert_ledger(quota, caplog, [30])


def json_completion(content, usage):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": usage})


def assert_usage(usage, expected):
    assert (usage.input_tokens, usage.output_tokens, usage.total_tokens, usage.accounting_complete) == expected


def test_public_sse_string_total_uses_valid_parts_after_read_error(quota, caplog):
    usage = {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": "150"}
    stream = Stream(composition_frame(), event({"usage": usage}), tail=disconnect)

    async def exercise():
        async with upstream(quota, stream) as provider:
            with pytest.raises(ProviderError) as caught:
                await provider.compose_grounded_answer(_sample_packet())
            assert caught.value.category == "provider_network"
            return caught.value.usage

    measured = asyncio.run(exercise())
    assert_ledger(quota, caplog, [30])
    assert_usage(measured, (20, 10, 30, True))


def test_public_json_string_total_does_not_inflate_structured_repair(quota, caplog):
    attempts = iter([
        json_completion(None, {"total_tokens": "500"}),
        json_completion(json.dumps(_sample_composition_payload()), {"total_tokens": 100}),
    ])

    def handle(request):
        assert json.loads(request.content)["stream"] is True
        return next(attempts)

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False) as client:
            provider = deepseek.DeepSeekProvider(api_key="dummy-test", client=client, max_retries=0)
            with token_quota_scope(quota, "sse-test-user"):
                return await provider.compose_grounded_answer(_sample_packet())

    result = asyncio.run(exercise())
    assert_ledger(quota, caplog, [None, 100])
    assert_usage(result.usage, (0, 0, 100, False))


@pytest.mark.parametrize("mode", ["sse", "json"])
@pytest.mark.parametrize("raw,expected,settled", [
    pytest.param({"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 150.5},
                 (20, 10, 30, True), 30, id="float-total"),
    pytest.param({"prompt_tokens": True, "completion_tokens": 7, "total_tokens": False},
                 (0, 7, 7, False), None, id="bool-fields"),
    pytest.param({"prompt_tokens": -9, "completion_tokens": 7, "total_tokens": -1},
                 (0, 7, 7, False), None, id="negative-fields"),
    pytest.param({"prompt_tokens": 2.9, "completion_tokens": "7", "total_tokens": 30},
                 (0, 0, 30, True), 30, id="valid-total"),
    pytest.param({"prompt_tokens": -1, "completion_tokens": False, "total_tokens": "500"},
                 (0, 0, 0, False), None, id="no-valid-field"),
])
def test_public_raw_usage_uses_only_nonnegative_plain_integers(quota, caplog, mode, raw, expected, settled):
    def handle(request):
        assert json.loads(request.content)["stream"] is True
        if mode == "json":
            return json_completion(json.dumps(_sample_composition_payload()), raw)
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              stream=Stream(composition_frame(), event({"usage": raw}), DONE))

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False) as client:
            provider = deepseek.DeepSeekProvider(api_key="dummy-test", client=client, max_retries=0)
            with token_quota_scope(quota, "sse-test-user"):
                return await provider.compose_grounded_answer(_sample_packet())

    result = asyncio.run(exercise())
    assert_ledger(quota, caplog, [settled])
    assert_usage(result.usage, expected)


@pytest.mark.parametrize("outcome,amounts,expected,complete", [
    ("review-settled-cancel", [30, 20], 50, True),
    ("review-unknown-cancel", [30, None], 30, False),
    ("review-confirmation-error", [30, 20], 50, True),
    ("repair-settled-cancel", [30, 20, 90], 140, True),
    ("repair-review-cancel", [30, 20, 90, 25], 165, True),
    ("repair-success", [30, 20, 90, 20], 160, True),
    ("review-not-sent", [30, "not_sent"], 30, True),
    ("independent-health-cancel", [30, 20], 50, True),
    ("independent-health-error", [30, 20], 50, True),
])
def test_public_review_and_repair_accounting(quota, caplog, monkeypatch, outcome, amounts, expected, complete):
    packet = _sample_packet()
    approved = _approve_review_json(packet, _sample_composition_payload())
    rejected = json.loads(approved)
    rejected["units"][0].update(status="unsupported", category="unsupported_fact", explanation="未证实")
    calls = []
    interrupted = asyncio.Event()
    release_settlement = threading.Event()
    settle = quota.settle_tokens

    async def stall():
        interrupted.set()
        await wait_forever()

    def handle(request):
        is_composition = json.loads(request.content).get("stream") is True
        calls.append("compose" if is_composition else "review")
        if is_composition:
            total = 30 if len(calls) == 1 else 90
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  stream=Stream(composition_frame(), usage_frame(total), DONE))
        if outcome == "review-unknown-cancel":
            return httpx.Response(200, headers={"content-type": "application/json"}, stream=Stream(tail=stall))
        if outcome == "review-not-sent":
            raise httpx.ConnectError("dummy connection failure", request=request)
        review = json.dumps(rejected) if outcome.startswith("repair-") and len(calls) == 2 else approved
        total = 25 if outcome == "repair-review-cancel" and len(calls) == 4 else 20
        return json_completion(review, {"total_tokens": total})

    async def fail_health(**_):
        raise RuntimeError("dummy review health failure")

    async def exercise():
        loop = asyncio.get_running_loop()

        def settle_attempt(reservation_id, amount):
            result = settle(reservation_id, amount)
            if outcome == "review-confirmation-error" and amount == 20:
                raise RuntimeError("dummy review confirmation failure")
            if ((outcome == "review-settled-cancel" and amount == 20)
                    or (outcome == "repair-settled-cancel" and amount == 90)
                    or (outcome == "repair-review-cancel" and amount == 25)):
                loop.call_soon_threadsafe(interrupted.set)
                assert release_settlement.wait(timeout=5)
            return result

        monkeypatch.setattr(quota, "settle_tokens", settle_attempt)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False) as client:
            options = dict(api_key="dummy-test", client=client, max_retries=0)
            reviewer = None
            if outcome.startswith("independent-health-"):
                reviewer = deepseek.DeepSeekProvider(**options, model="dummy-reviewer")
                record_health = fail_health if outcome == "independent-health-error" else lambda **_: stall()
                monkeypatch.setattr(reviewer, "_record_health", record_health)
            provider = deepseek.DeepSeekProvider(**options, content_review_enabled=True, reviewer_provider=reviewer)
            with token_quota_scope(quota, "sse-test-user"):
                if outcome == "repair-success":
                    return (await provider.compose_grounded_answer(packet)).usage
                if outcome == "review-confirmation-error":
                    with pytest.raises(RuntimeError, match="dummy review confirmation failure") as caught:
                        await provider.compose_grounded_answer(packet)
                elif outcome == "independent-health-error":
                    with pytest.raises(RuntimeError, match="dummy review health failure") as caught:
                        await provider.compose_grounded_answer(packet)
                elif outcome == "review-not-sent":
                    with pytest.raises(ProviderError) as caught:
                        await provider.compose_grounded_answer(packet)
                    assert caught.value.category == "provider_network"
                else:
                    task = asyncio.create_task(provider.compose_grounded_answer(packet))
                    try:
                        await asyncio.wait_for(interrupted.wait(), timeout=3)
                    finally:
                        task.cancel(f"cancel {outcome}")
                        release_settlement.set()
                        with pytest.raises(asyncio.CancelledError) as caught:
                            await task
                        assert caught.value.args == (f"cancel {outcome}",)
                return getattr(caught.value, "usage", None)

    usage = asyncio.run(exercise())
    assert calls == ["compose", "review", "compose", "review"][:len(amounts)]
    assert_ledger(quota, caplog, amounts)
    assert usage is not None
    assert (usage.total_tokens, usage.accounting_complete) == (expected, complete)


@pytest.mark.parametrize("limit", [502, 503])
@pytest.mark.parametrize("split", [False, True], ids=["one-chunk", "cr-lf-split"])
def test_public_done_crlf_counts_terminal_lf_without_reading_tail(quota, caplog, monkeypatch, limit, split):
    content = json.dumps(_sample_composition_payload(), ensure_ascii=False, separators=(",", ":"))
    prefix = (composition_frame(content) + usage_frame(30)).replace(b"\n", b"\r\n")
    done = b"data: [DONE]\r\n"
    padding_size = 503 - len(prefix) - len(done) - 3
    assert padding_size >= 0
    padding = b":" + b"x" * padding_size + b"\r\n"
    body = prefix + padding + done
    assert len(body) == 503
    chunks = (body[:-1], body[-1:]) if split else (body,)

    async def unexpected_read():
        pytest.fail("read after the complete [DONE] line")

    stream = Stream(*chunks, tail=unexpected_read)
    monkeypatch.setattr(deepseek, "MAX_PROVIDER_RESPONSE_BYTES", limit)

    async def exercise():
        async with upstream(quota, stream) as provider:
            if limit == len(body):
                return (await provider.compose_grounded_answer(_sample_packet())).usage
            with pytest.raises(ProviderOutputError, match="模型响应体积超过上限") as caught:
                await provider.compose_grounded_answer(_sample_packet())
            return caught.value.usage

    usage = asyncio.run(exercise())
    assert stream.close_count == 1
    logs = assert_ledger(quota, caplog, [30])
    assert logs[0].received_bytes == (502 if split and limit == len(body) else 503)
    assert_usage(usage, (20, 10, 30, True))


@pytest.mark.parametrize("cancel", [True, False], ids=["cancel", "propagate"])
def test_public_independent_review_confirmation_health(quota, caplog, monkeypatch, cancel):
    packet = _sample_packet()
    approved = _approve_review_json(packet, _sample_composition_payload())
    confirmation_error = RuntimeError("dummy independent review confirmation failure")
    settle = quota.settle_tokens
    health_calls = []

    def settle_attempt(reservation_id, amount):
        result = settle(reservation_id, amount)
        if amount == 20:
            raise confirmation_error
        return result

    def handle(request):
        body = json.loads(request.content)
        if body.get("stream") is True:
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  stream=Stream(composition_frame(), usage_frame(30), DONE))
        assert body["model"] == "dummy-reviewer"
        return json_completion(approved, {"total_tokens": 20})

    async def exercise():
        in_health = asyncio.Event()

        async def record_health(*, outcome, duration_ms, usage=None):
            health_calls.append((outcome, duration_ms, usage))
            in_health.set()
            if cancel:
                await wait_forever()

        monkeypatch.setattr(quota, "settle_tokens", settle_attempt)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False) as client:
            reviewer = deepseek.DeepSeekProvider(api_key="dummy-test", client=client, model="dummy-reviewer")
            monkeypatch.setattr(reviewer, "_record_health", record_health)
            provider = deepseek.DeepSeekProvider(
                api_key="dummy-test", client=client, content_review_enabled=True, reviewer_provider=reviewer,
            )
            with token_quota_scope(quota, "sse-test-user"):
                if not cancel:
                    with pytest.raises(RuntimeError) as caught:
                        await provider.compose_grounded_answer(packet)
                    assert caught.value is confirmation_error
                    return caught.value.usage
                task = asyncio.create_task(provider.compose_grounded_answer(packet))
                try:
                    await asyncio.wait_for(in_health.wait(), timeout=3)
                    assert_ledger(quota, caplog, [30, 20])
                finally:
                    task.cancel("caller cancelled during reviewer error health")
                    with pytest.raises(asyncio.CancelledError) as caught:
                        await task
                assert caught.value.args == ("caller cancelled during reviewer error health",)
                return caught.value.usage

    usage = asyncio.run(exercise())
    assert_ledger(quota, caplog, [30, 20])
    assert len(health_calls) == 1
    outcome, duration_ms, health_usage = health_calls[0]
    assert outcome == "provider_error"
    assert duration_ms >= 0
    assert health_usage is None
    assert_usage(usage, (20, 10, 50, True))


@pytest.mark.parametrize("state,amount,expected", [
    ("not-sent", "not_sent", (20, 10, 30, True)),
    ("sent-unknown", None, (20, 10, 30, False)),
    ("known", 20, (20, 10, 50, True)),
    ("known-missing-content", 20, (20, 10, 50, True)),
], ids=["not-sent", "sent-unknown", "known", "known-missing-content"])
def test_public_independent_review_executor_deadline(quota, caplog, state, amount, expected):
    from app.providers.content_review import ContentReviewUnavailable

    packet = _sample_packet()
    approved = _approve_review_json(packet, _sample_composition_payload())
    calls = []

    async def exercise():
        blocked = asyncio.Event()
        release = asyncio.Event()
        drained = asyncio.Event()

        async def occupy():
            blocked.set()
            await release.wait()

        class BufferedReview(httpx.Response):
            async def aclose(self):
                blocked.set()
                await release.wait()
                drained.set()
                await super().aclose()

        def handle(request):
            body = json.loads(request.content)
            if body.get("stream") is True:
                calls.append("compose")
                return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                      stream=Stream(composition_frame(), usage_frame(30), DONE))
            assert body["model"] == "dummy-reviewer"
            calls.append("review")
            if state.startswith("known"):
                content = approved if state == "known" else None
                return BufferedReview(200, json={"choices": [{"message": {"content": content}}],
                                                 "usage": {"total_tokens": 20}})
            return httpx.Response(200, headers={"content-type": "application/json"},
                                  stream=Stream(tail=occupy))

        executor = BoundedExecutor(name="review-test", max_concurrency=1, max_waiting=1, wait_timeout_seconds=3)
        occupied = asyncio.create_task(executor.run(occupy)) if state == "not-sent" else None
        if occupied is not None:
            await asyncio.wait_for(blocked.wait(), timeout=3)
        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False) as client:
                reviewer = deepseek.DeepSeekProvider(api_key="dummy-test", client=client, model="dummy-reviewer",
                                                    executor=executor, total_timeout_seconds=0.25, max_retries=0)
                provider = deepseek.DeepSeekProvider(
                    api_key="dummy-test", client=client, content_review_enabled=True, reviewer_provider=reviewer,
                )
                with token_quota_scope(quota, "sse-test-user"):
                    with pytest.raises(ContentReviewUnavailable) as caught:
                        await provider.compose_grounded_answer(packet)
                assert caught.value.__cause__.code == "provider_timeout"
                assert blocked.is_set()
                return caught.value.usage
        finally:
            release.set()
            if occupied is not None:
                await occupied
            if state.startswith("known"):
                await asyncio.wait_for(drained.wait(), timeout=3)

    usage = asyncio.run(exercise())
    assert calls == (["compose"] if state == "not-sent" else ["compose", "review"])
    assert_ledger(quota, caplog, [30, amount])
    assert_usage(usage, expected)


@pytest.mark.parametrize("limit", [502, 503, 1200])
@pytest.mark.parametrize("split", [False, True], ids=["one-chunk", "cr-lf-split"])
@pytest.mark.parametrize("comment", [b":", b":" + b"x" * 600], ids=["comment", "long-comment"])
def test_public_sse_done_ignores_trailing_bytes_in_the_same_read(quota, caplog, monkeypatch, limit, split, comment):
    terminal = (composition_frame() + usage_frame(30)).replace(b"\n", b"\r\n") + b"data: [DONE]\r\n"
    assert len(terminal) == 503
    body = terminal + comment + b"\r\n"
    chunks = (body[:502], body[502:]) if split else (body,)

    async def unexpected_read():
        pytest.fail("read after the complete [DONE] line")

    stream = Stream(*chunks, tail=unexpected_read)
    monkeypatch.setattr(deepseek, "MAX_PROVIDER_RESPONSE_BYTES", limit)
    monkeypatch.setattr(deepseek, "MAX_PROVIDER_STREAM_LINE_BYTES", 500)

    async def exercise():
        async with upstream(quota, stream) as provider:
            if limit >= len(terminal):
                return (await provider.compose_grounded_answer(_sample_packet())).usage
            with pytest.raises(ProviderOutputError, match="模型响应体积超过上限") as caught:
                await provider.compose_grounded_answer(_sample_packet())
            return caught.value.usage

    usage = asyncio.run(exercise())
    assert stream.close_count == 1
    logs = assert_ledger(quota, caplog, [30])
    assert logs[0].received_bytes == (502 if split and limit >= len(terminal) else len(body))
    assert_usage(usage, (20, 10, 30, True))


ZERO_TOTAL_SINGLE_PART_CASES = [
    pytest.param(
        {"prompt_tokens": 20, "completion_tokens": "invalid", "total_tokens": 0},
        (20, 0, 20, False),
        id="prompt-invalid-completion",
    ),
    pytest.param(
        {"prompt_tokens": 20, "completion_tokens": -1, "total_tokens": 0},
        (20, 0, 20, False),
        id="prompt-negative-completion",
    ),
    pytest.param(
        {"prompt_tokens": 20, "total_tokens": 0},
        (20, 0, 20, False),
        id="prompt-missing-completion",
    ),
    pytest.param(
        {"prompt_tokens": "invalid", "completion_tokens": 20, "total_tokens": 0},
        (0, 20, 20, False),
        id="completion-invalid-prompt",
    ),
    pytest.param(
        {"prompt_tokens": -1, "completion_tokens": 20, "total_tokens": 0},
        (0, 20, 20, False),
        id="completion-negative-prompt",
    ),
    pytest.param(
        {"completion_tokens": 20, "total_tokens": 0},
        (0, 20, 20, False),
        id="completion-missing-prompt",
    ),
]


@pytest.mark.parametrize("mode", ["sse-read-error", "sse-ok", "json-ok"])
@pytest.mark.parametrize("raw,expected", ZERO_TOTAL_SINGLE_PART_CASES)
def test_public_zero_total_with_single_positive_part_does_not_settle(quota, caplog, mode, raw, expected):
    def handle(request):
        assert json.loads(request.content)["stream"] is True
        if mode == "json-ok":
            return json_completion(json.dumps(_sample_composition_payload(), ensure_ascii=False), raw)
        if mode == "sse-read-error":
            stream = Stream(composition_frame(), event({"usage": raw}), tail=disconnect)
        else:
            stream = Stream(composition_frame(), event({"usage": raw}), DONE)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False) as client:
            provider = deepseek.DeepSeekProvider(api_key="dummy-test", client=client, max_retries=0)
            with token_quota_scope(quota, "sse-test-user"):
                if mode == "sse-read-error":
                    with pytest.raises(ProviderError) as caught:
                        await provider.compose_grounded_answer(_sample_packet())
                    assert caught.value.category == "provider_network"
                    return caught.value.usage
                return (await provider.compose_grounded_answer(_sample_packet())).usage

    usage = asyncio.run(exercise())
    assert_ledger(quota, caplog, [None])
    assert_usage(usage, expected)


@pytest.mark.parametrize("raw,partial", ZERO_TOTAL_SINGLE_PART_CASES)
def test_public_json_repair_zero_total_single_part_charges_only_valid_attempt(quota, caplog, raw, partial):
    attempts = iter([
        json_completion(None, raw),
        json_completion(json.dumps(_sample_composition_payload(), ensure_ascii=False), {"total_tokens": 100}),
    ])

    def handle(request):
        assert json.loads(request.content)["stream"] is True
        return next(attempts)

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False) as client:
            provider = deepseek.DeepSeekProvider(api_key="dummy-test", client=client, max_retries=0)
            with token_quota_scope(quota, "sse-test-user"):
                return await provider.compose_grounded_answer(_sample_packet())

    result = asyncio.run(exercise())
    assert_ledger(quota, caplog, [None, 100])
    assert_usage(result.usage, (partial[0], partial[1], partial[2] + 100, False))


@pytest.mark.parametrize("raw,_partial", ZERO_TOTAL_SINGLE_PART_CASES)
def test_public_sse_zero_total_single_part_does_not_overwrite_verified_usage(quota, caplog, raw, _partial):
    stream = Stream(composition_frame(), usage_frame(100), event({"usage": raw}), DONE)

    async def exercise():
        async with upstream(quota, stream) as provider:
            return (await provider.compose_grounded_answer(_sample_packet())).usage

    usage = asyncio.run(exercise())
    assert_ledger(quota, caplog, [100])
    assert_usage(usage, (67, 33, 100, True))


@pytest.mark.parametrize("mode", ["sse", "json"])
@pytest.mark.parametrize("raw,expected,settled", [
    pytest.param({"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 0},
                 (20, 10, 30, True), 30, id="both-positive-parts-fallback"),
    pytest.param({"prompt_tokens": 20, "completion_tokens": 0, "total_tokens": 0},
                 (20, 0, 20, True), 20, id="prompt-positive-completion-zero"),
    pytest.param({"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                 (0, 0, 0, True), 0, id="all-zero-parts"),
    pytest.param({"total_tokens": 0},
                 (0, 0, 0, True), 0, id="explicit-zero-total-only"),
])
def test_public_zero_total_preserves_valid_fallback_and_all_zero(quota, caplog, mode, raw, expected, settled):
    def handle(request):
        assert json.loads(request.content)["stream"] is True
        if mode == "json":
            return json_completion(json.dumps(_sample_composition_payload(), ensure_ascii=False), raw)
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              stream=Stream(composition_frame(), event({"usage": raw}), DONE))

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False) as client:
            provider = deepseek.DeepSeekProvider(api_key="dummy-test", client=client, max_retries=0)
            with token_quota_scope(quota, "sse-test-user"):
                return await provider.compose_grounded_answer(_sample_packet())

    result = asyncio.run(exercise())
    assert_ledger(quota, caplog, [settled])
    assert_usage(result.usage, expected)


@pytest.mark.parametrize("style", ["pure-cr", "lf-prefix-cr"])
def test_public_sse_cr_done_with_open_connection_completes_without_timeout(quota, caplog, style):
    if style == "pure-cr":
        body = (composition_frame() + usage_frame(30) + b"data: [DONE]\n").replace(b"\n", b"\r")
    else:
        body = composition_frame() + usage_frame(30) + b"data: [DONE]\r"
    tail_entered = False

    async def hold_open():
        nonlocal tail_entered
        tail_entered = True
        await wait_forever()

    stream = Stream(body, tail=hold_open)

    async def exercise():
        async with upstream(quota, stream) as provider:
            return await provider.compose_grounded_answer(_sample_packet(), timeout_seconds=0.3)

    result = asyncio.run(exercise())
    assert not tail_entered
    assert result.direct_reply == _sample_composition_payload()["direct_reply"]
    assert stream.close_count == 1
    assert_ledger(quota, caplog, [30])
    assert_usage(result.usage, (20, 10, 30, True))


@pytest.mark.parametrize("style", ["pure-cr", "lf-prefix-cr"])
@pytest.mark.parametrize("follow_up", ["open-connection", "non-lf-chunk", "lf"])
def test_public_sse_cr_done_exact_byte_boundary_probe_vs_lf_overflow(
    quota, caplog, monkeypatch, style, follow_up,
):
    if style == "pure-cr":
        body = (composition_frame() + usage_frame(30) + b"data: [DONE]\n").replace(b"\n", b"\r")
    else:
        body = composition_frame() + usage_frame(30) + b"data: [DONE]\r"
    monkeypatch.setattr(deepseek, "MAX_PROVIDER_RESPONSE_BYTES", len(body))
    tail_entered = False

    async def hold_open():
        nonlocal tail_entered
        tail_entered = True
        await wait_forever()

    if follow_up == "open-connection":
        stream = Stream(body, tail=hold_open)
    elif follow_up == "non-lf-chunk":
        stream = Stream(body, b":heartbeat\r\n")
    else:
        stream = Stream(body, b"\n")

    async def exercise():
        async with upstream(quota, stream) as provider:
            if follow_up == "lf":
                with pytest.raises(ProviderOutputError, match="模型响应体积超过上限") as caught:
                    await provider.compose_grounded_answer(_sample_packet(), timeout_seconds=0.3)
                return caught.value.usage
            result = await provider.compose_grounded_answer(_sample_packet(), timeout_seconds=0.3)
            assert result.direct_reply == _sample_composition_payload()["direct_reply"]
            return result.usage

    usage = asyncio.run(exercise())
    assert tail_entered is (follow_up == "open-connection")
    assert stream.close_count == 1
    assert_ledger(quota, caplog, [30])
    assert_usage(usage, (20, 10, 30, True))
