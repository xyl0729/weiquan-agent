"""咨询进度流（Server-Sent Events）。

普通 JSON 接口一次性返回结果；进度流接口在咨询进行中先推送若干
stage 事件，最后推送一条 result（内容与 JSON 接口的响应体完全相同），
或一条 error（结构与 JSON 错误体相同，另带对应的 HTTP 状态码）。

咨询本身在独立任务里运行：浏览器中途断开只会停止推送，不会打断
咨询。这与 JSON 接口在客户端断开后照常完成的行为一致——成功的答复
照常保存、照常计入额度，失败时额度照常退回。
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import anyio
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from starlette.types import Receive, Scope, Send

from app.agent.errors import SafeApplicationError
from app.api.errors import safe_error_detail, safe_error_status
from app.api.schemas import ConsultPreviewResponse, ConsultResponse
from app.observability.metrics import OperationalMetrics
from app.observability.request_context import current_request_id


ProgressCallback = Callable[[str], None]
PreviewCallback = Callable[[dict[str, Any]], None]
ConsultRunner = Callable[[ProgressCallback | None], Awaitable[ConsultResponse]]


class _StreamProgressReporter:
    """Backward-compatible progress callable that also forwards deterministic previews."""

    __slots__ = ("_on_stage", "_on_preview")

    def __init__(
        self,
        on_stage: ProgressCallback,
        on_preview: PreviewCallback,
    ) -> None:
        self._on_stage = on_stage
        self._on_preview = on_preview

    def __call__(self, stage: str) -> None:
        self._on_stage(stage)

    def emit_preview(self, payload: dict[str, Any]) -> None:
        self._on_preview(payload)

# 用户可见的五个步骤。内部阶段名只在服务端使用，不对外暴露。
PROGRESS_STEPS: tuple[tuple[str, str], ...] = (
    ("understand", "理解你的描述"),
    ("facts", "核对案件事实"),
    ("retrieval", "检索相关法条"),
    ("rules", "对照规则判断"),
    ("compose", "生成答复"),
)
_STAGE_STEP: dict[str, int] = {
    "request_validation": 0,
    "session": 0,
    "playbook_registry": 0,
    "safety": 0,
    "extraction": 0,
    "case_continuation": 0,
    "facts_validation": 1,
    "followup": 1,
    "retrieval": 2,
    "rules": 3,
    "jurisdiction": 3,
    "draft": 3,
    "composition": 4,
    "rendering": 4,
    "persistence": 4,
    "response": 4,
}

STREAM_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    # 让 Nginx 逐条转发事件，而不是攒满缓冲区再发。
    "X-Accel-Buffering": "no",
}
_HEARTBEAT_SECONDS = 10.0
_FAILED = ("consult_stream_failed", "咨询暂时无法完成，请稍后重试")
_INTERRUPTED = ("consult_interrupted", "咨询被中断，请重新提交")

# 持有后台咨询任务的强引用，避免客户端断开后任务被垃圾回收。
_BACKGROUND_CONSULTS: set[asyncio.Task[None]] = set()
_logger = logging.getLogger("weiquan.consult_stream")


def active_background_consult_count() -> int:
    """Return the number of in-flight detached consultations on the current loop."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return sum(1 for task in list(_BACKGROUND_CONSULTS) if not task.done())
    return sum(
        1
        for task in list(_BACKGROUND_CONSULTS)
        if task.get_loop() is loop and not task.done()
    )


async def drain_background_consults(timeout: float = 5.0) -> None:
    """Wait for in-flight detached consultations up to timeout, then cancel and join."""
    loop = asyncio.get_running_loop()
    pending = [
        task
        for task in list(_BACKGROUND_CONSULTS)
        if task.get_loop() is loop and not task.done()
    ]
    if not pending:
        return
    _logger.info(
        "consult_stream.drain_start",
        extra={"category": "drain_start", "pending_count": len(pending)},
    )
    _, still_pending = await asyncio.wait(pending, timeout=max(0.0, timeout))
    if not still_pending:
        _logger.info(
            "consult_stream.drain_complete",
            extra={"category": "drain_complete", "drained_count": len(pending)},
        )
        return
    _logger.warning(
        "consult_stream.drain_timeout",
        extra={
            "category": "drain_timeout",
            "cancelled_count": len(still_pending),
        },
    )
    for task in still_pending:
        task.cancel()
    await asyncio.gather(*still_pending, return_exceptions=True)


class _ConsultStreamingResponse(StreamingResponse):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Listen even while send is blocked by transport backpressure.
        async with anyio.create_task_group() as group:
            async def stream() -> None:
                try:
                    await self.stream_response(send)
                except OSError:
                    pass
                finally:
                    with anyio.CancelScope(shield=True):
                        await self.body_iterator.aclose()
                    group.cancel_scope.cancel()

            group.start_soon(stream)
            await self.listen_for_disconnect(receive)
            group.cancel_scope.cancel()


def consult_event_stream(
    runner: ConsultRunner,
    *,
    heartbeat_seconds: float = _HEARTBEAT_SECONDS,
    provider_budget_seconds: float = 60.0,
    metrics: OperationalMetrics | None = None,
    provider_id: str | None = None,
) -> StreamingResponse:
    return _ConsultStreamingResponse(
        consult_events(runner, heartbeat_seconds=heartbeat_seconds, metrics=metrics, provider_id=provider_id),
        media_type="text/event-stream",
        headers={**STREAM_HEADERS, 'X-Consult-Timeout-Ms': str(
            max(75000, min(255000, int((provider_budget_seconds + 15) * 1000)))
        )},
    )


async def consult_events(
    runner: ConsultRunner,
    *,
    heartbeat_seconds: float = _HEARTBEAT_SECONDS,
    metrics: OperationalMetrics | None = None,
    provider_id: str | None = None,
) -> AsyncIterator[str]:
    # Each stage can be emitted once, plus at most one deterministic preview,
    # one terminal event (result/error), and the completion sentinel.
    queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue(
        maxsize=len(PROGRESS_STEPS) + 3,
    )
    subscriber: asyncio.Queue[tuple[str, dict[str, Any]] | None] | None = queue
    reached = 0
    preview_sent = False

    def publish(item: tuple[str, dict[str, Any]] | None) -> None:
        if subscriber is not None:
            if item is None and subscriber.full():
                return
            subscriber.put_nowait(item)

    def progress(stage: str) -> None:
        # 流水线在事件循环线程里同步调用本回调；步骤只进不退，
        # 跳过的步骤（例如追问轮不检索法条）不会补发。
        nonlocal reached
        step = _STAGE_STEP.get(stage)
        if step is None or step <= reached:
            return
        reached = step
        if subscriber is not None:
            publish(("stage", _stage_payload(step)))

    def preview(payload: dict[str, Any]) -> None:
        # 等待期仅推送至多一次确定性已核法条/证据方向预览，经严格 Schema 校验。
        nonlocal preview_sent
        if preview_sent or subscriber is None:
            return
        try:
            validated = ConsultPreviewResponse.model_validate(payload).model_dump(
                mode="json"
            )
        except ValidationError:
            return
        preview_sent = True
        publish(("preview", validated))

    reporter = _StreamProgressReporter(progress, preview)

    async def produce() -> None:
        try:
            response = await runner(reporter)
        except SafeApplicationError as exc:
            status = safe_error_status(exc)
            if metrics is not None:
                metrics.record("consult_stream", "failure" if status >= 500 else "rejected")
            _log_error(status, exc.code, provider_id)
            publish(
                ("error", _error_payload(status, exc.code, exc.safe_message,
                                         getattr(exc, 'review_issues', None)))
            )
        except Exception:
            if metrics is not None:
                metrics.record("consult_stream", "failure")
            _log_error(500, _FAILED[0], provider_id)
            publish(("error", _error_payload(500, *_FAILED)))
        else:
            if metrics is not None:
                metrics.record("consult_stream", "success")
            _logger.info("consult_stream.result", extra={
                "request_id": current_request_id(),
                "provider": response.usage.provider,
                "model": response.usage.model,
                "category": "degraded" if response.degraded else "delivered",
            })
            if subscriber is not None:
                publish(("result", response.model_dump(mode="json")))

    task = asyncio.create_task(produce())
    _BACKGROUND_CONSULTS.add(task)
    task.add_done_callback(_BACKGROUND_CONSULTS.discard)
    # 任务结束后总会补一个哨兵：正常情况下它排在终止事件之后、不会被
    # 读到；任务在给出结果前被取消（例如服务停机）时，它让流及时结束。
    task.add_done_callback(lambda _: publish(None))

    try:
        yield _frame("stage", _stage_payload(0))
        while True:
            try:
                item = await asyncio.wait_for(
                    queue.get(),
                    timeout=heartbeat_seconds,
                )
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            if item is None:
                _log_error(503, _INTERRUPTED[0])
                yield _frame("error", _error_payload(503, *_INTERRUPTED))
                return
            event, data = item
            yield _frame(event, data)
            if event not in {"stage", "preview"}:
                return
    finally:
        subscriber = None
        while not queue.empty():
            queue.get_nowait()


def _stage_payload(step: int) -> dict[str, Any]:
    key, label = PROGRESS_STEPS[step]
    return {
        "step": key,
        "index": step,
        "total": len(PROGRESS_STEPS),
        "label": label,
    }


def _error_payload(status: int, code: str, message: str, review_issues=None) -> dict[str, Any]:
    return {"status": status, **safe_error_detail(code, message, review_issues)}


def _frame(event: str, data: dict[str, Any]) -> str:
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {body}\n\n"


def _log_error(status: int, code: str, provider_id: str | None = None) -> None:
    _logger.warning(
        "consult_stream.error",
        extra={"status_code": status, "category": code, "provider": provider_id, "request_id": current_request_id()},
    )
