from __future__ import annotations

import asyncio
from uuid import UUID
from fastapi import APIRouter, Depends, Request

from app.agent.pipeline import ConsultationPipeline
from app.agent.regeneration import RegenerationService
from app.api.schemas import ConsultResponse, RegenerateRequest
from app.api.providers import resolve_custom_provider
from app.attachments.projection import attachment_turn_public
from app.auth.dependencies import get_auth_service, require_write_principal
from app.auth.errors import PrivacyRequiredError
from app.auth.principal import Principal, RegisteredPrincipal
from app.auth.service import AuthService
from app.config import Settings
from app.deps import get_active_settings, get_consultation_pipeline, get_quota_service, request_client_ip
from app.health.drain import require_accepting_new_work
from app.health.system import require_new_work_capacity
from app.limits.reservations import QuotaService, account_billing

router = APIRouter(prefix="/api", tags=["consultation"])


@router.post("/sessions/{session_id}/turns/{turn_id}/regenerate", response_model=ConsultResponse)
async def regenerate(
    session_id: UUID, turn_id: UUID, request: Request,
    profile: RegenerateRequest | None = None,
    principal: Principal = Depends(require_write_principal),
    settings: Settings = Depends(get_active_settings),
    pipeline: ConsultationPipeline = Depends(get_consultation_pipeline),
    auth: AuthService = Depends(get_auth_service),
    quota: QuotaService = Depends(get_quota_service),
) -> ConsultResponse:
    require_accepting_new_work(request)
    await asyncio.to_thread(require_new_work_capacity, settings)
    if isinstance(principal, RegisteredPrincipal) and await asyncio.to_thread(
        auth.requires_privacy_acceptance,
        user_id=principal.user_id,
        context="consultation",
    ):
        raise PrivacyRequiredError()
    custom_provider = resolve_custom_provider(profile.custom_provider if profile else None, request, settings)
    platform_provider = pipeline.platform_provider(profile.provider_id) if profile and profile.provider_id is not None else None
    async with account_billing(quota, principal.user_id if isinstance(principal, RegisteredPrincipal) and custom_provider is None else None):
        payload = await RegenerationService(pipeline).regenerate(str(session_id), str(turn_id),
            owner_id=principal.user_id, client_identifier=request_client_ip(request),
            provider_override=custom_provider if custom_provider is not None else platform_provider)
    records = await asyncio.to_thread(
        pipeline.attachments.list_for_turn,
        str(turn_id),
        owner_id=principal.user_id,
    )
    payload["attachments"] = [attachment_turn_public(record).model_dump(mode="json") for record in records]
    if isinstance(principal, RegisteredPrincipal):
        quota_status = await asyncio.to_thread(quota.registered_status, principal.user_id)
        payload["quota"] = quota_status.model_dump(mode="json")
    return ConsultResponse.model_validate(payload)
