"""Explicit AI drafting, with the same write/privacy/quota policy as consultation."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from app.agent.models import UsageInfo
from app.agent.pipeline import ConsultationPipeline
from app.api._ai_tool_runner import case_snapshot_fields, execute_ai_tool_call, prepare_ai_tool_provider
from app.api.providers import resolve_custom_provider
from app.attachments.service import AttachmentService
from app.auth.dependencies import get_auth_service, require_write_principal
from app.auth.principal import Principal
from app.auth.service import AuthService
from app.config import Settings
from app.deps import get_active_settings, get_attachment_service, get_consultation_pipeline, get_quota_service
from app.limits.quota import RegisteredQuotaStatus
from app.limits.reservations import QuotaService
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
    session_id: str | None = None
    material_snapshot_fingerprint: str | None = None


@router.post('/generate', response_model=DocumentGenerationResponse)
async def generate_document(
    payload: DocumentGenerationRequest,
    request: Request,
    principal: Principal = Depends(require_write_principal),
    settings: Settings = Depends(get_active_settings),
    pipeline: ConsultationPipeline = Depends(get_consultation_pipeline),
    auth: AuthService = Depends(get_auth_service),
    quota: QuotaService = Depends(get_quota_service),
    attachments: AttachmentService = Depends(get_attachment_service),
):
    def _validate_request() -> None:
        if payload.needs_user_request():
            raise HTTPException(
                422,
                detail={
                    'code': 'document_request_required',
                    'message': '请补充你希望对方或接收单位处理什么，也可以直接在事情经过中说明自己的诉求。',
                },
            )

    resolved = await prepare_ai_tool_provider(
        request=request,
        principal=principal,
        settings=settings,
        pipeline=pipeline,
        auth=auth,
        provider_id=payload.provider_id,
        custom_provider=payload.custom_provider,
        provider_method='generate_document',
        session_id=payload.session_id,
        # Drafting takes explicit facts and requests. Attachment IDs describe their case provenance.
        attachment_ids=payload.attachment_ids,
        attachments=attachments,
        unavailable_message='当前模型不支持AI文书生成，请使用免费模板或选择在线模型',
        before_provider=_validate_request,
        custom_provider_resolver=resolve_custom_provider,
    )
    run_result = await execute_ai_tool_call(
        request=request,
        principal=principal,
        settings=settings,
        pipeline=pipeline,
        quota=quota,
        resolved=resolved,
        rate_limit_key=f'document-generation:{principal.user_id}',
        invoke=lambda provider: provider.generate_document(payload.packet()),
        assemble=lambda composition: assemble_document(payload, composition),
    )
    return DocumentGenerationResponse(
        **run_result.output,
        **case_snapshot_fields(payload.session_id, attachment_ids=payload.attachment_ids,
            source_texts=[payload.facts, payload.request]),
        provider_id=run_result.provider_id,
        model=run_result.model,
        usage=run_result.usage,
        quota=run_result.quota,
    )
