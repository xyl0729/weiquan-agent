from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.agent.errors import ProviderError
from app.config import Settings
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
    assert settings.is_anonymous_trial_enabled() is True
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
