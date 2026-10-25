"""Authenticated case work records and explicit exports."""
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException

from app.agent.errors import SessionNotFoundError
from app.attachments.service import AttachmentService
from app.auth.dependencies import require_read_principal, require_write_principal
from app.auth.principal import Principal
from app.cases.workbench import WorkbenchService
from app.cases.workbench_schemas import WorkbenchSave, VersionSave
from app.deps import get_attachment_service, get_session_history_service
from app.history.service import SessionHistoryService

router = APIRouter(prefix='/api/sessions', tags=['case workbench'])


def _service(history=Depends(get_session_history_service), attachments=Depends(get_attachment_service)):
    return WorkbenchService(history, attachments)


def _read(service, method, sid, owner, **kwargs):
    try:
        return getattr(service, method)(str(sid), owner, **kwargs)
    except SessionNotFoundError:
        raise HTTPException(404, detail={'code': 'session_not_found', 'message': '未找到可访问的案件'}) from None


@router.get('/{sid}/workbench')
def read_workbench(sid: UUID, principal: Principal=Depends(require_read_principal), service=Depends(_service)):
    return _read(service, 'read', sid, principal.user_id)


@router.put('/{sid}/workbench')
def save_workbench(sid: UUID, payload: WorkbenchSave, principal: Principal=Depends(require_write_principal), service=Depends(_service)):
    return _read(service, 'save', sid, principal.user_id, payload=payload)


@router.post('/{sid}/workbench/versions')
def save_version(sid: UUID, payload: VersionSave, principal: Principal=Depends(require_write_principal), service=Depends(_service)):
    return _read(service, 'save', sid, principal.user_id, payload=payload, version=True)


@router.get('/{sid}/document-seed')
def document_seed(sid: UUID, principal: Principal=Depends(require_read_principal), service=Depends(_service)):
    return _read(service, 'seed', sid, principal.user_id)


@router.get('/{sid}/handoff')
def handoff(sid: UUID, redact: bool=True, principal: Principal=Depends(require_read_principal), service=Depends(_service)):
    return _read(service, 'handoff', sid, principal.user_id, redact=redact)


@router.get('/{sid}/reminders/calendar')
def calendar(sid: UUID, principal: Principal=Depends(require_read_principal), service=Depends(_service)):
    return _read(service, 'calendar', sid, principal.user_id)
