"""Independent tools do not consume model quotas or change consultation state."""
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query

from app.attachments.service import AttachmentService
from app.auth.dependencies import require_write_principal
from app.auth.principal import Principal
from app.config import Settings
from app.deps import get_active_settings, get_attachment_service
from app.tools.contracts import ContractReviewRequest
from app.tools.documents import preview_document
from app.tools.laws import browse_laws
from app.tools.materials import review_sources
from app.tools.schemas import DocumentPreviewRequest, MaterialReviewRequest

router = APIRouter(prefix='/api/tools', tags=['tools'])


@router.get('/laws')
def laws(q: str = Query(default='', max_length=120), law: str | None = Query(default=None, max_length=120),
         offset: int = Query(default=0, ge=0, le=2147483647), limit: int = Query(default=10, ge=1, le=50),
         settings: Settings = Depends(get_active_settings)):
    try:
        return browse_laws(settings.law_library_database_path, query=q.strip(), law=law.strip() if law else None,
                           offset=offset, limit=limit)
    except (OSError, sqlite3.Error):
        raise HTTPException(503, detail={'code': 'law_library_unavailable', 'message': '本地法规库暂不可用，请稍后重试'}) from None


def material_sources(payload, principal, service, *, validate_attachment=None):
    if payload.text:
        sources = [dict(source_id='pasted-text', attachment_id=None, name='粘贴的材料', origin='pasted_text', text=payload.text)]
    else:
        sources = []
        for attachment_id in payload.attachment_ids:
            record = service.get(str(attachment_id), owner_id=principal.user_id)
            if validate_attachment is not None:
                validate_attachment(record)
            if record.status not in ('confirmed', 'bound'):
                raise HTTPException(409, detail={'code': 'material_confirmation_required', 'message': '请先核对并确认材料文字'})
            sources.append(dict(source_id=str(attachment_id), attachment_id=str(attachment_id),
                                name=record.original_name, origin='confirmed_attachment', text=record.confirmed_text or ''))
    return sources


@router.post('/materials/review')
def materials(payload: MaterialReviewRequest, principal: Principal = Depends(require_write_principal),
              service: AttachmentService = Depends(get_attachment_service)):
    return review_sources(material_sources(payload, principal, service))


@router.post('/contracts/review')
def contracts(payload: ContractReviewRequest, principal: Principal = Depends(require_write_principal),
              service: AttachmentService = Depends(get_attachment_service)):
    from app.tools.contracts import review_contract
    return review_contract(
        material_sources(payload, principal, service),
        contract_type=payload.contract_type,
    )


@router.post('/documents/preview')
def documents(payload: DocumentPreviewRequest, principal: Principal = Depends(require_write_principal)):
    return preview_document(payload)
