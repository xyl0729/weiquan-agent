"""Identity, budgets and source ownership for both AI analysis operations."""
import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.errors import ProviderOutputError
from app.agent.models import UsageInfo
from app.auth.dependencies import require_write_principal, get_auth_service
from app.auth.principal import RegisteredPrincipal
from app.deps import get_quota_service
from app.limits.rate_limit import hash_client_identifier
from app.limits.reservations import QuotaService, InMemoryQuotaStore
from app.main import create_app
from app.providers.material_analysis import MaterialAnalysisComposition
from app.providers.qwen import QwenProvider
from tests.test_ai_material_analysis import AnalysisProvider, TEXT, prose
from tests.test_pipeline import make_pipeline, create_confirmed_attachment


def registered_app(pipeline, *, quota=None, settings=None, privacy=False):
    app=create_app(settings or pipeline.settings,pipeline=pipeline)
    app.dependency_overrides[require_write_principal]=lambda:RegisteredPrincipal('fixture-analysis-user','session','user')
    app.dependency_overrides[get_auth_service]=lambda:SimpleNamespace(requires_privacy_acceptance=lambda **kw:privacy)
    if quota:app.dependency_overrides[get_quota_service]=lambda:quota
    return app


@pytest.mark.parametrize('outcome',['ok','error','invalid','cancel'])
def test_synthetic_analysis_output_does_not_invent_upstream_usage(tmp_path,outcome):
    pipeline,_=make_pipeline(tmp_path)
    class Provider(AnalysisProvider):
        async def analyze_materials(self,packet,**kwargs):
            if outcome=='error':raise ProviderOutputError()
            if outcome=='cancel':raise asyncio.CancelledError()
            raw=prose(packet)
            if outcome=='invalid':raw['findings'][0]['paragraph']=99
            return MaterialAnalysisComposition(**raw,usage=UsageInfo(input_tokens=5,output_tokens=7))
    pipeline.provider=Provider();quota=QuotaService(InMemoryQuotaStore())
    with TestClient(registered_app(pipeline,quota=quota)) as client:
        try:
            response=client.post('/api/tools/materials/analyze',json={'text':TEXT})
            assert response.status_code==(200 if outcome=='ok' else 503),response.text
        except BaseException:
            assert outcome=='cancel'
    assert quota.registered_status('fixture-analysis-user').remaining_tokens == 10000000
    reservations=list(quota.store._reservations.values())
    assert not reservations  # Metering is tested at the actual HTTP boundary.


def test_privacy_required_before_call_or_reservation(tmp_path):
    pipeline,_=make_pipeline(tmp_path);provider=AnalysisProvider();provider.calls=[];pipeline.provider=provider
    quota=QuotaService(InMemoryQuotaStore())
    with TestClient(registered_app(pipeline,quota=quota,privacy=True)) as client:
        assert client.post('/api/tools/materials/analyze',json={'text':TEXT}).status_code==409
    assert not quota.store._reservations and not provider.calls


def test_registered_csrf_and_origin_are_enforced():
    from tests.test_auth_api import _client, _register_and_verify, ORIGIN
    client,mailer=_client();_register_and_verify(client,mailer)
    assert client.post('/api/auth/login',headers={'Origin':ORIGIN},json={'email':'user@example.com','password':'password-12345'}).status_code==200
    for path in ['/api/tools/materials/analyze','/api/tools/contracts/analyze']:
        assert client.post(path,json={'text':TEXT}).status_code==403
        assert client.post(path,json={'text':TEXT},headers={'Origin':ORIGIN}).status_code==403
        csrf=client.get('/api/auth/csrf').json()['csrf_token']
        assert client.post(path,json={'text':TEXT},headers={'Origin':'https://attacker.example','X-CSRF-Token':csrf}).status_code==403


def test_anonymous_and_untrusted_custom_host_never_reach_model(tmp_path):
    pipeline,_=make_pipeline(tmp_path);provider=AnalysisProvider();provider.calls=[];pipeline.provider=provider
    with TestClient(create_app(pipeline.settings.model_copy(update={'deployment_mode':'test'}),pipeline=pipeline)) as client:
        assert client.post('/api/tools/materials/analyze',json={'text':TEXT}).status_code in (401,403)
    with TestClient(create_app(pipeline.settings,pipeline=pipeline)) as client:
        response=client.post('/api/tools/materials/analyze',json={'text':TEXT,'custom_provider':{
            'base_url':'https://127.0.0.1','model':'fixture','api_key':'private-fixture-key','data_processing_accepted':True}})
        assert response.status_code==422 and 'private-fixture-key' not in response.text
    assert not provider.calls


def test_byok_does_not_consume_platform_quota_or_usage_controls(tmp_path,monkeypatch):
    pipeline,_=make_pipeline(tmp_path);quota=QuotaService(InMemoryQuotaStore())
    custom=AnalysisProvider();custom.name='custom';custom.calls=[]
    monkeypatch.setattr('app.api.material_analysis.resolve_custom_provider',lambda *args:custom)
    def unexpected(*args):raise AssertionError('platform should not be resolved')
    monkeypatch.setattr(pipeline,'platform_provider',unexpected)
    monkeypatch.setattr(pipeline,'regeneration_usage_controls',unexpected)
    with TestClient(registered_app(pipeline,quota=quota)) as client:
        response=client.post('/api/tools/contracts/analyze',json={'text':TEXT,'custom_provider':{
            'base_url':'https://api.deepseek.com','model':'fixture','api_key':'secret-fixture-key','data_processing_accepted':True}})
        assert response.status_code==200,response.text
        assert response.json()['provider_id']=='custom' and 'secret-fixture-key' not in response.text
    assert not quota.store._reservations


def test_attempt_budget_is_shared_by_material_and_contract_and_persists(tmp_path):
    pipeline,store=make_pipeline(tmp_path);calls=[]
    class Provider(AnalysisProvider):
        async def analyze_materials(self,packet,**kwargs):
            calls.append(packet.task);error=ProviderOutputError();error.usage=UsageInfo(input_tokens=10,output_tokens=20);raise error
    pipeline.platform_provider=lambda selected:Provider()
    settings=pipeline.settings.model_copy(update={'document_generation_attempt_limit_per_day':2})
    quota=QuotaService(InMemoryQuotaStore())
    for index in range(4):
        with TestClient(registered_app(pipeline,quota=quota,settings=settings)) as client:
            response=client.post('/api/tools/'+('materials' if index%2 else 'contracts')+'/analyze',json={'text':TEXT,'provider_id':'qwen' if index%2 else 'deepseek'})
            assert response.status_code==(503 if index<2 else 429),response.text
    assert len(calls)==2 and quota.registered_status('fixture-analysis-user').remaining_tokens == 10000000
    usage=store.get_usage(day=datetime.now(UTC).date(),client_hash=hash_client_identifier('0.0.0.0'),provider='qwen')
    assert usage.total_tokens==60


@pytest.mark.parametrize('raw_valid',[True,False])
def test_real_transport_records_usage_for_success_and_rejected_output(tmp_path,raw_valid):
    pipeline,store=make_pipeline(tmp_path)
    requests = []

    def respond(request):
        import json
        from app.providers.material_analysis import MaterialAnalysisPacket
        requests.append(request)
        packet=MaterialAnalysisPacket.model_validate_json(json.loads(request.content)['messages'][1]['content'])
        return httpx.Response(200,json={'choices':[{'message':{'content':json.dumps(prose(packet),ensure_ascii=False) if raw_valid else None}}],
            'usage':{'prompt_tokens':10,'completion_tokens':20,'total_tokens':30}})
    transport=httpx.AsyncClient(transport=httpx.MockTransport(respond))
    pipeline.provider=QwenProvider(api_key='fixture-key',model='qwen-fixture',client=transport)
    with TestClient(create_app(pipeline.settings,pipeline=pipeline)) as client:
        response=client.post('/api/tools/materials/analyze',json={'text':TEXT})
        assert response.status_code==(200 if raw_valid else 503),response.text
    assert len(requests) == (1 if raw_valid else 2)
    usage=store.get_usage(day=datetime.now(UTC).date(),client_hash=hash_client_identifier('0.0.0.0'),provider='qwen')
    assert usage is not None and usage.request_count == 1
    assert usage.total_tokens == 30 * len(requests)
    asyncio.run(transport.aclose())


def test_attachment_owner_confirmation_expiry_and_readonly(tmp_path):
    pipeline,store=make_pipeline(tmp_path);provider=AnalysisProvider();provider.calls=[];pipeline.provider=provider
    aid=create_confirmed_attachment(pipeline,text=TEXT)
    original=pipeline.attachments.get(aid)
    with TestClient(create_app(pipeline.settings,pipeline=pipeline)) as client:
        response=client.post('/api/tools/materials/analyze',json={'attachment_ids':[aid]})
        assert response.status_code==200,response.text
        assert response.json()['sources'][0]['attachment_id']==aid and pipeline.attachments.get(aid)==original
        pending=pipeline.attachments.create_processing(original_name='pending.pdf',media_type='application/pdf',size_bytes=5,sha256='b'*64)
        assert client.post('/api/tools/materials/analyze',json={'attachment_ids':[pending.id]}).status_code==409
        other=pipeline.attachments.create_processing(owner_id=str(uuid4()),original_name='private.pdf',media_type='application/pdf',size_bytes=5,sha256='c'*64)
        assert client.post('/api/tools/contracts/analyze',json={'attachment_ids':[other.id]}).status_code==404
        with store._connect() as c:c.execute('UPDATE attachments SET expires_at=? WHERE id=?',((datetime.now(UTC)-timedelta(seconds=1)).isoformat(),aid))
        assert client.post('/api/tools/materials/analyze',json={'attachment_ids':[aid]}).status_code==404
    assert len(provider.calls)==1
