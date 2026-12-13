from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic
from typing import Any, TypeVar


T = TypeVar("T")


async def _cancel_and_await(task: asyncio.Future[Any]) -> None:
    task.cancel()
    while not task.done():
        try:
            await asyncio.shield(task)
        except BaseException:
            if not task.done():
                task.cancel()


class BoundedExecutionBusyError(RuntimeError):
    """The bounded queue cannot accept or start more work."""

    def __init__(self, reason: str = "queue_full") -> None:
        super().__init__(reason)
        self.reason = reason


class BoundedExecutionTimeoutError(RuntimeError):
    """The total queue and execution budget was exhausted."""


@dataclass(frozen=True, slots=True)
class BoundedExecutorSnapshot:
    name: str
    running: int
    waiting: int
    max_concurrency: int
    max_waiting: int


class BoundedExecutor:
    """Bound asynchronous work without creating an unbounded waiter list."""

    def __init__(
        self,
        *,
        name: str,
        max_concurrency: int,
        max_waiting: int,
        wait_timeout_seconds: float | None = None,
    ) -> None:
        if not name.strip():
            raise ValueError("执行器名称不能为空")
        if max_concurrency < 1:
            raise ValueError("并发上限必须大于零")
        if max_waiting < 0:
            raise ValueError("等待上限不能小于零")
        if (
            wait_timeout_seconds is not None
            and wait_timeout_seconds <= 0
        ):
            raise ValueError("等待超时必须大于零")
        self.name = name.strip()
        self.max_concurrency = int(max_concurrency)
        self.max_waiting = int(max_waiting)
        self.wait_timeout_seconds = wait_timeout_seconds
        self._condition = asyncio.Condition()
        self._running = 0
        self._running_long = 0
        self._waiting = 0
        self._cancelled_operations: set[asyncio.Future[Any]] = set()

    def snapshot(self) -> BoundedExecutorSnapshot:
        return BoundedExecutorSnapshot(
            name=self.name,
            running=self._running,
            waiting=self._waiting,
            max_concurrency=self.max_concurrency,
            max_waiting=self.max_waiting,
        )

    async def run(
        self,
        operation: Callable[[], Awaitable[T]],
        *,
        wait_timeout_seconds: float | None = None,
        total_timeout_seconds: float | None = None,
        long_request: bool = False,
        release_on_cancel: bool = False,
    ) -> T:
        if total_timeout_seconds is not None and total_timeout_seconds <= 0:
            raise ValueError("总执行预算必须大于零")
        started = monotonic()
        acquired = False
        queued = False
        # A single-slot executor must still run long requests.
        long_limit = max(1, self.max_concurrency - 1)

        def slot_available() -> bool:
            return self._running < self.max_concurrency and (
                not long_request or self._running_long < long_limit
            )

        def acquire_slot() -> None:
            self._running += 1
            self._running_long += int(long_request)

        async with self._condition:
            if slot_available():
                acquire_slot()
                acquired = True
            elif self._waiting >= self.max_waiting:
                raise BoundedExecutionBusyError("queue_full")
            else:
                self._waiting += 1
                queued = True

        try:
            if not acquired:
                timeout = (
                    self.wait_timeout_seconds
                    if wait_timeout_seconds is None
                    else wait_timeout_seconds
                )
                if total_timeout_seconds is not None:
                    remaining = total_timeout_seconds - (
                        monotonic() - started
                    )
                    if remaining <= 0:
                        raise BoundedExecutionTimeoutError(
                            "total_timeout"
                        )
                    timeout = (
                        remaining
                        if timeout is None
                        else min(timeout, remaining)
                    )
                async def wait_for_slot() -> None:
                    nonlocal acquired, queued
                    async with self._condition:
                        await self._condition.wait_for(slot_available)
                        self._waiting -= 1
                        acquire_slot()
                        queued = False
                        acquired = True

                waiter = asyncio.create_task(wait_for_slot())
                try:
                    done, _ = await asyncio.wait(
                        {waiter},
                        timeout=timeout,
                    )
                except BaseException:
                    await _cancel_and_await(waiter)
                    raise
                if not done:
                    await _cancel_and_await(waiter)
                    if (
                        total_timeout_seconds is not None
                        and monotonic() - started
                        >= total_timeout_seconds
                    ):
                        raise BoundedExecutionTimeoutError(
                            "total_timeout"
                        ) from None
                    raise BoundedExecutionBusyError(
                        "queue_timeout"
                    ) from None
                await waiter

            remaining_budget: float | None = None
            if total_timeout_seconds is not None:
                remaining_budget = total_timeout_seconds - (
                    monotonic() - started
                )
                if remaining_budget <= 0:
                    raise BoundedExecutionTimeoutError("total_timeout")
            pending = operation()
            if remaining_budget is None and not release_on_cancel:
                return await pending
            task = asyncio.ensure_future(pending)
            try:
                done, _ = await asyncio.wait(
                    {task},
                    timeout=remaining_budget,
                )
            except BaseException:
                await self._cancel_operation(task, release_on_cancel)
                raise
            if not done:
                await self._cancel_operation(task, release_on_cancel)
                raise BoundedExecutionTimeoutError(
                    "total_timeout"
                ) from None
            return await task
        finally:
            if queued or acquired:
                await self._release_slot(
                    queued=queued,
                    acquired=acquired,
                    long_request=long_request,
                )

    async def _cancel_operation(
        self, task: asyncio.Future[Any], release_on_cancel: bool,
    ) -> None:
        if not release_on_cancel:
            await _cancel_and_await(task)
            return
        # The transport has been cancelled. Keep a reference until its
        # asynchronous cleanup finishes without retaining admission capacity.
        task.cancel()
        self._cancelled_operations.add(task)
        task.add_done_callback(self._cancelled_operations.discard)
        task.add_done_callback(lambda done: None if done.cancelled() else done.exception())

    async def _release_slot(
        self,
        *,
        queued: bool,
        acquired: bool,
        long_request: bool,
    ) -> None:
        async def release() -> None:
            async with self._condition:
                if queued:
                    self._waiting -= 1
                if acquired:
                    self._running -= 1
                    self._running_long -= int(long_request)
                    self._condition.notify_all()

        release_task = asyncio.ensure_future(release())
        cancelled = False
        while not release_task.done():
            try:
                await asyncio.shield(release_task)
            except asyncio.CancelledError:
                cancelled = True
        if cancelled:
            raise asyncio.CancelledError()
