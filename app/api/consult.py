from __future__ import annotations

import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.agent.errors import (
    ConsultationInProgressError,
    ConsultationSessionDeletedError,
    RequestInputError,
    SafeApplicationError,
    SessionNotFoundError,
)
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
    require_read_principal,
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
from app.limits.reservations import QuotaService, account_billing
from app.health.drain import require_accepting_new_work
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
    request_key: UUID | None = Header(default=None, alias="Idempotency-Key"),
) -> ConsultResponse:
    runner = await _prepare_consult(
        payload,
        request,
        principal=principal,
        settings=settings,
        pipeline=pipeline,
        auth=auth,
        quota=quota,
        request_key=request_key,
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
    request_key: UUID | None = Header(default=None, alias="Idempotency-Key"),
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
        request_key=request_key,
    )
    return consult_event_stream(
        runner,
        provider_budget_seconds=settings.llm_total_timeout_seconds,
        metrics=request.app.state.operational_metrics,
        provider_id="custom" if payload.custom_provider is not None else payload.provider_id or settings.llm_provider,
    )


@router.get("/consult/result/{request_key}", response_model=ConsultResponse)
async def consult_result(
    request_key: UUID,
    session_id: UUID | None = None,
    principal: Principal = Depends(require_read_principal),
    pipeline: ConsultationPipeline = Depends(get_consultation_pipeline),
    quota: QuotaService = Depends(get_quota_service),
) -> ConsultResponse:
    payload = await asyncio.to_thread(
        pipeline.consultation_result, owner_id=principal.user_id,
        request_key=request_key, session_id=str(session_id) if session_id else None,
    )
    if payload is None:
        raise HTTPException(404, detail={"code": "consult_result_not_found", "message": "未找到可访问的咨询结果"})
    return await _consult_response(payload, principal, quota)


async def _consult_response(payload: dict, principal: Principal, quota: QuotaService) -> ConsultResponse:
    if not isinstance(principal, LocalPrincipal):
        quota_status = await asyncio.to_thread(quota.registered_status, principal.user_id)
        payload["quota"] = quota_status.model_dump(mode="json")
    return ConsultResponse.model_validate(payload)


async def _prepare_consult(
    payload: ConsultRequest,
    request: Request,
    *,
    principal: Principal,
    settings: Settings,
    pipeline: ConsultationPipeline,
    auth: AuthService,
    quota: QuotaService,
    request_key: UUID | None = None,
) -> ConsultRunner:
    require_accepting_new_work(request)
    if request_key is None:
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
    session_id = str(payload.session_id) if payload.session_id else None

    async def recover() -> dict | None:
        if request_key is None:
            return None
        return await asyncio.to_thread(
            pipeline.consultation_result, owner_id=principal.user_id,
            request_key=request_key, session_id=session_id,
        )

    claim_token: str | None = None

    async def release_claim() -> None:
        nonlocal claim_token
        if request_key is None or claim_token is None:
            return
        token_to_release = claim_token
        claim_token = None
        await asyncio.shield(
            asyncio.to_thread(
                pipeline.release_consultation_claim,
                owner_id=principal.user_id,
                request_key=request_key,
                claim_token=token_to_release,
            )
        )

    if request_key is not None:
        claim = await asyncio.to_thread(
            pipeline.claim_consultation,
            owner_id=principal.user_id,
            request_key=request_key,
            session_id=session_id,
        )
        if claim.outcome == "deleted":
            raise ConsultationSessionDeletedError()
        if claim.outcome == "in_flight":
            raise ConsultationInProgressError()
        if claim.outcome == "completed":
            recovered = await recover()
            if recovered is not None:
                async def replay(progress: ProgressCallback | None) -> ConsultResponse:
                    return await _consult_response(recovered, principal, quota)
                return replay
            if await asyncio.to_thread(
                pipeline.is_session_deleted,
                claim.session_id,
                owner_id=principal.user_id,
            ):
                raise ConsultationSessionDeletedError()
            raise SessionNotFoundError()
        claim_token = claim.claim_token

    try:
        if request_key is not None:
            await asyncio.to_thread(require_new_work_capacity, settings)
        custom_provider = resolve_custom_provider(payload.custom_provider, request, settings)
        platform_provider = pipeline.platform_provider(payload.provider_id) if payload.provider_id is not None else None
        client_identifier = request_client_ip(request)
    except BaseException:
        await release_claim()
        raise

    async def run(progress: ProgressCallback | None) -> ConsultResponse:
        completed = False
        try:
            async with account_billing(quota, principal.user_id if isinstance(principal, RegisteredPrincipal) and custom_provider is None else None):
                extra_kwargs: dict = {}
                if request_key is not None:
                    extra_kwargs["request_key"] = request_key
                if claim_token is not None:
                    extra_kwargs["idempotency_claim_token"] = claim_token
                result = await pipeline.consult(
                    message=payload.message,
                    session_id=session_id,
                    jurisdiction=payload.jurisdiction,
                    client_identifier=client_identifier,
                    attachment_ids=[str(attachment_id) for attachment_id in payload.attachment_ids],
                    owner_id=principal.user_id,
                    provider_override=custom_provider if custom_provider is not None else platform_provider,
                    progress=progress,
                    **extra_kwargs,
                )
            completed = True
        except SafeApplicationError:
            terminal = await recover()
            if terminal is None:
                raise
            completed = True
            return await _consult_response(terminal, principal, quota)
        finally:
            if not completed:
                await release_claim()
        return await _consult_response(result.public_payload(), principal, quota)

    return run
