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


class DraftProvider(FakeProvider):
    name = 'qwen'
    model = 'fixture-model'
    async def generate_document(self, packet, **kwargs):
        return DocumentComposition(facts='已付款，尚未交付。', request='', usage=UsageInfo(input_tokens=5, output_tokens=7))


def test_ai_api_does_not_create_sessions_and_keeps_original_facts(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    pipeline.provider = DraftProvider()
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        result = client.post('/api/tools/documents/generate', json={'kind':'complaint_letter', 'facts':'已付款，尚未交付。'})
        assert result.status_code == 200, result.text
        data = result.json()
        assert data['generation_mode'] == 'ai' and data['provider_id'] == 'qwen'
        assert data['title'] == '投诉申请' and data['usage']['total_tokens'] == 12
        assert '原始填写事实' in data['body'] and '【待填写：具体请求】' in data['body']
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
def test_registered_quota_success_once_and_all_failures_refunded(tmp_path, outcome):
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
    assert quota.registered_status('fixture-user').remaining_daily == (9 if outcome == 'ok' else 10)
    reservations = list(quota.store._reservations.values())
    assert len(reservations) == 1
    assert reservations[0].status == ('succeeded' if outcome == 'ok' else 'refunded')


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
