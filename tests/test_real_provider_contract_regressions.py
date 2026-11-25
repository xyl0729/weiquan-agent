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


def test_rejected_prose_with_a_valid_citation_does_not_misreport_an_unbound_reference():
    import httpx
    from app.agent.grounding import build_local_answer
    from app.providers.deepseek import DeepSeekProvider
    from tests.test_providers import deepseek_response
    source = packet(topic_id='service_contract', current_goal=None,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    draft = build_local_answer(source).model_dump(mode='json')
    captured = []
    def handler(request):
        body = json.loads(request.content)
        captured.append(body)
        answer = dict(draft)
        if len(captured) == 1:
            answer['direct_reply'] = '依据《民法典》第577条，服务未按约完成，你必然获赔。'
        return deepseek_response(json.dumps(answer, ensure_ascii=False))
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await DeepSeekProvider(api_key='fixture', client=client).compose_grounded_answer(source)
    result = asyncio.run(exercise())
    assert len(captured) == 2
    correction = captured[1]['messages'][-1]['content']
    assert 'direct_reply含未绑定的条号或网址' not in correction
    assert '保证结果' in correction
    assert result.direct_reply == draft['direct_reply']


def test_single_object_array_is_only_a_transport_envelope():
    assert _load_json_object('[{"actions": []}]') == {'actions': []}


@pytest.mark.parametrize('content', ['[]','[{},{}]','[1]','[[{}]]','null','1','{"a":1} trailing'])
def test_ambiguous_or_non_object_envelopes_still_fail(content):
    with pytest.raises(ProviderOutputError): _load_json_object(content)


@pytest.mark.parametrize('content', [
    '{"letter_body":"请提供记录。","letter_body":"请提供记录。"}',
    '{"facts":{"paid":false,"paid":true}}',
    '[{"field":"facts","value":{"amount":80,"amount":800}}]',
])
def test_duplicate_json_keys_do_not_silently_replace_candidate_content(content):
    with pytest.raises(ProviderOutputError):
        _load_json_object(content)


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
    composition = provider._validate_grounded_composition(json.dumps(raw),UsageInfo(),None,source,draft)
    from app.agent.grounding import merge_grounded_answer
    merged = merge_grounded_answer(source, draft, composition)
    assert 'invented-law' not in merged.used_statute_ids
    assert merged.direct_reply == draft.direct_reply


def test_public_reply_accepts_the_grounding_citation_capacity():
    refs=[f'law.{i}' for i in range(20)]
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
    assert data['guidance'] is not None,{'first':first.json().get('coverage'),'second':data.get('coverage'),'kind':data['turn_kind']}
    assert len(data['citations'])>3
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


def test_final_public_goal_conflict_cannot_be_saved(tmp_path, monkeypatch):
    import shutil
    from app.agent.pipeline import PipelineResult
    from app.providers.content_review import ContentReviewRequired
    from tests.test_pipeline import PROJECT_ROOT
    statute = tmp_path / 'statutes.db'
    shutil.copy2(PROJECT_ROOT / 'data/statutes.db', statute)
    pipeline, store = make_pipeline(tmp_path, statute_path=statute)
    original = PipelineResult.public_payload
    sessions = []
    def corrupt(result):
        sessions.append(result.session_id)
        payload = original(result)
        payload['reply'] = {'text': '请退费。', 'suggested_actions': [], 'citation_refs': [], 'new_case': None}
        return payload
    monkeypatch.setattr(PipelineResult, 'public_payload', corrupt)
    with pytest.raises(ContentReviewRequired):
        asyncio.run(pipeline.consult(message='朋友借的书还没还，暂不提退费，先问归还安排。'))
    assert sessions and not store.list_turns(sessions[-1])


def test_new_case_after_emergency_does_not_reuse_emergency_coverage(tmp_path):
    pipeline,_=make_pipeline(tmp_path)
    client=TestClient(create_app(pipeline.settings,pipeline=pipeline))
    first=client.post('/api/consult',json={'message':'有人拿刀威胁我，我现在很危险'}).json()
    second=client.post('/api/consult',json={'session_id':first['session_id'],
        'message':'另外一件事，另一个人给我带来了困扰'})
    assert second.status_code==200
    assert second.json()['turn_kind']=='new_case'
    assert second.json()['coverage'] is None


def test_semantic_review_uses_raw_roles_and_reviews_every_delivered_field():
    from app.agent.grounding import GroundedAnswerDraft
    from app.providers.content_review import build_review_packet, review_payload
    original = packet(current_message='对方说我同意赔偿，我没有同意。',
                      direct_answer_draft='我已同意赔偿。', formal_findings=['用户同意赔偿。'],
                      letter_draft='我承诺赔偿。')
    candidate = GroundedAnswerDraft(direct_reply='对方称你同意赔偿，你对此否认。',
        actions=['先核对聊天原文。'], evidence=['保存聊天记录。'],
        legal_explanation=['是否适用违约责任仍需核对合同义务。'],
        limitations=['现有材料不能证明同意赔偿。'], next_question='能否提供聊天原文？',
        letter_body='我尚未同意赔偿，请提供你所依据的记录。')
    review = build_review_packet('consultation', original, candidate)
    assert {unit.path for unit in review.units} == {
        'direct_reply', 'actions[0]', 'evidence[0]', 'legal_explanation[0]',
        'limitations[0]', 'next_question', 'letter_body', 'formal_findings[0]'}
    assert any(source.role == 'user_statement' and source.text == original.current_message
               for source in review.sources)
    assert not any(source.text in {'我已同意赔偿。', '用户同意赔偿。', '我承诺赔偿。'}
                   for source in review.sources)
    payload = review_payload(review)
    assert set(payload) == {'messages', 'response_format', 'max_tokens', 'temperature'}
    assert payload['temperature'] == 0
    assert payload['messages'][0]['role'] == 'system'
    assert payload['messages'][1]['role'] == 'user'
    assert json.loads(payload['messages'][1]['content'])['task'] == 'consultation'


def _review_document():
    from app.providers.content_review import build_review_packet
    from app.providers.document_drafting import DocumentDraftPacket, DocumentProse
    return build_review_packet('document',
        DocumentDraftPacket(kind='payment_notice', tone='plain', facts='对方欠我8000元。',
                            request='请核对付款安排。', date='2026年11月4日'),
        DocumentProse(facts='对方欠我8000元。', request='请核对付款安排。'))


def _supported_review(review):
    # Fixtures select the independently known original field, never generated prose.
    originals = {source.path: source for source in review.sources}
    return {'units': [{'unit_id': unit.unit_id, 'status': 'supported',
        'references': [{'source_id': originals[path].source_id,
                        'quote': originals[path].text} for path in (['facts', 'request'] if unit.path in {'request', 'source_coverage'} else [unit.path])], 'category': None}
        for unit in review.units], 'unresolved_needs': []}


def test_complete_source_located_semantic_review_passes():
    from app.providers.content_review import parse_review
    review = _review_document()
    assert parse_review(json.dumps(_supported_review(review), ensure_ascii=False), review) is None


@pytest.mark.parametrize('corruption', ['missing', 'duplicate', 'unknown_unit', 'unknown_source',
    'nonliteral', 'no_reference', 'blanket_not_applicable', 'unknown_field', 'empty'])
def test_semantic_review_fails_closed_on_invalid_or_uncovered_assessments(corruption):
    from app.providers.content_review import ContentReviewUnavailable, parse_review
    review = _review_document()
    response = _supported_review(review)
    if corruption == 'missing': response['units'].pop()
    elif corruption == 'duplicate': response['units'].append(response['units'][0])
    elif corruption == 'unknown_unit': response['units'][0]['unit_id'] = 'invented'
    elif corruption == 'unknown_source': response['units'][0]['references'][0]['source_id'] = 'invented'
    elif corruption == 'nonliteral': response['units'][0]['references'][0]['quote'] = '对方已归还8000元。'
    elif corruption == 'no_reference': response['units'][0]['references'] = []
    elif corruption == 'blanket_not_applicable':
        response['units'][0].update(status='not_applicable', references=[])
    elif corruption == 'unknown_field': response['revised_text'] = '泄露正文'
    elif corruption == 'empty': response['units'] = []
    with pytest.raises(ContentReviewUnavailable) as caught:
        parse_review(json.dumps(response, ensure_ascii=False), review)
    assert caught.value.code == 'content_review_unavailable'
    assert caught.value.review_issues == []


def test_semantic_rejection_renders_only_server_excerpt_and_fixed_question():
    from app.providers.content_review import ContentReviewRequired, parse_review
    review = _review_document()
    response = _supported_review(review)
    response['units'][0].update(status='contradicted', category='role_reversal')
    with pytest.raises(ContentReviewRequired) as caught:
        parse_review(json.dumps(response, ensure_ascii=False), review)
    assert caught.value.code == 'content_review_required'
    assert caught.value.review_issues == [{'category': 'role_reversal',
        'excerpt': '对方欠我8000元。', 'question': '请核对谁向谁提出要求、谁负有义务，以及各方原话。'}]


def test_critical_omission_blocks_even_when_every_unit_has_supported_review():
    from app.providers.content_review import ContentReviewRequired, parse_review
    review = _review_document()
    response = _supported_review(review)
    original = next(source for source in review.sources if source.path == 'request')
    response['unresolved_needs'] = [{'category': 'unresolved_request',
        'source_id': original.source_id, 'quote': '核对付款安排'}]
    with pytest.raises(ContentReviewRequired) as caught:
        parse_review(json.dumps(response, ensure_ascii=False), review)
    assert caught.value.review_issues[0]['excerpt'] == '核对付款安排'


def test_review_finding_cannot_borrow_a_different_paragraph_or_undeclared_law():
    from app.providers.content_review import build_review_packet, ContentReviewUnavailable, parse_review
    from app.providers.material_analysis import MaterialAnalysisPacket, MaterialAnalysisProse
    original = MaterialAnalysisPacket(task='materials', sources=[{'source_id': 'm1', 'name': '聊天',
        'paragraphs': [{'index': 1, 'text': '对方称我已同意赔偿。'},
                       {'index': 2, 'text': '我没有同意赔偿。'}]}])
    candidate = MaterialAnalysisProse(summary='赔偿是否获得同意存在争议。',
        sources=[{'source_id': 'm1', 'title': '聊天记录', 'purpose': '核对双方说法。', 'paragraphs': [1, 2]}],
        findings=[{'source_id': 'm1', 'paragraph': 1, 'kind': 'dispute', 'title': '对方说法',
            'explanation': '对方称用户已同意赔偿。', 'question': '有无同意记录？',
            'suggestion': '核对聊天原文。'}], next_steps=['核对双方原话。'])
    review = build_review_packet('materials', original, candidate)
    referenced = next(source for source in review.sources if source.path == 'sources[0].paragraphs[0].text')
    other = next(source for source in review.sources if source.path == 'sources[0].paragraphs[1].text')
    units = []
    for unit in review.units:
        units.append({'unit_id': unit.unit_id, 'status': 'supported', 'category': None,
            'references': [{'source_id': referenced.source_id, 'quote': referenced.text}]})
    finding = next(unit for unit in review.units if unit.path == 'findings[0].explanation')
    assert other.source_id not in finding.allowed_source_ids
    next(item for item in units if item['unit_id'] == finding.unit_id)['references'] = [
        {'source_id': other.source_id, 'quote': other.text}]
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps({'units': units, 'unresolved_needs': []}, ensure_ascii=False), review)


@pytest.mark.parametrize('content', ['null', '[]', '{}', '{',
    '{"units":[],"units":[],"unresolved_needs":[]}',
    '{"units":[],"unresolved_needs":[]} trailing'])
def test_review_malformed_or_duplicate_json_cannot_release_a_candidate(content):
    from app.providers.content_review import ContentReviewUnavailable, parse_review
    with pytest.raises(ContentReviewUnavailable): parse_review(content, _review_document())


def test_reviewer_uncertainty_blocks_even_when_source_references_are_valid():
    from app.providers.content_review import ContentReviewRequired, parse_review
    review = _review_document()
    response = _supported_review(review)
    response['units'][0].update(status='uncertain', category='unsupported_fact')
    with pytest.raises(ContentReviewRequired) as caught:
        parse_review(json.dumps(response, ensure_ascii=False), review)
    assert caught.value.review_issues[0]['category'] == 'unsupported_fact'


def test_content_repair_receives_verified_reviewer_sources_not_just_error_category():
    from app.providers.content_review import ContentReviewRequired, parse_review
    review = _review_document()
    response = _supported_review(review)
    response['units'][0].update(status='unsupported', category='role_reversal')
    with pytest.raises(ContentReviewRequired) as caught:
        parse_review(json.dumps(response, ensure_ascii=False), review)
    feedback = caught.value.repair_feedback
    assert feedback['reason'] == 'candidate_content_review'
    finding = feedback['reviewed_findings'][0]
    assert finding['candidate_path'] == review.units[0].path
    assert finding['category'] == 'role_reversal'
    source = next(s for s in review.sources if s.source_id==response['units'][0]['references'][0]['source_id'])
    assert finding['references'][0]['source_path'] == source.path
    assert finding['references'][0]['quote'] in source.text
    assert finding['references'][0]['role'] == source.role


def test_source_bound_rejection_explanation_reaches_repair_without_releasing_prose():
    from app.providers.content_review import ContentReviewRequired, parse_review
    review = _review_document()
    response = _supported_review(review)
    response['units'][0].update(status='unsupported', category='role_reversal',
        explanation='请核对欠款人的主体；该理由须与所引原话一起用于修稿。')
    with pytest.raises(ContentReviewRequired) as caught:
        parse_review(json.dumps(response, ensure_ascii=False), review)
    finding = caught.value.repair_feedback['reviewed_findings'][0]
    assert finding['explanation'] == response['units'][0]['explanation']
    assert finding['references'][0]['quote'] == '对方欠我8000元。'
    assert all('该理由' not in issue['question'] for issue in caught.value.review_issues)


@pytest.mark.parametrize('fault', ['wrong_source', 'invented_quote', 'unknown_field', 'too_long', 'wrong_type'])
def test_review_explanation_cannot_replace_source_or_schema_checks(fault):
    from app.providers.content_review import ContentReviewUnavailable, parse_review
    review = _review_document()
    response = _supported_review(review)
    row = response['units'][0]
    row['explanation'] = '来源已核对。'
    if fault == 'wrong_source': row['references'][0]['source_id'] = 'invented'
    elif fault == 'invented_quote': row['references'][0]['quote'] = '对方已经付款。'
    elif fault == 'unknown_field': row['revised_text'] = '未经审核的新正文'
    elif fault == 'too_long': row['explanation'] = 'x' * 601
    else: row['explanation'] = {'status': 'supported'}
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps(response, ensure_ascii=False), review)


@pytest.mark.parametrize('repeats_fault', [False, True])
@pytest.mark.parametrize('fault', ['unit_mixup', 'broken_json'])
def test_reviewer_unit_mixup_rechecks_same_full_candidate_once(repeats_fault, fault):
    import httpx
    from app.providers.content_review import ContentReviewUnavailable, build_review_packet
    from app.providers.document_drafting import DocumentDraftPacket, DocumentComposition
    from app.providers.qwen import QwenProvider
    from tests.test_providers import deepseek_response
    original = DocumentDraftPacket(kind='payment_notice', tone='plain',
        facts='对方欠我8000元。', request='请核对付款安排。')
    candidate = DocumentComposition(facts=original.facts, request=original.request)
    packet = build_review_packet('document', original, candidate)
    requests = []
    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        response = _supported_review(packet)
        if len(requests) == 1 or repeats_fault:
            if fault == 'broken_json':
                return deepseek_response('{"units": [], "unresolved_needs\': [], "]}')
            response['units'].append(dict(unit_id='c1', status='supported', references=[], category=None))
        return deepseek_response(json.dumps(response))
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = QwenProvider(api_key='fixture', client=client, content_review_enabled=True)
            if repeats_fault:
                with pytest.raises(ContentReviewUnavailable):
                    await provider._review_candidate('document', original, candidate, [])
            else:
                result = await provider._review_candidate('document', original, candidate, [])
                assert result.facts == candidate.facts and result.request == candidate.request
    asyncio.run(exercise())
    assert len(requests) == 2
    first, second = [json.loads(body['messages'][1]['content']) for body in requests]
    assert first['units'] == second['units']
    assert second['repair_feedback']['reason'] == ('invalid_review_unit' if fault == 'unit_mixup' else 'invalid_review_json')


def test_review_retry_retains_prior_assessment_and_names_missing_original_evidence():
    import httpx
    from app.providers.content_review import build_review_packet
    from app.providers.document_drafting import DocumentDraftPacket, DocumentComposition
    from app.providers.qwen import QwenProvider
    from tests.test_providers import deepseek_response
    original=DocumentDraftPacket(kind='refund_request',tone='plain',facts='我向乙购买相机，已支付1800元。',request='要求退货返还1800元。')
    candidate=DocumentComposition(facts=original.facts,request=original.request)
    review=build_review_packet('document',original,candidate)
    sent=[];first=[]
    def handler(req):
        wire=json.loads(req.content);sent.append(wire)
        response=_supported_review(review)
        if len(sent)==1:
            response['units'][1]['references']=[ref for ref in response['units'][1]['references'] if ref['source_id']=='s2']
            first.append(json.dumps(response,ensure_ascii=False))
            return deepseek_response(first[0])
        assert wire['messages'][-2]=={'role':'assistant','content':first[0]}
        feedback=json.loads(wire['messages'][1]['content'])['repair_feedback']
        assert feedback['missing_sources'][0]['source_id']=='s1'
        assert feedback['missing_sources'][0]['excerpts'][0]['text']==original.facts
        assert '重新审查全部' in wire['messages'][-1]['content']
        return deepseek_response(json.dumps(response))
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result=await QwenProvider(api_key='fixture',model='fixture',client=client,content_review_enabled=True)._review_candidate('document',original,candidate,[])
        assert result.request==candidate.request and len(sent)==2
    asyncio.run(run())


def test_review_feedback_identifies_candidate_ids_misused_as_evidence():
    from app.providers.content_review import build_review_packet, parse_review, ContentReviewProtocolError
    from app.providers.document_drafting import DocumentDraftPacket, DocumentComposition
    original = DocumentDraftPacket(kind='factual_statement', tone='plain',
        facts='款项到账尚未核实。', request='请提供记录。')
    review = build_review_packet('document', original, DocumentComposition(facts=original.facts, request=original.request))
    response = _supported_review(review)
    coverage = next(unit for unit in review.units if unit.claim_mode == 'source_coverage')
    row = next(row for row in response['units'] if row['unit_id'] == coverage.unit_id)
    row['references'].append({'source_id': 'u1', 'excerpt_id': 'u1.t1'})
    with pytest.raises(ContentReviewProtocolError) as caught:
        parse_review(json.dumps(response), review)
    fault = next(item for item in caught.value.repair_feedback['all_reference_faults']
        if item['reason'] == 'invalid_review_reference')
    assert (fault['unit_id'], fault['source_id'], fault['excerpt_id']) == (coverage.unit_id, 'u1', 'u1.t1')


def test_omission_repair_keeps_source_location_that_triggered_the_missing_request():
    from app.providers.content_review import ContentReviewRequired, parse_review
    review = _review_document()
    response = _supported_review(review)
    source = review.sources[0]
    response['unresolved_needs'] = [{'source_id':source.source_id,'quote':source.text,'category':'unresolved_request'}]
    with pytest.raises(ContentReviewRequired) as caught:
        parse_review(json.dumps(response, ensure_ascii=False), review)
    need = caught.value.repair_feedback['unresolved_needs'][0]
    assert need == {'source_path':source.path,'role':source.role,'quote':source.text,'category':'unresolved_request'}


def test_review_scopes_final_consultation_to_delivered_statute_references():
    from app.agent.grounding import GroundedAnswerDraft
    from app.providers.content_review import build_review_packet
    from tests.test_grounding import general_statute
    original = packet(verified_statutes=[general_statute(), general_statute('民法典.第五百八十四条')])
    final = GroundedAnswerDraft(direct_reply='先核对约定义务。', actions=['先核对聊天原文。'],
        evidence=['保存聊天记录。'], used_statute_ids=['民法典.第五百七十七条'])
    review = build_review_packet('consultation', original, final)
    used = next(source for source in review.sources if source.path == 'statutes[0]')
    unused = next(source for source in review.sources if source.path == 'statutes[1]')
    assert used.source_id in review.units[0].allowed_source_ids
    assert unused.source_id not in review.units[0].allowed_source_ids


def test_review_material_law_is_restricted_to_findings_declared_references():
    from app.providers.content_review import build_review_packet
    from app.providers.material_analysis import MaterialAnalysisPacket, MaterialAnalysisProse
    statutes = [{'ref': ref, 'law_name': '中华人民共和国民法典', 'article_no': number,
        'content': content, 'source_url': 'https://flk.npc.gov.cn/', 'effective_date': '2021-01-01'}
        for ref, number, content in [('a', '第五百七十七条', '不履行合同义务应当承担违约责任。'),
                                    ('b', '第五百八十四条', '损失赔偿额应当相当于因违约所造成的损失。')]]
    original = MaterialAnalysisPacket(task='contracts', sources=[{'source_id': 'm1', 'name': '合同',
        'paragraphs': [{'index': 1, 'text': '双方约定下周交付。'}]}], statutes=statutes)
    candidate = MaterialAnalysisProse(summary='需要核对交付约定。', sources=[{'source_id': 'm1',
        'title': '合同条款', 'purpose': '核对交付义务。', 'paragraphs': [1]}],
        findings=[{'source_id': 'm1', 'paragraph': 1, 'kind': 'clause', 'title': '交付义务',
            'explanation': '需核对是否按约交付，才能判断违约责任。', 'question': '',
            'suggestion': '保存交付凭证。', 'statute_refs': ['a']}], next_steps=[])
    review = build_review_packet('materials', original, candidate)
    laws = [source for source in review.sources if source.role == 'statute']
    finding = next(unit for unit in review.units if unit.path == 'findings[0].explanation')
    description = next(unit for unit in review.units if unit.path == 'sources[0].purpose')
    assert laws[0].source_id in finding.allowed_source_ids
    assert laws[1].source_id not in finding.allowed_source_ids
    assert not any(source.source_id in description.allowed_source_ids for source in laws)


def test_review_crosscheck_preserves_explicit_multi_source_scope():
    from app.providers.content_review import build_review_packet
    from app.providers.material_crosscheck import CrossCheckPacket, CrossCheckProse
    original = CrossCheckPacket(sources=[{'source_id': source_id, 'name': name,
        'paragraphs': [{'index': 1, 'text': text}, {'index': 2, 'text': '另一段不能借作依据。'}]}
        for source_id, name, text in [('m1', '用户陈述', '我没有同意赔偿。'),
                                      ('m2', '对方陈述', '对方称我同意赔偿。')]])
    candidate = CrossCheckProse(summary='双方说法冲突。', issues=[{'kind': 'conflict',
        'title': '赔偿同意有争议', 'explanation': '两份材料对是否同意赔偿记载不同。',
        'question': '能否提供完整聊天记录？', 'suggestion': '核对双方原话。',
        'references': [{'source_id': 'm1', 'paragraph': 1}, {'source_id': 'm2', 'paragraph': 1}]}],
        next_steps=['保存双方原话。'])
    review = build_review_packet('crosscheck', original, candidate)
    assert {unit.path for unit in review.units} == {'summary', 'issues[0].title',
        'issues[0].explanation', 'issues[0].question', 'issues[0].suggestion', 'issues[0].kind', 'next_steps[0]'}
    scoped = next(unit for unit in review.units if unit.path == 'issues[0].explanation')
    allowed = {source.path for source in review.sources if source.source_id in scoped.allowed_source_ids}
    assert allowed == {'sources[0].paragraphs[0].text', 'sources[1].paragraphs[0].text'}


def test_review_skill_includes_exact_opponent_statement_as_output_unit():
    from app.providers.content_review import build_review_packet
    from app.providers.practical_skills import SkillPacket, ReplyProse
    original = SkillPacket(skill_id='reply-analysis', opponent_source_id='m1', sources=[{
        'source_id': 'm1', 'name': '对方回复', 'paragraphs': [{'index': 1, 'text': '你已经同意赔偿。'}]}])
    candidate = ReplyProse(skill_id='reply-analysis', summary='对方提出赔偿同意的说法。',
        next_steps=['核对原始回复。'], items=[{'statement': '你已经同意赔偿。',
            'interpretation': '这是对方单方说法，不能直接认定为真实同意。',
            'check_question': '是否存在明确同意的记录？', 'response_direction': '要求对方提供记录。',
            'references': [{'source_id': 'm1', 'paragraph': 1}]}])
    review = build_review_packet('skill', original, candidate)
    assert {unit.path for unit in review.units} == {'summary', 'next_steps[0]', 'items[0].statement',
        'items[0].interpretation', 'items[0].check_question', 'items[0].response_direction'}
    assert next(source for source in review.sources if source.path.endswith('.text')).role == 'opponent_material'


def test_review_issues_bound_the_server_candidate_excerpt():
    from app.providers.content_review import ContentReviewRequired, build_review_packet, parse_review
    from app.providers.document_drafting import DocumentDraftPacket, DocumentProse
    original = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='原始事实。')
    review = build_review_packet('document', original, DocumentProse(facts='虚构事件。' * 60, request=''))
    response = {'units': [{'unit_id': review.units[0].unit_id, 'status': 'unsupported',
        'references': [], 'category': 'unsupported_fact'}], 'unresolved_needs': []}
    with pytest.raises(ContentReviewRequired) as caught: parse_review(json.dumps(response), review)
    assert caught.value.review_issues[0]['excerpt'] == ('虚构事件。' * 60)[:200]


def test_oversized_review_fails_before_spending_a_model_request():
    from pydantic import create_model
    from app.providers.content_review import ContentReviewUnavailable, build_review_packet
    from app.providers.document_drafting import DocumentDraftPacket
    original = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='原始事实。')
    candidate_type = create_model('ManyDeliveredFields', **{f'field{i}': (str, '事实。') for i in range(151)})
    with pytest.raises(ContentReviewUnavailable): build_review_packet('document', original, candidate_type())


def test_statute_applicability_notice_has_separate_exact_quote_source():
    from app.agent.grounding import GroundedAnswerDraft
    from app.providers.content_review import build_review_packet, parse_review
    original = packet()
    notice = original.verified_statutes[0].applicability_notice
    final = GroundedAnswerDraft(direct_reply=notice, actions=[original.allowed_actions[0]],
        evidence=[original.evidence_targets[0]],
        used_statute_ids=[original.verified_statutes[0].statute_id])
    review = build_review_packet('consultation', original, final)
    law = next(source for source in review.sources if source.role == 'statute')
    limitation = next(source for source in review.sources
                      if source.path == 'statutes[0].applicability_notice')
    assert limitation.role == 'limitation'
    assert limitation.text == notice and notice not in law.text
    original_paths = ['statutes[0].applicability_notice', 'allowed_actions[0]', 'evidence_targets[0]']
    by_path = {source.path: source for source in review.sources}
    response = {'units': [{'unit_id': unit.unit_id, 'status': 'supported', 'category': None,
        'references': [{'source_id': by_path[path].source_id, 'quote': by_path[path].text}]}
        for unit, path in zip(review.units, original_paths)], 'unresolved_needs': []}
    citation = next(unit for unit in review.units if unit.path == 'used_statute_ids[0]')
    response['units'].append({'unit_id': citation.unit_id, 'status': 'supported', 'category': None,
        'references': [{'source_id': source.source_id, 'quote': source.text}
                       for source in (law, by_path['current_message'])]})
    assert parse_review(json.dumps(response, ensure_ascii=False), review) is None


def test_consultation_formal_findings_are_reviewed_outputs_and_omission_blocks():
    from app.agent.grounding import GroundedAnswerDraft
    from app.providers.content_review import build_review_packet, ContentReviewUnavailable, parse_review
    original = packet(formal_findings=['已确认对方违约。'])
    final = GroundedAnswerDraft(direct_reply=original.current_message,
        actions=[original.allowed_actions[0]], evidence=[original.evidence_targets[0]])
    review = build_review_packet('consultation', original, final)
    finding = next(unit for unit in review.units if unit.path == 'formal_findings[0]')
    assert finding.text == '已确认对方违约。'
    assert not any(source.text == finding.text for source in review.sources)
    response = {'units': [{'unit_id': unit.unit_id, 'status': 'supported', 'category': None,
        'references': [{'source_id': review.sources[0].source_id, 'quote': review.sources[0].text}]}
        for unit in review.units if unit.path != 'formal_findings[0]'], 'unresolved_needs': []}
    with pytest.raises(ContentReviewUnavailable): parse_review(json.dumps(response), review)


def test_crosscheck_kind_is_semantic_output_and_needs_valid_source_support():
    from app.providers.content_review import build_review_packet, ContentReviewUnavailable, parse_review
    from app.providers.material_crosscheck import CrossCheckPacket, CrossCheckProse
    original = CrossCheckPacket(sources=[{'source_id': source_id, 'name': source_id,
        'paragraphs': [{'index': 1, 'text': text}]} for source_id, text in [
            ('m1', '我没有同意赔偿。'), ('m2', '对方称我同意赔偿。')]])
    candidate = CrossCheckProse(summary='双方对同意赔偿记载不同。', issues=[{'kind': 'conflict',
        'title': '是否同意赔偿', 'explanation': '双方说法有冲突。', 'question': '', 'suggestion': '',
        'references': [{'source_id': 'm1', 'paragraph': 1}, {'source_id': 'm2', 'paragraph': 1}]}], next_steps=[])
    conflict = build_review_packet('crosscheck', original, candidate)
    switched = candidate.model_copy(update={'issues': [candidate.issues[0].model_copy(update={'kind': 'support'})]})
    support = build_review_packet('crosscheck', original, switched)
    kind = next(unit for unit in conflict.units if unit.path == 'issues[0].kind')
    assert kind.text == '待核对差异'
    assert next(unit for unit in support.units if unit.path == kind.path).text == '相互印证线索'
    response = {'units': [{'unit_id': unit.unit_id, 'status': 'supported', 'category': None,
        'references': [] if unit.path == kind.path else [{'source_id': conflict.sources[1].source_id,
                                                       'quote': conflict.sources[1].text}]}
        for unit in conflict.units], 'unresolved_needs': []}
    with pytest.raises(ContentReviewUnavailable): parse_review(json.dumps(response), conflict)


def test_review_preserves_raw_extra_sources_and_rejects_extraction_only_support():
    from app.agent.grounding import GroundedAnswerDraft, GroundingPacket
    from app.providers.content_review import build_review_packet, ContentReviewUnavailable, parse_review
    class PacketWithSources(GroundingPacket):
        review_sources: list[str] = []
    original = packet(confirmed_facts={'agreement': '用户已经同意赔偿。'}).model_copy(update={
        'review_sources': ['用户原话：我没有同意赔偿。', '对方材料原文：你已经同意赔偿。']})
    final = GroundedAnswerDraft(direct_reply='用户已经同意赔偿。',
        actions=[original.allowed_actions[0]], evidence=[original.evidence_targets[0]])
    review = build_review_packet('consultation', original, final)
    extras = [source for source in review.sources if source.path.startswith('review_sources[')]
    assert [source.text for source in extras] == original.review_sources
    assert [source.role for source in extras] == ['historical_user_statement', 'material_statement']
    assert all(source.notice for source in extras)
    extracted = next(source for source in review.sources if source.role == 'extracted_fact')
    response = {'units': [{'unit_id': unit.unit_id, 'status': 'supported', 'category': None,
        'references': [{'source_id': extracted.source_id, 'quote': extracted.text}]}
        for unit in review.units], 'unresolved_needs': []}
    with pytest.raises(ContentReviewUnavailable): parse_review(json.dumps(response), review)


@pytest.mark.parametrize('kind', ['conflict', 'support'])
def test_crosscheck_review_must_examine_both_cited_materials(kind):
    from app.providers.content_review import build_review_packet, parse_review, ContentReviewUnavailable
    from app.providers.material_crosscheck import CrossCheckPacket, CrossCheckProse
    original = CrossCheckPacket(focus='核对双方说法。', sources=[
        {'source_id': 'm1', 'name': '用户陈述', 'paragraphs': [{'index': 1, 'text': '用户说没有收到退款。'}]},
        {'source_id': 'm2', 'name': '店家陈述', 'paragraphs': [{'index': 1, 'text': '店家说已经退款。'}]}])
    candidate = CrossCheckProse(summary='双方说法待核对。', next_steps=[], issues=[
        {'kind': kind, 'title': '退款状态', 'explanation': '需要比较双方的退款记载。',
         'question': '', 'suggestion': '', 'references': [
             {'source_id': 'm1', 'paragraph': 1}, {'source_id': 'm2', 'paragraph': 1}]}])
    review = build_review_packet('crosscheck', original, candidate)
    materials = [source for source in review.sources if source.role == 'material_statement']
    def response(selected):
        return {'units': [{'unit_id': unit.unit_id, 'status': 'supported', 'category': None,
            'references': [{'source_id': s.source_id, 'quote': s.text} for s in selected]}
            for unit in review.units], 'unresolved_needs': []}
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps(response(materials[:1]), ensure_ascii=False), review)
    # Complete quotes alone no longer establish that the compared events align.
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps(response(materials), ensure_ascii=False), review)


@pytest.mark.parametrize('source_role', ['user_goal', 'material_name'])
def test_material_fact_review_cannot_use_only_goal_or_filename(source_role):
    from app.providers.content_review import build_review_packet, parse_review, ContentReviewUnavailable
    from app.providers.material_analysis import MaterialAnalysisPacket, MaterialAnalysisProse
    original = MaterialAnalysisPacket(task='materials', focus='我希望拿回押金。', sources=[
        {'source_id': 'm1', 'name': '已同意扣费', 'paragraphs': [
            {'index': 1, 'text': '我没有同意扣费，要求说明依据。'}]}])
    candidate = MaterialAnalysisProse(summary='核对扣费。', sources=[
        {'source_id': 'm1', 'title': '扣费沟通', 'purpose': '核对是否同意扣费。', 'paragraphs': [1]}],
        findings=[{'source_id': 'm1', 'paragraph': 1, 'kind': 'fact', 'title': '扣费态度',
            'explanation': '用户未同意扣费。', 'question': '', 'suggestion': '', 'statute_refs': []}], next_steps=[])
    review = build_review_packet('materials', original, candidate)
    material = next(s for s in review.sources if s.role == 'material_statement')
    incidental = next(s for s in review.sources if s.role == source_role)
    response = {'units': [{'unit_id': u.unit_id, 'status': 'supported', 'category': None,
        'references': [{'source_id': material.source_id, 'quote': material.text}]} for u in review.units],
        'unresolved_needs': []}
    assert parse_review(json.dumps(response, ensure_ascii=False), review) is None
    target = next(u for u in review.units if u.path == ('sources[0].purpose' if source_role == 'material_name' else 'findings[0].explanation'))
    next(row for row in response['units'] if row['unit_id'] == target.unit_id)['references'] = [
        {'source_id': incidental.source_id, 'quote': incidental.text}]
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps(response, ensure_ascii=False), review)


def test_source_title_can_repeat_original_filename_without_using_it_as_fact():
    from app.providers.content_review import build_review_packet, parse_review
    from app.providers.material_analysis import MaterialAnalysisPacket, MaterialAnalysisProse
    original = MaterialAnalysisPacket(task='materials', sources=[{'source_id':'m1', 'name':'租赁合同',
        'paragraphs':[{'index':1, 'text':'退房时结清费用并交还钥匙。'}]}])
    candidate = MaterialAnalysisProse(summary='核对退房条款。', sources=[{'source_id':'m1',
        'title':'租赁合同', 'purpose':'核对退房条款。', 'paragraphs':[1]}], findings=[], next_steps=[])
    review = build_review_packet('materials', original, candidate)
    material = next(s for s in review.sources if s.role == 'material_statement')
    name = next(s for s in review.sources if s.role == 'material_name')
    rows=[]
    for unit in review.units:
        source = name if unit.path == 'sources[0].title' else material
        rows.append({'unit_id':unit.unit_id, 'status':'supported', 'category':None,
                     'references':[{'source_id':source.source_id,'quote':source.text}]})
    assert parse_review(json.dumps({'units':rows,'unresolved_needs':[]},ensure_ascii=False),review) is None


def test_material_citation_link_requires_review_of_law_and_referenced_material():
    from app.providers.content_review import build_review_packet, parse_review, ContentReviewUnavailable
    from app.providers.material_analysis import MaterialAnalysisPacket, MaterialAnalysisProse
    original = MaterialAnalysisPacket(task='contracts', sources=[{'source_id':'m1','name':'合同',
        'paragraphs':[{'index':1,'text':'约定下周交付，是否交付尚待核实。'}]}], statutes=[
        {'ref':'law-a','law_name':'测试法条','article_no':'第一条','content':'以存在合同义务为适用条件。',
         'source_url':'https://example.test/law','effective_date':'2021-01-01'}])
    candidate = MaterialAnalysisProse(summary='核对交付义务。', sources=[{'source_id':'m1',
        'title':'合同','purpose':'核对交付义务。','paragraphs':[1]}], findings=[
        {'source_id':'m1','paragraph':1,'kind':'clause','title':'交付义务',
         'explanation':'合同约定了交付时间，实际履行仍需核实。','question':'','suggestion':'',
         'statute_refs':['law-a']}],next_steps=[])
    review = build_review_packet('materials', original, candidate)
    citation = next((u for u in review.units if u.path == 'findings[0].statute_refs[0]'), None)
    assert citation is not None, '法条ID必须作为待核对的关联，不能只当元数据跳过'
    material = next(s for s in review.sources if s.role=='material_statement')
    law = next(s for s in review.sources if s.role=='statute')
    rows=[{'unit_id':u.unit_id,'status':'supported','category':None,
           'references':[{'source_id':material.source_id,'quote':material.text}]} for u in review.units]
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps({'units':rows,'unresolved_needs':[]},ensure_ascii=False),review)
    row=next(r for r in rows if r['unit_id']==citation.unit_id)
    row['references'].append({'source_id':law.source_id,'quote':law.text})
    assert parse_review(json.dumps({'units':rows,'unresolved_needs':[]},ensure_ascii=False),review) is None


def test_formal_plan_citations_are_reviewed_even_when_composer_did_not_select_them():
    from app.providers.content_review import build_review_packet
    from app.agent.grounding import GroundedAnswerDraft
    original=packet().model_copy(update={'review_plan':True,
        'review_plan_citation_ids':[s.statute_id for s in packet().verified_statutes]})
    final=GroundedAnswerDraft(direct_reply='仅按当前事实核对。',actions=['核对约定。'],evidence=['保存原件。'])
    review=build_review_packet('consultation',original,final)
    citation_units=[u for u in review.units if u.path.startswith('plan_citations[')]
    assert len(citation_units)==len(original.verified_statutes)
    assert all(any(s.role=='statute' and s.source_id in u.allowed_source_ids for s in review.sources)
               for u in citation_units)


@pytest.mark.parametrize('ref,context_ref', [
    ('住房租赁条例.第十条', '住房租赁条例.第二条'),
    ('民法典.第一千二百条', '民法典.第二十一条'),
    ('民法典.第一千二百条', '民法典.第一千一百九十九条'),
    ('民法典.第一千二百条', '民事诉讼法解释.第九十条'),
    ('民法典.第七百一十条', '民事诉讼证据规定.第九十五条'),
])
def test_citation_review_can_use_original_applicability_rules_without_replacing_target(ref, context_ref):
    from app.agent.grounding import GroundedAnswerDraft, GroundingStatute
    from app.providers.content_review import build_review_packet, parse_review, ContentReviewUnavailable, review_payload
    from app.retrieval.database import connect_database, get_statute_by_ref
    from pathlib import Path
    with connect_database(Path(__file__).parents[1] / 'data/statutes.db') as db:
        statutes = [GroundingStatute.from_statute(get_statute_by_ref(db, key), basis_scope='general')
                    for key in [ref, context_ref]]
    original = packet(verified_statutes=statutes)
    final = GroundedAnswerDraft(direct_reply='请结合原始事实及适用范围核对，不确定案件责任。',
        actions=['核对材料。'], evidence=['保留原件。'], used_statute_ids=[ref])
    review = build_review_packet('consultation', original, final)
    target = next(u for u in review.units if u.path=='used_statute_ids[0]')
    source = next(s for s in review.sources if s.path=='current_message')
    law, context = [s for s in review.sources if s.role=='statute']
    assert context.source_id in target.allowed_source_ids
    payload = json.loads(review_payload(review)['messages'][1]['content'])
    assert context.source_id in {s['source_id'] for s in payload['sources']}
    reference = lambda s: {'source_id':s.source_id, 'quote':s.text}
    rows = [{'unit_id':u.unit_id, 'status':'supported', 'category':None, 'references':[reference(source)]}
        for u in review.units]
    row = next(r for r in rows if r['unit_id']==target.unit_id)
    row['references'] = [reference(source), reference(law), reference(context)]
    assert parse_review(json.dumps({'units':rows,'unresolved_needs':[]}), review) is None
    row['references'] = [reference(source), reference(context)]
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps({'units':rows,'unresolved_needs':[]}), review)


@pytest.mark.parametrize('review_plan', [False, True])
@pytest.mark.parametrize('fault', ['none', 'missing_unit', 'only_law', 'only_facts', 'wrong_law', 'bad_quote', 'negative'])
def test_delivered_citation_association_requires_exact_law_and_case_sources(review_plan, fault):
    from app.agent.grounding import GroundedAnswerDraft
    from app.providers.content_review import build_review_packet, parse_review, ContentReviewRequired, ContentReviewUnavailable
    from tests.test_grounding import general_statute
    law = general_statute()
    unrelated = general_statute('unused-law').model_copy(update={'verified_text':'另一法条原文。'})
    original = packet(verified_statutes=[law, unrelated]).model_copy(update={
        'review_plan':review_plan, 'review_plan_citation_ids':[law.statute_id] if review_plan else []})
    final = GroundedAnswerDraft(direct_reply='先核对补发义务。', actions=['核对约定。'], evidence=['保存订单。'],
        used_statute_ids=[] if review_plan else [law.statute_id])
    review = build_review_packet('consultation', original, final)
    citations = [u for u in review.units if u.path.startswith(('plan_citations[', 'used_statute_ids['))]
    assert len(citations) == 1, '只审实际展示的法条，包含未被成文器重选的原方案引用'
    citation = citations[0]
    facts = next(s for s in review.sources if s.path=='current_message')
    statute = next(s for s in review.sources if s.path=='statutes[0]')
    other = next(s for s in review.sources if s.path=='statutes[1]')
    assert other.source_id not in citation.allowed_source_ids
    reference = lambda s: {'source_id':s.source_id, 'quote':s.text}
    rows = [{'unit_id':u.unit_id, 'status':'supported', 'category':None,
             'references':[reference(facts)]} for u in review.units]
    row = next(r for r in rows if r['unit_id']==citation.unit_id)
    row['references'] = [reference(facts), reference(statute)]
    if fault=='missing_unit': rows.remove(row)
    elif fault=='only_law': row['references']=[reference(statute)]
    elif fault=='only_facts': row['references']=[reference(facts)]
    elif fault=='wrong_law': row['references']=[reference(facts),reference(other)]
    elif fault=='bad_quote': row['references'][1]['quote']='不存在的法条文字。'
    elif fault=='negative': row.update(status='unsupported',category='legal_applicability')
    response=json.dumps({'units':rows,'unresolved_needs':[]},ensure_ascii=False)
    if fault=='none': assert parse_review(response,review) is None
    else:
        with pytest.raises(ContentReviewRequired if fault=='negative' else ContentReviewUnavailable):
            parse_review(response,review)


def test_formal_pipeline_identifies_displayed_citations_before_composition(tmp_path, library):
    pipeline, _ = make_pipeline(tmp_path)
    pipeline.settings=pipeline.settings.model_copy(update={'law_library_db_path':library})
    result=asyncio.run(pipeline.consult(message='培训授课质量严重不符，退费被扣70%违约金。'))
    original=pipeline.provider.composition_packet_calls[-1]
    assert original.review_plan
    base_refs={s.statute_id for s in original.verified_statutes if s.basis_scope=='case_specific'}
    assert base_refs <= set(original.review_plan_citation_ids)
    assert set(original.review_plan_citation_ids) <= {c.ref for c in result.draft.plan.citations}
    from app.agent.grounding import build_local_answer
    from app.providers.content_review import build_review_packet
    candidate=build_local_answer(original)
    review=build_review_packet('consultation',original,candidate)
    citations=[u for u in review.units if u.path.startswith('plan_citations[')]
    delivered={c.ref for c in result.draft.plan.citations}
    assert len(citations)==len(delivered)


@pytest.mark.parametrize('effective_date', ['2099-01-01', 'not-a-date'])
def test_core_lookup_rejects_future_or_invalid_effective_date(tmp_path, effective_date):
    import sqlite3
    import shutil
    from app.agent.errors import DataIntegrityError
    pipeline, _ = make_pipeline(tmp_path)
    isolated = tmp_path / 'isolated-statutes.db'
    shutil.copy2(pipeline.settings.statute_database_path, isolated)
    pipeline.settings = pipeline.settings.model_copy(update={'statutes_db_path': isolated})
    assert pipeline.settings.statute_database_path == isolated
    ref='民法典.第五百八十五条'
    with sqlite3.connect(pipeline.settings.statute_database_path) as connection:
        connection.execute('UPDATE statutes SET effective_date=? WHERE law_short=? AND article_no=?',
                           (effective_date, *ref.split('.')))
    with pytest.raises(DataIntegrityError) as caught:
        pipeline._retrieve_statutes_by_refs([ref])
    assert caught.value.code == 'statute_effective_date_unverified'
