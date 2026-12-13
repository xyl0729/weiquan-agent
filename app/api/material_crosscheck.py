"""Explicit multi-material comparison using existing privacy and model budgets."""
import asyncio
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.agent.pipeline import ConsultationPipeline
from app.api._ai_tool_runner import case_snapshot_fields, execute_ai_tool_call, prepare_ai_tool_provider
from app.api.providers import resolve_custom_provider
from app.api.schemas import CustomProviderRequest
from app.api.tools import material_sources
from app.auth.dependencies import get_auth_service, require_write_principal
from app.auth.principal import Principal
from app.auth.service import AuthService
from app.config import Settings
from app.deps import get_active_settings, get_attachment_service, get_consultation_pipeline, get_quota_service
from app.limits.reservations import QuotaService
from app.providers.material_crosscheck import prepare_crosscheck, assemble_crosscheck
from app.tools.schemas import MaterialReviewRequest, clean_text

router = APIRouter(prefix='/api/tools/materials', tags=['skills'])


class NamedMaterial(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=120, strict=True)
    text: str = Field(min_length=1, max_length=12000, strict=True)

    @field_validator('name', 'text')
    @classmethod
    def safe_strings(cls, value, info):
        value = clean_text(value, multiline=info.field_name == 'text')
        if not value:
            raise ValueError('empty material')
        return value


class CrossCheckRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    session_id: UUID | None = None
    sources: list[NamedMaterial] = Field(default_factory=list, max_length=3)
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=3)
    focus: str = Field(default='', max_length=500, strict=True)
    provider_id: Literal['fake', 'deepseek', 'qwen', 'qwen_flash', 'qwen_glm', 'qwen_kimi', 'zhipu'] | None = None
    custom_provider: CustomProviderRequest | None = None

    @field_validator('focus')
    @classmethod
    def safe_focus(cls, value):
        return clean_text(value)

    @model_validator(mode='after')
    def sources_are_exclusive(self):
        if bool(self.sources) == bool(self.attachment_ids) or not 2 <= len(self.sources or self.attachment_ids) <= 3:
            raise ValueError('请选择2–3份文本或2–3份已确认材料，不能混用')
        if len(self.attachment_ids) != len(set(self.attachment_ids)):
            raise ValueError('不能重复选择材料')
        if self.provider_id is not None and self.custom_provider is not None:
            raise ValueError('平台模型与自有API只能选择一种')
        return self


@router.post('/crosscheck')
async def crosscheck(payload: CrossCheckRequest, request: Request,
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
        provider_method='crosscheck_materials',
        session_id=payload.session_id,
        attachment_ids=payload.attachment_ids,
        attachments=attachments,
        unavailable_message='当前模型不支持AI交叉核对，请选择在线模型',
        custom_provider_resolver=resolve_custom_provider,
    )
    if payload.sources:
        sources = [dict(source_id=f'text-{i}', name=s.name, text=s.text, attachment_id=None,
            origin='pasted_text') for i, s in enumerate(payload.sources, 1)]
    else:
        sources = resolved.attachment_sources or await asyncio.to_thread(
            material_sources,
            MaterialReviewRequest(attachment_ids=payload.attachment_ids),
            principal,
            attachments,
        )
    packet = prepare_crosscheck(sources, focus=payload.focus)
    run_result = await execute_ai_tool_call(
        request=request,
        principal=principal,
        settings=settings,
        pipeline=pipeline,
        quota=quota,
        resolved=resolved,
        rate_limit_key=f'material-analysis:{principal.user_id}',
        invoke=lambda provider: provider.crosscheck_materials(packet),
        assemble=lambda composition: assemble_crosscheck(composition, packet),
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
