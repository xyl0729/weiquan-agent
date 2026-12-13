"""Deterministic legal calculator API endpoints (zero LLM calls, zero quota)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from app.auth.dependencies import require_write_principal
from app.auth.principal import Principal
from app.config import Settings
from app.deps import get_active_settings
from app.jurisdiction.rules import JurisdictionRegistry
from app.tools.calculators import (
    ConsumerCalculatorRequest,
    InterestDeadlineCalculatorRequest,
    LaborCalculatorRequest,
    LitigationFeeCalculatorRequest,
    calculate_consumer_compensation,
    calculate_interest_and_deadline,
    calculate_labor_compensation,
    calculate_litigation_fee,
    list_calculator_jurisdictions,
)

router = APIRouter(prefix="/api/tools/calculators", tags=["calculators"])


@lru_cache(maxsize=4)
def _load_jurisdiction_registry(path_str: str) -> JurisdictionRegistry:
    return JurisdictionRegistry.from_path(Path(path_str))


def _get_registry(settings: Settings) -> JurisdictionRegistry:
    try:
        return _load_jurisdiction_registry(
            str(settings.jurisdiction_path.resolve())
        )
    except (OSError, ValueError):
        raise HTTPException(
            503,
            detail={
                "code": "jurisdiction_data_unavailable",
                "message": "地区标准配置暂不可用，请稍后重试",
            },
        ) from None


@router.get("/jurisdictions")
def get_calculator_jurisdictions(
    settings: Settings = Depends(get_active_settings),
):
    return list_calculator_jurisdictions(_get_registry(settings))


@router.post("/labor")
def labor_calculator(
    payload: LaborCalculatorRequest,
    principal: Principal = Depends(require_write_principal),
    settings: Settings = Depends(get_active_settings),
):
    del principal
    return calculate_labor_compensation(payload, _get_registry(settings))


@router.post("/consumer")
def consumer_calculator(
    payload: ConsumerCalculatorRequest,
    principal: Principal = Depends(require_write_principal),
):
    del principal
    return calculate_consumer_compensation(payload)


@router.post("/litigation-fee")
def litigation_fee_calculator(
    payload: LitigationFeeCalculatorRequest,
    principal: Principal = Depends(require_write_principal),
    settings: Settings = Depends(get_active_settings),
):
    del principal
    return calculate_litigation_fee(payload, _get_registry(settings))


@router.post("/interest-deadline")
def interest_deadline_calculator(
    payload: InterestDeadlineCalculatorRequest,
    principal: Principal = Depends(require_write_principal),
):
    del principal
    return calculate_interest_and_deadline(payload)
