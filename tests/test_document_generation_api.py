from fastapi.testclient import TestClient

from app.agent.models import UsageInfo
from app.main import create_app
from app.providers.document_drafting import DocumentComposition
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline
import asyncio
from types import SimpleNamespace
import pytest
from app.agent.errors import ProviderOutputError
from app.auth.dependencies import require_write_principal, get_auth_service
from app.auth.principal import RegisteredPrincipal
from app.deps import get_quota_service
from app.limits.reservations import QuotaService, InMemoryQuotaStore
from datetime import datetime, UTC
from app.limits.rate_limit import hash_client_identifier


class DraftProvider(FakeProvider):
    name = 'qwen'
    model = 'fixture-model'
    async def generate_document(self, packet, **kwargs):
        return DocumentComposition(facts='已付款，尚未交付。', request='', usage=UsageInfo(input_tokens=5, output_tokens=7))


def test_message_api_publishes_exact_message_and_no_identity_placeholders(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    body = '请发送完整报告。请告知发送时间。'
    class MessageProvider(DraftProvider):
        async def generate_document(self, packet, **kwargs):
            assert packet.output_format == 'communication'
            return DocumentComposition(facts=packet.facts, request=body)
    pipeline.provider = MessageProvider()
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/tools/documents/generate', json={
            'kind':'factual_statement', 'document_use':'negotiation', 'facts':'报告还没收到。',
            'request':'拟两句微信，索要完整报告并问发送时间。'})
    assert response.status_code == 200, response.text
    assert response.json()['output_format'] == 'communication'
    assert response.json()['body'] == body
    assert response.json()['missing_fields'] == []


def test_ai_api_does_not_create_sessions_or_append_source_to_deliverable(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    pipeline.provider = DraftProvider()
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        result = client.post('/api/tools/documents/generate', json={'kind':'complaint_letter', 'facts':'已付款，尚未交付。'})
        assert result.status_code == 200, result.text
        data = result.json()
        assert data['generation_mode'] == 'ai' and data['provider_id'] == 'qwen'
        assert data['title'] == '投诉申请' and data['usage']['total_tokens'] == 12
        assert '原始填写事实' not in data['body'] and '【待填写：具体请求】' in data['body']
        assert data['body'].count('已付款，尚未交付。') == 1
        assert 'no-store' in result.headers['cache-control']
        assert client.get('/api/sessions').json()['sessions'] == []


def test_fake_unavailable_and_invalid_request(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        result = client.post('/api/tools/documents/generate', json={'kind':'refund_request','facts':'事实'})
        assert result.status_code == 503
        assert result.json()['detail']['code'] == 'provider_unavailable'
        assert client.post('/api/tools/documents/generate', json={'kind':'refund_request','facts':' '}).status_code == 422


@pytest.mark.parametrize('outcome', ['ok', 'invalid', 'error', 'cancel'])
def test_synthetic_document_output_does_not_invent_upstream_usage(tmp_path, outcome):
    pipeline, _ = make_pipeline(tmp_path)
    class Provider(DraftProvider):
        async def generate_document(self, packet, **kwargs):
            if outcome == 'error':
                raise ProviderOutputError()
            if outcome == 'cancel':
                raise asyncio.CancelledError()
            if outcome == 'invalid':
                return DocumentComposition(facts='应退999元。', request='')
            return await super().generate_document(packet)
    pipeline.provider = Provider()
    quota = QuotaService(InMemoryQuotaStore())
    app = create_app(pipeline.settings, pipeline=pipeline)
    app.dependency_overrides[require_write_principal] = lambda: RegisteredPrincipal('fixture-user', 'fixture-session', 'user')
    app.dependency_overrides[get_auth_service] = lambda: SimpleNamespace(requires_privacy_acceptance=lambda **kw: False)
    app.dependency_overrides[get_quota_service] = lambda: quota
    with TestClient(app) as client:
        try:
            result = client.post('/api/tools/documents/generate', json={'kind':'refund_request','facts':'已付款，尚未交付。'})
            assert result.status_code == (200 if outcome == 'ok' else 503)
        except BaseException:
            assert outcome == 'cancel'
    assert quota.registered_status('fixture-user').remaining_tokens == 10000000
    reservations = list(quota.store._reservations.values())
    assert not reservations  # This fake provider makes no HTTP model call.


def test_privacy_required_before_provider_or_quota(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    pipeline.provider = DraftProvider()
    quota = QuotaService(InMemoryQuotaStore())
    app = create_app(pipeline.settings, pipeline=pipeline)
    app.dependency_overrides[require_write_principal] = lambda: RegisteredPrincipal('user', 'session', 'user')
    app.dependency_overrides[get_auth_service] = lambda: SimpleNamespace(requires_privacy_acceptance=lambda **kw: True)
    app.dependency_overrides[get_quota_service] = lambda: quota
    with TestClient(app) as client:
        response = client.post('/api/tools/documents/generate', json={'kind':'refund_request','facts':'事实'})
        assert response.status_code == 409
    assert not quota.store._reservations


def test_unregistered_write_is_blocked(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(update={'deployment_mode': 'test'})
    with TestClient(create_app(settings, pipeline=pipeline)) as client:
        response = client.post('/api/tools/documents/generate', json={'kind':'refund_request','facts':'事实'})
        assert response.status_code in (401, 403)


def test_custom_bad_host_rejected_without_platform_call(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(update={'custom_llm_enabled': True})
    with TestClient(create_app(settings, pipeline=pipeline)) as client:
        result = client.post('/api/tools/documents/generate', json={'kind':'refund_request', 'facts':'事实', 'custom_provider': {
            'base_url':'https://127.0.0.1', 'model':'fixture', 'api_key':'private-fixture-key', 'data_processing_accepted':True,
        }})
        assert result.status_code == 422
        assert 'private-fixture-key' not in result.text


def test_registered_csrf_and_origin_are_enforced():
    from tests.test_auth_api import _client, _register_and_verify, ORIGIN
    client, mailer = _client()
    _register_and_verify(client, mailer)
    assert client.post('/api/auth/login', headers={'Origin':ORIGIN}, json={'email':'user@example.com','password':'password-12345'}).status_code == 200
    payload = {'kind':'refund_request','facts':'事实'}
    assert client.post('/api/tools/documents/generate', json=payload).status_code == 403
    assert client.post('/api/tools/documents/generate', json=payload, headers={'Origin':ORIGIN}).status_code == 403
    csrf = client.get('/api/auth/csrf').json()['csrf_token']
    assert client.post('/api/tools/documents/generate', json=payload, headers={'Origin':'https://attacker.example','X-CSRF-Token':csrf}).status_code == 403


def test_byok_success_has_no_platform_quota_or_usage_controls(tmp_path, monkeypatch):
    pipeline, _ = make_pipeline(tmp_path)
    quota = QuotaService(InMemoryQuotaStore())
    custom = DraftProvider()
    custom.name = 'custom'
    monkeypatch.setattr('app.api.document_generation.resolve_custom_provider', lambda *args: custom)
    def unexpected(*args):
        raise AssertionError('must not resolve platform or platform usage')
    monkeypatch.setattr(pipeline, 'platform_provider', unexpected)
    monkeypatch.setattr(pipeline, 'regeneration_usage_controls', unexpected)
    app = create_app(pipeline.settings, pipeline=pipeline)
    app.dependency_overrides[require_write_principal] = lambda: RegisteredPrincipal('user','session','user')
    app.dependency_overrides[get_auth_service] = lambda: SimpleNamespace(requires_privacy_acceptance=lambda **kw: False)
    app.dependency_overrides[get_quota_service] = lambda: quota
    with TestClient(app) as client:
        result = client.post('/api/tools/documents/generate', json={'kind':'refund_request','facts':'已付款，尚未交付。','custom_provider':{
            'base_url':'https://api.deepseek.com','model':'fixture','api_key':'secret-fixture-key','data_processing_accepted':True,
        }})
        assert result.status_code == 200, result.text
        assert result.json()['provider_id'] == 'custom'
        assert 'secret-fixture-key' not in result.text
    assert not quota.store._reservations


def test_selected_platform_usage_controls_charge_tokens_on_rejected_draft(tmp_path, monkeypatch):
    pipeline, _ = make_pipeline(tmp_path)
    class InvalidProvider(DraftProvider):
        async def generate_document(self, packet, **kw):
            error = ProviderOutputError()
            error.usage = UsageInfo(input_tokens=10, output_tokens=20)
            raise error
    pipeline.provider = InvalidProvider()
    events = []
    controls = SimpleNamespace(before_call=lambda client: events.append('before'), after_call=lambda client,usage: events.append(usage.total_tokens) or usage)
    monkeypatch.setattr(pipeline, 'regeneration_usage_controls', lambda provider: controls)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/tools/documents/generate', json={'kind':'refund_request','facts':'事实'})
        assert response.status_code == 503
        assert response.json()['detail']['code'] == 'provider_invalid_output'
    assert events == ['before', 30]


def test_attempt_limit_persists_across_requests_models_and_apps_and_records_failed_usage(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(update={'document_generation_attempt_limit_per_day':3})
    calls = []
    class PaidInvalidProvider(DraftProvider):
        async def generate_document(self, packet, **kw):
            calls.append(True)
            error = ProviderOutputError()
            error.usage = UsageInfo(input_tokens=10, output_tokens=20)
            raise error
    pipeline.platform_provider = lambda provider_id: PaidInvalidProvider()
    quota = QuotaService(InMemoryQuotaStore())
    def app():
        application = create_app(settings, pipeline=pipeline)
        application.dependency_overrides[require_write_principal] = lambda: RegisteredPrincipal('bounded-user','session','user')
        application.dependency_overrides[get_auth_service] = lambda: SimpleNamespace(requires_privacy_acceptance=lambda **kw: False)
        application.dependency_overrides[get_quota_service] = lambda: quota
        return application
    for index in range(5):
        with TestClient(app()) as client:
            response = client.post('/api/tools/documents/generate',json={'kind':'refund_request','facts':'事实','provider_id':'qwen' if index % 2 else 'deepseek'})
            assert response.status_code == (503 if index < 3 else 429)
    assert len(calls) == 3
    assert quota.registered_status('bounded-user').remaining_tokens == 10000000
    usage = store.get_usage(day=datetime.now(UTC).date(), client_hash=hash_client_identifier('0.0.0.0'), provider='qwen')
    assert usage is not None and usage.total_tokens == 90


def test_generation_attempt_config_has_non_disableable_bounds():
    from app.config import Settings
    from pydantic import ValidationError
    assert Settings(_env_file=None).document_generation_attempt_limit_per_day == 30
    for value in [0, -1, 1001]:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, document_generation_attempt_limit_per_day=value)


@pytest.mark.parametrize('content', [None, '{"facts":"已付款，尚未交付。","request":""}'])
def test_real_qwen_transport_usage_is_durable_without_controls(tmp_path, content):
    import httpx
    from app.providers.qwen import QwenProvider
    pipeline, store = make_pipeline(tmp_path)
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200,json={'choices':[{'message':{'content':content}}], 'usage':{'prompt_tokens':10,'completion_tokens':20,'total_tokens':30}})
    transport_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pipeline.provider = QwenProvider(api_key='fixture-only', model='qwen-fixture', client=transport_client)
    with TestClient(create_app(pipeline.settings,pipeline=pipeline)) as client:
        result = client.post('/api/tools/documents/generate',json={'kind':'refund_request','facts':'已付款，尚未交付。'})
        assert result.status_code == (503 if content is None else 200), result.text
    assert len(requests) == (2 if content is None else 1)
    usage = store.get_usage(day=datetime.now(UTC).date(),client_hash=hash_client_identifier('0.0.0.0'),provider='qwen')
    assert usage is not None and usage.request_count == 1
    assert usage.total_tokens == 30 * len(requests)
    assert usage.estimated_cost_usd is None
    asyncio.run(transport_client.aclose())
