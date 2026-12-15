"""No-model calls before validation; existing account/attachment/quota policy."""
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.agent.errors import ProviderOutputError
from app.agent.models import UsageInfo
from app.main import create_app
from app.limits.reservations import QuotaService, InMemoryQuotaStore
from app.limits.usage import hash_client_identifier
from tests.test_ai_material_analysis_api import registered_app
from tests.test_material_crosscheck import CrossCheckProvider, SOURCES
from tests.test_pipeline import make_pipeline, create_confirmed_attachment

BODY = {'sources': [{'name': s['name'], 'text': s['text']} for s in SOURCES]}


@pytest.mark.parametrize('body', [{}, {'sources': BODY['sources'][:1]}, {'sources': BODY['sources'] * 2},
    {'sources': [{'name': 'a', 'text': ' '}, BODY['sources'][1]]},
    {'sources': BODY['sources'], 'attachment_ids': [str(uuid4()), str(uuid4())]},
    {'sources': BODY['sources'], 'focus': 'x' * 501},
    {'sources': [{'name': 'a', 'text': 'x' * 7000}, {'name': 'b', 'text': 'y' * 7000}]},
    {'sources': [{'name': 'a', 'text': '\n'.join(['x'] * 500)}, {'name': 'b', 'text': 'y'}]},
    {'sources': BODY['sources'], 'provider_id': 'unlisted'},
    {'attachment_ids': ['8c5c5097-17ad-4119-b15d-133c4d033d6b'] * 2},
    {'sources': [{'name': 'sk-secret123456789012345678901234', 'text': '原文'}, BODY['sources'][1]]},
])
def test_invalid_sources_never_reach_model(tmp_path, body):
    provider = CrossCheckProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        assert client.post('/api/tools/materials/crosscheck', json=body).status_code == 422
    assert not provider.calls


def test_offline_is_not_a_successful_crosscheck(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/tools/materials/crosscheck', json=BODY)
        assert response.status_code == 503
        assert response.json()['detail']['code'] == 'provider_unavailable'


def test_owned_confirmed_attachments_can_be_compared_without_reupload(tmp_path):
    provider = CrossCheckProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    ids = [create_confirmed_attachment(pipeline, text=s['text']) for s in SOURCES]
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/tools/materials/crosscheck', json={'attachment_ids': ids})
        assert response.status_code == 200, response.text
        assert response.json()['issues'][0]['references'][0]['source_id'] == ids[0]
    assert all(pipeline.attachments.get(item).status == 'confirmed' for item in ids)


def test_foreign_material_is_never_sent_to_model(tmp_path):
    provider = CrossCheckProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    own = create_confirmed_attachment(pipeline, text=SOURCES[0]['text'])
    foreign = pipeline.attachments.create_processing(owner_id=str(uuid4()), original_name='private.pdf',
        media_type='application/pdf', size_bytes=5, sha256='c' * 64).id
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        assert client.post('/api/tools/materials/crosscheck', json={'attachment_ids': [own, foreign]}).status_code == 404
    assert not provider.calls


def test_unconfirmed_attachment_cannot_enter_crosscheck(tmp_path):
    provider = CrossCheckProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    own = create_confirmed_attachment(pipeline, text=SOURCES[0]['text'])
    pending = pipeline.attachments.create_processing(original_name='pending.pdf', media_type='application/pdf',
        size_bytes=5, sha256='b' * 64).id
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        assert client.post('/api/tools/materials/crosscheck', json={'attachment_ids': [own, pending]}).status_code == 409
    assert not provider.calls


def test_validation_does_not_spend_attempt_and_material_tools_share_budget(tmp_path):
    pipeline, _ = make_pipeline(tmp_path, provider=CrossCheckProvider())
    settings = pipeline.settings.model_copy(update={'document_generation_attempt_limit_per_day': 1})
    with TestClient(registered_app(pipeline, settings=settings)) as client:
        assert client.post('/api/tools/materials/crosscheck', json={
            'sources': [{'name': 'a', 'text': 'x' * 7000}, {'name': 'b', 'text': 'y' * 7000}]}).status_code == 422
        assert client.post('/api/tools/materials/crosscheck', json=BODY).status_code == 200
        assert client.post('/api/tools/materials/analyze', json={'text': SOURCES[0]['text']}).status_code == 429


def test_fake_failure_preserves_usage_telemetry_without_http_quota(tmp_path):
    class Failing(CrossCheckProvider):
        async def crosscheck_materials(self, packet, **kwargs):
            exc = ProviderOutputError(); exc.usage = UsageInfo(input_tokens=8, output_tokens=9)
            raise exc
    pipeline, store = make_pipeline(tmp_path, provider=Failing())
    quota = QuotaService(InMemoryQuotaStore())
    with TestClient(registered_app(pipeline, quota=quota)) as client:
        response = client.post('/api/tools/materials/crosscheck', json=BODY)
        assert response.status_code == 503
    assert quota.registered_status('fixture-analysis-user').remaining_tokens == 10000000
    usage = store.get_usage(day=datetime.now(UTC).date(), client_hash=hash_client_identifier('0.0.0.0'), provider='qwen')
    assert usage.total_tokens == 17


def test_byok_does_not_resolve_or_charge_platform(tmp_path, monkeypatch):
    pipeline, _ = make_pipeline(tmp_path); custom = CrossCheckProvider(); custom.name = 'custom'
    monkeypatch.setattr('app.api.material_crosscheck.resolve_custom_provider', lambda *args: custom)
    def unexpected(*args): raise AssertionError('platform used for BYOK')
    monkeypatch.setattr(pipeline, 'platform_provider', unexpected)
    monkeypatch.setattr(pipeline, 'regeneration_usage_controls', unexpected)
    quota = QuotaService(InMemoryQuotaStore())
    with TestClient(registered_app(pipeline, quota=quota)) as client:
        response = client.post('/api/tools/materials/crosscheck', json={**BODY, 'custom_provider': {
            'base_url': 'https://api.deepseek.com', 'model': 'fixture', 'api_key': 'synthetic-private-key',
            'data_processing_accepted': True}})
        assert response.status_code == 200, response.text
        assert 'synthetic-private-key' not in response.text and response.json()['provider_id'] == 'custom'
    assert not quota.store._reservations


def test_catalog_contains_only_real_workflow_actions(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.get('/api/skills')
        assert response.status_code == 200
        entries = response.json()['skills']
        assert len(entries) == len({s['id'] for s in entries}) == 11
        assert {s['action'] for s in entries} == {'crosscheck', 'materials', 'contracts', 'documents', 'laws',
            'timeline', 'issues', 'evidence-gaps', 'reply-analysis', 'comparison', 'negotiation'}


def test_privacy_precedes_provider_call_and_quota_reservation(tmp_path):
    provider = CrossCheckProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    quota = QuotaService(InMemoryQuotaStore())
    with TestClient(registered_app(pipeline, quota=quota, privacy=True)) as client:
        assert client.post('/api/tools/materials/crosscheck', json=BODY).status_code == 409
    assert not provider.calls and not quota.store._reservations


def test_registered_crosscheck_requires_csrf_and_trusted_origin():
    from tests.test_auth_api import _client, _register_and_verify, ORIGIN
    client, mailer = _client(); _register_and_verify(client, mailer)
    assert client.post('/api/auth/login', headers={'Origin': ORIGIN}, json={
        'email': 'user@example.com', 'password': 'password-12345'}).status_code == 200
    path = '/api/tools/materials/crosscheck'
    assert client.post(path, json=BODY).status_code == 403
    assert client.post(path, json=BODY, headers={'Origin': ORIGIN}).status_code == 403
    csrf = client.get('/api/auth/csrf').json()['csrf_token']
    assert client.post(path, json=BODY, headers={'Origin': 'https://attacker.example',
        'X-CSRF-Token': csrf}).status_code == 403


def test_anonymous_and_untrusted_custom_host_never_reach_crosscheck(tmp_path):
    provider = CrossCheckProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    with TestClient(create_app(pipeline.settings.model_copy(update={'deployment_mode': 'test'}), pipeline=pipeline)) as client:
        assert client.post('/api/tools/materials/crosscheck', json=BODY).status_code in (401, 403)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/tools/materials/crosscheck', json={**BODY, 'custom_provider': {
            'base_url': 'https://127.0.0.1', 'model': 'fixture', 'api_key': 'synthetic-private-key',
            'data_processing_accepted': True}})
        assert response.status_code == 422 and 'synthetic-private-key' not in response.text
    assert not provider.calls
