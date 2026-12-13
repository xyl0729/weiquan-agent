from __future__ import annotations

import asyncio
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse

from app.agent.errors import RequestInputError
from app.agent.pipeline import ConsultationPipeline
from app.api.schemas import (
    ConsultResponse,
    TrialConsultRequest,
    TrialQuotaResponse,
    TrialStartRequest,
    TrialStartResponse,
)
from app.api.streaming import (
    ConsultRunner,
    ProgressCallback,
    consult_event_stream,
)
from app.auth.dependencies import require_same_origin
from app.config import Settings
from app.deps import (
    get_active_settings,
    get_consultation_pipeline,
    get_quota_service,
    get_trial_conversation_store,
    get_trial_identity_manager,
    request_client_ip,
)
from app.trial.conversations import InMemoryTrialConversationStore
from app.limits.reservations import QuotaCallController, QuotaService
from app.health.drain import require_accepting_new_work
from app.health.system import require_new_work_capacity
from app.observability.request_context import set_request_identity
from app.providers.base import LLMProvider
from app.trial.identity import TrialIdentityManager
from app.trial.models import (
    TrialIdentityRequiredError,
    TrialModelSelectionForbiddenError,
    TrialUnavailableError,
)


def require_anonymous_trial_enabled(
    settings: Settings = Depends(get_active_settings),
) -> None:
    if not settings.is_anonymous_trial_enabled():
        raise TrialUnavailableError()


def _validate_trial_provider_selection(
    payload: TrialConsultRequest,
    settings: Settings,
) -> str:
    preset_provider_id = settings.trial_preset_provider_id()
    if (
        payload.provider_id is not None
        and payload.provider_id != preset_provider_id
    ):
        raise TrialModelSelectionForbiddenError()
    return preset_provider_id


def _resolve_trial_provider(
    payload: TrialConsultRequest,
    settings: Settings,
    pipeline: ConsultationPipeline,
) -> tuple[str, LLMProvider]:
    preset_provider_id = _validate_trial_provider_selection(payload, settings)
    return preset_provider_id, pipeline.trial_provider(preset_provider_id)


router = APIRouter(
    prefix="/api/trial",
    tags=["trial"],
    dependencies=[
        Depends(require_anonymous_trial_enabled),
        Depends(require_same_origin),
    ],
)


@router.post("/start", response_model=TrialStartResponse)
def start_trial(
    payload: TrialStartRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_active_settings),
    manager: TrialIdentityManager = Depends(
        get_trial_identity_manager
    ),
    quota: QuotaService = Depends(get_quota_service),
) -> TrialStartResponse:
    require_anonymous_trial_enabled(settings)
    started = manager.start(
        existing_token=request.cookies.get(
            settings.trial_cookie_name
        ),
        captcha_token=(
            payload.captcha_token.get_secret_value()
            if payload.captcha_token is not None
            else ""
        ),
        privacy_version=payload.privacy_version,
        privacy_accepted=payload.privacy_accepted,
        client_ip=request_client_ip(request),
    )
    if started.cookie_value is not None:
        response.set_cookie(
            key=settings.trial_cookie_name,
            value=started.cookie_value,
            max_age=settings.trial_cookie_ttl_seconds,
            path="/",
            secure=settings.cookie_secure,
            httponly=True,
            samesite="lax",
        )
    set_request_identity("trial", started.identity.id)
    return TrialStartResponse(
        identity_id=started.identity.id,
        quota=TrialQuotaResponse.model_validate(
            quota.trial_status(started.identity.id).model_dump()
        ),
    )


@router.post("/consult", response_model=ConsultResponse)
async def trial_consult(
    payload: TrialConsultRequest,
    request: Request,
    settings: Settings = Depends(get_active_settings),
    manager: TrialIdentityManager = Depends(
        get_trial_identity_manager
    ),
    quota: QuotaService = Depends(get_quota_service),
    pipeline: ConsultationPipeline = Depends(get_consultation_pipeline),
    conversations: InMemoryTrialConversationStore = Depends(
        get_trial_conversation_store
    ),
) -> ConsultResponse:
    runner, _ = await _prepare_trial_consult(
        payload,
        request,
        settings=settings,
        manager=manager,
        quota=quota,
        pipeline=pipeline,
        conversations=conversations,
    )
    return await runner(None)


@router.post(
    "/consult/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def trial_consult_stream(
    payload: TrialConsultRequest,
    request: Request,
    settings: Settings = Depends(get_active_settings),
    manager: TrialIdentityManager = Depends(
        get_trial_identity_manager
    ),
    quota: QuotaService = Depends(get_quota_service),
    pipeline: ConsultationPipeline = Depends(get_consultation_pipeline),
    conversations: InMemoryTrialConversationStore = Depends(
        get_trial_conversation_store
    ),
) -> StreamingResponse:
    # 前置检查在开始推送之前完成，失败时仍按普通 JSON 错误返回。
    runner, preset_provider_id = await _prepare_trial_consult(
        payload,
        request,
        settings=settings,
        manager=manager,
        quota=quota,
        pipeline=pipeline,
        conversations=conversations,
    )
    return consult_event_stream(
        runner,
        provider_budget_seconds=settings.trial_stream_budget(preset_provider_id),
        metrics=request.app.state.operational_metrics,
        provider_id=preset_provider_id,
    )


async def _prepare_trial_consult(
    payload: TrialConsultRequest,
    request: Request,
    *,
    settings: Settings,
    manager: TrialIdentityManager,
    quota: QuotaService,
    pipeline: ConsultationPipeline,
    conversations: InMemoryTrialConversationStore,
) -> tuple[ConsultRunner, str]:
    require_anonymous_trial_enabled(settings)
    require_accepting_new_work(request)
    _validate_trial_provider_selection(payload, settings)
    await asyncio.to_thread(require_new_work_capacity, settings)
    identity = await asyncio.to_thread(
        manager.authenticate,
        request.cookies.get(settings.trial_cookie_name),
    )
    if identity is None:
        raise TrialIdentityRequiredError()
    set_request_identity("trial", identity.id)
    if len(payload.message) > settings.trial_max_message_length:
        # The public schema enforces the fixed 3,000-character ceiling;
        # this preserves a stricter configured ceiling if one is used.
        raise RequestInputError(
            "message 长度不能超过 "
            f"{settings.trial_max_message_length}"
        )

    preset_provider_id, trial_provider = _resolve_trial_provider(
        payload,
        settings,
        pipeline,
    )
    await asyncio.to_thread(manager.activate_for_consult, identity)
    quota_call = QuotaCallController(
        quota,
        kind="trial",
        subject_id=identity.id,
        logical_call_id=str(uuid4()),
    )
    client_identifier = request_client_ip(request)

    async def run(progress: ProgressCallback | None) -> ConsultResponse:
        result = await pipeline.consult(
            message=payload.message,
            session_id=(
                str(payload.session_id)
                if payload.session_id is not None
                else None
            ),
            jurisdiction=payload.jurisdiction,
            client_identifier=client_identifier,
            owner_id=identity.id,
            persist=False,
            transient_store=conversations,
            provider_override=trial_provider,
            quota_call=quota_call,
            progress=progress,
            provider_budget_seconds=settings.trial_stream_budget(preset_provider_id) if progress is not None else None,
        )
        public_payload = result.public_payload()
        trial_status = await asyncio.to_thread(
            quota.trial_status,
            identity.id,
        )
        public_payload["quota"] = trial_status.model_dump(mode="json")
        return ConsultResponse.model_validate(public_payload)

    return run, preset_provider_id
