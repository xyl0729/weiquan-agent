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
    ConsultationInProgressError,
    ConsultationSessionDeletedError,
    DataIntegrityError,
    InvalidProviderError,
    NewWorkPausedError,
    ProviderError,
    RateLimitError,
    RequestInputError,
    SafeApplicationError,
    ServiceDrainingError,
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
        (
            CaseNoProgressError,
            ConsultationConflictError,
            ConsultationInProgressError,
            ConsultationSessionDeletedError,
        ),
    ):
        return 409
    if isinstance(
        exc,
        (
            ProviderError,
            CircuitTrippedError,
            StorageUnavailableError,
            NewWorkPausedError,
            ServiceDrainingError,
            DeletionUnavailableError,
        ),
    ):
        return 503
    if isinstance(exc, DataIntegrityError):
        return 500
    return 500


_SAFE_REVIEW_QUESTIONS: dict[str, str] = {
    "unsupported_fact": "请提供支持这段事实的原始材料，或确认哪些内容仍待核实。",
    "role_reversal": "请核对谁向谁提出要求、谁负有义务，以及各方原话。",
    "unsupported_commitment": "请确认是否明确同意了这项付款、赔偿、和解或权利处分。",
    "legal_applicability": "请核对所引法条的适用对象、事实条件和本案依据。",
    "missing_condition": "请补充影响结论的约定、时间、履行情况或相关证据。",
    "unresolved_request": "请核对这项关键诉求是否已经得到回应，或仍需哪些信息。",
    "source_conflict": "请核对有冲突的材料原文及各方说法，确认哪些仍有争议。",
}


def safe_error_detail(code: str, message: str, review_issues=None) -> dict[str, Any]:
    detail: dict[str, Any] = {"code": code, "message": message}
    if code in {'content_review_required', 'content_review_unavailable'}:
        sanitized: list[dict[str, str]] = []
        for item in (review_issues or [])[:3]:
            if not isinstance(item, dict):
                continue
            category = item.get('category')
            if category not in _SAFE_REVIEW_QUESTIONS:
                continue
            if not all(isinstance(item.get(key), str) for key in ('category', 'excerpt', 'question')):
                continue
            # Never return rejected/unreviewed prose excerpts or internal
            # repair prompts to clients; emit only safe category metadata.
            sanitized.append(
                {
                    'category': category,
                    'reason_code': category,
                    'excerpt': '',
                    'question': _SAFE_REVIEW_QUESTIONS[category],
                }
            )
        detail['review_issues'] = sanitized
    return {"detail": detail}
