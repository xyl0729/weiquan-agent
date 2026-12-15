from __future__ import annotations

import os
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.security.network import (
    DEFAULT_TRUSTED_PROXY_CIDRS,
    IPNetwork,
    parse_trusted_proxy_cidrs,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATUTES_DB_PATH = Path("data/statutes.db")

PRODUCTION_DISCLOSED_PROVIDERS = frozenset({"deepseek", "qwen"})


def platform_supplier(provider_id: str) -> str:
    # These model IDs use the disclosed Qwen gateway with its platform key.
    return "qwen" if provider_id in {"qwen_flash", "qwen_glm", "qwen_kimi"} else provider_id


OPENROUTER_FREE_TRIAL_PROVIDER = "openrouter_free"
SILICONFLOW_FREE_TRIAL_PROVIDER = "siliconflow_free"
KADO_FREE_TRIAL_PROVIDER = "kado_free"
SILICONFLOW_TRIAL_FREE_UNTIL = datetime(2026, 12, 15, 16, tzinfo=UTC)
FREE_TRIAL_PROVIDERS = frozenset({
    OPENROUTER_FREE_TRIAL_PROVIDER, SILICONFLOW_FREE_TRIAL_PROVIDER, KADO_FREE_TRIAL_PROVIDER,
})
TRIAL_DISCLOSED_LOW_COST_PROVIDERS: frozenset[str] = frozenset(
    {"deepseek", "qwen_flash", "qwen"} | FREE_TRIAL_PROVIDERS
)
TRIAL_LOCKED_DEEPSEEK_MODEL = "deepseek-flash"
TRIAL_LOCKED_QWEN_MODEL = "qwen3.8-flash"
TRIAL_LOCKED_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
TRIAL_LOCKED_QWEN_BASE_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1"
TRIAL_LOCKED_MODELS: Mapping[str, str] = MappingProxyType(
    {
        "deepseek": TRIAL_LOCKED_DEEPSEEK_MODEL,
        "qwen_flash": TRIAL_LOCKED_QWEN_MODEL,
        "qwen": TRIAL_LOCKED_QWEN_MODEL,
    }
)
TRIAL_LOCKED_BASE_URLS: Mapping[str, str] = MappingProxyType(
    {
        "deepseek": TRIAL_LOCKED_DEEPSEEK_BASE_URL,
        "qwen_flash": TRIAL_LOCKED_QWEN_BASE_URL,
        "qwen": TRIAL_LOCKED_QWEN_BASE_URL,
    }
)
TRIAL_DISCLOSED_HOSTS: frozenset[str] = frozenset(
    {"api.deepseek.com", "maas.qianwenaiapi.com"}
)


def siliconflow_trial_is_free() -> bool:
    return datetime.now(UTC) < SILICONFLOW_TRIAL_FREE_UNTIL


def _valid_payment_https_url(value: str, official_host: str | None = None) -> bool:
    if not value.startswith("https://") or "\\" in value or any(ch.isspace() or ord(ch) < 32 for ch in value):
        return False
    try:
        url = urlparse(value)
        port = url.port
    except ValueError:
        return False
    if not url.hostname or url.username is not None or url.password is not None or url.fragment:
        return False
    return official_host is None or (
        url.hostname == official_host and port in (None, 443) and not url.query and not url.params
    )


def _is_test_staging_path(path: Path, project_root: Path) -> bool:
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    staging_root = project_root.parent
    for parent in (path, *path.parents):
        if (
            parent.parent == staging_root
            and parent.name.startswith("pytest-temp-production-")
        ):
            return True
    return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    deployment_mode: Literal["local", "test", "production"] = "local"
    rollout_stage: Literal["internal", "invited", "public"] = "internal"
    new_work_enabled: bool = True
    require_case_entitlement_for_ai_tools: bool = False
    case_pro_pass_price_fen: int = Field(default=1990, ge=1, le=10_000_000)
    wechat_pay_mchid: str | None = None
    wechat_pay_appid: str | None = None
    wechat_pay_serial_no: str | None = None
    wechat_pay_private_key_pem: SecretStr | None = None
    wechat_pay_api_v3_key: SecretStr | None = None
    wechat_pay_platform_public_key_pem: str | None = None
    wechat_pay_platform_serial_no: str | None = None
    wechat_pay_notify_url: str | None = None
    wechat_pay_base_url: str = "https://api.mch.weixin.qq.com"
    wechat_pay_webhook_max_skew_seconds: int = Field(default=300, ge=1)
    alipay_app_id: str | None = None
    alipay_private_key_pem: SecretStr | None = None
    alipay_public_key_pem: str | None = None
    alipay_notify_url: str | None = None
    alipay_gateway_url: str = "https://openapi.alipay.com/gateway.do"
    public_launch_approved: bool = False
    anonymous_trial_enabled: bool | None = None
    trial_llm_provider: Literal[
        "deepseek", "qwen_flash", "qwen", "openrouter_free", "siliconflow_free", "kado_free",
    ] | None = None
    trial_allow_paid_deepseek: bool = False
    openrouter_api_key: SecretStr | None = Field(default=None, repr=False)
    siliconflow_trial_api_key: SecretStr | None = Field(default=None, repr=False)
    kado_trial_api_key: SecretStr | None = Field(default=None, repr=False)
    kado_trial_stream_budget_seconds: float | None = Field(default=None, gt=0, le=180)
    # Account limits include the administrator: 1000 trial users plus one admin.
    invited_user_limit: int = Field(default=10, ge=1, le=1001)
    database_url: SecretStr | None = None
    public_base_url: str | None = None
    cookie_name: str = "weiquan_session"
    cookie_secure: bool = False
    session_secret: SecretStr | None = None
    ip_hmac_secret: SecretStr | None = None
    privacy_policy_version: str = "local-development"
    registration_capacity_limit: int = Field(
        default=100,
        ge=1,
        le=1001,
    )
    auth_session_ttl_seconds: int = Field(
        default=7 * 24 * 60 * 60,
        ge=3600,
        le=30 * 24 * 60 * 60,
    )
    auth_token_ttl_minutes: int = Field(
        default=30,
        ge=5,
        le=60,
    )
    pending_registration_ttl_hours: int = Field(
        default=24,
        ge=1,
        le=72,
    )
    auth_rate_limit_window_seconds: int = Field(
        default=3600,
        ge=60,
        le=86_400,
    )
    auth_register_rate_limit: int = Field(default=10, ge=1, le=100)
    auth_resend_rate_limit: int = Field(default=5, ge=1, le=100)
    auth_verify_rate_limit: int = Field(default=20, ge=1, le=200)
    auth_login_rate_limit: int = Field(default=20, ge=1, le=200)
    auth_forgot_rate_limit: int = Field(default=5, ge=1, le=100)
    auth_reset_rate_limit: int = Field(default=10, ge=1, le=100)
    auth_change_password_rate_limit: int = Field(default=10, ge=1, le=100)
    session_retention_days: int = Field(default=30, ge=1, le=30)

    trial_cookie_name: str = "weiquan_trial"
    trial_cookie_ttl_seconds: int = Field(
        default=365 * 24 * 60 * 60,
        ge=24 * 60 * 60,
        le=365 * 24 * 60 * 60,
    )
    trial_ip_grant_ttl_days: int = Field(default=30, ge=1, le=30)
    trial_pending_ip_grant_ttl_minutes: int = Field(
        default=15,
        ge=5,
        le=60,
    )
    trial_max_identities_per_ip: int = Field(default=3, ge=1, le=3)
    trial_max_message_length: int = Field(default=3000, ge=100, le=3000)
    trial_conversation_ttl_seconds: int = Field(
        default=3600,
        ge=60,
        le=86_400,
    )
    trial_conversation_capacity: int = Field(
        default=256,
        ge=1,
        le=4096,
    )
    trial_conversation_max_turns: int = Field(
        default=6,
        ge=1,
        le=20,
    )
    trial_total_quota: int = Field(default=5, ge=1, le=5)
    trial_global_daily_quota: int = Field(default=50, ge=1, le=50)
    registered_daily_token_quota: int = Field(default=10000000, ge=1, le=10000000)
    platform_daily_token_quota: int = Field(default=1000000, ge=1, le=100000000)
    platform_max_usd_per_million_tokens: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    quota_reservation_stale_seconds: int = Field(
        default=5 * 60,
        ge=60,
        le=30 * 60,
    )
    ocr_max_concurrency: int = Field(default=1, ge=1, le=1)
    ocr_max_waiting: int = Field(default=2, ge=0, le=2)
    deepseek_max_concurrency: int = Field(default=2, ge=1, le=2)
    deepseek_max_waiting: int = Field(default=4, ge=0, le=4)
    deepseek_queue_timeout_seconds: float = Field(
        default=45,
        gt=0,
        le=45,
    )
    disk_max_used_percent: int = Field(default=80, ge=50, le=80)
    disk_min_free_bytes: int = Field(
        default=256 * 1024 * 1024,
        ge=16 * 1024 * 1024,
    )
    shutdown_drain_timeout_seconds: float = Field(
        default=25.0,
        gt=0,
        le=60.0,
    )
    shutdown_retry_after_seconds: int = Field(
        default=15,
        ge=1,
        le=120,
    )

    aliyun_access_key_id: SecretStr | None = None
    aliyun_access_key_secret: SecretStr | None = None
    directmail_account_name: str = ""
    directmail_from_alias: str = "维权咨询助手"
    directmail_region: str = "cn-hangzhou"
    captcha_enabled: bool = False
    captcha_scene_id: str = ""
    captcha_prefix: str = ""
    captcha_endpoint: str = "captcha.cn-shanghai.aliyuncs.com"
    oss_endpoint: str = ""
    oss_bucket: str = ""
    deletion_manifest_recipient: str = ""

    llm_provider: Literal["fake", "deepseek", "qwen", "qwen_flash", "qwen_glm", "qwen_kimi", "zhipu"] = "fake"
    llm_fallback_providers: str = ""
    provider_circuit_half_open_seconds: int = Field(default=60, ge=5, le=3600)
    content_review_provider: Literal["deepseek", "qwen", "qwen_flash", "qwen_glm", "qwen_kimi", "zhipu"] | None = None
    deepseek_api_key: SecretStr | None = None
    # 官方 API 名称；2026-10-17 对应 DeepSeek-V4.1-Flash-1017。
    deepseek_model: str = "deepseek-flash"
    deepseek_base_url: str = "https://api.deepseek.com"
    qwen_api_key: SecretStr | None = None
    qwen_model: str = "qwen3.8-27b"
    qwen_base_url: str = "https://maas.qianwenaiapi.com/compatible-mode/v1"
    zhipu_api_key: SecretStr | None = None
    custom_llm_enabled: bool = True
    custom_llm_allowed_hosts: str = "api.deepseek.com,api.openai.com,maas.qianwenaiapi.com"
    llm_timeout_seconds: float = Field(default=45.0, gt=0, le=120)
    # 本地审核链可能包含成文、审核、修稿和再次审核；生产仍受代理等待上限约束。
    llm_total_timeout_seconds: float = Field(
        default=60.0,
        gt=0,
        le=240,
    )
    llm_stream_first_content_timeout_seconds: float = Field(
        default=20.0,
        gt=0,
        le=120,
    )
    llm_stream_content_idle_timeout_seconds: float = Field(
        default=15.0,
        gt=0,
        le=120,
    )
    llm_review_budget_reserve_seconds: float = Field(
        default=15.0,
        ge=0,
        le=60,
    )
    llm_min_attempt_window_seconds: float = Field(
        default=5.0,
        gt=0,
        le=30,
    )
    llm_max_retries: int = Field(default=1, ge=0, le=3)
    deepseek_price_input_per_million: float | None = Field(
        default=None,
        ge=0,
    )
    deepseek_price_output_per_million: float | None = Field(
        default=None,
        ge=0,
    )

    max_message_length: int = Field(default=4000, ge=100, le=20000)
    max_slot_string_length: int = Field(default=2000, ge=100, le=10000)
    classification_min_confidence: float = Field(
        default=0.45,
        ge=0,
        le=1,
    )

    # These fields remain for the existing credential/limit boundary. The
    # consultation endpoint reads the DeepSeek key only from settings.
    key_mode: Literal["byok", "server", "hybrid"] = "byok"
    server_api_key: SecretStr | None = None
    free_quota_per_day: int = Field(default=2, ge=0)
    document_generation_attempt_limit_per_day: int = Field(default=30, ge=1, le=1000)
    daily_spend_limit_usd: float = Field(default=5.0, gt=0)

    db_path: Path = Path("./data/app.db")
    statutes_db_path: Path = DEFAULT_STATUTES_DB_PATH
    law_library_db_path: Path | None = None
    playbook_dir: Path = Path("./app/playbooks")
    template_dir: Path = Path("./app/rendering/templates")
    jurisdiction_config_path: Path = Path("./app/jurisdiction/data.yaml")
    retrieval_mode: Literal["bm25", "hybrid"] = "bm25"
    cors_origins: str = "http://localhost:8000"
    trusted_proxy_cidrs: str = DEFAULT_TRUSTED_PROXY_CIDRS
    session_ttl_hours: int = Field(default=72, gt=0)
    default_jurisdiction: str = ""

    max_attachments_per_turn: int = Field(default=3, ge=1, le=3)
    max_attachment_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=1024,
        le=50 * 1024 * 1024,
    )
    max_attachment_pdf_pages: int = Field(default=20, ge=1, le=100)
    max_attachment_image_pixels: int = Field(
        default=25_000_000,
        ge=1,
        le=100_000_000,
    )
    max_attachment_extracted_chars: int = Field(
        default=200_000,
        ge=1,
        le=1_000_000,
    )
    max_attachment_context_chars: int = Field(
        default=12_000,
        ge=1,
        le=100_000,
    )
    attachment_extraction_timeout_seconds: float = Field(
        default=90,
        ge=1,
        le=300,
    )
    attachment_draft_ttl_seconds: int = Field(
        default=3600,
        ge=60,
        le=86_400,
    )
    attachment_low_confidence_threshold: float = Field(
        default=0.75,
        ge=0,
        le=1,
    )
    attachment_temp_dir: Path = Path("./.tmp/attachments")
    log_dir: Path = Path("./logs")
    backup_staging_dir: Path = Path("./.tmp/backup-staging")

    @field_validator(
        "server_api_key",
        "deepseek_api_key",
        "qwen_api_key",
        "zhipu_api_key",
        "openrouter_api_key",
        "siliconflow_trial_api_key",
        "kado_trial_api_key",
        "content_review_provider",
        "trial_llm_provider",
        "anonymous_trial_enabled",
        "database_url",
        "session_secret",
        "ip_hmac_secret",
        "aliyun_access_key_id",
        "aliyun_access_key_secret",
        mode="before",
    )
    @classmethod
    def empty_key_is_none(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value

    @field_validator("llm_fallback_providers")
    @classmethod
    def validate_llm_fallback_providers(cls, value: str) -> str:
        allowed = {"deepseek", "qwen", "qwen_flash", "qwen_glm", "qwen_kimi", "zhipu"}
        items: list[str] = []
        for raw in value.split(","):
            provider_id = raw.strip()
            if not provider_id:
                continue
            if provider_id not in allowed:
                raise ValueError(
                    f"LLM_FALLBACK_PROVIDERS 包含不受支持的 Provider: {provider_id}"
                )
            items.append(provider_id)
        return ",".join(dict.fromkeys(items))

    @property
    def fallback_provider_ids(self) -> tuple[str, ...]:
        return tuple(
            item for item in self.llm_fallback_providers.split(",") if item
        )

    def platform_provider_allowed(self, provider_id: str) -> bool:
        return (
            self.deployment_mode != "production"
            or platform_supplier(provider_id) in PRODUCTION_DISCLOSED_PROVIDERS
        )

    def validate_platform_disclosure(self) -> None:
        configured = [
            ("LLM_PROVIDER", self.llm_provider),
            *(("LLM_FALLBACK_PROVIDERS", provider) for provider in self.fallback_provider_ids),
        ]
        if self.content_review_provider is not None:
            configured.append(("CONTENT_REVIEW_PROVIDER", self.content_review_provider))
        for field, provider in configured:
            if not self.platform_provider_allowed(provider):
                raise ValueError(f"生产配置 {field} 选择的供应商 {provider} 未在隐私政策披露")
        if self.deployment_mode == "production":
            for field, url, official_url in (
                ("DEEPSEEK_BASE_URL", self.deepseek_base_url, TRIAL_LOCKED_DEEPSEEK_BASE_URL),
                ("QWEN_BASE_URL", self.qwen_base_url, TRIAL_LOCKED_QWEN_BASE_URL),
            ):
                parsed = urlparse(url)
                if parsed.scheme != "https" or parsed.netloc != urlparse(official_url).netloc:
                    raise ValueError(f"生产配置 {field} 必须使用隐私政策披露的官方 HTTPS 域名")

    @field_validator(
        "deepseek_price_input_per_million",
        "deepseek_price_output_per_million",
        mode="before",
    )
    @classmethod
    def empty_price_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("deepseek_model")
    @classmethod
    def model_name_is_not_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("DEEPSEEK_MODEL 不能为空")
        # Migrate only the documented Flash aliases / release display name.
        # This also covers old environment overrides without rewriting secrets.
        if value.lower() in {
            "deepseek-v4-flash", "deepseek-v4-flash-vision-exp",
            "deepseek-v4.1-flash-1017",
        }:
            return "deepseek-flash"
        return value

    @field_validator("custom_llm_allowed_hosts")
    @classmethod
    def custom_hosts_are_explicit_dns_names(cls, value: str) -> str:
        import ipaddress
        hosts = []
        for item in value.split(","):
            host = item.strip().lower()
            if not host:
                continue
            try:
                ipaddress.ip_address(host)
            except ValueError:
                pass
            else:
                raise ValueError("CUSTOM_LLM_ALLOWED_HOSTS 必须是明确的公网服务域名")
            if (len(host) > 253 or "." not in host or host.endswith((".local", ".localhost", ".internal"))
                or any(len(label) > 63 for label in host.split("."))
                or re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+", host) is None):
                raise ValueError("CUSTOM_LLM_ALLOWED_HOSTS 必须是明确的公网服务域名")
            hosts.append(host)
        return ",".join(dict.fromkeys(hosts))

    @property
    def custom_llm_hosts(self) -> tuple[str, ...]:
        return tuple(host for host in self.custom_llm_allowed_hosts.split(",") if host)

    @field_validator("trusted_proxy_cidrs")
    @classmethod
    def validate_trusted_proxy_cidrs(cls, value: str) -> str:
        try:
            networks = parse_trusted_proxy_cidrs(value)
        except ValueError as exc:
            raise ValueError("TRUSTED_PROXY_CIDRS 包含无效的 IP 或 CIDR 网段") from exc
        return ",".join(str(network) for network in networks)

    @property
    def trusted_proxy_networks(self) -> tuple[IPNetwork, ...]:
        return parse_trusted_proxy_cidrs(self.trusted_proxy_cidrs)

    @field_validator("captcha_prefix")
    @classmethod
    def captcha_prefix_is_safe_dns_label(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            return ""
        if (
            len(normalized) > 63
            or re.fullmatch(
                r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",
                normalized,
            )
            is None
        ):
            raise ValueError(
                "CAPTCHA_PREFIX 必须是最长 63 字符的 DNS label"
            )
        return normalized

    @field_validator("cookie_name", "trial_cookie_name")
    @classmethod
    def cookie_name_is_safe(cls, value: str) -> str:
        normalized = value.strip()
        if (
            not normalized
            or len(normalized) > 64
            or any(
                character not in (
                    "abcdefghijklmnopqrstuvwxyz"
                    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                    "0123456789_-"
                )
                for character in normalized
            )
        ):
            raise ValueError("Cookie 名称只能包含字母、数字、下划线和连字符")
        return normalized

    @field_validator("deepseek_base_url")
    @classmethod
    def validate_deepseek_base_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        parsed = urlparse(normalized)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("DEEPSEEK_BASE_URL 必须是 http(s) URL")
        if parsed.query or parsed.fragment:
            raise ValueError("DEEPSEEK_BASE_URL 不能包含 query 或 fragment")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("DEEPSEEK_BASE_URL 不能包含 URL 凭据")
        return normalized

    @field_validator("qwen_base_url")
    @classmethod
    def validate_qwen_base_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        parsed = urlparse(normalized)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment):
            raise ValueError("QWEN_BASE_URL 必须是无凭据、query或fragment的http(s)地址")
        return normalized

    @field_validator("public_base_url")
    @classmethod
    def normalize_public_base_url(
        cls,
        value: str | None,
    ) -> str | None:
        if value is None:
            return None
        normalized = value.strip().rstrip("/")
        if not normalized:
            return None
        parsed = urlparse(normalized)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ValueError("PUBLIC_BASE_URL 必须是无凭据的站点根 URL")
        return normalized

    @field_validator(
        "directmail_account_name",
        "directmail_from_alias",
        "directmail_region",
        "captcha_scene_id",
        "captcha_endpoint",
        "oss_endpoint",
        "oss_bucket",
        "deletion_manifest_recipient",
        "privacy_policy_version",
    )
    @classmethod
    def trim_service_text(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def validate_production_timeout(self) -> "Settings":
        if self.deployment_mode == 'production' and self.llm_total_timeout_seconds > 90:
            raise ValueError('生产总等待时间不得超过90秒；更长审核链须先配置代理和客户端')
        return self

    @model_validator(mode="after")
    def validate_spend_prices(self) -> "Settings":
        prices = (
            self.deepseek_price_input_per_million,
            self.deepseek_price_output_per_million,
        )
        if (prices[0] is None) != (prices[1] is None):
            raise ValueError("DeepSeek 输入和输出单价必须同时配置或同时留空")
        return self

    @model_validator(mode="after")
    def validate_cookie_names(self) -> "Settings":
        if self.cookie_name == self.trial_cookie_name:
            raise ValueError("登录与试用 Cookie 名称必须不同")
        return self

    @model_validator(mode="after")
    def validate_attachment_temp_directory(self) -> "Settings":
        root = PROJECT_ROOT.resolve()
        temp_path = self.attachment_temp_path
        static_paths = (
            (root / "app" / "web").resolve(),
            (root / "app" / "web-v2").resolve(),
        )
        forbidden_files = {
            self.database_path,
            self.statute_database_path,
        }
        test_staging_path = _is_test_staging_path(temp_path, root)
        if (
            self.deployment_mode != "production"
            and (
                temp_path == root
                or (
                    not temp_path.is_relative_to(root)
                    and not test_staging_path
                )
            )
        ):
            raise ValueError("附件临时目录必须位于项目根目录内")
        if any(
            temp_path == static_path or temp_path.is_relative_to(static_path)
            for static_path in static_paths
        ):
            raise ValueError("附件临时目录不能位于静态资源目录")
        if temp_path in forbidden_files:
            raise ValueError("附件临时目录不能指向数据库文件")
        if temp_path.exists() and not temp_path.is_dir():
            raise ValueError("附件临时目录不能指向普通文件")
        return self

    @property
    def configured_payment_channels(self) -> list[str]:
        required = {
            "wechat": (
                self.wechat_pay_mchid, self.wechat_pay_appid, self.wechat_pay_serial_no,
                self.wechat_pay_private_key_pem, self.wechat_pay_api_v3_key,
                self.wechat_pay_platform_public_key_pem, self.wechat_pay_notify_url,
            ),
            "alipay": (self.alipay_app_id, self.alipay_private_key_pem, self.alipay_public_key_pem, self.alipay_notify_url),
        }
        return [
            channel for channel, fields in required.items()
            if all((field.get_secret_value() if isinstance(field, SecretStr) else field or "").strip() for field in fields)
        ]

    @model_validator(mode="after")
    def validate_payment_urls(self) -> "Settings":
        if self.deployment_mode != "production":
            return self
        official = {
            "wechat": (self.wechat_pay_base_url, "api.mch.weixin.qq.com", self.wechat_pay_notify_url),
            "alipay": (self.alipay_gateway_url, "openapi.alipay.com", self.alipay_notify_url),
        }
        for channel in self.configured_payment_channels:
            gateway_url, host, notify_url = official[channel]
            if not _valid_payment_https_url(gateway_url, host):
                raise ValueError(f"{channel} payment gateway must use its official HTTPS domain")
            if not _valid_payment_https_url(notify_url):
                raise ValueError(f"{channel} payment notification URL must use HTTPS")
        return self

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        if self.deployment_mode != "production":
            return self
        self.validate_platform_disclosure()

        invalid: set[str] = set()
        if (
            self.rollout_stage == "public"
            and not self.public_launch_approved
        ):
            invalid.add("PUBLIC_LAUNCH_APPROVED")
        dsn = self.database_dsn
        if dsn is None or urlparse(dsn).scheme != "postgresql+psycopg":
            invalid.add("DATABASE_URL")

        parsed_public = urlparse(self.public_base_url or "")
        if (
            parsed_public.scheme != "https"
            or not parsed_public.netloc
            or parsed_public.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            invalid.add("PUBLIC_BASE_URL")

        origins = self.allowed_origins
        if (
            not origins
            or "*" in origins
            or self.public_origin is None
            or set(origins) != {self.public_origin}
        ):
            invalid.add("CORS_ORIGINS")

        if not self.cookie_secure:
            invalid.add("COOKIE_SECURE")
        if self.key_mode != "server":
            invalid.add("KEY_MODE")
        parsed_oss = urlparse(self.oss_endpoint)
        if (
            parsed_oss.scheme != "https"
            or not parsed_oss.hostname
            or parsed_oss.username is not None
            or parsed_oss.password is not None
            or parsed_oss.query
            or parsed_oss.fragment
        ):
            invalid.add("OSS_ENDPOINT")

        provider_key_map = {
            'deepseek': ('DEEPSEEK_API_KEY', self.deepseek_api_key),
            'qwen': ('QWEN_API_KEY', self.qwen_api_key),
            'qwen_flash': ('QWEN_API_KEY', self.qwen_api_key),
            'qwen_glm': ('QWEN_API_KEY', self.qwen_api_key),
            'qwen_kimi': ('QWEN_API_KEY', self.qwen_api_key),
            'zhipu': ('ZHIPU_API_KEY', self.zhipu_api_key),
        }
        model_key, model_secret = provider_key_map.get(
            self.llm_provider, ('DEEPSEEK_API_KEY', self.deepseek_api_key)
        )
        required_secrets = {
            model_key: model_secret,
            "SESSION_SECRET": self.session_secret,
            "IP_HMAC_SECRET": self.ip_hmac_secret,
            "ALIYUN_ACCESS_KEY_ID": self.aliyun_access_key_id,
            "ALIYUN_ACCESS_KEY_SECRET": self.aliyun_access_key_secret,
        }
        if self.content_review_provider is not None:
            review_key, review_secret = provider_key_map[
                self.content_review_provider
            ]
            required_secrets[review_key] = review_secret
        if self.trial_llm_provider in {"deepseek", "qwen_flash", "qwen"}:
            trial_key, trial_secret = provider_key_map[
                self.trial_llm_provider
            ]
            required_secrets[trial_key] = trial_secret
        for field_name, secret in required_secrets.items():
            if secret is None:
                invalid.add(field_name)

        for field_name, secret in {
            "SESSION_SECRET": self.session_secret,
            "IP_HMAC_SECRET": self.ip_hmac_secret,
        }.items():
            if (
                secret is not None
                and len(secret.get_secret_value().encode("utf-8")) < 32
            ):
                invalid.add(field_name)

        required_text = {
            "DIRECTMAIL_ACCOUNT_NAME": self.directmail_account_name,
            "OSS_ENDPOINT": self.oss_endpoint,
            "OSS_BUCKET": self.oss_bucket,
            "DELETION_MANIFEST_RECIPIENT": (
                self.deletion_manifest_recipient
            ),
            "PRIVACY_POLICY_VERSION": self.privacy_policy_version,
        }
        if self.captcha_enabled:
            required_text.update(
                {
                    "CAPTCHA_SCENE_ID": self.captcha_scene_id,
                    "CAPTCHA_PREFIX": self.captcha_prefix,
                }
            )
        for field_name, value in required_text.items():
            if not value:
                invalid.add(field_name)

        if (
            not self.statute_database_path.exists()
            or not self.statute_database_path.is_file()
        ):
            invalid.add("STATUTES_DB_PATH")

        if self.law_library_db_path is not None and not self.law_library_database_path.is_file():
            invalid.add("LAW_LIBRARY_DB_PATH")

        private_paths = {
            "ATTACHMENT_TEMP_DIR": self.attachment_temp_path,
            "LOG_DIR": self.logs_path,
            "BACKUP_STAGING_DIR": self.backup_staging_path,
        }
        values = list(private_paths.values())
        if len(set(values)) != len(values):
            invalid.update(private_paths)
        static_paths = (
            (PROJECT_ROOT / "app" / "web").resolve(),
            (PROJECT_ROOT / "app" / "web-v2").resolve(),
        )
        for field_name, path in private_paths.items():
            if any(
                path == static_path or path.is_relative_to(static_path)
                for static_path in static_paths
            ):
                invalid.add(field_name)

        if invalid:
            fields = ", ".join(sorted(invalid))
            raise ValueError(f"生产配置无效: {fields}")
        return self

    def trial_stream_budget(self, provider_id: str) -> float:
        if provider_id == KADO_FREE_TRIAL_PROVIDER and self.kado_trial_stream_budget_seconds is not None:
            return self.kado_trial_stream_budget_seconds
        return self.llm_total_timeout_seconds

    def production_trial_provider_allowed(self, provider_id: str) -> bool:
        return provider_id in FREE_TRIAL_PROVIDERS or (
            provider_id == self.trial_llm_provider == "deepseek" and self.trial_allow_paid_deepseek
        )

    def _has_trial_provider_credential(self, provider_id: str) -> bool:
        if provider_id == KADO_FREE_TRIAL_PROVIDER:
            return bool(self.kado_trial_api_key and self.kado_trial_api_key.get_secret_value().strip())
        if provider_id == OPENROUTER_FREE_TRIAL_PROVIDER:
            return bool(self.openrouter_api_key and self.openrouter_api_key.get_secret_value().strip())
        if provider_id == SILICONFLOW_FREE_TRIAL_PROVIDER:
            return bool(siliconflow_trial_is_free() and self.siliconflow_trial_api_key
                        and self.siliconflow_trial_api_key.get_secret_value().strip())
        if provider_id == "deepseek":
            return self.deepseek_api_key is not None
        if provider_id in {"qwen_flash", "qwen"}:
            return self.qwen_api_key is not None
        return False

    def trial_review_provider_id(
        self,
        primary_provider_id: str | None = None,
    ) -> str | None:
        primary = (
            self.trial_preset_provider_id()
            if primary_provider_id is None
            else primary_provider_id.strip()
        )
        if primary == "fake":
            return "fake" if self.deployment_mode != "production" else None
        if primary not in TRIAL_DISCLOSED_LOW_COST_PROVIDERS:
            return None
        if not self._has_trial_provider_credential(primary):
            return None
        if self.production_trial_provider_allowed(primary):
            return primary
        configured = self.content_review_provider
        if (
            configured in TRIAL_DISCLOSED_LOW_COST_PROVIDERS
            and self._has_trial_provider_credential(configured)
        ):
            return "qwen_flash" if configured == "qwen" else configured
        if configured is not None:
            # Global reviewer is undisclosed or high-cost (e.g. zhipu / qwen_glm / qwen_kimi):
            # prefer the other disclosed low-cost family when configured, else same-family low-cost review.
            if (
                primary == "deepseek"
                and self._has_trial_provider_credential("qwen_flash")
            ):
                return "qwen_flash"
            if (
                primary in {"qwen_flash", "qwen"}
                and self._has_trial_provider_credential("deepseek")
            ):
                return "deepseek"
        return "qwen_flash" if primary == "qwen" else primary

    def has_disclosed_trial_provider_credentials(self) -> bool:
        preset = self.trial_preset_provider_id()
        if self.deployment_mode == "production" and not self.production_trial_provider_allowed(preset):
            return False
        if preset == "fake":
            return self.deployment_mode != "production"
        if preset not in TRIAL_DISCLOSED_LOW_COST_PROVIDERS:
            return False
        if not self._has_trial_provider_credential(preset):
            return False
        reviewer = self.trial_review_provider_id(preset)
        return (
            reviewer in TRIAL_DISCLOSED_LOW_COST_PROVIDERS
            and self._has_trial_provider_credential(reviewer)
        )

    def is_anonymous_trial_enabled(self) -> bool:
        if self.anonymous_trial_enabled is False:
            return False
        if self.deployment_mode == "production":
            gate_open = (
                self.rollout_stage == "public"
                and self.public_launch_approved is True
            )
        elif self.deployment_mode == "test":
            gate_open = self.rollout_stage == "public"
        else:
            gate_open = True
        if not gate_open:
            return False
        if self.trial_preset_provider_id() == "fake":
            return True
        return self.has_disclosed_trial_provider_credentials()

    def trial_preset_provider_id(self) -> str:
        if (
            self.deployment_mode != "production"
            and self.trial_llm_provider is None
            and self.llm_provider == "fake"
        ):
            return "fake"
        if self.trial_llm_provider is not None:
            return self.trial_llm_provider
        if self.deployment_mode == "production":
            return OPENROUTER_FREE_TRIAL_PROVIDER
        if self.deepseek_api_key is not None:
            return "deepseek"
        if self.qwen_api_key is not None:
            return "qwen_flash"
        if self.llm_provider in TRIAL_DISCLOSED_LOW_COST_PROVIDERS:
            return self.llm_provider
        return "deepseek"

    def trial_consent_scope(self) -> str:
        preset = self.trial_preset_provider_id()
        if preset == 'deepseek' and self.production_trial_provider_allowed(preset):
            return 'deepseek'
        return {
            OPENROUTER_FREE_TRIAL_PROVIDER: 'openrouter',
            SILICONFLOW_FREE_TRIAL_PROVIDER: 'siliconflow',
            KADO_FREE_TRIAL_PROVIDER: 'kado',
        }.get(preset, '')

    @property
    def allowed_origins(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]

    @property
    def database_dsn(self) -> str | None:
        if self.database_url is None:
            return None
        return self.database_url.get_secret_value()

    @property
    def public_origin(self) -> str | None:
        if self.public_base_url is None:
            return None
        parsed = urlparse(self.public_base_url)
        return f"{parsed.scheme}://{parsed.netloc}"

    @property
    def auth_rate_limits(self) -> dict[str, int]:
        return {
            "register": self.auth_register_rate_limit,
            "resend_verification": self.auth_resend_rate_limit,
            "verify_email": self.auth_verify_rate_limit,
            "login": self.auth_login_rate_limit,
            "forgot_password": self.auth_forgot_rate_limit,
            "reset_password": self.auth_reset_rate_limit,
            "change_password": self.auth_change_password_rate_limit,
        }

    def absolute_path(self, value: Path) -> Path:
        if value.is_absolute():
            return value.resolve()
        return (PROJECT_ROOT / value).resolve()

    @property
    def database_path(self) -> Path:
        return self.absolute_path(self.db_path)

    @property
    def statute_database_path(self) -> Path:
        return self.absolute_path(self.statutes_db_path)

    @property
    def law_library_database_path(self) -> Path:
        return (self.absolute_path(self.law_library_db_path)
                if self.law_library_db_path is not None else self.statute_database_path)

    def with_local_law_library(self, root: Path, *, fallback: Path | None = None) -> Settings:
        if (
            self.deployment_mode != "local"
            or self.law_library_db_path is not None
            or self.statute_database_path != self.absolute_path(DEFAULT_STATUTES_DB_PATH)
        ):
            return self
        for candidate in (root / "data/law-library.db", fallback):
            if candidate is not None and candidate.is_file():
                return self.model_copy(update={"law_library_db_path": candidate.resolve()})
        return self

    @property
    def playbooks_path(self) -> Path:
        return self.absolute_path(self.playbook_dir)

    @property
    def templates_path(self) -> Path:
        return self.absolute_path(self.template_dir)

    @property
    def jurisdiction_path(self) -> Path:
        return self.absolute_path(self.jurisdiction_config_path)

    @property
    def attachment_temp_path(self) -> Path:
        return self.absolute_path(self.attachment_temp_dir)

    @property
    def logs_path(self) -> Path:
        return self.absolute_path(self.log_dir)

    @property
    def backup_staging_path(self) -> Path:
        return self.absolute_path(self.backup_staging_dir)


@lru_cache
def get_settings() -> Settings:
    return Settings().with_local_law_library(PROJECT_ROOT)
