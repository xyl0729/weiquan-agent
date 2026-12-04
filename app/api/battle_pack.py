"""Authenticated per-case battle pack & official platform filing checklist endpoints.

Read-only, zero LLM calls, zero AI quota consumption, drain-compatible.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request

from app.agent.errors import SessionNotFoundError
from app.api._ai_tool_runner import require_case_access
from app.auth.dependencies import require_read_principal
from app.auth.principal import Principal
from app.cases.battle_pack import (
    BattlePackRequest,
    BattlePackResponse,
    BattlePackScenarioInput,
    BattlePackService,
)
from app.config import Settings
from app.deps import get_active_settings, get_session_history_service, get_session_store
from app.history.service import SessionHistoryService
from app.jurisdiction.rules import JurisdictionRegistry


router = APIRouter(prefix="/api/sessions", tags=["battle pack"])


@lru_cache(maxsize=4)
def _load_jurisdiction_registry(path_str: str) -> JurisdictionRegistry:
    return JurisdictionRegistry.from_path(Path(path_str))


def _optional_jurisdiction_registry(settings: Settings) -> JurisdictionRegistry | None:
    try:
        return _load_jurisdiction_registry(str(settings.jurisdiction_path.resolve()))
    except (OSError, ValueError):
        return None


def _service(
    history: SessionHistoryService = Depends(get_session_history_service),
    settings: Settings = Depends(get_active_settings),
) -> BattlePackService:
    return BattlePackService(
        history,
        jurisdiction_registry=_optional_jurisdiction_registry(settings),
        statute_paths=(settings.law_library_database_path, settings.statute_database_path),
    )


def _battle_pack_principal(
    sid: UUID,
    request: Request,
    principal: Principal = Depends(require_read_principal),
    settings: Settings = Depends(get_active_settings),
) -> Principal:
    if settings.require_case_entitlement_for_ai_tools:
        require_case_access(get_session_store(request), sid, principal.user_id, require_entitlement=True)
    return principal


def _assemble(
    service: BattlePackService,
    *,
    sid: UUID,
    owner_id: str,
    scenario: BattlePackScenarioInput,
    redact: bool,
) -> BattlePackResponse:
    try:
        return service.build(
            str(sid),
            owner_id=owner_id,
            scenario=scenario,
            redact=redact,
        )
    except SessionNotFoundError:
        raise HTTPException(
            404,
            detail={"code": "session_not_found", "message": "未找到可访问的案件"},
        ) from None


@router.get("/{sid}/battle-pack", response_model=BattlePackResponse)
def get_battle_pack(
    sid: UUID,
    scenario: BattlePackScenarioInput = Query(default="auto"),
    redact: bool = Query(default=True),
    principal: Principal = Depends(_battle_pack_principal),
    service: BattlePackService = Depends(_service),
) -> BattlePackResponse:
    return _assemble(
        service,
        sid=sid,
        owner_id=principal.user_id,
        scenario=scenario,
        redact=redact,
    )


@router.post("/{sid}/battle-pack", response_model=BattlePackResponse)
def post_battle_pack(
    sid: UUID,
    payload: BattlePackRequest | None = Body(default=None),
    principal: Principal = Depends(_battle_pack_principal),
    service: BattlePackService = Depends(_service),
) -> BattlePackResponse:
    effective = payload or BattlePackRequest()
    return _assemble(
        service,
        sid=sid,
        owner_id=principal.user_id,
        scenario=effective.scenario,
        redact=effective.redact,
    )
