from __future__ import annotations

import httpx

from app.agent.errors import ProviderConfigurationError
from app.config import Settings
from app.execution.bounded import BoundedExecutor
from app.health.service import ProviderHealthService
from app.providers.base import LLMProvider
from app.providers.deepseek import DeepSeekProvider
from app.providers.fake import FakeProvider
from app.providers.qwen import QwenProvider, QWEN_PLATFORM_MODELS
from app.providers.zhipu import ZhipuProvider


def create_provider(
    settings: Settings,
    *,
    client: httpx.AsyncClient | None = None,
    executor: BoundedExecutor | None = None,
    health_service: ProviderHealthService | None = None,
) -> LLMProvider:
    try:
        settings.validate_platform_disclosure()
    except ValueError as exc:
        raise ProviderConfigurationError(str(exc)) from None
    budget_kwargs = {
        "timeout_seconds": settings.llm_timeout_seconds,
        "total_timeout_seconds": settings.llm_total_timeout_seconds,
        "first_content_timeout_seconds": settings.llm_stream_first_content_timeout_seconds,
        "content_idle_timeout_seconds": settings.llm_stream_content_idle_timeout_seconds,
        "review_budget_reserve_seconds": settings.llm_review_budget_reserve_seconds,
        "min_attempt_window_seconds": settings.llm_min_attempt_window_seconds,
    }
    if settings.llm_provider == 'zhipu':
        if settings.zhipu_api_key is None:
            raise ProviderConfigurationError('未配置 ZHIPU_API_KEY')
        return ZhipuProvider(
            api_key=settings.zhipu_api_key,
            **budget_kwargs,
            client=client,
            executor=executor,
            health_service=health_service,
            content_review_enabled=True,
        )
    if settings.llm_provider == "qwen" or settings.llm_provider in QWEN_PLATFORM_MODELS:
        if settings.qwen_api_key is None:
            raise ProviderConfigurationError("未配置 QWEN_API_KEY")
        return QwenProvider(
            api_key=settings.qwen_api_key,
            model=QWEN_PLATFORM_MODELS.get(settings.llm_provider, settings.qwen_model),
            base_url=settings.qwen_base_url,
            **budget_kwargs,
            client=client,
            executor=executor,
            health_service=health_service,
            content_review_enabled=True,
        )
    if settings.deployment_mode == "production":
        if settings.deepseek_api_key is None:
            raise ProviderConfigurationError("未配置 DEEPSEEK_API_KEY")
        return DeepSeekProvider(
            api_key=settings.deepseek_api_key,
            model=settings.deepseek_model,
            base_url=settings.deepseek_base_url,
            **budget_kwargs,
            max_retries=settings.llm_max_retries,
            client=client,
            executor=executor,
            health_service=health_service,
            content_review_enabled=True,
        )
    if settings.llm_provider == "fake":
        return FakeProvider()
    if settings.llm_provider == "deepseek":
        if settings.deepseek_api_key is None:
            raise ProviderConfigurationError("未配置 DEEPSEEK_API_KEY")
        return DeepSeekProvider(
            api_key=settings.deepseek_api_key,
            model=settings.deepseek_model,
            base_url=settings.deepseek_base_url,
            **budget_kwargs,
            max_retries=settings.llm_max_retries,
            client=client,
            executor=executor,
            health_service=health_service,
            content_review_enabled=True,
        )
    raise ProviderConfigurationError("未知 LLM_PROVIDER")
