from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agent.errors import (
    InvalidProviderError,
    ProviderConfigurationError,
    ProviderUnavailableError,
)
from app.config import (
    KADO_FREE_TRIAL_PROVIDER,
    OPENROUTER_FREE_TRIAL_PROVIDER,
    SILICONFLOW_FREE_TRIAL_PROVIDER,
    TRIAL_DISCLOSED_HOSTS,
    TRIAL_DISCLOSED_LOW_COST_PROVIDERS,
    TRIAL_LOCKED_DEEPSEEK_BASE_URL,
    TRIAL_LOCKED_DEEPSEEK_MODEL,
    TRIAL_LOCKED_MODELS,
    TRIAL_LOCKED_QWEN_BASE_URL,
    TRIAL_LOCKED_QWEN_MODEL,
    Settings,
    platform_supplier,
    PRODUCTION_DISCLOSED_PROVIDERS,
)
from app.execution.bounded import BoundedExecutor
from app.providers.base import LLMProvider
from app.providers.custom import KadoFreeTrialProvider, OpenRouterFreeTrialProvider, SiliconFlowFreeTrialProvider
from app.providers.deepseek import DeepSeekProvider
from app.providers.failover import FailoverProvider
from app.providers.fake import FakeProvider
from app.providers.qwen import QwenProvider, QWEN_PLATFORM_MODELS
from app.providers.zhipu import ZhipuProvider

if TYPE_CHECKING:
    from app.health.service import ProviderHealthService
    from app.limits.reservations import QuotaService


_PINNED_TRIAL_PROVIDERS = {
    OPENROUTER_FREE_TRIAL_PROVIDER: OpenRouterFreeTrialProvider,
    SILICONFLOW_FREE_TRIAL_PROVIDER: SiliconFlowFreeTrialProvider,
    KADO_FREE_TRIAL_PROVIDER: KadoFreeTrialProvider,
}


def is_compliant_trial_provider(provider: LLMProvider) -> bool:
    """Verify real LLM providers used in anonymous trials stay on disclosed low-cost non-thinking models."""
    if isinstance(provider, tuple(_PINNED_TRIAL_PROVIDERS.values())):
        return (provider.model == provider.free_model
                and provider._endpoint == provider.base_url + "/chat/completions"
                and provider.content_review_enabled and provider.reviewer_provider is None
                and provider.is_free_review_route)
    if not isinstance(provider, DeepSeekProvider):
        return True
    if (
        provider.name not in {"deepseek", "qwen"}
        or provider.model not in TRIAL_LOCKED_MODELS.values()
        or urlsplit(provider._endpoint).hostname not in TRIAL_DISCLOSED_HOSTS
        or not provider.content_review_enabled
    ):
        return False
    reviewer = provider.reviewer_provider
    if reviewer is not None:
        if (
            reviewer.name not in {"deepseek", "qwen"}
            or reviewer.model not in TRIAL_LOCKED_MODELS.values()
            or urlsplit(reviewer._endpoint).hostname not in TRIAL_DISCLOSED_HOSTS
        ):
            return False
    return True


def is_disclosed_platform_provider(provider: LLMProvider) -> bool:
    if isinstance(provider, FailoverProvider):
        return all(
            platform_supplier(provider_id) in PRODUCTION_DISCLOSED_PROVIDERS
            and is_disclosed_platform_provider(candidate)
            for provider_id, candidate in provider.provider_chain
        )
    if provider.name not in PRODUCTION_DISCLOSED_PROVIDERS:
        return False
    if isinstance(provider, DeepSeekProvider):
        expected = {
            "deepseek": TRIAL_LOCKED_DEEPSEEK_BASE_URL,
            "qwen": TRIAL_LOCKED_QWEN_BASE_URL,
        }[provider.name]
        endpoint = urlsplit(provider._endpoint)
        if endpoint.scheme != "https" or endpoint.netloc != urlsplit(expected).netloc:
            return False
        reviewer = provider.reviewer_provider
        return reviewer is None or is_disclosed_platform_provider(reviewer)
    return True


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
        try:
            settings.validate_platform_disclosure()
        except ValueError as exc:
            raise ProviderConfigurationError(str(exc)) from None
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
            return cls([entry for entry in [deepseek, qwen, *platform_models]
                        if settings.platform_provider_allowed(entry.id)])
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
        *,
        fallback_provider_ids: Sequence[str] = (),
        health_service: ProviderHealthService | None = None,
        circuit_half_open_seconds: int = 60,
        trial_providers: Mapping[str, LLMProvider] | None = None,
    ) -> None:
        self.catalog = catalog
        self._providers = MappingProxyType(dict(providers))
        if trial_providers is not None:
            filtered_trial: dict[str, LLMProvider] = {}
            for provider_id, provider in trial_providers.items():
                if (
                    provider_id == "fake"
                    or (
                        provider_id in TRIAL_DISCLOSED_LOW_COST_PROVIDERS
                        and is_compliant_trial_provider(provider)
                        and (provider_id not in _PINNED_TRIAL_PROVIDERS
                             or isinstance(provider, _PINNED_TRIAL_PROVIDERS[provider_id]))
                    )
                ):
                    filtered_trial[provider_id] = provider
            self._trial_providers = MappingProxyType(filtered_trial)
        else:
            fallback_trial: dict[str, LLMProvider] = {}
            for provider_id, provider in self._providers.items():
                if provider_id == "fake":
                    fallback_trial[provider_id] = provider
                elif (
                    provider_id in TRIAL_DISCLOSED_LOW_COST_PROVIDERS
                    and is_compliant_trial_provider(provider)
                ):
                    fallback_trial[provider_id] = provider
            self._trial_providers = MappingProxyType(fallback_trial)
        self._fallback_provider_ids = tuple(
            dict.fromkeys(
                item.strip()
                for item in fallback_provider_ids
                if item and item.strip()
            )
        )
        self._health_service = health_service
        self._circuit_half_open_seconds = int(circuit_half_open_seconds)
        self._failover_cache: dict[str, FailoverProvider] = {}
        self._trial_failover_cache: dict[str, FailoverProvider] = {}
        missing = {
            entry.id
            for entry in catalog.entries
            if entry.available and entry.id not in self._providers
        }
        if missing:
            raise ValueError(
                "可用 Provider 缺少实现: " + ", ".join(sorted(missing))
            )

    @staticmethod
    def _build_platform_provider(
        provider_id: str,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None,
        executor: BoundedExecutor | None,
        health_service: ProviderHealthService | None,
        platform_quota: QuotaService | None,
        content_review_enabled: bool,
        reviewer_provider: DeepSeekProvider | None = None,
    ) -> DeepSeekProvider | None:
        if not settings.platform_provider_allowed(provider_id):
            return None
        if provider_id == "deepseek":
            if settings.deepseek_api_key is None:
                return None
            return DeepSeekProvider(
                api_key=settings.deepseek_api_key,
                model=settings.deepseek_model,
                base_url=settings.deepseek_base_url,
                timeout_seconds=settings.llm_timeout_seconds,
                total_timeout_seconds=settings.llm_total_timeout_seconds,
                first_content_timeout_seconds=settings.llm_stream_first_content_timeout_seconds,
                content_idle_timeout_seconds=settings.llm_stream_content_idle_timeout_seconds,
                review_budget_reserve_seconds=settings.llm_review_budget_reserve_seconds,
                min_attempt_window_seconds=settings.llm_min_attempt_window_seconds,
                max_retries=settings.llm_max_retries,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=content_review_enabled,
                health_provider_id="deepseek",
                reviewer_provider=reviewer_provider,
            )
        if provider_id == "qwen":
            if settings.qwen_api_key is None:
                return None
            return QwenProvider(
                api_key=settings.qwen_api_key,
                model=settings.qwen_model,
                base_url=settings.qwen_base_url,
                timeout_seconds=settings.llm_timeout_seconds,
                total_timeout_seconds=settings.llm_total_timeout_seconds,
                first_content_timeout_seconds=settings.llm_stream_first_content_timeout_seconds,
                content_idle_timeout_seconds=settings.llm_stream_content_idle_timeout_seconds,
                review_budget_reserve_seconds=settings.llm_review_budget_reserve_seconds,
                min_attempt_window_seconds=settings.llm_min_attempt_window_seconds,
                max_retries=settings.llm_max_retries,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=content_review_enabled,
                health_provider_id="qwen",
                reviewer_provider=reviewer_provider,
            )
        if provider_id in QWEN_PLATFORM_MODELS:
            if settings.qwen_api_key is None:
                return None
            return QwenProvider(
                api_key=settings.qwen_api_key,
                model=QWEN_PLATFORM_MODELS[provider_id],
                base_url=settings.qwen_base_url,
                timeout_seconds=settings.llm_timeout_seconds,
                total_timeout_seconds=settings.llm_total_timeout_seconds,
                first_content_timeout_seconds=settings.llm_stream_first_content_timeout_seconds,
                content_idle_timeout_seconds=settings.llm_stream_content_idle_timeout_seconds,
                review_budget_reserve_seconds=settings.llm_review_budget_reserve_seconds,
                min_attempt_window_seconds=settings.llm_min_attempt_window_seconds,
                max_retries=settings.llm_max_retries,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=content_review_enabled,
                health_provider_id=provider_id,
                reviewer_provider=reviewer_provider,
            )
        if provider_id == "zhipu":
            if settings.zhipu_api_key is None:
                return None
            return ZhipuProvider(
                api_key=settings.zhipu_api_key,
                timeout_seconds=settings.llm_timeout_seconds,
                total_timeout_seconds=settings.llm_total_timeout_seconds,
                first_content_timeout_seconds=settings.llm_stream_first_content_timeout_seconds,
                content_idle_timeout_seconds=settings.llm_stream_content_idle_timeout_seconds,
                review_budget_reserve_seconds=settings.llm_review_budget_reserve_seconds,
                min_attempt_window_seconds=settings.llm_min_attempt_window_seconds,
                max_retries=settings.llm_max_retries,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=content_review_enabled,
                health_provider_id="zhipu",
                reviewer_provider=reviewer_provider,
            )
        return None

    @staticmethod
    def _build_trial_provider(
        provider_id: str,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None,
        executor: BoundedExecutor | None,
        health_service: ProviderHealthService | None,
        platform_quota: QuotaService | None,
        content_review_enabled: bool,
        reviewer_provider: DeepSeekProvider | None = None,
    ) -> DeepSeekProvider | None:
        """Build an isolated disclosed low-cost non-thinking provider for anonymous trials.

        Never inherits account-level free-form model/endpoint overrides or undisclosed reviewers.
        """
        if provider_id == "deepseek":
            if settings.deepseek_api_key is None:
                return None
            return DeepSeekProvider(
                api_key=settings.deepseek_api_key,
                model=TRIAL_LOCKED_DEEPSEEK_MODEL,
                base_url=TRIAL_LOCKED_DEEPSEEK_BASE_URL,
                timeout_seconds=settings.llm_timeout_seconds,
                total_timeout_seconds=settings.llm_total_timeout_seconds,
                first_content_timeout_seconds=settings.llm_stream_first_content_timeout_seconds,
                content_idle_timeout_seconds=settings.llm_stream_content_idle_timeout_seconds,
                review_budget_reserve_seconds=settings.llm_review_budget_reserve_seconds,
                min_attempt_window_seconds=settings.llm_min_attempt_window_seconds,
                max_retries=settings.llm_max_retries,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=content_review_enabled,
                health_provider_id="deepseek",
                reviewer_provider=reviewer_provider,
            )
        if provider_id in {"qwen_flash", "qwen"}:
            if settings.qwen_api_key is None:
                return None
            return QwenProvider(
                api_key=settings.qwen_api_key,
                model=TRIAL_LOCKED_QWEN_MODEL,
                base_url=TRIAL_LOCKED_QWEN_BASE_URL,
                timeout_seconds=settings.llm_timeout_seconds,
                total_timeout_seconds=settings.llm_total_timeout_seconds,
                first_content_timeout_seconds=settings.llm_stream_first_content_timeout_seconds,
                content_idle_timeout_seconds=settings.llm_stream_content_idle_timeout_seconds,
                review_budget_reserve_seconds=settings.llm_review_budget_reserve_seconds,
                min_attempt_window_seconds=settings.llm_min_attempt_window_seconds,
                max_retries=settings.llm_max_retries,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=content_review_enabled,
                health_provider_id="qwen_flash",
                reviewer_provider=reviewer_provider,
            )
        return None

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
        if executor is None:
            executor = BoundedExecutor(
                name="deepseek",
                max_concurrency=settings.deepseek_max_concurrency,
                max_waiting=settings.deepseek_max_waiting,
                wait_timeout_seconds=settings.deepseek_queue_timeout_seconds,
            )
        independent_reviewer: DeepSeekProvider | None = None
        review_provider_id = settings.content_review_provider
        if review_provider_id is not None:
            # A review can hit the same upstream as a user-selected platform model.
            independent_reviewer = cls._build_platform_provider(
                review_provider_id,
                settings,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=False,
                reviewer_provider=None,
            )

        providers: dict[str, LLMProvider] = {}
        if settings.deployment_mode != "production":
            providers["fake"] = FakeProvider()

        platform_ids = (
            "deepseek",
            "qwen",
            *QWEN_PLATFORM_MODELS.keys(),
            "zhipu",
        )
        for provider_id in platform_ids:
            assigned_reviewer = (
                independent_reviewer
                if (
                    independent_reviewer is not None
                    and provider_id != review_provider_id
                )
                else None
            )
            built = cls._build_platform_provider(
                provider_id,
                settings,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=True,
                reviewer_provider=assigned_reviewer,
            )
            if built is not None:
                providers[provider_id] = built

        trial_reviewers: dict[str, DeepSeekProvider] = {}
        if settings.deployment_mode != "production":
            trial_reviewer_ids = ("deepseek", "qwen_flash")
            trial_generation_ids = (*trial_reviewer_ids, "qwen")
        else:
            trial_reviewer_ids = ("deepseek",) if settings.production_trial_provider_allowed("deepseek") else ()
            trial_generation_ids = trial_reviewer_ids
        for reviewer_id in trial_reviewer_ids:
            built_reviewer = cls._build_trial_provider(
                reviewer_id,
                settings,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=False,
                reviewer_provider=None,
            )
            if built_reviewer is not None:
                trial_reviewers[reviewer_id] = built_reviewer

        trial_providers: dict[str, LLMProvider] = {}
        trial_keys = {}
        if settings.deployment_mode != "production" or not trial_generation_ids:
            trial_keys[OPENROUTER_FREE_TRIAL_PROVIDER] = settings.openrouter_api_key
        if settings.trial_preset_provider_id() == SILICONFLOW_FREE_TRIAL_PROVIDER:
            trial_keys[SILICONFLOW_FREE_TRIAL_PROVIDER] = settings.siliconflow_trial_api_key
        if settings.trial_preset_provider_id() == KADO_FREE_TRIAL_PROVIDER:
            trial_keys[KADO_FREE_TRIAL_PROVIDER] = settings.kado_trial_api_key
        for trial_id, api_key in trial_keys.items():
            if api_key is None:
                continue
            trial_providers[trial_id] = _PINNED_TRIAL_PROVIDERS[trial_id](
                api_key=api_key,
                timeout_seconds=settings.llm_timeout_seconds,
                total_timeout_seconds=max(settings.llm_total_timeout_seconds, settings.trial_stream_budget(trial_id)),
                first_content_timeout_seconds=settings.llm_stream_first_content_timeout_seconds,
                content_idle_timeout_seconds=settings.llm_stream_content_idle_timeout_seconds,
                review_budget_reserve_seconds=settings.llm_review_budget_reserve_seconds,
                min_attempt_window_seconds=settings.llm_min_attempt_window_seconds,
                client=client,
                executor=executor,
                health_service=health_service,
            )
        if settings.deployment_mode != "production" and "fake" in providers:
            trial_providers["fake"] = providers["fake"]
        for trial_id in trial_generation_ids:
            trial_review_id = settings.trial_review_provider_id(trial_id)
            if trial_review_id is None or trial_review_id not in trial_reviewers:
                continue
            canonical_trial_id = "qwen_flash" if trial_id == "qwen" else trial_id
            assigned_trial_reviewer = (
                trial_reviewers[trial_review_id]
                if trial_review_id != canonical_trial_id
                else None
            )
            built_trial = cls._build_trial_provider(
                trial_id,
                settings,
                client=client,
                executor=executor,
                health_service=health_service,
                platform_quota=platform_quota,
                content_review_enabled=True,
                reviewer_provider=assigned_trial_reviewer,
            )
            if built_trial is not None:
                trial_providers[trial_id] = built_trial

        return cls(
            catalog,
            providers,
            fallback_provider_ids=settings.fallback_provider_ids,
            health_service=health_service,
            circuit_half_open_seconds=settings.provider_circuit_half_open_seconds,
            trial_providers=trial_providers,
        )

    def resolve(self, provider_id: str | None = None) -> LLMProvider:
        return self._resolve_with_fallbacks(
            provider_id,
            provider_map=self._providers,
            allowed_fallback_ids=None,
            cache=self._failover_cache,
        )

    def resolve_trial(self, provider_id: str) -> LLMProvider:
        selected = provider_id.strip()
        is_offline_fake = (
            selected == "fake"
            and (entry := self.catalog.get("fake")) is not None
            and entry.offline
        )
        if not is_offline_fake and selected not in TRIAL_DISCLOSED_LOW_COST_PROVIDERS:
            raise InvalidProviderError()
        if selected not in self._trial_providers:
            entry = self.catalog.get(selected)
            reason = (
                entry.unavailable_reason
                if entry is not None and not entry.available
                else "所选匿名试用模型服务当前不可用"
            )
            raise ProviderUnavailableError(reason)
        if selected in _PINNED_TRIAL_PROVIDERS:
            provider = self._trial_providers[selected]
            if not isinstance(provider, _PINNED_TRIAL_PROVIDERS[selected]) or not is_compliant_trial_provider(provider):
                raise ProviderUnavailableError()
            return provider
        return self._resolve_with_fallbacks(
            selected,
            provider_map=self._trial_providers,
            allowed_fallback_ids=TRIAL_DISCLOSED_LOW_COST_PROVIDERS - {
                SILICONFLOW_FREE_TRIAL_PROVIDER, KADO_FREE_TRIAL_PROVIDER,
            },
            cache=self._trial_failover_cache,
            dedupe_endpoints=True,
        )

    def _resolve_with_fallbacks(
        self,
        provider_id: str | None,
        *,
        provider_map: Mapping[str, LLMProvider],
        allowed_fallback_ids: frozenset[str] | None,
        cache: dict[str, FailoverProvider],
        dedupe_endpoints: bool = False,
    ) -> LLMProvider:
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
        provider = provider_map.get(selected)
        if provider is None:
            raise ProviderUnavailableError()
        if entry.offline or not self._fallback_provider_ids:
            return provider
        cached = cache.get(selected)
        if cached is not None:
            return cached
        seen_signatures: set[tuple[str, str, str | None]] = set()
        if dedupe_endpoints:
            seen_signatures.add(
                (
                    provider.name,
                    provider.model,
                    getattr(provider, "_endpoint", None),
                )
            )
        fallbacks: list[tuple[str, LLMProvider]] = []
        for fallback_id in self._fallback_provider_ids:
            if fallback_id == selected:
                continue
            if (
                allowed_fallback_ids is not None
                and fallback_id not in allowed_fallback_ids
            ):
                continue
            fallback_entry = self.catalog.get(fallback_id)
            if (
                fallback_entry is None
                or not fallback_entry.available
                or fallback_entry.offline
            ):
                continue
            fallback_provider = provider_map.get(fallback_id)
            if fallback_provider is None:
                continue
            if dedupe_endpoints:
                signature = (
                    fallback_provider.name,
                    fallback_provider.model,
                    getattr(fallback_provider, "_endpoint", None),
                )
                if signature in seen_signatures:
                    continue
                seen_signatures.add(signature)
            fallbacks.append((fallback_id, fallback_provider))
        if not fallbacks:
            return provider
        wrapped = FailoverProvider(
            primary=provider,
            primary_id=selected,
            fallbacks=fallbacks,
            health_service=self._health_service,
            circuit_half_open_seconds=self._circuit_half_open_seconds,
        )
        cache[selected] = wrapped
        return wrapped
