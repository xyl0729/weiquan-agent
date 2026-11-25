from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agent.errors import (
    InvalidProviderError,
    ProviderUnavailableError,
)
from app.config import Settings
from app.execution.bounded import BoundedExecutor
from app.providers.base import LLMProvider
from app.providers.deepseek import DeepSeekProvider
from app.providers.fake import FakeProvider
from app.providers.qwen import QwenProvider, QWEN_PLATFORM_MODELS
from app.providers.zhipu import ZhipuProvider

if TYPE_CHECKING:
    from app.health.service import ProviderHealthService
    from app.limits.reservations import QuotaService


class ProviderCatalogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,49}$")
    display_name: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=200)
    available: bool
    unavailable_reason: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
    )
    offline: bool
    is_default: bool

    @model_validator(mode="after")
    def availability_is_consistent(self) -> "ProviderCatalogEntry":
        if self.available and self.unavailable_reason is not None:
            raise ValueError("可用 Provider 不得包含不可用原因")
        if not self.available and self.unavailable_reason is None:
            raise ValueError("不可用 Provider 必须包含公开原因")
        return self


class ProviderCatalog:
    def __init__(self, entries: list[ProviderCatalogEntry]) -> None:
        if not entries:
            raise ValueError("Provider 目录不能为空")
        by_id: dict[str, ProviderCatalogEntry] = {}
        for entry in entries:
            if entry.id in by_id:
                raise ValueError(f"Provider ID 重复: {entry.id}")
            by_id[entry.id] = entry
        defaults = [entry.id for entry in entries if entry.is_default]
        if len(defaults) != 1:
            raise ValueError("Provider 目录必须有且仅有一个默认项")
        self._entries = tuple(entries)
        self._by_id = MappingProxyType(by_id)
        self._default_provider_id = defaults[0]

    @classmethod
    def from_settings(cls, settings: Settings) -> "ProviderCatalog":
        deepseek_available = settings.deepseek_api_key is not None
        deepseek = ProviderCatalogEntry(
            id="deepseek",
            display_name="DeepSeek",
            model=settings.deepseek_model,
            available=deepseek_available,
            unavailable_reason=(
                None
                if deepseek_available
                else "服务端尚未配置 DeepSeek"
            ),
            offline=False,
            is_default=(
                (settings.deployment_mode == "production" and settings.llm_provider not in {"qwen", "qwen_flash", "qwen_glm", "qwen_kimi", "zhipu"})
                or settings.llm_provider == "deepseek"
            ),
        )
        qwen_name = {"qwen3.8-27b": "Qwen3.8-27B", "qwen3.8-max": "Qwen3.8-Max"}.get(settings.qwen_model, settings.qwen_model)
        qwen = ProviderCatalogEntry(id="qwen", display_name=qwen_name, model=settings.qwen_model,
            available=settings.qwen_api_key is not None,
            unavailable_reason=None if settings.qwen_api_key is not None else "服务端尚未配置 Qwen",
            offline=False, is_default=settings.llm_provider == "qwen")
        platform_models = []
        if settings.qwen_api_key is not None or settings.llm_provider in QWEN_PLATFORM_MODELS:
            platform_models = [ProviderCatalogEntry(
                id=provider_id, display_name=f"{model} (千问平台)", model=model,
                available=settings.qwen_api_key is not None,
                unavailable_reason=None if settings.qwen_api_key is not None else "服务端尚未配置千问平台",
                offline=False, is_default=settings.llm_provider == provider_id,
            ) for provider_id, model in QWEN_PLATFORM_MODELS.items()]
        zhipu = []
        if settings.zhipu_api_key is not None or settings.llm_provider == 'zhipu':
            zhipu = [ProviderCatalogEntry(id='zhipu', display_name='智谱 GLM-4.7-Flash',
                model='glm-4.7-flash', available=settings.zhipu_api_key is not None,
                unavailable_reason=None if settings.zhipu_api_key is not None else '服务端尚未配置智谱',
                offline=False, is_default=settings.llm_provider == 'zhipu')]
        if settings.deployment_mode == "production":
            return cls([deepseek, qwen, *platform_models, *zhipu])
        return cls(
            [
                ProviderCatalogEntry(
                    id="fake",
                    display_name="离线演示",
                    model=FakeProvider.model,
                    available=True,
                    offline=True,
                    is_default=settings.llm_provider == "fake",
                ),
                deepseek,
                qwen,
                *platform_models,
                *zhipu,
            ]
        )

    @property
    def entries(self) -> tuple[ProviderCatalogEntry, ...]:
        return self._entries

    @property
    def public_entries(self) -> tuple[ProviderCatalogEntry, ...]:
        return self.entries

    @property
    def default_provider_id(self) -> str:
        return self._default_provider_id

    def get(self, provider_id: str) -> ProviderCatalogEntry | None:
        return self._by_id.get(provider_id)


class ProviderResolver:
    def __init__(
        self,
        catalog: ProviderCatalog,
        providers: Mapping[str, LLMProvider],
    ) -> None:
        self.catalog = catalog
        self._providers = MappingProxyType(dict(providers))
        missing = {
            entry.id
            for entry in catalog.entries
            if entry.available and entry.id not in self._providers
        }
        if missing:
            raise ValueError(
                "可用 Provider 缺少实现: " + ", ".join(sorted(missing))
            )

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
        executor: BoundedExecutor | None = None,
        health_service: ProviderHealthService | None = None,
        platform_quota: QuotaService | None = None,
    ) -> "ProviderResolver":
        catalog = ProviderCatalog.from_settings(settings)
        providers: dict[str, LLMProvider] = {}
        if settings.deployment_mode != "production":
            providers["fake"] = FakeProvider()
        if settings.deepseek_api_key is not None:
            providers["deepseek"] = DeepSeekProvider(
                api_key=settings.deepseek_api_key,
                model=settings.deepseek_model,
                base_url=settings.deepseek_base_url,
                timeout_seconds=settings.llm_timeout_seconds,
                total_timeout_seconds=settings.llm_total_timeout_seconds,
                max_retries=settings.llm_max_retries,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=True,
                health_provider_id="deepseek",
            )
        if settings.qwen_api_key is not None:
            providers["qwen"] = QwenProvider(
                api_key=settings.qwen_api_key,
                model=settings.qwen_model,
                base_url=settings.qwen_base_url,
                timeout_seconds=settings.llm_timeout_seconds,
                total_timeout_seconds=settings.llm_total_timeout_seconds,
                max_retries=settings.llm_max_retries,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=True,
                health_provider_id="qwen",
            )
        if settings.qwen_api_key is not None:
            for provider_id, model in QWEN_PLATFORM_MODELS.items():
                providers[provider_id] = QwenProvider(
                    api_key=settings.qwen_api_key,
                    model=model,
                    base_url=settings.qwen_base_url,
                    timeout_seconds=settings.llm_timeout_seconds,
                    total_timeout_seconds=settings.llm_total_timeout_seconds,
                    max_retries=settings.llm_max_retries,
                    client=client,
                    executor=executor,
                    health_service=health_service,
                    platform_quota=platform_quota,
                    content_review_enabled=True,
                    health_provider_id=provider_id,
                )
        if settings.zhipu_api_key is not None:
            providers['zhipu'] = ZhipuProvider(
                api_key=settings.zhipu_api_key,
                timeout_seconds=settings.llm_timeout_seconds,
                total_timeout_seconds=settings.llm_total_timeout_seconds,
                max_retries=settings.llm_max_retries,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=True,
                health_provider_id="zhipu",
            )
        return cls(catalog, providers)

    def resolve(self, provider_id: str | None = None) -> LLMProvider:
        selected = (
            self.catalog.default_provider_id
            if provider_id is None
            else provider_id.strip()
        )
        entry = self.catalog.get(selected)
        if entry is None:
            raise InvalidProviderError()
        if not entry.available:
            raise ProviderUnavailableError(
                entry.unavailable_reason or "所选模型服务当前不可用"
            )
        provider = self._providers.get(selected)
        if provider is None:
            raise ProviderUnavailableError()
        return provider
