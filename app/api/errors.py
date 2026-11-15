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
    if exc.code == 'content_review_required':
        return 422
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


def safe_error_detail(code: str, message: str, review_issues=None) -> dict[str, Any]:
    detail = {"code": code, "message": message}
    if code in {'content_review_required', 'content_review_unavailable'}:
        allowed = {'unsupported_fact', 'role_reversal', 'unsupported_commitment',
                   'legal_applicability', 'missing_condition', 'unresolved_request', 'source_conflict'}
        detail['review_issues'] = [
            {key: item[key][:200 if key == 'excerpt' else 300] for key in ('category', 'excerpt', 'question')}
            for item in (review_issues or [])[:3]
            if isinstance(item, dict) and item.get('category') in allowed
            and all(isinstance(item.get(key), str) for key in ('category', 'excerpt', 'question'))
        ]
    return {"detail": detail}
