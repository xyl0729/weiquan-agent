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
from app.providers.qwen import QWEN_PLATFORM_MODELS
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


def platform_resolver(settings, default, *, qwen=None):
    providers = {'fake': default, 'qwen': qwen if qwen is not None else QwenFake()}
    for provider_id, model in QWEN_PLATFORM_MODELS.items():
        provider = QwenFake()
        provider.model = model
        providers[provider_id] = provider
    return ProviderResolver(ProviderCatalog.from_settings(settings), providers)


def test_platform_selection_is_per_request_and_never_requires_browser_key(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(update={"qwen_api_key": SecretStr("server-qwen-sentinel")})
    pipeline.settings = settings
    pipeline.provider_resolver = platform_resolver(settings, pipeline.provider)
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
    pipeline.provider_resolver = platform_resolver(pipeline.settings, pipeline.provider)
    return pipeline, store


@pytest.mark.parametrize('operation', ['consult', 'document', 'material', 'contract', 'crosscheck', 'skill'])
@pytest.mark.parametrize('limit', [100000, 2600])
def test_all_account_model_routes_meter_generation_and_review(tmp_path, operation, limit):
    from app.limits.reservations import QuotaService, InMemoryQuotaStore
    from app.providers.deepseek import DeepSeekProvider
    from tests.test_ai_material_analysis_api import registered_app
    from tests.test_document_generation_api import DraftProvider
    from tests.test_ai_material_analysis import AnalysisProvider, TEXT
    from tests.test_material_crosscheck import CrossCheckProvider
    from tests.test_material_crosscheck_api import BODY
    from tests.test_practical_skills_api import PracticalProvider, body
    choices = {
        'consult': (QwenFake(), 'compose_grounded_answer', '/api/consult', {'message':'房东不退押金怎么办？'}),
        'document': (DraftProvider(), 'generate_document', '/api/tools/documents/generate', {'kind':'refund_request','facts':'已付款，尚未交付。'}),
        'material': (AnalysisProvider(), 'analyze_materials', '/api/tools/materials/analyze', {'text':TEXT}),
        'contract': (AnalysisProvider(), 'analyze_materials', '/api/tools/contracts/analyze', {'text':TEXT}),
        'crosscheck': (CrossCheckProvider(), 'crosscheck_materials', '/api/tools/materials/crosscheck', BODY),
        'skill': (PracticalProvider(), 'analyze_skill', '/api/skills/analyze', body()),
    }
    provider, method, route, payload = choices[operation]
    original = getattr(provider, method)
    sent = []
    def respond(request):
        sent.append(request)
        return httpx.Response(200, json={'choices':[{'message':{'content':'{}'}}],
            'usage':{'prompt_tokens':300,'completion_tokens':200,'total_tokens':500}})
    async def metered(*args, **kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            transport = DeepSeekProvider(api_key='synthetic', client=client, max_retries=0)
            # Exercise the production HTTP meter for both generation and review.
            for _ in range(2):
                await transport._request({'messages':[], 'max_tokens':128})
        return await original(*args, **kwargs)
    setattr(provider, method, metered)
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    quota = QuotaService(InMemoryQuotaStore(), registered_daily_token_limit=limit, platform_daily_token_limit=1000000)
    application = registered_app(pipeline, quota=quota)
    from app.auth.dependencies import require_write_principal
    from app.auth.principal import RegisteredPrincipal
    user = '11111111-1111-4111-8111-111111111111'
    application.dependency_overrides[require_write_principal] = lambda: RegisteredPrincipal(user, 'session', 'user')
    with TestClient(application) as client:
        result = client.post(route, json=payload)
    assert result.status_code == (200 if limit == 100000 else 429), result.text
    status = quota.registered_status(user)
    assert status.used_tokens == (1000 if limit == 100000 else 0)
    assert quota.platform_remaining_tokens() == 1000000 - 500 * len(sent)
    assert len(sent) == (2 if limit == 100000 else 1)
    assert status.reserved_tokens == 0
    if limit == 2600:
        assert result.json()['detail']['code'] == 'daily_token_quota_exceeded'


def test_synthetic_platform_qwen_has_no_upstream_token_charge(tmp_path):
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
    before = client.get("/api/auth/me").json()["quota"]["remaining_tokens"]
    response = client.post("/api/consult", headers=headers, json={"message":"房东不退押金怎么办？","provider_id":"qwen"})
    assert response.status_code == 200 and response.json()["usage"]["provider"] == "qwen"
    assert response.json()["quota"]["remaining_tokens"] == before


def test_trial_rejects_arbitrary_platform_selection_and_locks_preset(tmp_path):
    from tests.test_trial_api import ORIGIN
    pipeline, store = platform_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(update={"public_base_url":ORIGIN,"cors_origins":ORIGIN,"privacy_policy_version":"2026-08-10"})
    pipeline.settings = settings
    with TestClient(create_app(settings, pipeline=pipeline)) as client:
        start = client.post("/api/trial/start", headers={"Origin":ORIGIN}, json={"privacy_version":"2026-08-10","privacy_accepted":True})
        assert start.status_code == 200
        rejected = client.post("/api/trial/consult", headers={"Origin":ORIGIN}, json={"message":"房东不退押金怎么办？","provider_id":"qwen"})
        assert rejected.status_code == 403
        assert rejected.json()["detail"]["code"] == "trial_model_selection_forbidden"
        response = client.post("/api/trial/consult", headers={"Origin":ORIGIN}, json={"message":"房东不退押金怎么办？"})
        assert response.status_code == 200
        assert response.json()["usage"]["provider"] == "fake"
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
    pipeline.provider_resolver = platform_resolver(pipeline.settings, pipeline.provider, qwen=OnceUnavailable())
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


@pytest.mark.parametrize('stage', ['extract', 'review'])
@pytest.mark.parametrize('stream', [False, True])
@pytest.mark.parametrize('failure', ['quota', 'network', 'rate_limit'])
def test_qwen_transport_failure_survives_review_and_public_api(tmp_path, stage, stream, failure):
    from app.agent.models import UsageInfo
    from app.providers.qwen import QwenProvider
    from tests.test_consult_stream import parse_events
    calls = []
    def handler(request):
        calls.append(request)
        if failure == 'network':
            raise httpx.ReadError('upstream-private-marker', request=request)
        if failure == 'rate_limit':
            return httpx.Response(429, json={'error': {'message': 'upstream-private-marker'}})
        return httpx.Response(403, json={'error': {'code': 'insufficient_quota',
            'message': 'Free quota exhausted. upstream-private-marker'}})
    transport = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = QwenProvider(api_key='server-qwen-sentinel', model='kimi-k3.1-pro',
        base_url='https://maas.qianwenaiapi.com/compatible-mode/v1',
        client=transport, content_review_enabled=True)
    class QuotaFailure(QwenFake):
        content_review_enabled = True
        async def extract_facts(self, *args, **kwargs):
            if stage == 'extract':
                return await provider.extract_facts(*args, **kwargs)
            return await super().extract_facts(*args, **kwargs)
        async def compose_grounded_answer(self, packet, **kwargs):
            candidate = await super().compose_grounded_answer(packet, **kwargs)
            candidate = candidate.model_copy(update={'usage': UsageInfo(input_tokens=10, output_tokens=5, total_tokens=15)})
            return await provider._review_candidate('consultation', packet, candidate, [])
    pipeline, store = platform_pipeline(tmp_path)
    pipeline.provider_resolver = platform_resolver(pipeline.settings, pipeline.provider, qwen=QuotaFailure())
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/consult/stream' if stream else '/api/consult',
            json={'provider_id': 'qwen', 'message': '房东不退押金怎么办？'})
        if stream:
            events = parse_events(response.text)
            assert events[-1][0] == 'error' and not any(e == 'result' for e, _ in events)
            body = events[-1][1]
        else:
            assert response.status_code == 503
            body = response.json()
        assert body['detail']['code'] == {'quota':'provider_rejected', 'network':'provider_network',
                                         'rate_limit':'provider_rate_limited'}[failure]
        if failure == 'quota':
            assert '额度' in body['detail']['message']
        assert 'upstream-private-marker' not in response.text
        assert 'server-qwen-sentinel' not in response.text
        assert len(calls) == 1
        with __import__('sqlite3').connect(pipeline.settings.database_path) as db:
            assert db.execute('SELECT COUNT(*) FROM turns').fetchone()[0] == 0
