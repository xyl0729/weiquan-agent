"""Explicit AI material calls with existing privacy, budget and usage policy."""
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from pydantic import field_validator, model_validator

from app.agent.errors import DataIntegrityError, ProviderUnavailableError
from app.agent.models import UsageInfo
from app.agent.pipeline import ConsultationPipeline
from app.api.providers import resolve_custom_provider
from app.api.schemas import CustomProviderRequest
from app.api.tools import material_sources
from app.auth.dependencies import get_auth_service, require_write_principal
from app.auth.errors import PrivacyRequiredError
from app.auth.principal import Principal, RegisteredPrincipal
from app.auth.service import AuthService
from app.config import Settings
from app.deps import get_active_settings, get_attachment_service, get_consultation_pipeline, get_quota_service, request_client_ip
from app.health.system import require_new_work_capacity
from app.limits.rate_limit import DailyRateLimiter
from app.limits.reservations import QuotaCallController, QuotaService
from app.limits.usage import UsageTracker
from app.providers.material_analysis import AnalysisStatute
from app.retrieval.consultation import retrieve_expanded_statutes
from app.tools.ai_materials import prepare_material_analysis, build_analysis_response
from app.tools.schemas import MaterialReviewRequest, clean_text
from pydantic import Field

router = APIRouter(prefix='/api/tools', tags=['tools'])


class MaterialAnalysisRequest(MaterialReviewRequest):
    focus: str = Field(default='', max_length=500, strict=True)
    provider_id: Literal['fake','deepseek','qwen'] | None = None
    custom_provider: CustomProviderRequest | None = None

    @field_validator('focus')
    @classmethod
    def safe_focus(cls, value):
        return clean_text(value)

    @model_validator(mode='after')
    def exclusive_provider(self):
        if self.provider_id is not None and self.custom_provider is not None:
            raise ValueError('平台模型与自有API只能选择一种')
        return self


async def _analyze(task, payload, request, principal, settings, pipeline, auth, quota, attachments):
    require_new_work_capacity(settings)
    if isinstance(principal, RegisteredPrincipal) and auth.requires_privacy_acceptance(user_id=principal.user_id, context='consultation'):
        raise PrivacyRequiredError()
    custom = resolve_custom_provider(payload.custom_provider, request, settings)
    provider = custom if custom is not None else pipeline.platform_provider(payload.provider_id)
    if provider.name == 'fake' or not callable(getattr(provider, 'analyze_materials', None)):
        raise ProviderUnavailableError('当前模型不支持AI材料审阅，请选择在线模型或使用快速规则提取')
    sources = material_sources(payload, principal, attachments)
    # Validate the complete input before accounting an attempted model call.
    packet, local = prepare_material_analysis(sources, task=task, focus=payload.focus)
    query = payload.focus+'\n'+'\n'.join(s['text'] for s in sources)
    law_unavailable = False
    try:
        laws = retrieve_expanded_statutes(settings.law_library_database_path, query, limit=6)
    except DataIntegrityError:
        # No unverifiable text is supplied to the model; factual review remains usable.
        laws = []
        law_unavailable = True
    packet = packet.model_copy(update={'statutes': [
        AnalysisStatute(**{
            key:getattr(law,key) for key in ('ref','law_name','article_no','content','source_url','effective_date')}) for law in laws]})
    DailyRateLimiter(pipeline.store, limit=settings.document_generation_attempt_limit_per_day).check_and_increment(
        f'material-analysis:{principal.user_id}')
    controls = pipeline.regeneration_usage_controls(provider) if custom is None else None
    client_id = request_client_ip(request)
    call = QuotaCallController(quota, kind='registered', subject_id=principal.user_id, logical_call_id=str(uuid4())) if isinstance(principal, RegisteredPrincipal) and custom is None else None
    usage_recorded = False

    def record_usage(usage):
        if controls is not None:
            usage = controls.after_call(client_id, usage)
        if custom is None and (controls is None or not getattr(controls, 'enabled', True)):
            UsageTracker(pipeline.store).record(client_identifier=client_id, provider=provider.name, usage=usage)
        return usage

    try:
        if controls is not None:
            controls.before_call(client_id)
        if call is not None:
            call.reserve()
        composition = await provider.analyze_materials(packet)
        usage = record_usage(composition.usage)
        usage_recorded = True
        result = build_analysis_response(local, composition, packet)
        if law_unavailable:
            result['law_notice'] = '法规库暂不可用或未通过核验，本次未向AI提供法条，仅整理材料内容与待核对问题。'
        result.update(provider_id=provider.name, model=provider.model, usage=usage.model_dump(), quota=None)
        if isinstance(principal, RegisteredPrincipal):
            result['quota'] = quota.registered_status(principal.user_id).model_dump()
        if call is not None:
            call.succeed()
        return result
    except BaseException as exc:
        if call is not None:
            call.refund()
        measured = getattr(exc, 'usage', None)
        if not usage_recorded and isinstance(measured, UsageInfo):
            record_usage(measured)
        raise


@router.post('/materials/analyze')
async def analyze_materials(payload: MaterialAnalysisRequest, request: Request,
    principal: Principal=Depends(require_write_principal), settings: Settings=Depends(get_active_settings),
    pipeline: ConsultationPipeline=Depends(get_consultation_pipeline), auth: AuthService=Depends(get_auth_service),
    quota: QuotaService=Depends(get_quota_service), attachments=Depends(get_attachment_service)):
    return await _analyze('materials',payload,request,principal,settings,pipeline,auth,quota,attachments)


@router.post('/contracts/analyze')
async def analyze_contracts(payload: MaterialAnalysisRequest, request: Request,
    principal: Principal=Depends(require_write_principal), settings: Settings=Depends(get_active_settings),
    pipeline: ConsultationPipeline=Depends(get_consultation_pipeline), auth: AuthService=Depends(get_auth_service),
    quota: QuotaService=Depends(get_quota_service), attachments=Depends(get_attachment_service)):
    return await _analyze('contracts',payload,request,principal,settings,pipeline,auth,quota,attachments)
