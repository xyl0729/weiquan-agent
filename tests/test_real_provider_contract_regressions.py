"""Actual provider envelopes and expanded citations must reach HTTP and history."""
import asyncio
import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.agent.errors import ProviderOutputError
from app.api.schemas import ReplyResponse, ConsultResponse
from app.main import create_app
from app.providers.deepseek import _load_json_object
from tests.test_consultation_composition_compat import validated
from tests.test_grounding import packet
from tests.test_pipeline import make_pipeline
from tests.test_consultation_library import library


def test_single_object_array_is_only_a_transport_envelope():
    assert _load_json_object('[{"actions": []}]') == {'actions': []}


@pytest.mark.parametrize('content', ['[]','[{},{}]','[1]','[[{}]]','null','1','{"a":1} trailing'])
def test_ambiguous_or_non_object_envelopes_still_fail(content):
    with pytest.raises(ProviderOutputError): _load_json_object(content)


def test_singleton_envelope_keeps_all_composition_validation():
    from app.providers.deepseek import DeepSeekProvider
    from app.agent.grounding import build_local_answer
    from app.agent.models import UsageInfo
    source=packet();draft=build_local_answer(source)
    provider=DeepSeekProvider(api_key='test-only-placeholder')
    raw=[draft.model_dump(mode='json')]
    result=provider._validate_grounded_composition(json.dumps(raw),UsageInfo(),None,source,draft)
    assert result.direct_reply == draft.direct_reply
    raw[0]['used_statute_ids']=['invented-law']
    with pytest.raises(ProviderOutputError):
        provider._validate_grounded_composition(json.dumps(raw),UsageInfo(),None,source,draft)


def test_public_reply_accepts_the_grounding_citation_capacity():
    refs=[f'law.{i}' for i in range(12)]
    assert ReplyResponse(text='核对原文后继续处理。',citation_refs=refs).citation_refs == refs
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ReplyResponse(text='核对原文。',citation_refs=refs+['law.13'])


def test_expanded_general_followup_is_valid_over_http_stream_and_history(tmp_path,library):
    from app.providers.fake import FakeProvider
    from app.agent.models import ExtractionResult
    provider=FakeProvider(responses=[ExtractionResult(candidate_topic_id='service_contract',topic_label='宠物寄养纠纷',
        turn_intent='question' if i==0 else 'stated_goal',explicit_question='怎么办？' if i==0 else None,
        bounded_answer='先明确接回猫，再核对对方提出的费用和损失依据。',
        facts={'amount':3000,'counterparty':'朋友'},confidence=.9,
        provider='fake',model='fake-deterministic-v1') for i in range(2)])
    pipeline, store=make_pipeline(tmp_path,provider=provider)
    pipeline.settings=pipeline.settings.model_copy(update={'law_library_db_path':library})
    client=TestClient(create_app(pipeline.settings,pipeline=pipeline))
    first=client.post('/api/consult',json={'message':'我把猫放朋友那寄养，他现在说猫把他家沙发抓坏了，让我赔三千才给我接走，怎么办'})
    assert first.status_code==200
    assert first.json()['coverage']['topic_id']=='service_contract',first.json().get('provider_error_code')
    sid=first.json()['session_id']
    second=client.post('/api/consult/stream',json={'session_id':sid,'message':'按民法典第883条和第884条，我希望先接回猫。'})
    assert 'event: result' in second.text,second.text
    data=[json.loads(line[6:]) for line in second.text.splitlines() if line.startswith('data: ')][-1]
    assert data['reply'] is not None,{'first':first.json().get('coverage'),'second':data.get('coverage'),'kind':data['turn_kind']}
    assert len(data['reply']['citation_refs'])>3
    assert data['reply']['citation_refs']==[c['ref'] for c in data['citations']]
    assert ConsultResponse.model_validate(data)
    detail=client.get(f'/api/sessions/{sid}')
    assert detail.status_code==200
    assert len(detail.json()['turns'])==2


def test_invalid_public_contract_never_commits_an_unreadable_turn(tmp_path,monkeypatch):
    from app.agent.pipeline import PipelineResult
    from app.agent.errors import DataIntegrityError
    pipeline,store=make_pipeline(tmp_path);ids=[]
    original=PipelineResult.public_payload
    def corrupt(result):
        ids.append(result.session_id)
        payload=original(result)
        payload['usage']['input_tokens']=-1
        return payload
    monkeypatch.setattr(PipelineResult,'public_payload',corrupt)
    with pytest.raises(DataIntegrityError):
        asyncio.run(pipeline.consult(message='朋友借走我的东西一直不还'))
    assert ids and not store.list_turns(ids[-1])


def test_new_unverified_case_hint_has_a_valid_http_contract(tmp_path):
    pipeline,_=make_pipeline(tmp_path)
    client=TestClient(create_app(pipeline.settings,pipeline=pipeline))
    first=client.post('/api/consult',json={'message':'借给朋友2000元，他一直不还钱'}).json()
    second=client.post('/api/consult',json={'session_id':first['session_id'],
        'message':'另外一件事，另一位朋友借了钱一直不还'})
    assert second.status_code==200
    assert second.json()['turn_kind']=='new_case'


def test_new_case_after_emergency_does_not_reuse_emergency_coverage(tmp_path):
    pipeline,_=make_pipeline(tmp_path)
    client=TestClient(create_app(pipeline.settings,pipeline=pipeline))
    first=client.post('/api/consult',json={'message':'有人拿刀威胁我，我现在很危险'}).json()
    second=client.post('/api/consult',json={'session_id':first['session_id'],
        'message':'另外一件事，另一个人给我带来了困扰'})
    assert second.status_code==200
    assert second.json()['turn_kind']=='new_case'
    assert second.json()['coverage'] is None
