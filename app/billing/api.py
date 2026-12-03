"""Authenticated read-only status for the current case's professional pass."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.agent.errors import SessionNotFoundError
from app.auth.dependencies import require_read_principal
from app.auth.principal import Principal
from app.billing.service import CaseEntitlementService
from app.config import Settings
from app.db.contracts import SessionRepository
from app.deps import get_active_settings, get_session_store


router = APIRouter(prefix="/api/sessions", tags=["case entitlements"])


@router.get("/{sid}/entitlement")
def get_case_entitlement(
    sid: UUID,
    principal: Principal = Depends(require_read_principal),
    settings: Settings = Depends(get_active_settings),
    store: SessionRepository = Depends(get_session_store),
) -> dict:
    try:
        status = CaseEntitlementService(store).get_case_entitlement_status(str(sid), principal.user_id)
    except SessionNotFoundError as exc:
        raise HTTPException(404, detail={"code": exc.code, "message": exc.safe_message}) from None
    return {"enforcement_enabled": settings.require_case_entitlement_for_ai_tools, **status}
