import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.main import create_app
from app.providers.catalog import ProviderCatalog, ProviderResolver
from app.providers.factory import create_provider
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline
from tests.test_providers import deepseek_response


def test_qwen_is_a_server_configured_platform_provider_with_a_secret_free_catalog():
    settings = Settings(_env_file=None, llm_provider="qwen", qwen_api_key="server-qwen-sentinel")
    catalog = ProviderCatalog.from_settings(settings)
    assert catalog.default_provider_id == "qwen"
    entry = catalog.get("qwen")
    assert entry.available and entry.model == "qwen3.8-27b"
    public = json.dumps([e.model_dump() for e in catalog.public_entries])
    assert "server-qwen-sentinel" not in public
    assert sum(e.is_default for e in catalog.public_entries) == 1


def test_qwen_factory_uses_its_own_credential_and_vendor_parameters():
    requests = []
    def handler(request):
        requests.append(request)
        return deepseek_response('{"ok":true}')
    async def exercise():
        settings = Settings(_env_file=None, llm_provider="qwen", qwen_api_key="server-qwen-sentinel")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = create_provider(settings, client=client)
            assert provider.name == "qwen"
            assert await provider.test_connection()
    asyncio.run(exercise())
    assert len(requests) == 1
    assert requests[0].headers["Authorization"] == "Bearer server-qwen-sentinel"
    assert str(requests[0].url) == "https://maas.qianwenaiapi.com/compatible-mode/v1/chat/completions"
    body = json.loads(requests[0].content)
    assert body["model"] == "qwen3.8-27b" and body["enable_thinking"] is False


def test_qwen_blank_secret_is_unavailable_instead_of_a_silent_fallback():
    settings = Settings(_env_file=None, qwen_api_key="   ")
    assert settings.qwen_api_key is None
    assert not ProviderCatalog.from_settings(settings).get("qwen").available


class QwenFake(FakeProvider):
    name = "qwen"
    model = "qwen3.8-27b"


def test_platform_selection_is_per_request_and_never_requires_browser_key(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(update={"qwen_api_key": SecretStr("server-qwen-sentinel")})
    pipeline.settings = settings
    pipeline.provider_resolver = ProviderResolver(ProviderCatalog.from_settings(settings),
        {"fake": pipeline.provider, "qwen": QwenFake()})
    with TestClient(create_app(settings, pipeline=pipeline)) as client:
        catalog = client.get("/api/providers")
        assert catalog.status_code == 200 and "server-qwen-sentinel" not in catalog.text
        chosen = client.post("/api/consult", json={"message": "房东不退押金怎么办？", "provider_id": "qwen"})
        assert chosen.status_code == 200
        assert chosen.json()["usage"]["provider"] == "qwen"
        default = client.post("/api/consult", json={"message": "房东不退押金怎么办？"})
        assert default.status_code == 200 and default.json()["usage"]["provider"] == "fake"
        assert "server-qwen-sentinel" not in chosen.text
        assert b"server-qwen-sentinel" not in settings.database_path.read_bytes()
        assert client.post("/api/consult", json={"message": "test", "provider_id": "unlisted"}).status_code == 422
        conflicting = client.post("/api/consult", json={"message": "test", "provider_id": "qwen",
            "custom_provider": {"base_url": "https://api.deepseek.com", "model": "deepseek-flash", "api_key": "browser-fixture", "data_processing_accepted": True}})
        assert conflicting.status_code == 422


def test_production_qwen_default_requires_qwen_key_instead_of_deepseek_key(tmp_path):
    from tests.test_config import production_values
    values = production_values(tmp_path)
    values.update(llm_provider="qwen", deepseek_api_key=None, qwen_api_key="server-qwen-sentinel")
    settings = Settings(**values)
    assert ProviderCatalog.from_settings(settings).default_provider_id == "qwen"
    assert all(e.id != "fake" for e in ProviderCatalog.from_settings(settings).public_entries)
    values["qwen_api_key"] = None
    with pytest.raises(ValueError, match="QWEN_API_KEY"):
        Settings(**values)


@pytest.mark.parametrize("url", ["http://maas.qianwenaiapi.com/compatible-mode/v1", "https://user:private@maas.qianwenaiapi.com/compatible-mode/v1"])
def test_production_qwen_rejects_insecure_or_credential_bearing_endpoint(tmp_path, url):
    from tests.test_config import production_values
    values = production_values(tmp_path)
    values["qwen_base_url"] = url
    with pytest.raises(ValueError, match="QWEN_BASE_URL"):
        Settings(**values)


def platform_pipeline(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    pipeline.settings = pipeline.settings.model_copy(update={"qwen_api_key": SecretStr("server-qwen-sentinel")})
    pipeline.provider_resolver = ProviderResolver(ProviderCatalog.from_settings(pipeline.settings),
        {"fake": pipeline.provider, "qwen": QwenFake()})
    return pipeline, store


def test_platform_qwen_still_charges_registered_quota(tmp_path):
    from app.deps import get_consultation_pipeline
    from tests.test_auth_api import ORIGIN, _client, _register_and_verify
    pipeline, store = platform_pipeline(tmp_path)
    client, mailer = _client()
    client.app.state.session_store = store
    client.app.dependency_overrides[get_consultation_pipeline] = lambda: pipeline
    _register_and_verify(client, mailer)
    client.post("/api/auth/login", headers={"Origin": ORIGIN}, json={"email":"user@example.com","password":"password-12345"})
    csrf = client.get("/api/auth/csrf").json()["csrf_token"]
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
    client.post("/api/privacy/accept", headers=headers, json={"policy_version":"2026-08-10","context":"consultation"})
    before = client.get("/api/auth/me").json()["quota"]["remaining_daily"]
    response = client.post("/api/consult", headers=headers, json={"message":"房东不退押金怎么办？","provider_id":"qwen"})
    assert response.status_code == 200 and response.json()["usage"]["provider"] == "qwen"
    assert response.json()["quota"]["remaining_daily"] == before - 1


def test_trial_platform_selection_is_explicit_and_keeps_trial_quota(tmp_path):
    from tests.test_trial_api import ORIGIN
    pipeline, store = platform_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(update={"public_base_url":ORIGIN,"cors_origins":ORIGIN,"privacy_policy_version":"2026-08-10"})
    pipeline.settings = settings
    with TestClient(create_app(settings, pipeline=pipeline)) as client:
        start = client.post("/api/trial/start", headers={"Origin":ORIGIN}, json={"privacy_version":"2026-08-10","privacy_accepted":True})
        assert start.status_code == 200
        response = client.post("/api/trial/consult", headers={"Origin":ORIGIN}, json={"message":"房东不退押金怎么办？","provider_id":"qwen"})
        assert response.status_code == 200
        assert response.json()["usage"]["provider"] == "qwen"
        assert response.json()["quota"]["remaining_total"] == 4


def test_selected_platform_regeneration_keeps_frozen_turn_and_model(tmp_path):
    from app.agent.errors import ProviderError
    from app.agent.regeneration import immutable_response
    class OnceUnavailable(QwenFake):
        failed = False
        async def compose_grounded_answer(self, *args, **kwargs):
            if not self.failed:
                self.failed = True
                raise ProviderError("provider_unavailable")
            return await super().compose_grounded_answer(*args, **kwargs)
    pipeline, _ = platform_pipeline(tmp_path)
    pipeline.provider_resolver = ProviderResolver(ProviderCatalog.from_settings(pipeline.settings),
        {"fake": pipeline.provider, "qwen": OnceUnavailable()})
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        first = client.post("/api/consult", json={"provider_id":"qwen",
            "message":"押金2000元，房东扣2000元，没理由，而且合同没写可以扣。"})
        assert first.status_code == 200
        old = first.json()
        assert old["degraded"] and old["regeneration_available"]
        retry = client.post(f"/api/sessions/{old['session_id']}/turns/{old['turn_id']}/regenerate", json={"provider_id":"qwen"})
        assert retry.status_code == 200 and not retry.json()["degraded"]
        assert retry.json()["usage"]["provider"] == "qwen"
        assert immutable_response(old) == immutable_response(retry.json())


def test_production_pipeline_rejects_fake_even_if_a_local_resolver_was_injected(tmp_path):
    from app.agent.errors import InvalidProviderError
    pipeline, _ = platform_pipeline(tmp_path)
    pipeline.settings = pipeline.settings.model_copy(update={"deployment_mode":"production","llm_provider":"qwen"})
    with pytest.raises(InvalidProviderError):
        pipeline.platform_provider("fake")


def test_unavailable_platform_choice_does_not_fall_back_or_create_a_turn(tmp_path):
    pipeline, store = platform_pipeline(tmp_path)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        result = client.post("/api/consult", json={"message":"房东不退押金","provider_id":"deepseek"})
        assert result.status_code == 503
        assert result.json()["detail"]["code"] == "provider_unavailable"
        assert store.list_sessions() == []
