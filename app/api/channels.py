"""Official channel routing, complaint forms, elements-style pleadings,
and opponent objection rebuttal endpoints (zero LLM calls, zero AI quota).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query

from app.auth.dependencies import require_write_principal
from app.auth.principal import Principal
from app.config import Settings
from app.deps import get_active_settings
from app.jurisdiction.rules import JurisdictionRegistry
from app.tools.channels import ChannelRouteRequest, route_official_channels
from app.tools.objections import query_objections
from app.tools.schemas import clean_text

router = APIRouter(prefix="/api/tools", tags=["channels"])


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


@router.post("/channels/route")
def route_channels(
    payload: ChannelRouteRequest,
    principal: Principal = Depends(require_write_principal),
    settings: Settings = Depends(get_active_settings),
):
    del principal
    return route_official_channels(payload, _get_registry(settings))


@router.get("/objections")
def list_objections(
    category: str = Query(default="all", max_length=40),
    q: str = Query(default="", max_length=120),
):
    try:
        cleaned_category = clean_text(category, multiline=False) or "all"
        cleaned_q = clean_text(q, multiline=False)
    except ValueError:
        raise HTTPException(
            422,
            detail={
                "code": "request_validation",
                "message": "请求字段无效",
            },
        ) from None
    return query_objections(category=cleaned_category, q=cleaned_q)
