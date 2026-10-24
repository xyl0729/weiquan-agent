from __future__ import annotations

from uuid import UUID
from typing import Literal
from app.cases.schemas import CaseMetadataPatch, FactReviewRequest
from app.cases.review import CaseReviewService
from app.cases.progress import CaseProgressService
from app.cases.export import CaseExportService
from app.cases.progress_schemas import CaseActionPatch, CaseActionsResponse, CaseExportResponse
from app.cases.letters import LetterDraftService
from app.cases.letter_schemas import LetterSaveRequest,LetterResponse

from fastapi import APIRouter, Depends, Response, status, Query, HTTPException
from app.agent.errors import SessionNotFoundError

from app.api.schemas import (
    SessionDetailResponse,
    SessionListResponse,
    SessionSummaryResponse,
    SessionTurnResponse,
)
from app.auth.dependencies import (
    require_read_principal,
    require_write_principal,
)
from app.auth.principal import Principal
from app.deps import get_session_history_service
from app.history.service import SessionHistoryService


router = APIRouter(prefix="/api/sessions", tags=["consultation history"])


@router.get('/{session_id}/letter',response_model=LetterResponse)
def get_case_letter(session_id:UUID,response:Response,plan_turn_id:UUID|None=None,
    principal:Principal=Depends(require_read_principal),service:SessionHistoryService=Depends(get_session_history_service)):
    response.headers['Cache-Control']='no-store'
    try:
        return LetterDraftService(service).read(str(session_id),owner_id=principal.user_id,plan_turn_id=str(plan_turn_id) if plan_turn_id else None)
    except SessionNotFoundError:
        raise HTTPException(status_code=404,detail={'code':'session_not_found','message':'未找到可访问的文书草稿'}) from None


@router.patch('/{session_id}/letter',response_model=LetterResponse)
def save_case_letter(session_id:UUID,payload:LetterSaveRequest,response:Response,
    principal:Principal=Depends(require_write_principal),service:SessionHistoryService=Depends(get_session_history_service)):
    response.headers['Cache-Control']='no-store'
    try:
        return LetterDraftService(service).save(str(session_id),owner_id=principal.user_id,payload=payload)
    except SessionNotFoundError:
        raise HTTPException(status_code=404,detail={'code':'session_not_found','message':'未找到可访问的文书草稿'}) from None


@router.get('/{session_id}/actions', response_model=CaseActionsResponse)
def get_case_actions(session_id: UUID, response: Response,
    principal: Principal = Depends(require_read_principal),
    service: SessionHistoryService = Depends(get_session_history_service)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        return CaseProgressService(service).read(str(session_id),owner_id=principal.user_id)
    except SessionNotFoundError:
        raise HTTPException(status_code=404,detail={'code':'session_not_found','message':'未找到可访问的咨询记录'}) from None


@router.patch('/{session_id}/actions', response_model=CaseActionsResponse)
def update_case_actions(session_id: UUID, payload: CaseActionPatch, response: Response,
    principal: Principal = Depends(require_write_principal),
    service: SessionHistoryService = Depends(get_session_history_service)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        return CaseProgressService(service).apply(str(session_id),owner_id=principal.user_id,payload=payload)
    except SessionNotFoundError:
        raise HTTPException(status_code=404,detail={'code':'session_not_found','message':'未找到可访问的咨询记录'}) from None


@router.get('/{session_id}/export', response_model=CaseExportResponse)
def export_case_summary(session_id: UUID, response: Response,
    principal: Principal = Depends(require_read_principal),
    service: SessionHistoryService = Depends(get_session_history_service)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        return CaseExportService(service).read(str(session_id),owner_id=principal.user_id)
    except SessionNotFoundError:
        raise HTTPException(status_code=404,detail={'code':'session_not_found','message':'未找到可访问的咨询记录'}) from None


@router.get("", response_model=SessionListResponse)
def list_sessions(
    q: str = Query(default="", max_length=100),
    archived: Literal["active", "archived", "all"] = "active",
    principal: Principal = Depends(require_read_principal),
    service: SessionHistoryService = Depends(get_session_history_service),
) -> SessionListResponse:
    return SessionListResponse(
        sessions=[
            SessionSummaryResponse.model_validate(item)
            for item in service.list_sessions(
                owner_id=principal.user_id, q=q, archived=archived,
            )
        ]
    )


@router.get("/{session_id}", response_model=SessionDetailResponse)
def get_session(
    session_id: UUID,
    principal: Principal = Depends(require_read_principal),
    service: SessionHistoryService = Depends(get_session_history_service),
) -> SessionDetailResponse:
    detail = service.get_session(
        str(session_id),
        owner_id=principal.user_id,
    )
    return SessionDetailResponse(
        session=SessionSummaryResponse.model_validate(detail.session),
        turns=[
            SessionTurnResponse.model_validate(turn)
            for turn in detail.turns
        ],
    )


@router.delete(
    "/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_session(
    session_id: UUID,
    principal: Principal = Depends(require_write_principal),
    service: SessionHistoryService = Depends(get_session_history_service),
) -> Response:
    service.delete_session(
        str(session_id),
        owner_id=principal.user_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/{session_id}", response_model=SessionSummaryResponse)
def update_session_metadata(session_id: UUID, patch: CaseMetadataPatch,
    principal: Principal = Depends(require_write_principal),
    service: SessionHistoryService = Depends(get_session_history_service)):
    try:
        return SessionSummaryResponse.model_validate(service.update_metadata(str(session_id), owner_id=principal.user_id, patch=patch))
    except SessionNotFoundError:
        raise HTTPException(status_code=404, detail={"code": "session_not_found", "message": "未找到可访问的咨询记录"}) from None


@router.get("/{session_id}/facts")
def get_case_facts(session_id: UUID,
    principal: Principal = Depends(require_read_principal),
    service: SessionHistoryService = Depends(get_session_history_service)):
    try:
        return CaseReviewService(service).read(str(session_id), owner_id=principal.user_id)
    except SessionNotFoundError:
        raise HTTPException(status_code=404, detail={"code": "session_not_found", "message": "未找到可访问的咨询记录"}) from None


@router.post("/{session_id}/facts", response_model=SessionDetailResponse)
def review_case_facts(session_id: UUID, payload: FactReviewRequest,
    principal: Principal = Depends(require_write_principal),
    service: SessionHistoryService = Depends(get_session_history_service)):
    try:
        CaseReviewService(service).apply(str(session_id), owner_id=principal.user_id, payload=payload)
    except SessionNotFoundError:
        raise HTTPException(status_code=404, detail={"code": "session_not_found", "message": "未找到可访问的咨询记录"}) from None
    detail = service.get_session(str(session_id), owner_id=principal.user_id)
    return SessionDetailResponse.model_validate({"session": detail.session, "turns": detail.turns})
