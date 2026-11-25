from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.agent.errors import RequestInputError
from app.agent.pipeline import ConsultationPipeline
from app.api.schemas import ConsultRequest, ConsultResponse
from app.api.providers import resolve_custom_provider
from app.api.streaming import (
    ConsultRunner,
    ProgressCallback,
    consult_event_stream,
)
from app.auth.dependencies import (
    get_auth_service,
    require_write_principal,
)
from app.auth.errors import PrivacyRequiredError
from app.auth.principal import (
    LocalPrincipal,
    Principal,
    RegisteredPrincipal,
)
from app.auth.service import AuthService
from app.config import Settings
from app.deps import (
    get_active_settings,
    get_consultation_pipeline,
    get_quota_service,
    request_client_ip,
)
from app.limits.reservations import QuotaService, token_quota_scope
from app.health.system import require_new_work_capacity


router = APIRouter(prefix="/api", tags=["consultation"])


@router.post("/consult", response_model=ConsultResponse)
async def consult(
    payload: ConsultRequest,
    request: Request,
    principal: Principal = Depends(require_write_principal),
    settings: Settings = Depends(get_active_settings),
    pipeline: ConsultationPipeline = Depends(get_consultation_pipeline),
    auth: AuthService = Depends(get_auth_service),
    quota: QuotaService = Depends(get_quota_service),
) -> ConsultResponse:
    runner = await _prepare_consult(
        payload,
        request,
        principal=principal,
        settings=settings,
        pipeline=pipeline,
        auth=auth,
        quota=quota,
    )
    return await runner(None)


@router.post(
    "/consult/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def consult_stream(
    payload: ConsultRequest,
    request: Request,
    principal: Principal = Depends(require_write_principal),
    settings: Settings = Depends(get_active_settings),
    pipeline: ConsultationPipeline = Depends(get_consultation_pipeline),
    auth: AuthService = Depends(get_auth_service),
    quota: QuotaService = Depends(get_quota_service),
) -> StreamingResponse:
    # 前置检查在开始推送之前完成，失败时仍按普通 JSON 错误返回。
    runner = await _prepare_consult(
        payload,
        request,
        principal=principal,
        settings=settings,
        pipeline=pipeline,
        auth=auth,
        quota=quota,
    )
    return consult_event_stream(
        runner,
        provider_budget_seconds=settings.llm_total_timeout_seconds,
        metrics=request.app.state.operational_metrics,
        provider_id="custom" if payload.custom_provider is not None else payload.provider_id or settings.llm_provider,
    )


async def _prepare_consult(
    payload: ConsultRequest,
    request: Request,
    *,
    principal: Principal,
    settings: Settings,
    pipeline: ConsultationPipeline,
    auth: AuthService,
    quota: QuotaService,
) -> ConsultRunner:
    await asyncio.to_thread(require_new_work_capacity, settings)
    if len(payload.message) > settings.max_message_length:
        raise RequestInputError(
            f"message 长度不能超过 {settings.max_message_length}"
        )
    if isinstance(principal, RegisteredPrincipal):
        if await asyncio.to_thread(
            auth.requires_privacy_acceptance,
            user_id=principal.user_id,
            context="consultation",
        ):
            raise PrivacyRequiredError()
    custom_provider = resolve_custom_provider(payload.custom_provider, request, settings)
    platform_provider = pipeline.platform_provider(payload.provider_id) if payload.provider_id is not None else None
    client_identifier = request_client_ip(request)

    async def run(progress: ProgressCallback | None) -> ConsultResponse:
        with token_quota_scope(quota, principal.user_id if isinstance(principal, RegisteredPrincipal) and custom_provider is None else None):
            result = await pipeline.consult(
                message=payload.message,
                session_id=(
                    str(payload.session_id)
                    if payload.session_id is not None
                    else None
                ),
                jurisdiction=payload.jurisdiction,
                client_identifier=client_identifier,
                attachment_ids=[
                    str(attachment_id)
                    for attachment_id in payload.attachment_ids
                ],
                owner_id=principal.user_id,
                provider_override=custom_provider if custom_provider is not None else platform_provider,
                progress=progress,
            )
        public_payload = result.public_payload()
        if not isinstance(principal, LocalPrincipal):
            quota_status = await asyncio.to_thread(
                quota.registered_status,
                principal.user_id,
            )
            public_payload["quota"] = quota_status.model_dump(mode="json")
        return ConsultResponse.model_validate(public_payload)

    return run
