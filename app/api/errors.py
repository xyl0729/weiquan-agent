"""安全错误到 HTTP 状态码的统一映射。

普通 JSON 接口由 app.main 的异常处理器使用；进度流接口在流内发送
error 事件时使用同一张表，保证两种接口对同一错误给出相同的状态语义。
"""

from __future__ import annotations

from typing import Any

from app.agent.errors import (
    CaseNoProgressError,
    CircuitTrippedError,
    ConsultationConflictError,
    DataIntegrityError,
    InvalidProviderError,
    NewWorkPausedError,
    ProviderError,
    RateLimitError,
    RequestInputError,
    SafeApplicationError,
    SessionNotFoundError,
    StorageUnavailableError,
)
from app.attachments.errors import AttachmentError
from app.auth.errors import AuthError
from app.deletion.service import DeletionUnavailableError
from app.limits.quota import QuotaExceededError


def safe_error_status(exc: SafeApplicationError) -> int:
    if isinstance(exc, AuthError):
        return exc.status_code
    if isinstance(exc, AttachmentError):
        return exc.status_code
    if isinstance(
        exc,
        (InvalidProviderError, RequestInputError, SessionNotFoundError),
    ):
        return 422
    if isinstance(exc, (RateLimitError, QuotaExceededError)):
        return 429
    if isinstance(
        exc,
        (CaseNoProgressError, ConsultationConflictError),
    ):
        return 409
    if isinstance(
        exc,
        (
            ProviderError,
            CircuitTrippedError,
            StorageUnavailableError,
            NewWorkPausedError,
            DeletionUnavailableError,
        ),
    ):
        return 503
    if isinstance(exc, DataIntegrityError):
        return 500
    return 500


def safe_error_detail(code: str, message: str) -> dict[str, Any]:
    return {"detail": {"code": code, "message": message}}
