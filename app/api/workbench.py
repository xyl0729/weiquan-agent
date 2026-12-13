"""Authenticated case work records and explicit exports."""
from uuid import UUID
from datetime import date
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.agent.errors import SessionNotFoundError
from app.attachments.service import AttachmentService
from app.auth.dependencies import require_read_principal, require_write_principal
from app.auth.principal import Principal
from app.cases.workbench import WorkbenchService
from app.cases.workbench_schemas import WorkbenchSave, VersionSave
from app.deps import get_attachment_service, get_session_history_service
from app.history.service import SessionHistoryService

router = APIRouter(prefix='/api/sessions', tags=['case workbench'])


@router.get('/workbench/overview')
def case_overview(today: str = Query(pattern=r'^\d{4}-\d{2}-\d{2}$'),
                  scope: Literal['active', 'archived', 'all'] = 'active',
                  filter: Literal['all', 'overdue', 'today', 'upcoming', 'missing_evidence'] = 'all',
                  q: str = Query(default='', max_length=100),
                  offset: int = Query(default=0, ge=0), limit: int = Query(default=20, ge=1, le=50),
                  principal: Principal = Depends(require_read_principal),
                  history: SessionHistoryService = Depends(get_session_history_service)):
    from app.cases.overview import CaseOverviewService
    try:
        day = date.fromisoformat(today)
        if not 1900 <= day.year <= 9998:
            raise ValueError('date range')
    except ValueError:
        raise HTTPException(422, detail={'code': 'invalid_date', 'message': '请填写有效的本地日期'}) from None
    return CaseOverviewService(history).read(principal.user_id, today=day, scope=scope,
        filter=filter, q=q, offset=offset, limit=limit)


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


@router.get('/{sid}/workbench/tables.zip')
def workbench_tables(sid: UUID, expected_latest_turn_id: UUID,
                     expected_revision: int = Query(ge=0), redact: bool = True,
                     principal: Principal = Depends(require_read_principal), service=Depends(_service)):
    content = _read(service, 'table_archive', sid, principal.user_id,
                    expected_latest_turn_id=expected_latest_turn_id, expected_revision=expected_revision, redact=redact)
    return Response(content, media_type='application/zip', headers={
        'Content-Disposition': f'attachment; filename="weiquan-tables-{sid}.zip"', 'Cache-Control': 'no-store'})


@router.get('/{sid}/handoff')
def handoff(sid: UUID, redact: bool=True, principal: Principal=Depends(require_read_principal), service=Depends(_service)):
    return _read(service, 'handoff', sid, principal.user_id, redact=redact)


@router.get('/{sid}/reminders/calendar')
def calendar(sid: UUID, principal: Principal=Depends(require_read_principal), service=Depends(_service)):
    return _read(service, 'calendar', sid, principal.user_id)
