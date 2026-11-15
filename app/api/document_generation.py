"""Explicit AI drafting, with the same write/privacy/quota policy as consultation."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from typing import Literal

from app.agent.errors import ProviderUnavailableError
from app.agent.models import UsageInfo
from app.agent.pipeline import ConsultationPipeline
from app.api.providers import resolve_custom_provider
from app.auth.dependencies import get_auth_service, require_write_principal
from app.auth.errors import PrivacyRequiredError
from app.auth.principal import Principal, RegisteredPrincipal
from app.auth.service import AuthService
from app.config import Settings
from app.deps import get_active_settings, get_consultation_pipeline, get_quota_service, request_client_ip
from app.health.system import require_new_work_capacity
from app.limits.quota import RegisteredQuotaStatus
from app.limits.reservations import QuotaService, token_quota_scope
from app.limits.rate_limit import DailyRateLimiter
from app.limits.usage import UsageTracker
from app.tools.ai_documents import DocumentGenerationRequest, assemble_document
from app.tools.schemas import DocumentKind


router = APIRouter(prefix='/api/tools/documents', tags=['tools'])


class DocumentGenerationResponse(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: DocumentKind
    title: str
    body: str
    missing_fields: list[str]
    notice: str
    output_format: Literal['document', 'communication'] = 'document'
    generation_mode: Literal['ai'] = 'ai'
    provider_id: str
    model: str
    usage: UsageInfo
    quota: RegisteredQuotaStatus | None = None


@router.post('/generate', response_model=DocumentGenerationResponse)
async def generate_document(
    payload: DocumentGenerationRequest,
    request: Request,
    principal: Principal = Depends(require_write_principal),
    settings: Settings = Depends(get_active_settings),
    pipeline: ConsultationPipeline = Depends(get_consultation_pipeline),
    auth: AuthService = Depends(get_auth_service),
    quota: QuotaService = Depends(get_quota_service),
):
    require_new_work_capacity(settings)
    if isinstance(principal, RegisteredPrincipal) and auth.requires_privacy_acceptance(user_id=principal.user_id, context='consultation'):
        raise PrivacyRequiredError()
    if payload.needs_user_request():
        raise HTTPException(422, detail={'code': 'document_request_required',
            'message': '请补充你希望对方或接收单位处理什么，也可以直接在事情经过中说明自己的诉求。'})
    custom = resolve_custom_provider(payload.custom_provider, request, settings)
    provider = custom if custom is not None else pipeline.platform_provider(payload.provider_id)
    if provider.name == 'fake' or not callable(getattr(provider, 'generate_document', None)):
        raise ProviderUnavailableError('当前模型不支持AI文书生成，请使用免费模板或选择在线模型')
    # Durable, identity-wide attempt budget is deliberately independent of
    # refundable success quotas and model selection (including BYOK).
    DailyRateLimiter(pipeline.store, limit=settings.document_generation_attempt_limit_per_day).check_and_increment(
        f'document-generation:{principal.user_id}'
    )
    controls = pipeline.regeneration_usage_controls(provider) if custom is None else None
    client_id = request_client_ip(request)
    usage_recorded = False

    def record_usage(usage: UsageInfo) -> UsageInfo:
        if controls is not None:
            usage = controls.after_call(client_id, usage)
        if custom is None and (controls is None or not getattr(controls, 'enabled', True)):
            # Qwen and production need durable token accounting even when no
            # consultation-specific usage controls were configured. Unknown
            # pricing remains unknown; never invent a dollar amount.
            UsageTracker(pipeline.store).record(client_identifier=client_id, provider=provider.name, usage=usage)
        return usage

    try:
        if controls is not None:
            controls.before_call(client_id)
        with token_quota_scope(quota, principal.user_id if isinstance(principal, RegisteredPrincipal) and custom is None else None):
            composition = await provider.generate_document(payload.packet())
        usage = composition.usage
        usage = record_usage(usage)
        usage_recorded = True
        result = assemble_document(payload, composition)
        response = DocumentGenerationResponse(**result, provider_id=provider.name, model=provider.model, usage=usage)
        if isinstance(principal, RegisteredPrincipal):
            response.quota = quota.registered_status(principal.user_id)
        return response
    except BaseException as exc:
        measured_usage = getattr(exc, 'usage', None)
        if not usage_recorded and isinstance(measured_usage, UsageInfo):
            record_usage(measured_usage)
        raise
