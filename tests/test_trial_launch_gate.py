from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.agent.errors import ProviderError
from app.config import (
    OPENROUTER_FREE_TRIAL_PROVIDER,
    PROJECT_ROOT,
    Settings,
)
from app.integrations.directmail import InMemoryMailSender
from app.main import create_app
from app.providers.catalog import ProviderCatalog, ProviderResolver
from app.providers.fake import FakeProvider
from app.providers.qwen import QWEN_PLATFORM_MODELS
from tests.test_config import production_values
from tests.test_consult_stream import parse_events
from tests.test_pipeline import make_pipeline


ORIGIN = "http://testserver"
PRIVACY_VERSION = "2026-08-10"
CUSTOM_PROFILE = {
    "base_url": "https://api.openai.com/v1",
    "model": "gpt-6.1-sol",
    "api_key": "trial-forbidden-custom-key",
    "data_processing_accepted": True,
}


def test_production_trial_requires_the_free_key_and_cannot_fall_back(tmp_path: Path) -> None:
    values = production_values(tmp_path)
    values.update(rollout_stage="public", public_launch_approved=True,
                  llm_fallback_providers="qwen_flash,deepseek", qwen_api_key="qwen-key")
    settings = Settings(**values)
    assert not settings.is_anonymous_trial_enabled()

    settings = Settings(**values, openrouter_api_key="free-key")
    assert settings.is_anonymous_trial_enabled()
    assert settings.trial_preset_provider_id() == "openrouter_free"
    provider = ProviderResolver.from_settings(settings).resolve_trial("openrouter_free")
    assert provider.reviewer_provider is None
    payload = provider._prepare_request_payload({"model": "paid-model"})
    assert payload["model"] == "nvidia/nemotron-3.5-super-vl:free"
    assert payload["provider"]["max_price"] == {"prompt": 0, "completion": 0, "request": 0}
    assert payload["provider"]["allow_fallbacks"] is False


def test_production_kado_trial_requires_its_own_key_and_cannot_fall_back(tmp_path):
    from app.privacy.policy import load_privacy_policy

    values = production_values(tmp_path)
    values.update(
        rollout_stage="public",
        public_launch_approved=True,
        trial_llm_provider="kado_free",
        deepseek_api_key="platform-deepseek",
        qwen_api_key="platform-qwen",
        openrouter_api_key="other-free-key",
        llm_fallback_providers="deepseek,qwen_flash",
        content_review_provider="qwen",
    )
    assert not Settings(**values).is_anonymous_trial_enabled()
    settings = Settings(**values, kado_trial_api_key="free-kado-key", kado_trial_stream_budget_seconds=150)
    assert settings.is_anonymous_trial_enabled()
    assert settings.trial_review_provider_id() == "kado_free"
    assert settings.trial_consent_scope() == "kado"
    assert "Kado" in load_privacy_policy(version="test", trial_provider="kado_free").text

    requests = []

    def reject(request):
        requests.append(request)
        return httpx.Response(429, json={"error": {"code": "rate_limit"}})

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reject)) as client:
            resolver = ProviderResolver.from_settings(settings, client=client)
            provider = resolver.resolve_trial("kado_free")
            assert provider._total_timeout == 150
            assert provider.reviewer_provider is None
            assert provider.content_review_enabled and provider.supports_compact_review
            with pytest.raises(ProviderError, match="限流"):
                await provider._request({
                    "model": "deepseek",
                    "models": ["deepseek"],
                    "messages": [{"role": "user", "content": "示例"}],
                    "max_tokens": 256,
                })

    asyncio.run(exercise())
    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == "https://api.kado.so/v1/chat/completions"
    assert request.headers["x-api-key"] == "free-kado-key"
    assert request.headers["x-kado-web-search"] == "off"
    assert "Authorization" not in request.headers
    body = json.loads(request.content)
    assert body["model"] == "kado" and "models" not in body
    assert body["safety_identifier"] == "weiquan_anonymous_trial"


def test_explicit_paid_deepseek_trial_uses_only_official_flash_and_refreshes_consent(tmp_path):
    from app.privacy.policy import load_privacy_policy

    values = production_values(tmp_path)
    values.update(
        rollout_stage="public",
        public_launch_approved=True,
        trial_llm_provider="deepseek",
        deepseek_api_key="production-deepseek-key",
        deepseek_model="deepseek-v4-pro",
        qwen_api_key="production-qwen-key",
        content_review_provider="qwen",
        llm_fallback_providers="qwen",
    )
    settings = Settings(**values, trial_allow_paid_deepseek=True)
    assert settings.is_anonymous_trial_enabled()
    assert settings.trial_review_provider_id() == "deepseek"
    assert settings.trial_consent_scope() == "deepseek"
    assert "DeepSeek 官方 Flash" in load_privacy_policy(version="test", trial_provider="deepseek").text

    recorded: list[dict[str, Any]] = []
    result, resolver = _run_production_trial_consult(tmp_path, settings=settings, recorded=recorded)
    assert not result.degraded
    assert {call["host"] for call in recorded} == {"api.deepseek.com"}
    assert {call["body"]["model"] for call in recorded} == {"deepseek-flash"}
    assert {"composition", "review"} <= {call["stage"] for call in recorded}
    assert resolver.resolve_trial("deepseek").reviewer_provider is None
    with pytest.raises(ProviderError):
        resolver.resolve_trial("qwen")

    failed_requests: list[dict[str, Any]] = []
    with pytest.raises(ProviderError):
        _run_production_trial_consult(
            tmp_path,
            settings=settings.model_copy(update={"llm_max_retries": 0}),
            recorded=failed_requests,
            fail_first_host="api.deepseek.com",
        )
    assert [call["host"] for call in failed_requests] == ["api.deepseek.com"]


def test_production_can_explicitly_select_the_siliconflow_promotion_and_stops_at_expiry(tmp_path, monkeypatch):
    from app import config
    from app.privacy.policy import load_privacy_policy
    from app.agent.errors import ProviderUnavailableError

    values = production_values(tmp_path)
    values.update(rollout_stage='public', public_launch_approved=True,
                  llm_fallback_providers='deepseek', siliconflow_trial_api_key='trial-key')
    monkeypatch.setattr(config, 'SILICONFLOW_TRIAL_FREE_UNTIL', datetime.now(UTC) + timedelta(hours=1), raising=False)
    assert not Settings(**values).is_anonymous_trial_enabled()
    settings = Settings(**values, trial_llm_provider='siliconflow_free')
    assert settings.is_anonymous_trial_enabled()
    assert settings.trial_review_provider_id() == settings.trial_preset_provider_id() == 'siliconflow_free'
    assert settings.trial_consent_scope() == 'siliconflow'
    assert Settings(**values).trial_consent_scope() == 'openrouter'
    assert '硅基流动' in load_privacy_policy(version='test', trial_provider='siliconflow_free').text
    assert 'OpenRouter' in load_privacy_policy(version='test').text

    async def check():
        transport = httpx.MockTransport(lambda request: pytest.fail('expired route sent an upstream request'))
        async with httpx.AsyncClient(transport=transport) as client:
            resolver = ProviderResolver.from_settings(settings, client=client)
            provider = resolver.resolve_trial('siliconflow_free')
            assert provider.reviewer_provider is None
            assert provider._endpoint == 'https://api.siliconflow.cn/v1/chat/completions'
            request = provider._prepare_request_payload({'model': 'paid', 'models': ['paid']})
            assert request['model'] == 'XingChenAGI/Xing4.1-Preview' and request['enable_thinking'] is False
            assert 'models' not in request
            monkeypatch.setattr(config, 'SILICONFLOW_TRIAL_FREE_UNTIL', datetime.now(UTC))
            assert not settings.is_anonymous_trial_enabled()
            with pytest.raises(ProviderUnavailableError):
                resolver.resolve_trial('siliconflow_free')
            with pytest.raises(ProviderUnavailableError):
                await provider._request({'messages': [{'role': 'user', 'content': '示例'}]})

    asyncio.run(check())


class NamedFakeProvider(FakeProvider):
    def __init__(self, name: str, model: str, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.name = name
        self.model = model


def _build_multi_provider_pipeline(
    tmp_path: Path,
    *,
    deployment_mode: str = "test",
    rollout_stage: str = "public",
    public_launch_approved: bool = False,
    anonymous_trial_enabled: bool | None = None,
    llm_provider: str = "qwen_kimi",
    trial_llm_provider: str | None = None,
    llm_fallback_providers: str = "",
    deepseek_error: Exception | None = None,
):
    pipeline, store = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(
        update={
            "deployment_mode": deployment_mode,
            "rollout_stage": rollout_stage,
            "public_launch_approved": public_launch_approved,
            "anonymous_trial_enabled": anonymous_trial_enabled,
            "public_base_url": ORIGIN,
            "cors_origins": ORIGIN,
            "privacy_policy_version": PRIVACY_VERSION,
            "llm_provider": llm_provider,
            "trial_llm_provider": trial_llm_provider,
            "llm_fallback_providers": llm_fallback_providers,
            "deepseek_api_key": SecretStr("deepseek-test-key"),
            "qwen_api_key": SecretStr("qwen-test-key"),
            "zhipu_api_key": SecretStr("zhipu-test-key"),
        }
    )
    providers: dict[str, FakeProvider] = {
        "deepseek": NamedFakeProvider(
            "deepseek",
            settings.deepseek_model,
            error=deepseek_error,
        ),
        "qwen": NamedFakeProvider("qwen", settings.qwen_model),
        "zhipu": NamedFakeProvider("zhipu", "glm-4.7-flash"),
    }
    for provider_id, model in QWEN_PLATFORM_MODELS.items():
        providers[provider_id] = NamedFakeProvider("qwen", model)
    if deployment_mode != "production":
        providers["fake"] = FakeProvider()
    catalog = ProviderCatalog.from_settings(settings)
    resolver = ProviderResolver(
        catalog,
        providers,
        fallback_provider_ids=settings.fallback_provider_ids,
    )
    pipeline.settings = settings
    pipeline.provider_resolver = resolver
    pipeline.provider = resolver.resolve()
    return pipeline, store, providers, settings


@pytest.mark.parametrize(
    (
        "deployment_mode",
        "rollout_stage",
        "public_launch_approved",
        "anonymous_trial_enabled",
        "expected",
    ),
    [
        ("production", "internal", False, None, False),
        ("production", "internal", True, True, False),
        ("production", "invited", False, None, False),
        ("production", "invited", True, True, False),
        ("production", "public", False, None, False),
        ("production", "public", False, True, False),
        ("production", "public", True, False, False),
        ("production", "public", True, None, True),
        ("production", "public", True, True, True),
        ("test", "internal", False, None, False),
        ("test", "internal", False, True, False),
        ("test", "invited", False, None, False),
        ("test", "invited", False, True, False),
        ("test", "public", False, None, True),
        ("test", "public", False, True, True),
        ("test", "public", False, False, False),
        ("local", "internal", False, None, True),
        ("local", "internal", False, True, True),
        ("local", "internal", False, False, False),
    ],
)
def test_anonymous_trial_enabled_truth_table(
    deployment_mode: str,
    rollout_stage: str,
    public_launch_approved: bool,
    anonymous_trial_enabled: bool | None,
    expected: bool,
) -> None:
    settings = Settings(_env_file=None).model_copy(
        update={
            "deployment_mode": deployment_mode,
            "rollout_stage": rollout_stage,
            "public_launch_approved": public_launch_approved,
            "anonymous_trial_enabled": anonymous_trial_enabled,
            "deepseek_api_key": SecretStr("deepseek-test-key"),
            "openrouter_api_key": SecretStr("free-test-key"),
        }
    )
    assert settings.is_anonymous_trial_enabled() is expected


def test_env_parsing_for_anonymous_trial_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANONYMOUS_TRIAL_ENABLED", "   ")
    assert Settings(_env_file=None).anonymous_trial_enabled is None

    monkeypatch.setenv("ANONYMOUS_TRIAL_ENABLED", "false")
    disabled = Settings(_env_file=None)
    assert disabled.anonymous_trial_enabled is False
    assert disabled.is_anonymous_trial_enabled() is False

    monkeypatch.setenv("ANONYMOUS_TRIAL_ENABLED", "true")
    enabled = Settings(_env_file=None)
    assert enabled.anonymous_trial_enabled is True
    assert enabled.is_anonymous_trial_enabled() is True


def test_production_settings_validate_explicit_trial_provider_secret(
    tmp_path: Path,
) -> None:
    values = production_values(tmp_path)
    values.update(
        rollout_stage="public",
        public_launch_approved=True,
        trial_llm_provider="qwen_flash",
        qwen_api_key=None,
    )
    with pytest.raises(ValueError, match="QWEN_API_KEY"):
        Settings(**values)

    values["qwen_api_key"] = "production-qwen-key"
    settings = Settings(**values)
    assert settings.is_anonymous_trial_enabled() is False
    assert settings.trial_preset_provider_id() == "qwen_flash"


@pytest.mark.parametrize(
    (
        "deployment_mode",
        "rollout_stage",
        "public_launch_approved",
        "anonymous_trial_enabled",
    ),
    [
        ("production", "internal", False, None),
        ("production", "invited", False, None),
        ("production", "public", False, None),
        ("production", "public", True, False),
        ("test", "internal", False, None),
        ("test", "invited", False, None),
        ("test", "public", False, False),
        ("local", "internal", False, False),
    ],
)
def test_closed_trial_gate_blocks_all_trial_endpoints_and_runtime_config(
    tmp_path: Path,
    deployment_mode: str,
    rollout_stage: str,
    public_launch_approved: bool,
    anonymous_trial_enabled: bool | None,
) -> None:
    pipeline, store, providers, settings = _build_multi_provider_pipeline(
        tmp_path,
        deployment_mode=deployment_mode,
        rollout_stage=rollout_stage,
        public_launch_approved=public_launch_approved,
        anonymous_trial_enabled=anonymous_trial_enabled,
        llm_provider="deepseek",
    )
    application = create_app(settings, pipeline=pipeline)
    client = TestClient(application)
    runtime = client.get("/api/runtime-config")
    runtime_limits = client.get("/api/runtime-config?include_limits=true")
    assert runtime.status_code == 200
    assert runtime.json()["anonymous_trial_enabled"] is False
    assert runtime_limits.status_code == 200
    assert runtime_limits.json()["anonymous_trial_enabled"] is False

    started = client.post(
        "/api/trial/start",
        headers={"Origin": ORIGIN},
        json={
            "privacy_version": PRIVACY_VERSION,
            "privacy_accepted": True,
        },
    )
    consult_json = client.post(
        "/api/trial/consult",
        headers={"Origin": ORIGIN},
        json={"message": "房东无故克扣押金"},
    )
    consult_sse = client.post(
        "/api/trial/consult/stream",
        headers={"Origin": ORIGIN},
        json={"message": "房东无故克扣押金"},
    )

    for response in (started, consult_json, consult_sse):
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "trial_unavailable"
        assert "set-cookie" not in response.headers
        assert "application/json" in response.headers["content-type"]

    assert store.list_sessions() == []
    assert all(provider.extraction_calls == 0 for provider in providers.values())
    assert getattr(application.state, "trial_identity_manager", None) is None


def test_test_public_allows_trial_and_exposes_runtime_flag(
    tmp_path: Path,
) -> None:
    pipeline, _, providers, settings = _build_multi_provider_pipeline(
        tmp_path,
        deployment_mode="test",
        rollout_stage="public",
        llm_provider="qwen_kimi",
    )
    with TestClient(create_app(settings, pipeline=pipeline)) as client:
        runtime = client.get("/api/runtime-config")
        assert runtime.status_code == 200
        assert runtime.json() == {
            "identity_mode": "account",
            "anonymous_trial_enabled": True,
        }
        started = client.post(
            "/api/trial/start",
            headers={"Origin": ORIGIN},
            json={
                "privacy_version": PRIVACY_VERSION,
                "privacy_accepted": True,
            },
        )
        assert started.status_code == 200
        assert started.json()["quota"]["remaining_total"] == 5

        consulted = client.post(
            "/api/trial/consult",
            headers={"Origin": ORIGIN},
            json={"message": "房东扣留押金两千元"},
        )
        assert consulted.status_code == 200
        assert consulted.json()["usage"]["provider"] == "deepseek"
        assert consulted.json()["usage"]["model"] == "deepseek-flash"
        assert consulted.json()["quota"]["remaining_total"] == 4

    assert providers["deepseek"].extraction_calls == 1
    assert providers["qwen_kimi"].extraction_calls == 0
    assert providers["qwen_glm"].extraction_calls == 0
    assert providers["zhipu"].extraction_calls == 0


@pytest.mark.parametrize("endpoint", ["/api/trial/consult", "/api/trial/consult/stream"])
@pytest.mark.parametrize(
    ("extra_payload", "expected_status", "expected_code"),
    [
        ({"provider_id": "qwen"}, 403, "trial_model_selection_forbidden"),
        ({"provider_id": "qwen_flash"}, 403, "trial_model_selection_forbidden"),
        ({"provider_id": "fake"}, 403, "trial_model_selection_forbidden"),
        ({"provider_id": "qwen_kimi"}, 422, "request_validation"),
        ({"provider_id": "qwen_glm"}, 422, "request_validation"),
        ({"provider_id": "zhipu"}, 422, "request_validation"),
        ({"provider_id": "unlisted"}, 422, "request_validation"),
        ({"custom_provider": CUSTOM_PROFILE}, 422, "request_validation"),
        ({"reasoning_enabled": True}, 422, "request_validation"),
    ],
)
def test_trial_consult_json_and_sse_reject_model_overrides_with_zero_calls(
    tmp_path: Path,
    endpoint: str,
    extra_payload: dict[str, object],
    expected_status: int,
    expected_code: str,
) -> None:
    pipeline, _, providers, settings = _build_multi_provider_pipeline(
        tmp_path,
        deployment_mode="test",
        rollout_stage="public",
        llm_provider="qwen_kimi",
    )
    application = create_app(settings, pipeline=pipeline)
    with TestClient(application) as client:
        started = client.post(
            "/api/trial/start",
            headers={"Origin": ORIGIN},
            json={
                "privacy_version": PRIVACY_VERSION,
                "privacy_accepted": True,
            },
        )
        assert started.status_code == 200
        identity_id = started.json()["identity_id"]
        manager = application.state.trial_identity_manager
        manager.activate_for_consult = Mock(wraps=manager.activate_for_consult)

        response = client.post(
            endpoint,
            headers={"Origin": ORIGIN},
            json={"message": "房东无理由扣除押金", **extra_payload},
        )
        assert response.status_code == expected_status
        assert response.json()["detail"]["code"] == expected_code
        assert "application/json" in response.headers["content-type"]
        assert manager.activate_for_consult.call_count == 0
        assert (
            application.state.quota_service.trial_status(
                identity_id
            ).remaining_total
            == 5
        )
        assert all(
            provider.extraction_calls == 0 for provider in providers.values()
        )


def test_trial_stream_default_and_explicit_preset_use_single_low_cost_model(
    tmp_path: Path,
) -> None:
    pipeline, _, providers, settings = _build_multi_provider_pipeline(
        tmp_path,
        deployment_mode="test",
        rollout_stage="public",
        llm_provider="qwen_glm",
    )
    with TestClient(create_app(settings, pipeline=pipeline)) as client:
        assert (
            client.post(
                "/api/trial/start",
                headers={"Origin": ORIGIN},
                json={
                    "privacy_version": PRIVACY_VERSION,
                    "privacy_accepted": True,
                },
            ).status_code
            == 200
        )

        default_stream = parse_events(
            client.post(
                "/api/trial/consult/stream",
                headers={"Origin": ORIGIN},
                json={"message": "房东不退两千元押金"},
            ).text
        )
        explicit_preset_stream = parse_events(
            client.post(
                "/api/trial/consult/stream",
                headers={"Origin": ORIGIN},
                json={
                    "message": "押金合同里没写可以扣款",
                    "provider_id": "deepseek",
                },
            ).text
        )

        assert default_stream[-1][0] == "result"
        assert default_stream[-1][1]["usage"]["provider"] == "deepseek"
        assert default_stream[-1][1]["usage"]["model"] == "deepseek-flash"
        assert default_stream[-1][1]["quota"]["remaining_total"] == 4

        assert explicit_preset_stream[-1][0] == "result"
        assert explicit_preset_stream[-1][1]["usage"]["provider"] == "deepseek"
        assert explicit_preset_stream[-1][1]["quota"]["remaining_total"] == 3

    assert providers["deepseek"].extraction_calls == 2
    assert providers["qwen_glm"].extraction_calls == 0
    assert providers["qwen_kimi"].extraction_calls == 0
    assert providers["zhipu"].extraction_calls == 0


def test_trial_controlled_fallback_excludes_high_cost_and_undisclosed_models(
    tmp_path: Path,
) -> None:
    pipeline, _, providers, settings = _build_multi_provider_pipeline(
        tmp_path,
        deployment_mode="test",
        rollout_stage="public",
        llm_provider="deepseek",
        llm_fallback_providers="qwen_kimi,qwen_glm,zhipu,qwen_flash",
        deepseek_error=ProviderError("provider_timeout", retryable=True),
    )
    with TestClient(create_app(settings, pipeline=pipeline)) as client:
        assert (
            client.post(
                "/api/trial/start",
                headers={"Origin": ORIGIN},
                json={
                    "privacy_version": PRIVACY_VERSION,
                    "privacy_accepted": True,
                },
            ).status_code
            == 200
        )
        consulted = client.post(
            "/api/trial/consult",
            headers={"Origin": ORIGIN},
            json={"message": "房东不退押金"},
        )
        assert consulted.status_code == 200
        assert consulted.json()["usage"]["provider"] == "qwen"
        assert consulted.json()["usage"]["model"] == "qwen3.8-flash"

    assert providers["deepseek"].extraction_calls == 1
    assert providers["qwen_flash"].extraction_calls == 1
    assert providers["qwen_kimi"].extraction_calls == 0
    assert providers["qwen_glm"].extraction_calls == 0
    assert providers["zhipu"].extraction_calls == 0


def _chat_completion_response(
    content: str,
    *,
    request_id: str,
    prompt_tokens: int = 80,
    completion_tokens: int = 40,
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": request_id,
            "choices": [{"message": {"content": content}}],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        },
    )


def _build_trial_mock_transport(
    recorded: list[dict[str, Any]],
    *,
    fail_first_host: str | None = None,
) -> httpx.MockTransport:
    failed_once = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal failed_once
        body = json.loads(request.content)
        messages = body.get("messages", [])
        system_text = messages[0].get("content", "") if messages else ""
        user_text = messages[1].get("content", "") if len(messages) > 1 else ""
        stage = "unknown"
        parsed_user: dict[str, Any] | None = None
        try:
            candidate_json = json.loads(user_text)
            if isinstance(candidate_json, dict):
                parsed_user = candidate_json
        except ValueError:
            parsed_user = None

        if "allowed_topic_ids" in system_text:
            stage = "extraction"
        elif parsed_user is not None and "units" in parsed_user and "sources" in parsed_user:
            stage = "review"
        elif parsed_user is not None and "current_message" in parsed_user:
            stage = "composition"

        recorded.append(
            {
                "stage": stage,
                "url": str(request.url),
                "host": request.url.host,
                "auth": request.headers.get("authorization"),
                "body": body,
            }
        )

        if fail_first_host and not failed_once and request.url.host == fail_first_host:
            failed_once = True
            raise httpx.ReadTimeout("simulated primary timeout", request=request)

        if stage == "extraction":
            return _chat_completion_response(
                json.dumps(
                    {
                        "candidate_topic_id": "unknown",
                        "topic_label": "退租押金纠纷",
                        "turn_intent": "question",
                        "facts": {
                            "counterparty": "房东",
                            "amount": "2000元",
                            "harm": "合同到期搬走后房东一直不退押金",
                            "request": "要求房东退还2000元押金",
                        },
                        "unknown_slots": [],
                        "risk_flags": [],
                        "explicit_question": "我现在该怎么办？",
                        "confidence": 0.9,
                    },
                    ensure_ascii=False,
                ),
                request_id=f"req-{len(recorded)}",
            )

        if stage == "composition" and parsed_user is not None:
            allowed_actions = parsed_user.get("allowed_actions") or []
            evidence_targets = parsed_user.get("evidence_targets") or []
            letter_body = parsed_user.get("letter_draft")
            if letter_body is None and parsed_user.get("communication_requested"):
                letter_body = (
                    "您好，合同到期搬走后2000元押金尚未退还，"
                    "请书面告知预计退还时间和处理联系人。"
                )
            return _chat_completion_response(
                json.dumps(
                    {
                        "direct_reply": (
                            "可以先向房东书面询问合同到期搬走后未退还押金的原因和预计时间，"
                            "并保留合同与沟通记录以便进一步核对。"
                        ),
                        "actions": allowed_actions[:1] or ["先向对方书面确认未退还押金的原因及时间"],
                        "evidence": evidence_targets[:1] or ["保留合同及沟通记录"],
                        "next_question": parsed_user.get("one_allowed_next_question"),
                        "used_statute_ids": [],
                        "letter_body": letter_body,
                    },
                    ensure_ascii=False,
                ),
                request_id=f"req-{len(recorded)}",
            )

        if stage == "review" and parsed_user is not None:
            sources_by_id = {
                src["source_id"]: src
                for src in parsed_user.get("sources", [])
                if isinstance(src, dict) and "source_id" in src
            }
            fallback_source = next(iter(sources_by_id.values()))
            raw_sources = [
                src
                for src in sources_by_id.values()
                if src.get("role")
                in {
                    "user_statement",
                    "material_statement",
                    "opponent_material",
                    "historical_user_statement",
                }
            ]
            units_payload = []
            for unit in parsed_user.get("units", []):
                groups = unit.get("required_source_groups") or []
                allowed = unit.get("allowed_source_ids") or []
                chosen_refs: list[dict[str, Any]] = []
                seen_ref_keys: set[tuple[str, str | None, str]] = set()

                def _add_ref(
                    sid: str,
                    *,
                    excerpt_id: str | None = None,
                ) -> None:
                    src = sources_by_id.get(sid, fallback_source)
                    excerpts = src.get("excerpts") or []
                    chosen_excerpt_id = excerpt_id
                    if chosen_excerpt_id is None and excerpts:
                        chosen_excerpt_id = excerpts[0].get("excerpt_id")
                    quote = (
                        None
                        if chosen_excerpt_id is not None
                        else (src.get("text") or fallback_source.get("text") or "")[:20]
                    )
                    key = (src["source_id"], chosen_excerpt_id, quote or "")
                    if key not in seen_ref_keys:
                        seen_ref_keys.add(key)
                        chosen_refs.append(
                            {
                                "source_id": src["source_id"],
                                "quote": quote,
                                "excerpt_id": chosen_excerpt_id,
                            }
                        )

                for group in groups:
                    if group:
                        _add_ref(group[0])
                coverage = unit.get("coverage_source")
                if isinstance(coverage, list) and len(coverage) == 2:
                    _add_ref(coverage[0], excerpt_id=coverage[1])
                if not chosen_refs:
                    _add_ref(allowed[0] if allowed else fallback_source["source_id"])
                if any(
                    sources_by_id.get(r["source_id"], {}).get("role") == "extracted_fact"
                    for r in chosen_refs
                ):
                    raw_allowed = [
                        src
                        for src in raw_sources
                        if not allowed or src["source_id"] in allowed
                    ]
                    if raw_allowed:
                        _add_ref(raw_allowed[0]["source_id"])
                units_payload.append(
                    {
                        "unit_id": unit["unit_id"],
                        "status": "supported",
                        "references": chosen_refs,
                        "category": None,
                        "explanation": "",
                    }
                )
            return _chat_completion_response(
                json.dumps(
                    {
                        "units": units_payload,
                        "unresolved_needs": [],
                        "comparisons": [],
                    },
                    ensure_ascii=False,
                ),
                request_id=f"req-{len(recorded)}",
            )

        raise AssertionError(f"Unexpected mock request stage={stage!r} url={request.url}")

    return httpx.MockTransport(handler)


def _run_production_trial_consult(
    tmp_path: Path,
    *,
    settings: Settings,
    recorded: list[dict[str, Any]],
    fail_first_host: str | None = None,
) -> tuple[Any, ProviderResolver]:
    pipeline, _ = make_pipeline(tmp_path)

    async def exercise():
        async with httpx.AsyncClient(
            transport=_build_trial_mock_transport(
                recorded,
                fail_first_host=fail_first_host,
            )
        ) as client:
            resolver = ProviderResolver.from_settings(settings, client=client)
            pipeline.settings = settings
            pipeline.provider_resolver = resolver
            pipeline.provider = resolver.resolve()
            trial_provider = pipeline.trial_provider(settings.trial_preset_provider_id())
            result = await pipeline.consult(
                message="房东扣了我2000元押金，合同到期搬走后一直不退，我现在该怎么办？",
                owner_id="00000000-0000-4000-8000-000000000001",
                persist=False,
                provider_override=trial_provider,
            )
            return result, resolver

    return asyncio.run(asyncio.wait_for(exercise(), 10))


@pytest.mark.parametrize("with_qwen_credential", [True, False])
def test_p0_trial_uses_disclosed_review_even_with_an_unused_zhipu_key(
    tmp_path: Path,
    with_qwen_credential: bool,
) -> None:
    values = production_values(tmp_path)
    values.update(
        rollout_stage="public",
        public_launch_approved=True,
        llm_provider="deepseek",
        content_review_provider="qwen_kimi" if with_qwen_credential else None,
        deepseek_api_key="prod-deepseek-key",
        openrouter_api_key="prod-openrouter-test-key",
        qwen_api_key="prod-qwen-key" if with_qwen_credential else None,
        zhipu_api_key="prod-zhipu-key",
        statutes_db_path=PROJECT_ROOT / "data" / "statutes.db",
    )
    settings = Settings(**values)
    assert settings.is_anonymous_trial_enabled() is True

    recorded: list[dict[str, Any]] = []
    result, resolver = _run_production_trial_consult(
        tmp_path,
        settings=settings,
        recorded=recorded,
    )

    # A stored credential alone cannot enable an undisclosed model or reviewer.
    account_provider = resolver.resolve("deepseek")
    if with_qwen_credential:
        assert account_provider.reviewer_provider.name == "qwen"
    else:
        assert account_provider.reviewer_provider is None
    assert resolver.catalog.get("zhipu") is None

    # Every trial stage, including content review, uses the same locked free route.
    assert result.degraded is False
    hosts = [item["host"] for item in recorded]
    stages = [item["stage"] for item in recorded]
    assert set(hosts) == {"openrouter.ai"}
    assert "composition" in stages
    assert "review" in stages
    review_calls = [item for item in recorded if item["stage"] == "review"]
    assert len(review_calls) >= 1
    review_format = review_calls[0]["body"]["response_format"]
    assert review_format["type"] == "json_schema"
    review_schema = review_format["json_schema"]["schema"]
    assert set(review_schema["required"]) == set(review_schema["properties"])
    for item in recorded:
        assert item["body"]["model"] == "nvidia/nemotron-3.5-super-vl:free"
        assert item["body"]["provider"]["max_price"] == {"prompt": 0, "completion": 0, "request": 0}
        assert item["body"]["provider"]["allow_fallbacks"] is False


@pytest.mark.parametrize('trial_provider, host', [('openrouter_free', 'openrouter.ai'), ('siliconflow_free', 'api.siliconflow.cn')])
def test_production_trial_provider_failure_never_switches_to_platform_fallback(
    tmp_path: Path, monkeypatch, trial_provider, host,
) -> None:
    from app import config

    monkeypatch.setattr(config, 'SILICONFLOW_TRIAL_FREE_UNTIL', datetime.now(UTC) + timedelta(hours=1))
    values = production_values(tmp_path)
    values.update(
        rollout_stage="public",
        public_launch_approved=True,
        llm_provider="deepseek",
        llm_fallback_providers="qwen_kimi,qwen_glm,qwen_flash",
        llm_max_retries=0,
        content_review_provider="qwen_kimi",
        deepseek_api_key="prod-deepseek-key",
        qwen_api_key="prod-qwen-key",
        openrouter_api_key="prod-openrouter-test-key",
        siliconflow_trial_api_key="prod-siliconflow-test-key",
        trial_llm_provider=trial_provider,
        zhipu_api_key="prod-zhipu-key",
        statutes_db_path=PROJECT_ROOT / "data" / "statutes.db",
    )
    settings = Settings(**values)
    recorded: list[dict[str, Any]] = []
    with pytest.raises(ProviderError):
        _run_production_trial_consult(tmp_path, settings=settings, recorded=recorded,
                                      fail_first_host=host)
    assert [item["host"] for item in recorded] == [host]


@pytest.mark.parametrize("trial_provider_id", ["deepseek", "qwen", "qwen_flash"])
def test_legacy_trial_setting_cannot_send_production_traffic_to_paid_providers(
    tmp_path: Path, trial_provider_id: str,
) -> None:
    values = production_values(tmp_path)
    values.update(
        rollout_stage="public",
        public_launch_approved=True,
        llm_provider="deepseek",
        trial_llm_provider=trial_provider_id,
        deepseek_model="deepseek-v4-pro",
        qwen_model="glm-5.3",
        content_review_provider=None,
        deepseek_api_key="prod-deepseek-key",
        qwen_api_key="prod-qwen-key",
        openrouter_api_key="prod-openrouter-test-key",
        statutes_db_path=PROJECT_ROOT / "data" / "statutes.db",
    )
    settings = Settings(**values)
    assert not settings.is_anonymous_trial_enabled()
    resolver = ProviderResolver.from_settings(settings)

    # Account-level resolvers preserve operator free-form model overrides.
    assert resolver.resolve("deepseek").model == "deepseek-v4-pro"
    assert resolver.resolve("qwen").model == "glm-5.3"

    with pytest.raises(ProviderError):
        resolver.resolve_trial(trial_provider_id)
    assert resolver.resolve_trial(OPENROUTER_FREE_TRIAL_PROVIDER).reviewer_provider is None


def test_p2_trial_enabled_requires_disclosed_credentials_when_only_zhipu_configured(
    tmp_path: Path,
) -> None:
    values = production_values(tmp_path)
    values.update(
        rollout_stage="public",
        public_launch_approved=True,
        llm_provider="zhipu",
        deepseek_api_key=None,
        qwen_api_key=None,
        zhipu_api_key="prod-zhipu-only-key",
        content_review_provider=None,
    )
    # Even a legacy Settings instance that bypassed startup validation cannot
    # enable anonymous trials with a credential for an undisclosed supplier.
    settings = Settings(**{**values, "deployment_mode": "test"}).model_copy(
        update={"deployment_mode": "production"},
    )
    assert settings.has_disclosed_trial_provider_credentials() is False
    assert settings.is_anonymous_trial_enabled() is False

    app = create_app(settings)
    client = TestClient(app)

    runtime = client.get("/api/runtime-config")
    assert runtime.status_code == 200
    assert runtime.json() == {
        "identity_mode": "account",
        "anonymous_trial_enabled": False,
    }

    started = client.post(
        "/api/trial/start",
        headers={"Origin": "https://weiquan.example.test"},
        json={
            "privacy_version": PRIVACY_VERSION,
            "privacy_accepted": True,
        },
    )
    assert started.status_code == 403
    assert started.json()["detail"]["code"] == "trial_unavailable"
    assert "set-cookie" not in started.headers


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_p2_legacy_web_skips_trial_start_on_boot_and_logout_when_trial_disabled(
    tmp_path: Path,
) -> None:
    from playwright.sync_api import expect, sync_playwright

    port = _pick_free_port()
    base_url = f"http://127.0.0.1:{port}"
    pipeline, _ = make_pipeline(tmp_path)
    settings = Settings(
        _env_file=None,
        deployment_mode="test",
        rollout_stage="public",
        anonymous_trial_enabled=False,
        public_base_url=base_url,
        cors_origins=base_url,
        llm_provider="fake",
        db_path=tmp_path / "legacy-disabled-trial.db",
        statutes_db_path=pipeline.settings.statutes_db_path,
        attachment_temp_dir=tmp_path / "legacy-attachments",
        privacy_policy_version=PRIVACY_VERSION,
    )
    pipeline.settings = settings
    application = create_app(
        settings,
        pipeline=pipeline,
        web_root=PROJECT_ROOT / "app" / "web",
    )

    server = uvicorn.Server(
        uvicorn.Config(
            application,
            host="127.0.0.1",
            port=port,
            log_level="error",
            access_log=False,
        )
    )
    server.install_signal_handlers = lambda: None
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                if (
                    httpx.get(
                        f"{base_url}/health",
                        timeout=0.5,
                        trust_env=False,
                    ).status_code
                    == 200
                ):
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            raise AssertionError("Legacy test server failed to start")

        # Seed a verified account through the real HTTP API for login/logout verification.
        email = "legacy-gate-user@example.com"
        password = "legacy-password-12345"
        with httpx.Client(
            base_url=base_url,
            headers={"Origin": base_url},
            trust_env=False,
        ) as http_client:
            reg = http_client.post(
                "/api/auth/register",
                json={
                    "email": email,
                    "password": password,
                    "privacy_version": PRIVACY_VERSION,
                    "privacy_accepted": True,
                },
            )
            assert reg.status_code == 202
            mailer = application.state.auth_mailer
            assert isinstance(mailer, InMemoryMailSender)
            code = mailer.verification_messages[-1][1]
            verified = http_client.post(
                "/api/auth/verify",
                json={"email": email, "code": code},
            )
            assert verified.status_code == 200

        trial_start_requests: list[str] = []
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.on(
                "request",
                lambda req: (
                    trial_start_requests.append(req.url)
                    if "/api/trial/start" in req.url
                    else None
                ),
            )
            try:
                # 1. Boot with anonymous_trial_enabled === false: must never call /api/trial/start.
                page.goto(base_url, wait_until="networkidle")
                expect(page.locator("#app")).to_have_attribute(
                    "data-identity",
                    "login_required",
                )
                expect(page.locator("#app")).to_have_attribute(
                    "data-anonymous-trial",
                    "false",
                )
                expect(page.locator("#trial-strip-title")).to_have_text(
                    "当前仅限受邀/已注册账户登录使用"
                )
                expect(page.locator("#quota-summary")).to_have_text(
                    "仅限受邀/已注册账户登录"
                )
                expect(page.locator("#new-message")).to_be_disabled()
                expect(page.locator("#new-send")).to_be_disabled()
                expect(page.locator("#trial-again")).to_be_hidden()
                assert trial_start_requests == []

                # 2. Log in via the login guidance button, then log out: must still never call /api/trial/start.
                page.locator("#trial-login").click()
                page.locator("#auth-email").fill(email)
                page.locator("#auth-password").fill(password)
                page.locator("#auth-submit").click()
                expect(page.locator("#app")).to_have_attribute(
                    "data-identity",
                    "authenticated",
                )
                expect(page.locator("#new-message")).to_be_enabled()

                page.locator("#account-button").click()
                page.locator("#auth-logout").click()
                expect(page.locator("#app")).to_have_attribute(
                    "data-identity",
                    "login_required",
                )
                expect(page.locator("#trial-strip-title")).to_have_text(
                    "当前仅限受邀/已注册账户登录使用"
                )
                expect(page.locator("#new-message")).to_be_disabled()
                expect(page.locator("#new-send")).to_be_disabled()
                assert trial_start_requests == []
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
