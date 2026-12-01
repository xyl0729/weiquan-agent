from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.schemas import RuntimeConfigResponse
from app.config import Settings
from app.deps import get_active_settings


router = APIRouter(prefix="/api", tags=["runtime"])


@router.get("/runtime-config", response_model=RuntimeConfigResponse, response_model_exclude_none=True)
def runtime_config(
    include_limits: bool = False,
    settings: Settings = Depends(get_active_settings),
) -> RuntimeConfigResponse:
    identity_mode = (
        "local_full_test"
        if settings.deployment_mode == "local"
        else "account"
    )
    return RuntimeConfigResponse(
        identity_mode=identity_mode,
        anonymous_trial_enabled=settings.is_anonymous_trial_enabled(),
        max_message_length=settings.max_message_length if include_limits else None,
        trial_max_message_length=settings.trial_max_message_length if include_limits else None,
    )
