"""Application-level graceful shutdown drain controller."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import threading
from typing import Any

from fastapi import FastAPI, Request

from app.agent.errors import ServiceDrainingError


DEFAULT_SHUTDOWN_DRAIN_TIMEOUT_SECONDS = 25.0
DEFAULT_DRAIN_RETRY_AFTER_SECONDS = 15


@dataclass(frozen=True, slots=True)
class DrainState:
    draining: bool = False
    reason: str | None = None
    started_at: datetime | None = None
    retry_after_seconds: int = DEFAULT_DRAIN_RETRY_AFTER_SECONDS


class DrainController:
    """Thread-safe, signal-safe lifecycle gate for rejecting new work during shutdown."""

    def __init__(
        self,
        *,
        retry_after_seconds: int = DEFAULT_DRAIN_RETRY_AFTER_SECONDS,
    ) -> None:
        self._lock = threading.RLock()
        self._draining = False
        self._reason: str | None = None
        self._started_at: datetime | None = None
        self._retry_after_seconds = max(1, int(retry_after_seconds))

    @property
    def is_draining(self) -> bool:
        return self._draining

    @property
    def retry_after_seconds(self) -> int:
        return self._retry_after_seconds

    def mark_draining_signal_safe(self, *, reason: str = "sigterm") -> None:
        """Flip drain state without acquiring locks so it is safe inside signal handlers."""
        self._draining = True
        if self._reason is None:
            self._reason = reason

    def begin_drain(
        self,
        *,
        reason: str = "shutdown",
        retry_after_seconds: int | None = None,
    ) -> DrainState:
        with self._lock:
            if not self._draining:
                self._draining = True
                self._reason = reason
                self._started_at = datetime.now(UTC)
            elif self._started_at is None:
                self._started_at = datetime.now(UTC)
            if retry_after_seconds is not None:
                self._retry_after_seconds = max(1, int(retry_after_seconds))
            return self.snapshot()

    def reset(self) -> None:
        with self._lock:
            self._draining = False
            self._reason = None
            self._started_at = None

    def snapshot(self) -> DrainState:
        with self._lock:
            return DrainState(
                draining=self._draining,
                reason=self._reason,
                started_at=self._started_at,
                retry_after_seconds=self._retry_after_seconds,
            )

    def require_accepting_new_work(self) -> None:
        if self._draining:
            raise ServiceDrainingError(
                retry_after_seconds=self._retry_after_seconds,
            )


def _resolve_app(target: FastAPI | Request | Any) -> FastAPI:
    app = getattr(target, "app", None)
    if app is not None:
        return app
    return target


def initialize_drain_controller(
    application: FastAPI,
    *,
    retry_after_seconds: int | None = None,
) -> DrainController:
    existing = getattr(application.state, "drain_controller", None)
    if isinstance(existing, DrainController):
        if not hasattr(application.state, "draining"):
            application.state.draining = existing.is_draining
        return existing

    if retry_after_seconds is None:
        settings = getattr(application.state, "settings", None)
        retry_after_seconds = int(
            getattr(
                settings,
                "shutdown_retry_after_seconds",
                DEFAULT_DRAIN_RETRY_AFTER_SECONDS,
            )
        )
    controller = DrainController(retry_after_seconds=retry_after_seconds)
    application.state.drain_controller = controller
    application.state.draining = False
    return controller


def get_drain_controller(target: FastAPI | Request | Any) -> DrainController:
    return initialize_drain_controller(_resolve_app(target))


def is_draining(target: FastAPI | Request | Any) -> bool:
    application = _resolve_app(target)
    controller = initialize_drain_controller(application)
    return controller.is_draining or bool(
        getattr(application.state, "draining", False)
    )


def begin_drain(
    target: FastAPI | Request | Any,
    *,
    reason: str = "shutdown",
    retry_after_seconds: int | None = None,
) -> DrainState:
    application = _resolve_app(target)
    controller = initialize_drain_controller(application)
    state = controller.begin_drain(
        reason=reason,
        retry_after_seconds=retry_after_seconds,
    )
    application.state.draining = True
    return state


def reset_drain(target: FastAPI | Request | Any) -> None:
    application = _resolve_app(target)
    controller = initialize_drain_controller(application)
    controller.reset()
    application.state.draining = False


def require_accepting_new_work(target: FastAPI | Request | Any) -> None:
    application = _resolve_app(target)
    controller = initialize_drain_controller(application)
    if controller.is_draining or bool(
        getattr(application.state, "draining", False)
    ):
        raise ServiceDrainingError(
            retry_after_seconds=controller.retry_after_seconds,
        )
