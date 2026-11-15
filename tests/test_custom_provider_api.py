import json
from uuid import uuid4

from fastapi.testclient import TestClient

from app.deps import get_consultation_pipeline
from app.main import create_app
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline
from tests.test_auth_api import ORIGIN, _client, _register_and_verify


PROFILE = {"base_url": "https://api.openai.com/v1", "model": "gpt-6.1-sol", "api_key": "private-user-api-sentinel", "data_processing_accepted": True}
MESSAGE = "押金2000元，房东扣2000元，没理由，而且合同没写可以扣。"


class CustomFake(FakeProvider):
    name = "custom"
    async def test_connection(self):
        return True


def custom_client(tmp_path, monkeypatch):
    pipeline, store = make_pipeline(tmp_path)
    client = TestClient(create_app(pipeline.settings, pipeline=pipeline))
    made = []
    def build(profile, settings, **kwargs):
        provider = CustomFake()
        provider.model = profile.model
        made.append((profile, provider))
        return provider
    monkeypatch.setattr("app.api.providers.build_custom_provider", build, raising=False)
    return client, pipeline, store, made


def test_custom_config_and_connection_are_explicit_and_secret_free(tmp_path, monkeypatch):
    client, _, _, made = custom_client(tmp_path, monkeypatch)
    config = client.get("/api/providers/custom/config")
    assert config.status_code == 200
    assert "maas.qianwenaiapi.com" in config.json()["allowed_hosts"]
    assert "openrouter.ai" not in config.json()["allowed_hosts"]
    assert "ps.air-outer.com" not in config.json()["allowed_hosts"]
    assert not any(p["base_url"] == "https://openrouter.ai/api/v1" for p in config.json()["presets"])
    qianwen = next(p for p in config.json()["presets"] if p["id"] == "qianwen")
    assert qianwen["model"] == "qwen3.8-27b" and qianwen["reasoning_enabled"] is False
    assert made == []
    checked = client.post("/api/providers/custom/test", json=PROFILE)
    assert checked.status_code == 200
    assert checked.json() == {"connected": True, "provider": "custom", "model": "gpt-6.1-sol"}
    assert len(made) == 1
    assert PROFILE["api_key"] not in checked.text


def test_custom_consultation_does_not_mutate_default_or_persist_key(tmp_path, monkeypatch):
    client, pipeline, store, made = custom_client(tmp_path, monkeypatch)
    first = client.post("/api/consult", json={"message": MESSAGE, "custom_provider": PROFILE})
    assert first.status_code == 200
    body = first.json()
    assert body["usage"]["provider"] == "custom"
    assert body["usage"]["model"] == PROFILE["model"]
    followup = client.post("/api/consult", json={"session_id": body["session_id"], "message": "如果对方有维修发票，就一定要我赔吗？", "custom_provider": PROFILE})
    assert followup.status_code == 200
    assert followup.json()["usage"]["provider"] == "custom"
    default = client.post("/api/consult", json={"message": MESSAGE})
    assert default.status_code == 200 and default.json()["usage"]["provider"] == "fake"
    assert len(made) == 2 and pipeline.provider.name == "fake"
    assert PROFILE["api_key"] not in first.text + followup.text
    assert PROFILE["api_key"].encode() not in pipeline.settings.database_path.read_bytes()


def test_custom_stream_uses_request_profile(tmp_path, monkeypatch):
    client, _, _, made = custom_client(tmp_path, monkeypatch)
    result = client.post("/api/consult/stream", json={"message": MESSAGE, "custom_provider": PROFILE})
    assert result.status_code == 200 and "text/event-stream" in result.headers["content-type"]
    assert '"provider":"custom"' in result.text.replace(" ", "")
    assert PROFILE["api_key"] not in result.text and len(made) == 1


def test_custom_validation_and_operator_disable_happen_before_provider_creation(tmp_path, monkeypatch):
    client, _, _, made = custom_client(tmp_path, monkeypatch)
    assert client.post("/api/providers/custom/test", json={**PROFILE, "data_processing_accepted": False}).status_code == 422
    assert client.post("/api/providers/custom/test", json={**PROFILE, "base_url": "http://127.0.0.1/v1"}).status_code == 422
    assert client.post("/api/providers/custom/test", json={**PROFILE, "api_key": "bad\nkey"}).status_code == 422
    assert client.post("/api/providers/custom/test", json={**PROFILE, "model": PROFILE["api_key"]}).status_code == 422
    assert client.post("/api/providers/custom/test", json={**PROFILE, "model": "prefix-" + PROFILE["api_key"]}).status_code == 422
    client.app.state.settings.custom_llm_enabled = False
    result = client.post("/api/consult", json={"message": MESSAGE, "custom_provider": PROFILE})
    assert result.status_code == 422
    assert PROFILE["api_key"] not in result.text
    assert made == []


def test_public_custom_test_requires_authentication_csrf_and_current_privacy(tmp_path, monkeypatch):
    _, pipeline, store, made = custom_client(tmp_path, monkeypatch)
    client, mailer = _client()
    client.app.state.session_store = store
    client.app.dependency_overrides[get_consultation_pipeline] = lambda: pipeline
    assert client.post("/api/providers/custom/test", headers={"Origin": ORIGIN}, json=PROFILE).status_code == 401
    _register_and_verify(client, mailer)
    assert client.post("/api/auth/login", headers={"Origin": ORIGIN}, json={"email": "user@example.com", "password": "password-12345"}).status_code == 200
    assert client.post("/api/providers/custom/test", headers={"Origin": ORIGIN}, json=PROFILE).status_code == 403
    csrf = client.get("/api/auth/csrf").json()["csrf_token"]
    result = client.post("/api/providers/custom/test", headers={"Origin": ORIGIN, "X-CSRF-Token": csrf}, json=PROFILE)
    assert result.status_code == 409  # registration consent is not consultation consent
    assert made == []
    assert client.post("/api/privacy/accept", headers={"Origin": ORIGIN, "X-CSRF-Token": csrf}, json={"policy_version": "2026-08-10", "context": "consultation"}).status_code == 200
    result = client.post("/api/providers/custom/test", headers={"Origin": ORIGIN, "X-CSRF-Token": csrf}, json=PROFILE)
    assert result.status_code == 200
    assert len(made) == 1


def test_user_provided_profiles_are_not_accepted_on_trial_endpoint(tmp_path, monkeypatch):
    client, _, _, made = custom_client(tmp_path, monkeypatch)
    response = client.post("/api/trial/consult", json={"message": MESSAGE, "custom_provider": PROFILE})
    assert response.status_code in (401, 403, 422)
    assert made == []


def test_custom_retry_requires_reprovided_key_and_never_switches_to_default(tmp_path, monkeypatch):
    from app.agent.errors import ProviderError
    client, pipeline, _, _ = custom_client(tmp_path, monkeypatch)
    made = []
    def build(profile, settings, **kwargs):
        provider = CustomFake(composition_error=ProviderError("provider_timeout") if not made else None)
        provider.model = profile.model
        made.append(provider)
        return provider
    monkeypatch.setattr("app.api.providers.build_custom_provider", build)
    first = client.post("/api/consult", json={"message": MESSAGE, "custom_provider": PROFILE})
    assert first.status_code == 200 and first.json()["degraded"]
    assert first.json()["provider_error_code"] == "provider_timeout"
    assert first.json()["regeneration_available"] is True
    body = first.json()
    endpoint = f"/api/sessions/{body['session_id']}/turns/{body['turn_id']}/regenerate"
    missing = client.post(endpoint)
    assert missing.status_code == 422
    assert pipeline.provider.composition_calls == 0
    fixed = client.post(endpoint, json={"custom_provider": PROFILE})
    assert fixed.status_code == 200 and not fixed.json()["degraded"]
    assert fixed.json()["provider_error_code"] is None
    assert fixed.json()["regeneration_available"] is False
    assert fixed.json()["turn_id"] == body["turn_id"]
    assert fixed.json()["usage"]["provider"] == "custom"
    assert PROFILE["api_key"] not in fixed.text


def test_registered_custom_consultation_does_not_charge_platform_quota(tmp_path, monkeypatch):
    _, pipeline, store, made = custom_client(tmp_path, monkeypatch)
    client, mailer = _client()
    client.app.state.session_store = store
    client.app.dependency_overrides[get_consultation_pipeline] = lambda: pipeline
    _register_and_verify(client, mailer)
    client.post("/api/auth/login", headers={"Origin": ORIGIN}, json={"email": "user@example.com", "password": "password-12345"})
    csrf = client.get("/api/auth/csrf").json()["csrf_token"]
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
    client.post("/api/privacy/accept", headers=headers, json={"policy_version": "2026-08-10", "context": "consultation"})
    before = client.get("/api/auth/me").json()["quota"]
    def forbidden(*args, **kwargs):
        raise AssertionError("BYOK must not create platform-credit reservation")
    monkeypatch.setattr("app.limits.reservations.QuotaService.reserve_tokens", forbidden)
    result = client.post("/api/consult", headers=headers, json={"message": MESSAGE, "custom_provider": PROFILE})
    assert result.status_code == 200 and result.json()["usage"]["provider"] == "custom"
    assert client.get("/api/auth/me").json()["quota"] == before
    assert len(made) == 1


def test_rate_limited_custom_model_returns_safe_reason_and_preserves_previous_case(tmp_path, monkeypatch):
    from app.agent.errors import ProviderError
    client, pipeline, store, _ = custom_client(tmp_path, monkeypatch)
    initial = client.post("/api/consult", json={"message": MESSAGE, "custom_provider": PROFILE}).json()
    before = store.require_session(initial["session_id"]).facts
    class Limited(CustomFake):
        async def extract_facts(self, *args, **kwargs):
            raise ProviderError("provider_rate_limited", "private-user-api-sentinel upstream message")
        async def continue_case(self, *args, **kwargs):
            raise ProviderError("provider_rate_limited", "private-user-api-sentinel upstream message")
    monkeypatch.setattr("app.api.providers.build_custom_provider", lambda profile, settings, **kwargs: Limited())
    response = client.post("/api/consult", json={"session_id": initial["session_id"], "message": "刚才的材料里没有发票，现在应该怎样问房东？", "custom_provider": PROFILE})
    assert response.status_code == 200
    body = response.json()
    assert body["degraded"] is True
    assert body["provider_error_code"] == "provider_rate_limited"
    assert body["regeneration_available"] is False
    assert PROFILE["api_key"] not in response.text
    assert store.require_session(initial["session_id"]).facts == before
    history = client.get(f"/api/sessions/{initial['session_id']}").json()
    assert history["turns"][-1]["response"]["provider_error_code"] == "provider_rate_limited"


def test_unbound_material_after_extraction_failure_can_be_explicitly_resubmitted(tmp_path, monkeypatch):
    from app.agent.errors import ProviderError
    from scripts.smoke_material_followups import confirmed_material
    client, pipeline, _, _ = custom_client(tmp_path, monkeypatch)
    material_id = confirmed_material(pipeline.attachments, "押金2000元，房东扣2000元，理由为正常损耗，合同没有约定扣款。")
    class Limited(CustomFake):
        async def extract_facts(self, *args, **kwargs):
            raise ProviderError("provider_rate_limited")
    failed = Limited()
    failed.model = PROFILE["model"]
    monkeypatch.setattr("app.api.providers.build_custom_provider", lambda *args, **kwargs: failed)
    response = client.post("/api/consult", json={"message": "房东不退押金怎么办？", "attachment_ids": [material_id], "custom_provider": PROFILE})
    assert response.status_code == 200
    body = response.json()
    assert body["degraded"] and body["regeneration_available"] is False
    assert body["attachments"] == []
    assert client.get(f"/api/attachments/{material_id}").json()["status"] == "confirmed"
    endpoint = f"/api/sessions/{body['session_id']}/turns/{body['turn_id']}/regenerate"
    assert client.post(endpoint, json={"custom_provider": PROFILE}).status_code == 409
    assert failed.composition_calls == 0
    restored = CustomFake()
    restored.model = PROFILE["model"]
    monkeypatch.setattr("app.api.providers.build_custom_provider", lambda *args, **kwargs: restored)
    recovered = client.post("/api/consult", json={"session_id": body["session_id"], "message": "房东不退押金怎么办？", "attachment_ids": [material_id], "custom_provider": PROFILE})
    assert recovered.status_code == 200 and not recovered.json()["degraded"]
    assert recovered.json()["attachments"][0]["id"] == material_id
