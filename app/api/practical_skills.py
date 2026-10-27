"""Explicit task-specific skill analysis with existing account and usage policy."""
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from app.agent.errors import ProviderUnavailableError
from app.agent.models import UsageInfo
from app.agent.pipeline import ConsultationPipeline
from app.api.material_crosscheck import NamedMaterial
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
from app.providers.practical_skills import SkillId, prepare_skill, assemble_skill
from app.tools.schemas import MaterialReviewRequest, clean_text

router = APIRouter(prefix='/api/skills', tags=['skills'])


class SkillAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    skill_id: SkillId
    sources: list[NamedMaterial] = Field(default_factory=list, max_length=3)
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=3)
    focus: str = Field(default='', max_length=500, strict=True)
    opponent_source_index: int | None = Field(default=None, ge=1, le=3, strict=True)
    opponent_attachment_id: UUID | None = None
    provider_id: Literal['fake', 'deepseek', 'qwen'] | None = None
    custom_provider: CustomProviderRequest | None = None
    _focus = field_validator('focus')(clean_text)

    @model_validator(mode='after')
    def validate_selection(self):
        if bool(self.sources) == bool(self.attachment_ids) or not 1 <= len(self.sources or self.attachment_ids) <= 3:
            raise ValueError('请选择1–3份文本或已确认附件，两种来源不能混用')
        if len(self.attachment_ids) != len(set(self.attachment_ids)):
            raise ValueError('不能重复选择附件')
        if self.provider_id is not None and self.custom_provider is not None:
            raise ValueError('平台模型与自有API只能选择一种')
        if self.skill_id != 'reply-analysis':
            if self.opponent_source_index is not None or self.opponent_attachment_id is not None:
                raise ValueError('当前技能无需指定对方回复')
        elif self.sources:
            if self.opponent_attachment_id is not None or self.opponent_source_index is None or self.opponent_source_index > len(self.sources):
                raise ValueError('请指定哪份文字是对方回复')
        elif self.opponent_source_index is not None or self.opponent_attachment_id not in self.attachment_ids:
            raise ValueError('请在所选附件中指定对方回复')
        return self


@router.post('/analyze')
async def analyze_skill(payload: SkillAnalysisRequest, request: Request,
    principal: Principal = Depends(require_write_principal), settings: Settings = Depends(get_active_settings),
    pipeline: ConsultationPipeline = Depends(get_consultation_pipeline), auth: AuthService = Depends(get_auth_service),
    quota: QuotaService = Depends(get_quota_service), attachments=Depends(get_attachment_service)):
    require_new_work_capacity(settings)
    if isinstance(principal, RegisteredPrincipal) and auth.requires_privacy_acceptance(user_id=principal.user_id, context='consultation'):
        raise PrivacyRequiredError()
    custom = resolve_custom_provider(payload.custom_provider, request, settings)
    provider = custom if custom is not None else pipeline.platform_provider(payload.provider_id)
    if provider.name == 'fake' or not callable(getattr(provider, 'analyze_skill', None)):
        raise ProviderUnavailableError('当前模型不支持AI实务技能，请选择在线模型')
    if payload.sources:
        sources = [dict(source_id=f'text-{i}', name=s.name, text=s.text, attachment_id=None,
            origin='pasted_text') for i, s in enumerate(payload.sources, 1)]
        opponent = f'text-{payload.opponent_source_index}' if payload.opponent_source_index is not None else None
    else:
        sources = material_sources(MaterialReviewRequest(attachment_ids=payload.attachment_ids), principal, attachments)
        opponent = str(payload.opponent_attachment_id) if payload.opponent_attachment_id is not None else None
    try:
        packet = prepare_skill(payload.skill_id, sources, focus=payload.focus, opponent_source_id=opponent)
    except ValueError:
        raise HTTPException(422, detail={'code': 'skill_input_invalid', 'message': '请核对材料、关注点和对方回复来源'}) from None
    DailyRateLimiter(pipeline.store, limit=settings.document_generation_attempt_limit_per_day).check_and_increment(f'material-analysis:{principal.user_id}')
    controls = pipeline.regeneration_usage_controls(provider) if custom is None else None
    client_id = request_client_ip(request)
    call = QuotaCallController(quota, kind='registered', subject_id=principal.user_id, logical_call_id=str(uuid4())) if isinstance(principal, RegisteredPrincipal) and custom is None else None
    recorded = False

    def record(usage):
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
        composition = await provider.analyze_skill(packet)
        usage = record(composition.usage); recorded = True
        result = assemble_skill(composition, packet)
        result.update(provider_id=provider.name, model=provider.model, usage=usage.model_dump(),
            quota=quota.registered_status(principal.user_id).model_dump() if isinstance(principal, RegisteredPrincipal) else None)
        if call is not None:
            call.succeed()
        return result
    except BaseException as exc:
        if call is not None:
            call.refund()
        if not recorded and isinstance(getattr(exc, 'usage', None), UsageInfo):
            record(exc.usage)
        raise
