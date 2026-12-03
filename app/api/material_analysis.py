"""Explicit AI material calls with existing privacy, budget and usage policy."""
import asyncio
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field, field_validator, model_validator

from app.agent.errors import DataIntegrityError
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
from app.providers.material_analysis import AnalysisStatute
from app.retrieval.consultation import retrieve_expanded_statutes
from app.tools.ai_materials import prepare_material_analysis, build_analysis_response
from app.tools.schemas import MaterialReviewRequest, clean_text

router = APIRouter(prefix='/api/tools', tags=['tools'])


class MaterialAnalysisRequest(MaterialReviewRequest):
    session_id: UUID | None = None
    focus: str = Field(default='', max_length=500, strict=True)
    provider_id: Literal['fake','deepseek','qwen','qwen_flash','qwen_glm','qwen_kimi','zhipu'] | None = None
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
    resolved = await prepare_ai_tool_provider(
        request=request,
        principal=principal,
        settings=settings,
        pipeline=pipeline,
        auth=auth,
        provider_id=payload.provider_id,
        custom_provider=payload.custom_provider,
        provider_method='analyze_materials',
        session_id=payload.session_id,
        attachment_ids=payload.attachment_ids,
        attachments=attachments,
        unavailable_message='当前模型不支持AI材料审阅，请选择在线模型或使用快速规则提取',
        custom_provider_resolver=resolve_custom_provider,
    )
    sources = resolved.attachment_sources or await asyncio.to_thread(material_sources, payload, principal, attachments)
    # Validate the complete input before accounting an attempted model call.
    packet, local = prepare_material_analysis(sources, task=task, focus=payload.focus)
    query = payload.focus+'\n'+'\n'.join(s['text'] for s in sources)
    law_unavailable = False
    try:
        laws = await asyncio.to_thread(
            retrieve_expanded_statutes,
            settings.law_library_database_path,
            query,
            limit=6,
            require_machine_verification=settings.law_library_db_path is not None,
        )
    except DataIntegrityError:
        # No unverifiable text is supplied to the model; factual review remains usable.
        laws = []
        law_unavailable = True
    packet = packet.model_copy(update={'statutes': [
        AnalysisStatute(**{
            key:getattr(law,key) for key in ('ref','law_name','article_no','content','source_url','effective_date')}) for law in laws]})
    run_result = await execute_ai_tool_call(
        request=request,
        principal=principal,
        settings=settings,
        pipeline=pipeline,
        quota=quota,
        resolved=resolved,
        rate_limit_key=f'material-analysis:{principal.user_id}',
        invoke=lambda provider: provider.analyze_materials(packet),
        assemble=lambda composition: build_analysis_response(local, composition, packet),
    )
    result = run_result.output
    if law_unavailable:
        result['law_notice'] = '法规库暂不可用或未通过核验，本次未向AI提供法条，仅整理材料内容与待核对问题。'
    result.update(
        **case_snapshot_fields(payload.session_id, attachment_ids=payload.attachment_ids,
            source_texts=[payload.text] if payload.text else []),
        provider_id=run_result.provider_id,
        model=run_result.model,
        usage=run_result.usage.model_dump(),
        quota=run_result.quota.model_dump() if run_result.quota is not None else None,
    )
    return result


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
