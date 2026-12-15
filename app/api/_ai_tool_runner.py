"""Shared preflight, rate-limit, usage, and quota execution helper for AI tools."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from hashlib import sha256
from typing import Any, TypeVar
from uuid import UUID

from fastapi import HTTPException, Request

from app.agent.errors import ProviderUnavailableError, SessionNotFoundError
from app.agent.models import UsageInfo
from app.agent.pipeline import ConsultationPipeline
from app.api.providers import resolve_custom_provider
from app.api.tools import material_sources
from app.attachments.service import AttachmentService
from app.auth.errors import PrivacyRequiredError
from app.auth.principal import Principal, RegisteredPrincipal
from app.auth.service import AuthService
from app.billing.service import CaseEntitlementService
from app.config import Settings
from app.deps import request_client_ip
from app.health.drain import require_accepting_new_work
from app.health.system import require_new_work_capacity
from app.limits.quota import RegisteredQuotaStatus
from app.limits.rate_limit import DailyRateLimiter
from app.limits.reservations import QuotaService, account_billing
from app.limits.usage import UsageTracker
from app.tools.schemas import MaterialReviewRequest


TComposition = TypeVar("TComposition")
TOutput = TypeVar("TOutput")


@dataclass(frozen=True, slots=True)
class ResolvedToolProvider:
    provider: Any
    is_custom: bool
    attachment_sources: list[dict] | None


@dataclass(frozen=True, slots=True)
class AIToolRunResult:
    output: Any
    provider_id: str
    model: str
    usage: UsageInfo
    quota: RegisteredQuotaStatus | None


def require_case_access(store, session_id: UUID | None, owner_id: str, *, require_entitlement: bool) -> None:
    sid = str(session_id) if session_id is not None else None
    if sid is not None:
        try:
            store.require_session(sid, owner_id=owner_id)
        except SessionNotFoundError as exc:
            raise HTTPException(404, detail={"code": exc.code, "message": exc.safe_message}) from None
    if require_entitlement and (sid is None or not CaseEntitlementService(store).has_active_entitlement(sid, owner_id)):
        raise HTTPException(402, detail={
            "code": "case_entitlement_required",
            "message": "请先选择案件并开通该案件的单案专业通行证，再使用此工具。",
        })


def _case_material_sources(payload: MaterialReviewRequest, principal: Principal, attachments: AttachmentService,
                           session_id: UUID) -> list[dict]:
    def validate_attachment(record):
        if record.status == "bound" and record.session_id != str(session_id):
            raise HTTPException(422, detail={
                "code": "cross_case_attachment_forbidden",
                "message": "所选材料已绑定到其他案件，请改选本案或尚未绑定的材料。",
            })

    return material_sources(payload, principal, attachments, validate_attachment=validate_attachment)


def case_snapshot_fields(
    session_id: UUID | None,
    *,
    attachment_ids: list[UUID],
    source_texts: list[str],
) -> dict[str, str | None]:
    if session_id is None:
        return {"session_id": None, "material_snapshot_fingerprint": None}
    sid = str(session_id)
    snapshot = json.dumps([
        sid,
        sorted(str(attachment_id) for attachment_id in attachment_ids),
        [sha256(source.strip().replace("\r\n", "\n").replace("\r", "\n").encode()).hexdigest()
         for source in source_texts],
    ], separators=(",", ":"))
    return {"session_id": sid, "material_snapshot_fingerprint": sha256(snapshot.encode()).hexdigest()[:16]}


async def prepare_ai_tool_provider(
    *,
    request: Request,
    principal: Principal,
    settings: Settings,
    pipeline: ConsultationPipeline,
    auth: AuthService,
    provider_id: str | None,
    custom_provider: Any,
    provider_method: str,
    unavailable_message: str,
    session_id: UUID | None,
    attachment_ids: list[UUID],
    attachments: AttachmentService,
    before_provider: Callable[[], None] | None = None,
    custom_provider_resolver: Callable[[Any, Request, Settings], Any] = resolve_custom_provider,
) -> ResolvedToolProvider:
    """Run capacity/privacy gates and resolve a capable AI provider off the event loop."""
    require_accepting_new_work(request)
    await asyncio.to_thread(require_new_work_capacity, settings)
    if isinstance(principal, RegisteredPrincipal) and await asyncio.to_thread(
        auth.requires_privacy_acceptance,
        user_id=principal.user_id,
        context="consultation",
    ):
        raise PrivacyRequiredError()
    if before_provider is not None:
        before_provider()
    custom = custom_provider_resolver(custom_provider, request, settings)
    require_entitlement = settings.require_case_entitlement_for_ai_tools and custom is None
    if session_id is not None or require_entitlement:
        await asyncio.to_thread(
            require_case_access, pipeline.store, session_id, principal.user_id,
            require_entitlement=require_entitlement,
        )
    attachment_sources = None
    if session_id is not None and attachment_ids:
        attachment_sources = await asyncio.to_thread(
            _case_material_sources, MaterialReviewRequest(attachment_ids=attachment_ids),
            principal, attachments, session_id,
        )
    provider = custom if custom is not None else pipeline.platform_provider(provider_id)
    if provider.name == "fake" or not callable(getattr(provider, provider_method, None)):
        raise ProviderUnavailableError(unavailable_message)
    return ResolvedToolProvider(provider=provider, is_custom=custom is not None, attachment_sources=attachment_sources)


async def execute_ai_tool_call(
    *,
    request: Request,
    principal: Principal,
    settings: Settings,
    pipeline: ConsultationPipeline,
    quota: QuotaService,
    resolved: ResolvedToolProvider,
    rate_limit_key: str,
    invoke: Callable[[Any], Awaitable[TComposition]],
    assemble: Callable[[TComposition], TOutput],
) -> AIToolRunResult:
    """Enforce attempt budget, usage accounting, and token quota around an AI tool call."""
    provider = resolved.provider
    is_custom = resolved.is_custom
    # Durable, identity-wide attempt budget is deliberately independent of
    # refundable success quotas and model selection (including BYOK).
    await asyncio.to_thread(
        DailyRateLimiter(
            pipeline.store,
            limit=settings.document_generation_attempt_limit_per_day,
        ).check_and_increment,
        rate_limit_key,
    )
    controls = pipeline.regeneration_usage_controls(provider) if not is_custom else None
    client_id = request_client_ip(request)
    usage_recorded = False

    def _record_usage_sync(usage: UsageInfo) -> UsageInfo:
        if controls is not None:
            usage = controls.after_call(client_id, usage)
        if not is_custom and (controls is None or not getattr(controls, "enabled", True)):
            # Qwen and production need durable token accounting even when no
            # consultation-specific usage controls were configured. Unknown
            # pricing remains unknown; never invent a dollar amount.
            UsageTracker(pipeline.store).record(
                client_identifier=client_id,
                provider=provider.name,
                usage=usage,
            )
        return usage

    try:
        if controls is not None:
            await asyncio.to_thread(controls.before_call, client_id)
        quota_user_id = (
            principal.user_id
            if isinstance(principal, RegisteredPrincipal) and not is_custom
            else None
        )
        async with account_billing(quota, quota_user_id):
            composition = await invoke(provider)
        usage = await asyncio.to_thread(_record_usage_sync, composition.usage)
        usage_recorded = True
        output = assemble(composition)
        quota_status = (
            await asyncio.to_thread(quota.registered_status, principal.user_id)
            if isinstance(principal, RegisteredPrincipal)
            else None
        )
        return AIToolRunResult(
            output=output,
            provider_id=provider.name,
            model=provider.model,
            usage=usage,
            quota=quota_status,
        )
    except BaseException as exc:
        measured_usage = getattr(exc, "usage", None)
        if not usage_recorded and isinstance(measured_usage, UsageInfo):
            try:
                await asyncio.shield(asyncio.to_thread(_record_usage_sync, measured_usage))
            except asyncio.CancelledError:
                pass
        raise
