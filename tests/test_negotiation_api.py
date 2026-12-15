import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.errors import ProviderOutputError
from app.agent.models import UsageInfo
from app.main import create_app
from app.providers.deepseek import DeepSeekProvider
from app.providers.fake import FakeProvider
from app.providers.qwen import QwenProvider
from app.providers.practical_skills import NegotiationProse, SkillComposition, prepare_skill, validate_skill
from app.limits.reservations import InMemoryQuotaStore, QuotaService
from tests.test_ai_material_analysis_api import registered_app
from tests.test_negotiation_skill import negotiation
from tests.test_pipeline import make_pipeline, create_confirmed_attachment
from tests.test_practical_skills import SOURCES
from tests.test_providers import deepseek_response


def body():
    return dict(skill_id='negotiation', sources=[dict(name=s['name'], text=s['text']) for s in SOURCES])


class NegotiationProvider(FakeProvider):
    name = 'qwen'
    model = 'synthetic-negotiation'

    def __init__(self, outcome='ok'):
        self.outcome = outcome
        self.calls = []

    async def analyze_skill(self, packet, **kwargs):
        self.calls.append(packet)
        output = negotiation()
        output['items'][0]['references'] = [dict(source_id=s.source_id, paragraph=p.index)
            for s in packet.sources for p in s.paragraphs][:4]
        if self.outcome == 'unsafe':
            output['items'][0]['message_draft'] = '我接受扣款。'
            # A provider bypassing validation must still be checked by assemble_skill.
            return SkillComposition(analysis=NegotiationProse(**output), usage=UsageInfo(input_tokens=12, output_tokens=8))
        if self.outcome == 'error':
            error = ProviderOutputError(); error.usage = UsageInfo(input_tokens=12, output_tokens=8)
            raise error
        return validate_skill(json.dumps(output, ensure_ascii=False), packet).model_copy(
            update={'usage': UsageInfo(input_tokens=12, output_tokens=8)})


def test_actual_endpoint_has_grounded_messages_usage_and_no_case_mutation(tmp_path):
    provider = NegotiationProvider(); pipeline, _ = make_pipeline(tmp_path, provider=provider)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/skills/analyze', json=body())
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['skill_id'] == 'negotiation' and data['usage']['total_tokens'] == 20
        assert data['items'][0]['references'][1]['quote'] == SOURCES[1]['text']
        assert client.get('/api/sessions').json()['sessions'] == []
        assert 'no-store' in response.headers['cache-control']
    assert len(provider.calls) == 1


@pytest.mark.parametrize('bad', [
    {'opponent_source_index': 2}, {'opponent_attachment_id': str(uuid4())},
    {'focus': 'x' * 501}, {'sources': []},
    {'sources': [dict(name='材料', text=' ')]},
    {'attachment_ids': [str(uuid4())]},
    {'provider_id': 'qwen', 'custom_provider': {'base_url': 'https://api.deepseek.com',
        'model': 'synthetic', 'api_key': 'synthetic-private-key', 'data_processing_accepted': True}},
])
def test_bad_input_does_not_start_provider(tmp_path, bad):
    provider = NegotiationProvider(); pipeline, _ = make_pipeline(tmp_path, provider=provider)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        assert client.post('/api/skills/analyze', json=body() | bad).status_code == 422
    assert not provider.calls


def test_owned_confirmed_material_works_and_foreign_or_pending_are_blocked(tmp_path):
    provider = NegotiationProvider(); pipeline, _ = make_pipeline(tmp_path, provider=provider)
    own = create_confirmed_attachment(pipeline, text='\n'.join(s['text'] for s in SOURCES))
    other = pipeline.attachments.create_processing(owner_id=str(uuid4()), original_name='private.pdf',
        media_type='application/pdf', size_bytes=5, sha256='d' * 64).id
    pending = pipeline.attachments.create_processing(original_name='pending.pdf',
        media_type='application/pdf', size_bytes=5, sha256='e' * 64).id
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        for aid, status in [(other, 404), (pending, 409)]:
            assert client.post('/api/skills/analyze', json=dict(skill_id='negotiation', attachment_ids=[str(aid)])).status_code == status
        assert not provider.calls
        response = client.post('/api/skills/analyze', json=dict(skill_id='negotiation', attachment_ids=[own]))
        assert response.status_code == 200, response.text
        assert {r['source_id'] for r in response.json()['items'][0]['references']} == {own}


@pytest.mark.parametrize('outcome,code,remaining', [('ok', 200, 9), ('error', 503, 10), ('unsafe', 503, 10)])
def test_fake_skill_outcomes_do_not_invent_upstream_token_charges(tmp_path, outcome, code, remaining):
    provider = NegotiationProvider(outcome); pipeline, _ = make_pipeline(tmp_path, provider=provider)
    quota = QuotaService(InMemoryQuotaStore())
    with TestClient(registered_app(pipeline, quota=quota)) as client:
        response = client.post('/api/skills/analyze', json=body())
        assert response.status_code == code, response.text
    assert quota.registered_status('fixture-analysis-user').remaining_tokens == 10000000
    assert not quota.store._reservations  # Fake output has no upstream token charge.


def test_privacy_and_offline_model_do_not_generate_a_fake_negotiation(tmp_path):
    provider = NegotiationProvider(); pipeline, _ = make_pipeline(tmp_path, provider=provider)
    with TestClient(registered_app(pipeline, privacy=True)) as client:
        assert client.post('/api/skills/analyze', json=body()).status_code == 409
    assert not provider.calls
    pipeline, _ = make_pipeline(tmp_path / 'offline')
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        assert client.post('/api/skills/analyze', json=body()).status_code == 503


def test_byok_has_no_platform_charge_or_key_echo(tmp_path, monkeypatch):
    provider = NegotiationProvider(); provider.name = 'custom'
    pipeline, _ = make_pipeline(tmp_path, provider=provider); quota = QuotaService(InMemoryQuotaStore())
    monkeypatch.setattr('app.api.practical_skills.resolve_custom_provider', lambda *args: provider)
    def forbidden(*args): raise AssertionError('BYOK must not use the platform provider or budget')
    monkeypatch.setattr(pipeline, 'platform_provider', forbidden)
    monkeypatch.setattr(pipeline, 'regeneration_usage_controls', forbidden)
    with TestClient(registered_app(pipeline, quota=quota)) as client:
        response = client.post('/api/skills/analyze', json=body() | {'custom_provider': {
            'base_url': 'https://api.deepseek.com', 'model': 'synthetic',
            'api_key': 'synthetic-private-key', 'data_processing_accepted': True}})
        assert response.status_code == 200 and response.json()['provider_id'] == 'custom'
        assert 'synthetic-private-key' not in response.text
    assert not quota.store._reservations


@pytest.mark.parametrize('provider_class', [QwenProvider, DeepSeekProvider])
def test_both_model_adapters_send_the_new_task_contract(provider_class):
    async def exercise():
        requests = []
        def respond(request):
            requests.append(json.loads(request.content))
            return deepseek_response(json.dumps(negotiation(), ensure_ascii=False))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = provider_class(api_key='synthetic-key', model='synthetic-negotiation', client=client)
            result = await provider.analyze_skill(prepare_skill('negotiation', SOURCES))
        assert result.analysis.skill_id == 'negotiation' and len(requests) == 1
        assert requests[0]['response_format'] == {'type': 'json_object'}
        assert requests[0]['max_tokens'] <= 6144
        assert 'message_draft' in requests[0]['messages'][0]['content']
    asyncio.run(exercise())
