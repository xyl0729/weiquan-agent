"""Shared preflight, rate-limit, usage, and quota execution helper for AI tools."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from fastapi import Request

from app.agent.errors import ProviderUnavailableError
from app.agent.models import UsageInfo
from app.agent.pipeline import ConsultationPipeline
from app.api.providers import resolve_custom_provider
from app.auth.errors import PrivacyRequiredError
from app.auth.principal import Principal, RegisteredPrincipal
from app.auth.service import AuthService
from app.config import Settings
from app.deps import request_client_ip
from app.health.drain import require_accepting_new_work
from app.health.system import require_new_work_capacity
from app.limits.quota import RegisteredQuotaStatus
from app.limits.rate_limit import DailyRateLimiter
from app.limits.reservations import QuotaService, token_quota_scope
from app.limits.usage import UsageTracker


TComposition = TypeVar("TComposition")
TOutput = TypeVar("TOutput")


@dataclass(frozen=True, slots=True)
class ResolvedToolProvider:
    provider: Any
    is_custom: bool


@dataclass(frozen=True, slots=True)
class AIToolRunResult:
    output: Any
    provider_id: str
    model: str
    usage: UsageInfo
    quota: RegisteredQuotaStatus | None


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
    provider = custom if custom is not None else pipeline.platform_provider(provider_id)
    if provider.name == "fake" or not callable(getattr(provider, provider_method, None)):
        raise ProviderUnavailableError(unavailable_message)
    return ResolvedToolProvider(provider=provider, is_custom=custom is not None)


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
        with token_quota_scope(quota, quota_user_id):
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
