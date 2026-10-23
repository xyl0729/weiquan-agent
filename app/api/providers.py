from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.schemas import ProviderListResponse, ProviderResponse
from app.config import Settings
from app.deps import get_active_settings
from app.providers.catalog import ProviderCatalog
from app.api.schemas import CustomProviderRequest, CustomProviderTestResponse
from app.auth.dependencies import get_auth_service, require_write_principal
from app.auth.errors import PrivacyRequiredError
from app.auth.principal import Principal, RegisteredPrincipal
from app.auth.service import AuthService
from app.agent.errors import RequestInputError
from app.deps import initialize_execution_dependencies
from app.health.system import require_new_work_capacity
from app.providers.custom import build_custom_provider, validate_custom_base_url


router = APIRouter(prefix="/api/providers", tags=["providers"])


def resolve_custom_provider(profile, request: Request, settings: Settings):
    if profile is None:
        return None
    if not settings.custom_llm_enabled:
        raise RequestInputError("当前服务未开放自有API")
    validate_custom_base_url(profile.base_url, settings)
    _, executor, _ = initialize_execution_dependencies(request.app)
    return build_custom_provider(profile, settings, executor=executor)


@router.get("/custom/config")
def custom_config(settings: Settings = Depends(get_active_settings)):
    return {
        "enabled": settings.custom_llm_enabled, "allowed_hosts": list(settings.custom_llm_hosts),
        "default_model": "deepseek-flash", "default_base_url": "https://api.deepseek.com",
        "protocol": "chat_completions",
        "presets": [
            {"id": "deepseek", "display_name": "DeepSeek", "base_url": "https://api.deepseek.com", "model": "deepseek-flash", "reasoning_enabled": False},
            {"id": "qianwen", "display_name": "千问 Qwen3.8-27B", "base_url": "https://maas.qianwenaiapi.com/compatible-mode/v1", "model": "qwen3.8-27b", "reasoning_enabled": False},
        ],
    }


@router.post("/custom/test", response_model=CustomProviderTestResponse)
async def test_custom_connection(
    profile: CustomProviderRequest, request: Request,
    principal: Principal = Depends(require_write_principal),
    settings: Settings = Depends(get_active_settings),
    auth: AuthService = Depends(get_auth_service),
):
    require_new_work_capacity(settings)
    if isinstance(principal, RegisteredPrincipal) and auth.requires_privacy_acceptance(user_id=principal.user_id, context="consultation"):
        raise PrivacyRequiredError()
    provider = resolve_custom_provider(profile, request, settings)
    await provider.test_connection()
    return CustomProviderTestResponse(connected=True, model=provider.model)


@router.get("", response_model=ProviderListResponse)
def list_providers(
    settings: Settings = Depends(get_active_settings),
) -> ProviderListResponse:
    catalog = ProviderCatalog.from_settings(settings)
    return ProviderListResponse(
        providers=[
            ProviderResponse.model_validate(
                entry.model_dump(mode="json")
            )
            for entry in catalog.public_entries
        ]
    )
