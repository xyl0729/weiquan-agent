"""Explicit task-specific skill analysis with existing account and usage policy."""
import asyncio
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.agent.pipeline import ConsultationPipeline
from app.api._ai_tool_runner import case_snapshot_fields, execute_ai_tool_call, prepare_ai_tool_provider
from app.api.material_crosscheck import NamedMaterial
from app.api.providers import resolve_custom_provider
from app.api.schemas import CustomProviderRequest
from app.api.tools import material_sources
from app.auth.dependencies import get_auth_service, require_write_principal
from app.auth.principal import Principal
from app.auth.service import AuthService
from app.config import Settings
from app.deps import get_active_settings, get_attachment_service, get_consultation_pipeline, get_quota_service
from app.limits.reservations import QuotaService
from app.providers.practical_skills import SkillId, prepare_skill, assemble_skill
from app.tools.schemas import MaterialReviewRequest, clean_text

router = APIRouter(tags=['skills'])


class SkillAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    session_id: UUID | None = None
    skill_id: SkillId
    sources: list[NamedMaterial] = Field(default_factory=list, max_length=3)
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=3)
    focus: str = Field(default='', max_length=500, strict=True)
    opponent_source_index: int | None = Field(default=None, ge=1, le=3, strict=True)
    opponent_attachment_id: UUID | None = None
    provider_id: Literal['fake', 'deepseek', 'qwen', 'qwen_flash', 'qwen_glm', 'qwen_kimi', 'zhipu'] | None = None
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


@router.post('/api/tools/skills/analyze')
@router.post('/api/skills/analyze')
async def analyze_skill(payload: SkillAnalysisRequest, request: Request,
    principal: Principal = Depends(require_write_principal), settings: Settings = Depends(get_active_settings),
    pipeline: ConsultationPipeline = Depends(get_consultation_pipeline), auth: AuthService = Depends(get_auth_service),
    quota: QuotaService = Depends(get_quota_service), attachments=Depends(get_attachment_service)):
    resolved = await prepare_ai_tool_provider(
        request=request,
        principal=principal,
        settings=settings,
        pipeline=pipeline,
        auth=auth,
        provider_id=payload.provider_id,
        custom_provider=payload.custom_provider,
        provider_method='analyze_skill',
        session_id=payload.session_id,
        attachment_ids=payload.attachment_ids,
        attachments=attachments,
        unavailable_message='当前模型不支持AI实务技能，请选择在线模型',
        custom_provider_resolver=resolve_custom_provider,
    )
    if payload.sources:
        sources = [dict(source_id=f'text-{i}', name=s.name, text=s.text, attachment_id=None,
            origin='pasted_text') for i, s in enumerate(payload.sources, 1)]
        opponent = f'text-{payload.opponent_source_index}' if payload.opponent_source_index is not None else None
    else:
        sources = resolved.attachment_sources or await asyncio.to_thread(
            material_sources,
            MaterialReviewRequest(attachment_ids=payload.attachment_ids),
            principal,
            attachments,
        )
        opponent = str(payload.opponent_attachment_id) if payload.opponent_attachment_id is not None else None
    try:
        packet = prepare_skill(payload.skill_id, sources, focus=payload.focus, opponent_source_id=opponent)
    except ValueError:
        raise HTTPException(422, detail={'code': 'skill_input_invalid', 'message': '请核对材料、关注点和对方回复来源'}) from None
    run_result = await execute_ai_tool_call(
        request=request,
        principal=principal,
        settings=settings,
        pipeline=pipeline,
        quota=quota,
        resolved=resolved,
        rate_limit_key=f'material-analysis:{principal.user_id}',
        invoke=lambda provider: provider.analyze_skill(packet),
        assemble=lambda composition: assemble_skill(composition, packet),
    )
    result = run_result.output
    result.update(
        **case_snapshot_fields(payload.session_id, attachment_ids=payload.attachment_ids,
            source_texts=[source.text for source in payload.sources]),
        provider_id=run_result.provider_id,
        model=run_result.model,
        usage=run_result.usage.model_dump(),
        quota=run_result.quota.model_dump() if run_result.quota is not None else None,
    )
    return result
