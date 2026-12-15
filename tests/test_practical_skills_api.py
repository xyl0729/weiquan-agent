"""Explicit skill calls reuse current permissions, quota and source ownership."""
import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from app.agent.errors import ProviderOutputError
from app.agent.models import UsageInfo
from app.main import create_app
from app.providers.fake import FakeProvider
from app.providers.qwen import QwenProvider
from app.providers.practical_skills import prepare_skill, validate_skill
from tests.test_practical_skills import SOURCES, SKILLS, prose
from tests.test_pipeline import make_pipeline, create_confirmed_attachment
from tests.test_providers import deepseek_response
from tests.test_ai_material_analysis_api import registered_app
from app.limits.reservations import QuotaService, InMemoryQuotaStore


def body(skill='timeline'):
    result = dict(skill_id=skill, sources=[dict(name=s['name'], text=s['text']) for s in SOURCES])
    if skill == 'reply-analysis':
        result['opponent_source_index'] = 2
    return result


class PracticalProvider(FakeProvider):
    name = 'qwen'
    model = 'synthetic-practical-skills'
    calls = []

    async def analyze_skill(self, packet, **kwargs):
        self.calls.append(packet)
        raw = prose(packet.skill_id)
        for item in raw['items']:
            for ref in item['references']:
                ref['source_id'] = packet.sources[int(ref['source_id'].split('-')[-1]) - 1].source_id
        return validate_skill(json.dumps(raw, ensure_ascii=False), packet).model_copy(
            update={'usage': UsageInfo(input_tokens=12, output_tokens=8)})


def test_compatible_provider_keeps_grounded_partial_report_and_usage(tmp_path):
    raw = prose('timeline')
    import copy
    invalid = copy.deepcopy(raw['items'][0])
    invalid['event'] = '维修费500元已经确认。'
    raw['items'].append(invalid)
    provider = QwenProvider(api_key='offline-fixture', model='offline-partial-check')
    calls = []

    async def request(payload):
        calls.append(payload)
        return json.dumps(raw, ensure_ascii=False), UsageInfo(input_tokens=12, output_tokens=8), None

    provider._request = request
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/skills/analyze', json=body('timeline'))
        assert response.status_code == 200
        result = response.json()
        assert len(result['items']) == 1 and '排除1项' in result['notice']
        assert result['usage']['total_tokens'] == 20
        assert result['items'][0]['event'] == raw['items'][0]['event']
    assert len(calls) == 1


def test_partial_reply_preserves_measured_usage_and_explains_exclusions(tmp_path):
    from tests.test_practical_skills import mixed_reply

    class MixedProvider(PracticalProvider):
        async def analyze_skill(self, packet, **kwargs):
            return validate_skill(json.dumps(mixed_reply(), ensure_ascii=False), packet).model_copy(
                update={'usage': UsageInfo(input_tokens=12, output_tokens=8)})

    pipeline, _ = make_pipeline(tmp_path, provider=MixedProvider())
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/skills/analyze', json=body('reply-analysis'))
        assert response.status_code == 200
        result = response.json()
        assert len(result['items']) == 1 and '排除1项' in result['notice']
        assert result['usage']['total_tokens'] == 20


@pytest.mark.parametrize('skill', SKILLS)
def test_four_real_endpoints_have_distinct_results_and_leave_cases_untouched(tmp_path, skill):
    provider = PracticalProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/skills/analyze', json=body(skill))
        assert response.status_code == 200, response.text
        result = response.json()
        assert result['skill_id'] == skill and result['analysis_mode'] == 'ai'
        assert result['usage']['total_tokens'] == 20
        assert result['items'][0]['references'][0]['quote'] in [s['text'] for s in SOURCES]
        assert client.get('/api/sessions').json()['sessions'] == []
        assert 'no-store' in response.headers['cache-control']
    assert len(provider.calls) == 1


@pytest.mark.parametrize('bad', [
    {}, {'skill_id': 'unknown'}, {'skill_id': 'timeline', 'sources': []},
    {**body(), 'sources': body()['sources'] * 2},
    {**body(), 'attachment_ids': [str(uuid4())]},
    {**body(), 'opponent_source_index': 2},
    {**body('reply-analysis'), 'opponent_source_index': 3},
    {**body(), 'skill_id': 'reply-analysis'},
    {**body(), 'focus': 'x' * 501},
    {**body(), 'sources': [dict(name='a', text='x' * 7000), dict(name='b', text='x' * 6000)]},
    {**body(), 'sources': [dict(name='a', text='\n'.join(['x'] * 501))]},
])
def test_invalid_input_never_calls_model(tmp_path, bad):
    provider = PracticalProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        assert client.post('/api/skills/analyze', json=bad).status_code == 422
    assert not provider.calls


def test_owned_attachment_works_and_foreign_or_unconfirmed_never_enters_model(tmp_path):
    provider = PracticalProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    own = create_confirmed_attachment(pipeline, text=SOURCES[0]['text'])
    foreign = pipeline.attachments.create_processing(owner_id=str(uuid4()), original_name='private.pdf',
        media_type='application/pdf', size_bytes=5, sha256='c' * 64).id
    pending = pipeline.attachments.create_processing(original_name='pending.pdf',
        media_type='application/pdf', size_bytes=5, sha256='b' * 64).id
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        assert client.post('/api/skills/analyze', json=dict(skill_id='timeline', attachment_ids=[str(foreign)])).status_code == 404
        assert client.post('/api/skills/analyze', json=dict(skill_id='timeline', attachment_ids=[str(pending)])).status_code == 409
        assert not provider.calls
        assert client.post('/api/skills/analyze', json=dict(skill_id='timeline', attachment_ids=[own])).status_code == 200
    assert pipeline.attachments.get(own).status == 'confirmed'


def test_fake_unavailable_and_shared_attempt_limit(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        assert client.post('/api/skills/analyze', json=body()).status_code == 503
    provider = PracticalProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path / 'limited', provider=provider)
    settings = pipeline.settings.model_copy(update={'document_generation_attempt_limit_per_day': 1})
    with TestClient(registered_app(pipeline, settings=settings)) as client:
        assert client.post('/api/skills/analyze', json={**body(), 'focus': 'x' * 501}).status_code == 422
        assert client.post('/api/skills/analyze', json=body()).status_code == 200
        assert client.post('/api/tools/materials/analyze', json={'text': SOURCES[0]['text']}).status_code == 429


def test_catalog_has_eleven_executable_entries(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        skills = client.get('/api/skills').json()['skills']
        assert len(skills) == 11
        assert set(SKILLS) <= {s['action'] for s in skills}


def test_paid_failure_refunds_registered_quota(tmp_path):
    class Failing(PracticalProvider):
        async def analyze_skill(self, packet, **kwargs):
            error = ProviderOutputError(); error.usage = UsageInfo(input_tokens=12, output_tokens=8)
            raise error
    pipeline, _ = make_pipeline(tmp_path, provider=Failing())
    quota = QuotaService(InMemoryQuotaStore())
    with TestClient(registered_app(pipeline, quota=quota)) as client:
        assert client.post('/api/skills/analyze', json=body()).status_code == 503
    assert quota.registered_status('fixture-analysis-user').remaining_tokens == 10000000


def test_privacy_blocks_calls_and_byok_never_uses_platform_budget(tmp_path, monkeypatch):
    provider = PracticalProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    quota = QuotaService(InMemoryQuotaStore())
    with TestClient(registered_app(pipeline, quota=quota, privacy=True)) as client:
        assert client.post('/api/skills/analyze', json=body()).status_code == 409
    assert not provider.calls and not quota.store._reservations
    provider.name = 'custom'
    monkeypatch.setattr('app.api.practical_skills.resolve_custom_provider', lambda *args: provider)
    def forbidden(*args):
        raise AssertionError('BYOK must not resolve or charge platform')
    monkeypatch.setattr(pipeline, 'platform_provider', forbidden)
    monkeypatch.setattr(pipeline, 'regeneration_usage_controls', forbidden)
    with TestClient(registered_app(pipeline, quota=quota)) as client:
        request = body() | {'custom_provider': dict(base_url='https://api.deepseek.com', model='fixture',
            api_key='synthetic-private-key', data_processing_accepted=True)}
        response = client.post('/api/skills/analyze', json=request)
        assert response.status_code == 200 and response.json()['provider_id'] == 'custom'
        assert 'synthetic-private-key' not in response.text
    assert not quota.store._reservations


def test_registered_requests_require_csrf_and_trusted_origin():
    from tests.test_auth_api import _client, _register_and_verify, ORIGIN
    client, mailer = _client(); _register_and_verify(client, mailer)
    assert client.post('/api/auth/login', headers={'Origin': ORIGIN}, json={
        'email': 'user@example.com', 'password': 'password-12345'}).status_code == 200
    assert client.post('/api/skills/analyze', json=body()).status_code == 403
    assert client.post('/api/skills/analyze', headers={'Origin': ORIGIN}, json=body()).status_code == 403
    csrf = client.get('/api/auth/csrf').json()['csrf_token']
    assert client.post('/api/skills/analyze', headers={'Origin': 'https://attacker.example',
        'X-CSRF-Token': csrf}, json=body()).status_code == 403


def test_anonymous_and_untrusted_custom_host_do_not_reach_provider(tmp_path):
    provider = PracticalProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    with TestClient(create_app(pipeline.settings.model_copy(update={'deployment_mode': 'test'}), pipeline=pipeline)) as client:
        assert client.post('/api/skills/analyze', json=body()).status_code in (401, 403)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/skills/analyze', json=body() | {'custom_provider': {
            'base_url': 'https://127.0.0.1', 'model': 'fixture', 'api_key': 'synthetic-private-key',
            'data_processing_accepted': True}})
        assert response.status_code == 422 and 'synthetic-private-key' not in response.text
    assert not provider.calls


def test_qwen_adapter_uses_task_specific_bounded_json_request():
    import asyncio
    async def exercise():
        requests = []
        def respond(request):
            requests.append(json.loads(request.content))
            return deepseek_response(json.dumps(prose('timeline'), ensure_ascii=False))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = QwenProvider(api_key='synthetic-key', model='qwen-fixture',
                base_url='https://maas.qianwenaiapi.com/compatible-mode/v1', client=client)
            result = await provider.analyze_skill(prepare_skill('timeline', SOURCES))
        assert len(requests) == 1 and result.analysis.skill_id == 'timeline'
        assert requests[0]['response_format'] == {'type': 'json_object'}
        assert requests[0]['enable_thinking'] is False
        assert requests[0]['max_tokens'] <= 6144
    asyncio.run(exercise())
