import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.agent.errors import ProviderOutputError, ProviderUnavailableError
from app.providers.document_drafting import DocumentDraftPacket, validate_composition
from app.providers.fake import FakeProvider
from app.providers.qwen import QwenProvider
from app.tools.ai_documents import DocumentGenerationRequest, assemble_document
from app.providers.document_drafting import DocumentComposition
from tests.test_providers import deepseek_response


@pytest.mark.parametrize('denial', ['不承诺支付', '不答应付款', '没有承诺支付'])
def test_payment_noncommitment_is_not_an_added_payment_request(denial):
    original = DocumentDraftPacket(kind='factual_statement', tone='plain', document_use='negotiation',
        facts='录音室报价480元，没有付款。', request='请提供试听版，不承诺付480元，暂不要求退款。')
    text = f'请提供试听版。暂不要求退款，也{denial}480元。'
    assert validate_composition(json.dumps(dict(facts=original.facts, request=text)), original)
    for wrong in ['请支付480元。', '不是不承诺支付480元。',
                  '不承诺支付480元，但请支付480元。', f'请提供试听版。{denial}580元。']:
        with pytest.raises(ProviderOutputError):
            validate_composition(json.dumps(dict(facts=original.facts, request=wrong)), original)


@pytest.mark.parametrize('negative', ['我不要求退还180元代烧费。', '本次暂不主张退还180元代烧费。'])
def test_negated_refund_is_not_a_new_refund_amount(negative):
    p = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='支付代烧费180元和押金300元。',
                            request='核对押金归还情况，不要求退180元代烧费。')
    assert validate_composition(json.dumps(dict(facts=p.facts, request='请核对押金归还情况。'+negative)), p)
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=p.facts, request='请退还180元代烧费。')), p)


def packet():
    return DocumentDraftPacket(kind='refund_request', tone='plain', facts='我支付了200元，尚未收到商品。', request='请退款200元。')


@pytest.mark.parametrize('ask, splits', [('请写两句微信，索要明细并问发送时间。', True),
    ('请写最多两句微信，索要明细并问发送时间。', False)])
def test_short_message_can_split_two_complete_requests_without_changing_words(ask, splits):
    original = DocumentDraftPacket(kind='factual_statement', tone='plain', document_use='negotiation',
        facts='已经退房。', request=ask, output_format='communication')
    sent = '请提供书面押金扣款明细，什么时候可以发给我？'
    result = validate_composition(json.dumps({'facts': original.facts, 'request': sent}), original)
    assert result.request == (sent.replace('，', '。') if splits else sent)


def test_short_message_preserves_a_request_to_tell_the_sending_time_when_splitting():
    original = DocumentDraftPacket(kind='factual_statement', tone='plain', document_use='negotiation',
        facts='已经退房。', request='请写两句微信，索要扣款明细并问发送时间。', output_format='communication')
    sent = '请提供书面押金扣款明细，并告知什么时候可以发给我。'
    result = validate_composition(json.dumps({'facts': original.facts, 'request': sent}), original)
    assert result.request == '请提供书面押金扣款明细。请告知什么时候可以发给我。'


def test_document_keeps_colloquial_past_deposit_without_authorizing_new_payment():
    packet = DocumentDraftPacket(kind='factual_statement', tone='plain', document_use='negotiation',
        output_format='communication', facts='租期结束后我已交还钥匙，已经交过押金2000元。',
        request='请写两句微信，保留我已支付押金2000元的事实，索要书面扣款明细并询问发送时间，本次不要求退款。')
    draft = {'facts':'租期结束后，我已交还钥匙，并已支付押金2000元。',
             'request':'我已支付押金2000元。请问您什么时候能发送书面押金扣款明细？'}
    assert validate_composition(json.dumps(draft), packet).request == draft['request']
    alternate = '我之前支付了2000元押金。请提供书面押金扣款明细并告知何时发送。'
    assert validate_composition(json.dumps({**draft, 'request': alternate}), packet).request == alternate
    alternate = alternate.replace('之前支付了', '曾支付')
    assert validate_composition(json.dumps({**draft, 'request': alternate}), packet).request == alternate
    for wrong in ('我未交过押金2000元。', '对方已经交过押金2000元。', '我打算交押金2000元。', '我已经交过租金2000元。'):
        with pytest.raises(ProviderOutputError):
            validate_composition(json.dumps(draft), packet.model_copy(update={'facts': wrong}))
    for wrong in ('我已支付押金1800元。', '请退还我已支付的押金2000元。', '我同意再支付押金2000元。'):
        with pytest.raises(ProviderOutputError):
            validate_composition(json.dumps({**draft, 'request': wrong}), packet)


def test_document_retries_by_separating_recorded_payment_from_merged_actions():
    packet = DocumentDraftPacket(kind='factual_statement', tone='plain', document_use='negotiation',
        output_format='communication', facts='我已交还钥匙，已经交过押金2000元。',
        request='请写两句微信，保留我已支付押金2000元的事实，并索要书面扣款明细。')
    final_request = '我已支付押金2000元。请提供书面押金扣款明细。'
    merged_request = '我已支付押金2000元并交还钥匙。请提供书面押金扣款明细。'
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        draft = final_request if len(calls) == 2 and '拆成独立短句' in body['messages'][-1]['content'] else merged_request
        return deepseek_response(json.dumps({'facts': packet.facts, 'request': draft}, ensure_ascii=False))

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await QwenProvider(api_key='fixture', client=client, content_review_enabled=False).generate_document(packet)

    assert asyncio.run(exercise()).request == final_request
    assert len(calls) == 2


@pytest.mark.parametrize('output_format', ['document', 'communication'])
def test_current_unsigned_status_cannot_become_a_conditional_future_refusal(output_format):
    original = DocumentDraftPacket(kind='factual_statement', tone='plain', document_use='negotiation',
        output_format=output_format, facts='人事让我在离职确认单上签字，表上写着工资已结清。我还没有签，工资是否到账也尚未核实。',
        request='索要工资结算明细并询问付款日期，保留未签和到账尚未核实。不要替我同意工资已结清。')
    draft = dict(facts=original.facts,
        request='请提供我的工资结算明细，并告知付款日期。在收到明细并确认款项实际到账前，我不会在离职确认单上签字。')
    with pytest.raises(ProviderOutputError, match='未来拒绝决定'):
        validate_composition(json.dumps(draft), original)


@pytest.mark.parametrize('source,changed', [
    ('我不会签离职确认单。', '到账前我不会签离职确认单。'),
    ('到账前我不会签离职确认单。', '我不会签离职确认单。'),
    ('我不会签离职确认单。', '我不会签和解协议。'),
    ('对方称我不会维修。', '我不会维修。'),
    ('不要替我同意维修。', '我拒绝维修。'),
    ('我不会签离职确认单。', '我们不会签离职确认单。'),
    ('收到明细后，我不会签离职确认单。', '收到明细并到账后，我不会签离职确认单。'),
])
def test_future_refusal_must_keep_the_users_object_and_condition(source, changed):
    original = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='事项尚待核对。'+source,
        request='请提供相关记录。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=original.facts, request='请提供相关记录。'+changed)), original)


@pytest.mark.parametrize('position', ['我不会签离职确认单。', '到账前我不会签离职确认单。', '我不会承担维修费。'])
def test_explicit_future_refusal_can_be_kept_in_the_document(position):
    original = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='事项尚待核对。'+position,
        request='请提供相关记录。')
    assert validate_composition(json.dumps(dict(facts=original.facts, request='请提供相关记录。'+position)), original)


def test_joining_fact_and_explicit_refusal_does_not_invent_a_condition():
    from app.providers.content_review import build_review_packet
    original = DocumentDraftPacket(kind='factual_statement', tone='plain', output_format='communication',
        facts='工资还没到账。我拒绝签字。', request='请提供相关记录。')
    text = '工资还没到账，我拒绝签字。请提供相关记录。'
    candidate = validate_composition(json.dumps(dict(facts=original.facts, request=text)), original)
    assert candidate.request == text
    assert build_review_packet('document', original, candidate)


@pytest.mark.parametrize('text', ['我不会签离职确认单吗？', '我不会签离职确认单？', '请勿维修。', '我还没有签字。',
    '我没有承诺付款。', '对方称我不会签离职确认单。'])
def test_future_refusal_guard_preserves_questions_states_and_recipient_requests(text):
    from app.providers.practical_skills import unsupported_future_refusal
    assert not unsupported_future_refusal(text, '事项尚待核对。')


def test_message_review_only_assesses_delivered_message_and_requires_reverse_source_coverage():
    from app.providers.content_review import build_review_packet, review_payload
    original = DocumentGenerationRequest(kind='factual_statement', document_use='negotiation',
        facts='房租2800元已付。我还没有同意垫付维修费。', request='写两句问上门时间和联系人，保留房租已付。').packet()
    candidate = DocumentComposition(facts=original.facts, request='房租2800元已付，请问何时上门？请提供维修联系人。')
    review = build_review_packet('document', original, candidate)
    assert not any(u.path == 'facts' for u in review.units), 'internal facts cannot satisfy delivered-message completeness'
    coverage = next(u for u in review.units if u.claim_mode == 'source_coverage')
    assert 'u1' in coverage.text and original.facts.split('。')[0] in coverage.text
    assert {s.path for s in review.sources if s.source_id in coverage.allowed_source_ids} >= {'facts', 'request'}
    wire = review_payload(review)
    assert '从原始输入逐项核对' in wire['messages'][0]['content']
    assert '授权' in wire['messages'][0]['content']


def test_source_coverage_requires_each_original_excerpt_not_only_one_source_id():
    from app.providers.content_review import build_review_packet, parse_review, ContentReviewUnavailable
    original = DocumentDraftPacket(kind='refund_request', tone='plain', facts='我支付1800元购买相机。合同、付款记录和聊天尚待核对。', request='请退货退款。')
    candidate = DocumentComposition(facts='我支付1800元购买相机。', request='请退货退款。')
    review = build_review_packet('document', original, candidate)
    coverage = [u for u in review.units if u.claim_mode=='source_coverage']
    assert len(coverage)==3
    assert any(u.coverage_source == ('s1','s1.e2') for u in coverage)
    # A prior positive review only cited the first fact excerpt and never handled the qualification.
    raw={'units':[dict(unit_id=u.unit_id,status='supported',category=None,explanation='未遗漏',
        references=[dict(source_id='s1',excerpt_id='s1.e1'),dict(source_id='s2',excerpt_id='s2.e1')]) for u in review.units], 'unresolved_needs':[]}
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps(raw),review)


def test_source_coverage_does_not_repeat_full_document_for_each_excerpt():
    from app.providers.content_review import build_review_packet
    facts='材料记载交付情况仍需进一步核对。' * 80
    original=DocumentDraftPacket(kind='factual_statement',tone='plain',facts=facts,request='请提供交付记录。')
    review=build_review_packet('document',original,DocumentComposition(facts=facts,request=original.request))
    assert sum(len(u.text) for u in review.units) < 10000
    assert len([u for u in review.units if u.coverage_source])==81


def test_omitted_source_qualification_is_repaired_then_entire_document_reaudited():
    from app.providers.content_review import build_review_packet
    original = DocumentDraftPacket(kind='refund_request', tone='plain', facts='我支付1800元购买相机，无法开机。合同、付款记录和聊天尚待核对。',
        request='要求退货并返还1800元。')
    calls = []
    def handler(req):
        wire = json.loads(req.content); calls.append(wire)
        if len(calls) in (1, 3):
            facts = '我支付1800元购买相机，无法开机。' if len(calls) == 1 else original.facts
            return deepseek_response(json.dumps(dict(facts=facts, request=original.request)))
        review = json.loads(wire['messages'][1]['content'])
        coverage = next(u for u in review['units'] if u['claim_mode'] == 'source_coverage' and u['coverage_source']==['s1','s1.e2'])
        if len(calls) == 4:
            assert '合同、付款记录和聊天尚待核对。' in next(u['text'] for u in review['units'] if u['path']=='facts')
        assessments = [dict(unit_id=u['unit_id'],status='supported',category=None,
            references=[dict(source_id=s['source_id'],excerpt_id=e['excerpt_id'])
                for s in review['sources'] if s['source_id'] in u['allowed_source_ids'] for e in s['excerpts']]) for u in review['units']]
        if len(calls) == 2:
            unit = next(u for u in assessments if u['unit_id']==coverage['unit_id'])
            unit.update(status='unsupported',category='unsupported_fact',explanation='成稿删除合同、付款记录和聊天尚待核对。')
        return deepseek_response(json.dumps(dict(units=assessments,unresolved_needs=[])))
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            final = await QwenProvider(api_key='fixture',model='fixture',client=client,content_review_enabled=True).generate_document(original)
        assert final.facts == original.facts
        assert len(calls)==4
        assert '尚待核对' in calls[2]['messages'][-1]['content']
        assert any(u.claim_mode=='source_coverage' for u in build_review_packet('document',original,final).units)
    asyncio.run(run())


@pytest.mark.parametrize('user_request', ['仅要求退货并返还1800元。', '写两句索要退款安排，暂不谈赔偿。'])
def test_original_verification_status_survives_as_separate_usage_condition(user_request):
    original = DocumentGenerationRequest(kind='refund_request', document_use='negotiation',
        facts='我购买相机支付1800元。合同、付款记录和聊天尚待核对。', request=user_request)
    prose = DocumentComposition(facts='我购买相机支付1800元。', request='请告知退款安排。暂不谈赔偿。')
    result = assemble_document(original, prose)
    assert '合同、付款记录和聊天尚待核对。' in result['notice']
    assert '合同、付款记录和聊天尚待核对。' not in result['body']
    assert '未经过法律专业人员复核' in result['notice']


def test_document_schema_repair_receives_extra_field_names_without_input_values():
    sent = []
    original = packet()
    def handler(request):
        sent.append(json.loads(request.content))
        raw = {'facts': original.facts, 'request': original.request}
        if len(sent) == 1:
            raw['counterparty'] = 'untrusted-extra-value'
        return deepseek_response(json.dumps(raw, ensure_ascii=False))
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await QwenProvider(api_key='fixture', model='fixture', client=client).generate_document(original)
        assert result.facts == original.facts and result.request == original.request
    asyncio.run(exercise())
    assert len(sent) == 2
    feedback = sent[1]['messages'][-1]['content']
    assert 'counterparty' in feedback and 'extra_forbidden' in feedback
    assert 'untrusted-extra-value' not in feedback


def test_document_review_requires_current_request_and_marks_sendable_text():
    from app.providers.content_review import build_review_packet, parse_review, ContentReviewUnavailable
    original = DocumentDraftPacket(kind='refund_request',tone='plain',document_use='negotiation',
        facts='我已付1800元，相机无法开机。',request='要求退货返还1800元，不要求惩罚性赔偿。不要替我编造鉴定结果。')
    draft = DocumentComposition(facts=original.facts,request='请配合退货并返还1800元，不要求惩罚性赔偿。')
    review = build_review_packet('document', original, draft)
    assert all(unit.claim_mode == 'outgoing_text' for unit in review.units if unit.path in {'facts','request'})
    goal = next(s for s in review.sources if s.path=='request')
    fact = next(s for s in review.sources if s.path=='facts')
    payload = {'units':[{'unit_id':u.unit_id,'status':'supported','category':None,
        'references':[{'source_id':fact.source_id,'quote':fact.text}]} for u in review.units], 'unresolved_needs':[]}
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps(payload,ensure_ascii=False),review)
    for unit in review.units:
        if unit.path in {'request', 'source_coverage'}:
            next(u for u in payload['units'] if u['unit_id']==unit.unit_id)['references'].append(
                {'source_id':goal.source_id,'quote':goal.text})
    parse_review(json.dumps(payload,ensure_ascii=False),review)


def test_outgoing_request_review_requires_relationship_facts_as_well_as_goal():
    from app.providers.content_review import build_review_packet, parse_review, ContentReviewUnavailable
    original = DocumentDraftPacket(kind='refund_request',tone='plain',document_use='negotiation',
        facts='我向乙购买相机并支付1800元，相机无法开机。', request='要求退货退款1800元，不要求惩罚性赔偿。')
    candidate = DocumentComposition(facts=original.facts, request='请乙配合退货并退还1800元；我不要求惩罚性赔偿。')
    review = build_review_packet('document', original, candidate)
    sources = {s.path: s for s in review.sources}
    raw = {'units':[dict(unit_id=u.unit_id,status='supported',category=None,
        references=[dict(source_id=sources[path].source_id,quote=sources[path].text)
                    for path in (('facts','request') if u.path=='source_coverage' else (u.path,))])
        for u in review.units], 'unresolved_needs':[]}
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps(raw,ensure_ascii=False),review)
    raw['units'][1]['references'].append(dict(source_id=sources['facts'].source_id,quote=sources['facts'].text))
    assert parse_review(json.dumps(raw,ensure_ascii=False),review) is None


@pytest.mark.parametrize('draft_request', ['请退还我已支付的360元。', '请退回此前支付过的360元。', '请把我已支付的360元退还。'])
def test_refund_of_a_past_payment_is_not_a_new_payment_request(draft_request):
    original = DocumentDraftPacket(kind='refund_request', tone='plain', facts='我已付360元，未得到服务。', request='要求退还已付360元。')
    assert validate_composition(json.dumps(dict(facts=original.facts, request=draft_request)), original).request == draft_request
    for changed in ['请退还我已支付的361元。', '请退还360元并支付50元赔偿。', '我同意支付360元。']:
        with pytest.raises(ProviderOutputError):
            validate_composition(json.dumps(dict(facts=original.facts, request=changed)), original)


def test_document_missing_material_request_is_repaired_before_complete_review():
    original = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='未同意维修。', request='请提供检测结果和旧件清单。')
    calls = []
    def handler(request):
        body = json.loads(request.content); calls.append(body)
        if len(calls) <= 2:
            return deepseek_response(json.dumps({'facts':original.facts, 'request':'请提供检测结果。' if len(calls)==1 else original.request}))
        review = json.loads(body['messages'][1]['content'])
        return deepseek_response(json.dumps({'units':[{'unit_id':u['unit_id'],'status':'supported','category':None,
            'references':[{'source_id':s['source_id'],'excerpt_id':s['excerpts'][0]['excerpt_id']} for s in review['sources'] if s['source_id'] in u['allowed_source_ids']]}
            for u in review['units']], 'unresolved_needs':[]}))
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await QwenProvider(api_key='fixture', model='fixture', client=client, content_review_enabled=True).generate_document(original)
        assert result.request == original.request
        assert len(calls)==3
        assert '旧件清单' in calls[1]['messages'][-1]['content']
        reviewed = json.loads(calls[2]['messages'][1]['content'])
        assert next(u['text'] for u in reviewed['units'] if u['path']=='request')==original.request
    asyncio.run(run())


@pytest.mark.parametrize('use', [None, 'negotiation', 'complaint'])
def test_empty_candidate_request_is_repaired_and_reviewed_before_assembly(use):
    original = DocumentGenerationRequest(kind='refund_request', document_use=use,
        facts='我支付了200元，尚未收到商品。', request='请帮我写退款200元的请求，不要添加承诺。')
    calls = []
    drafts = []
    reviews = []
    def handler(request):
        body = json.loads(request.content)
        data = json.loads(body['messages'][1]['content'])
        if 'units' not in data:
            calls.append('draft')
            drafts.append(body)
            return deepseek_response(json.dumps({'facts': original.facts,
                'request': '' if len(drafts) == 1 else '请退还200元。'}, ensure_ascii=False))
        calls.append('review')
        reviews.append(data)
        return deepseek_response(json.dumps({'units': [dict(unit_id=u['unit_id'],
            status='supported', category=None, references=[dict(source_id=s['source_id'],
                excerpt_id=s['excerpts'][0]['excerpt_id']) for s in data['sources']
                if s['source_id'] in u['allowed_source_ids']]) for u in data['units']],
            'unresolved_needs': []}, ensure_ascii=False))
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            composition = await QwenProvider(api_key='fixture', model='fixture', client=client,
                content_review_enabled=True).generate_document(original.packet())
        result = assemble_document(original, composition)
        assert '请退还200元。' in result['body']
        assert '请帮我写' not in result['body']
        assert calls == ['draft', 'draft', 'review']
        assert next(u['text'] for u in reviews[0]['units'] if u['path'] == 'request') == '请退还200元。'
    asyncio.run(run())


@pytest.mark.parametrize('review_status,cross_model', [
    ('supported', False), ('contradicted', False), ('unavailable', False),
    ('timeout', False), ('supported', True),
])
def test_content_review_checks_final_document_and_accounts_both_calls(review_status, cross_model):
    from app.providers.content_review import ContentReviewRequired, ContentReviewUnavailable
    captured = []
    original = packet()
    def handler(request):
        body = json.loads(request.content)
        captured.append(body)
        if len(captured) == 1 or (review_status == 'contradicted' and len(captured) == 3):
            return deepseek_response(json.dumps({'facts': original.facts, 'request': original.request}, ensure_ascii=False))
        if review_status == 'unavailable':
            return deepseek_response('not-json')
        if review_status == 'timeout':
            raise httpx.ReadTimeout('review timed out', request=request)
        review = json.loads(body['messages'][-1]['content'])
        source = next(s for s in review['sources'] if ''.join(e['text'] for e in s['excerpts']) == original.facts)
        units = [dict(unit_id=u['unit_id'], status=review_status,
                      references=[dict(source_id=source['source_id'], quote=''.join(e['text'] for e in source['excerpts']))],
                      category=None if review_status == 'supported' else 'source_conflict') for u in review['units']]
        if review_status == 'supported':
            goal = next(s for s in review['sources'] if s['path']=='request')
            for unit in review['units']:
                if unit['path'] in {'request', 'source_coverage'}:
                    next(u for u in units if u['unit_id']==unit['unit_id'])['references'].append(
                        dict(source_id=goal['source_id'],quote=''.join(e['text'] for e in goal['excerpts'])))
        return deepseek_response(json.dumps({'units': units, 'unresolved_needs': []}, ensure_ascii=False))
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            if cross_model:
                from app.config import Settings
                from app.providers.catalog import ProviderResolver

                settings = Settings(
                    _env_file=None, llm_provider="deepseek", deepseek_api_key="fixture-author",
                    qwen_api_key="fixture-reviewer", content_review_provider="qwen",
                    deepseek_max_concurrency=1, deepseek_max_waiting=0,
                )
                provider = ProviderResolver.from_settings(settings, client=client).resolve()
            else:
                provider = QwenProvider(api_key='fixture', model='fixture', client=client, content_review_enabled=True)
            if review_status == 'supported':
                result = await provider.generate_document(original)
                assert result.facts == original.facts
                assert result.usage.total_tokens > 0
            else:
                with pytest.raises(ContentReviewRequired if review_status == 'contradicted' else ContentReviewUnavailable) as caught:
                    await provider.generate_document(original)
                assert caught.value.usage.total_tokens > 0
        assert len(captured) == (4 if review_status == 'contradicted' else 3 if review_status == 'unavailable' else 2)
    asyncio.run(asyncio.wait_for(exercise(), 5))


def test_consultation_review_includes_delivered_letter_and_final_summary():
    from app.agent.grounding import build_local_answer
    from tests.test_grounding import packet as grounding_packet
    source = grounding_packet().model_copy(update={'review_plan': True,
        'letter_draft': '请提供扣款依据。', 'letter_recipient':'对方', 'letter_objective':'核对扣款'})
    local = build_local_answer(source)
    class InspectingProvider(QwenProvider):
        async def _request_structured(self, payload, validator, **kwargs):
            # The final letter must be present before complete content review.
            raw = local.model_dump(mode='json')
            raw['letter_body'] = source.letter_draft
            return validator(json.dumps(raw, ensure_ascii=False), UsageInfo(), 'generation')
        async def _review_candidate(self, task, packet, candidate, measured_usage):
            assert candidate.letter_body == source.letter_draft
            assert len('\n\n'.join([candidate.direct_reply, *candidate.legal_explanation])) <= 1000
            return candidate
    from app.agent.models import UsageInfo
    provider = InspectingProvider(api_key='fixture', content_review_enabled=True)
    asyncio.run(provider._compose_grounded_answer(source))


def test_review_precedes_shortening_of_nonplan_legal_conditions():
    from app.agent.models import UsageInfo
    from app.agent.grounding import GroundedAnswerComposition, build_local_answer
    from tests.test_grounding import packet as grounding_packet
    source = grounding_packet().model_copy(update={'review_plan': False})
    class Provider(QwenProvider):
        async def _request_structured(self, *args, **kwargs):
            local = build_local_answer(source)
            text = '商家交付的问题仍应核对。' * 88
            return GroundedAnswerComposition(**{**local.model_dump(), 'direct_reply': text,
                'legal_explanation': local.legal_explanation}, provider=self.name, model=self.model, usage=UsageInfo())
        async def _review_candidate(self, task, packet, candidate, measured_usage):
            from app.agent.pipeline import ConsultationPipeline
            visible = ConsultationPipeline._grounded_text(candidate)
            assert visible == candidate.direct_reply
            assert len(visible) <= 1200
            assert not candidate.legal_explanation
            return candidate
    asyncio.run(Provider(api_key='fixture',content_review_enabled=True)._compose_grounded_answer(source))


@pytest.mark.parametrize('field', ['facts', 'request'])
@pytest.mark.parametrize('report', ['代烧店称', '店家说', '对方表示', '店家：'])
def test_document_does_not_adopt_an_opponent_literal_claim(field, report):
    p = DocumentDraftPacket(kind='factual_statement', tone='plain',
        facts=report + '花瓶原本有裂纹，我尚未确认。', request='请说明裂纹的依据。')
    values = dict(facts=p.facts, request=p.request)
    values[field] = '花瓶原本有裂纹。'
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(values, ensure_ascii=False), p)


@pytest.mark.parametrize('facts,output', [
    ('代烧店称花瓶原本有裂纹，我尚未确认。', '代烧店声称“花瓶原本有裂纹”，我尚未确认。'),
    ('代烧店称花瓶原本有裂纹，我尚未确认。', '花瓶原本有裂纹的说法尚未确认。'),
    ('代烧店称花瓶原本有裂纹，我尚未确认。', '我不认可花瓶原本有裂纹的说法。'),
    ('代烧店称花瓶原本有裂纹，我尚未确认。', '如果花瓶原本有裂纹，请说明依据。'),
    ('代烧店称花瓶原本有裂纹，我尚未确认。', '若花瓶原本有裂纹，应核对交接记录。'),
    ('代烧店称花瓶原本有裂纹，我尚未确认。', '尚不确定花瓶原本有裂纹。'),
    ('代烧店称花瓶原本有裂纹，我尚未确认。', '没有证据证明花瓶原本有裂纹。'),
    ('代烧店称花瓶原本有裂纹，我尚未确认。', '不应写成花瓶原本有裂纹。'),
    ('代烧店称花瓶原本有裂纹，我尚未确认。', '是否花瓶原本有裂纹仍需核对。'),
    ('代烧店称花瓶原本有裂纹，我尚未确认。', '花瓶原本有裂纹吗？'),
    ('对方说花瓶原本有裂纹，我未确认。', '对方说花瓶原本有裂纹，我未确认。'),
    ('代烧店称花瓶原本有裂纹，我也已确认花瓶原本有裂纹。', '花瓶原本有裂纹。'),
])
def test_document_preserves_literal_claim_boundaries_and_confirmed_facts(facts, output):
    p = DocumentDraftPacket(kind='factual_statement', tone='plain', facts=facts)
    assert validate_composition(json.dumps(dict(facts=output, request=''), ensure_ascii=False), p)


def test_document_does_not_treat_a_denied_claim_as_confirmed_support():
    p = DocumentDraftPacket(kind='factual_statement', tone='plain',
        facts='店家称花瓶原本有裂纹，但我不能确认花瓶原本有裂纹。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts='花瓶原本有裂纹。', request=''), ensure_ascii=False), p)


@pytest.mark.parametrize('output', ['不是不能确认花瓶原本有裂纹。',
    '并非没有证据证明花瓶原本有裂纹。', '不是不认可花瓶原本有裂纹。',
    '花瓶原本有裂纹的说法并非不成立。'])
def test_document_double_negation_does_not_confirm_a_reported_claim(output):
    p = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='店家声称花瓶原本有裂纹，我尚未确认。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=output, request=''), ensure_ascii=False), p)


@pytest.mark.parametrize('qualification', ['若花瓶原本有裂纹，应核对交接记录。',
    '尚不确定花瓶原本有裂纹。', '没有证据证明花瓶原本有裂纹。', '不应写成花瓶原本有裂纹。'])
def test_document_claim_caution_does_not_exempt_a_later_fact(qualification):
    p = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='店家称花瓶原本有裂纹，我尚未确认。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=qualification + '花瓶原本有裂纹。', request=''), ensure_ascii=False), p)


@pytest.mark.parametrize('output', ['不能据此认定交接完好但花瓶原本有裂纹。',
    '店家称需要核对但花瓶原本有裂纹。'])
def test_document_claim_caution_does_not_exempt_an_adversative_fact(output):
    p = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='店家称花瓶原本有裂纹，我尚未确认。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=output, request=''), ensure_ascii=False), p)


def test_document_signature_date_does_not_become_an_event_date():
    p = DocumentDraftPacket(kind='factual_statement', tone='plain',
        facts='我把花瓶交给修复店。店家声称花瓶原本有裂纹，我尚未确认。',
        request='请提供交接时的照片和检查记录。', date='2026年11月4日')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts='2026年11月4日，我将花瓶交给修复店。' + p.facts,
            request=p.request), ensure_ascii=False), p)
    assert validate_composition(json.dumps(dict(facts=p.facts, request=p.request), ensure_ascii=False), p)
    dated = p.model_copy(update={'facts': '2026年11月4日，我把花瓶交给修复店。'})
    assert validate_composition(json.dumps(dict(facts=dated.facts, request=dated.request), ensure_ascii=False), dated)


def test_document_requested_deadline_does_not_become_past_event_date():
    p = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='我把花瓶交给修复店。',
        request='请说明损坏原因。', deadline='2026年11月8日')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts='2026年11月8日，我把花瓶交给修复店。',
            request=p.request), ensure_ascii=False), p)
    assert validate_composition(json.dumps(dict(facts=p.facts, request='请于2026年11月8日说明损坏原因。'), ensure_ascii=False), p)


@pytest.mark.parametrize('output', [
    '我将花瓶交给修复店。店家称花瓶原本有裂纹，我尚未确认这一说法。我只记得交付时没有拍照。店家称我已同意免除其赔偿责任，我没有同意。',
    '我把花瓶交给修复店。店家称花瓶原本有裂纹，我尚未确认；我只记得交付时没有拍照。店家称我已同意免除赔偿责任，我没有同意。',
])
def test_document_keeps_model_rephrased_opponent_assent_with_explicit_denial(output):
    source = '我把花瓶交给修复店。店家声称花瓶原本有裂纹，我尚未确认；我只记得交付时没有拍照。店家说我已同意免除赔偿责任，我没有同意。'
    p = DocumentDraftPacket(kind='factual_statement', document_use='statement', tone='plain', facts=source,
        request='请提供交接时的照片和检查记录，继续核对损坏原因。')
    assert validate_composition(json.dumps(dict(facts=output, request=p.request), ensure_ascii=False), p)
    for unsupported in ('我已同意免除赔偿责任。', output + '我已同意免除赔偿责任。',
                        '店家称我已同意免除赔偿责任，我同意免除赔偿责任。'):
        with pytest.raises(ProviderOutputError):
            validate_composition(json.dumps(dict(facts=unsupported, request=p.request), ensure_ascii=False), p)


def test_no_disposal_permission_is_not_rewritten_as_no_disposal_prohibition():
    p = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='服务单没写可以丢弃原带，我没同意扔。', request='请继续查找原带。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts='服务单未注明不可丢弃原带。', request=p.request)), p)
    assert validate_composition(json.dumps(dict(facts=p.facts, request=p.request)), p)


@pytest.mark.parametrize('output', ['请将2000元退还给我。', '2000元退还给我。', '2000元请退还给我。'])
def test_preposed_refund_amount_cannot_reuse_paid_total(output):
    p = DocumentDraftPacket(kind='refund_request', tone='plain', facts='我支付了2000元，其中已经消费1800元。', request='请退还未消费部分200元。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=p.facts, request=output)), p)


@pytest.mark.parametrize('source_request', ['200元请退还给我。', '200元退还给我。'])
def test_document_keeps_bare_preposed_refund_amount(source_request):
    p = DocumentDraftPacket(kind='refund_request', tone='plain', facts='已经支付2000元。', request=source_request)
    assert validate_composition(json.dumps(dict(facts=p.facts, request='请退还200元。')), p)
    assert validate_composition(json.dumps(dict(facts=p.facts, request=source_request)), p)


def test_paid_background_does_not_authorize_bare_preposed_refund():
    p = DocumentDraftPacket(kind='refund_request', tone='plain', facts='已支付2000元。', request='已支付2000元想退还200元。')
    assert validate_composition(json.dumps(dict(facts=p.facts, request='200元退还给我。')), p)
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=p.facts, request='2000元请退还给我。')), p)


def test_bare_preposed_payment_does_not_authorize_refund():
    p = DocumentDraftPacket(kind='refund_request', tone='plain', facts='已经支付2000元。', request='500元请支付给维修店，退还200元。')
    assert validate_composition(json.dumps(dict(facts=p.facts, request='请支付500元给维修店，200元退还给我。')), p)
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=p.facts, request='500元退还给我。')), p)


def test_colloquial_paid_cost_and_partial_money_back_are_valid_document_sources():
    p = DocumentDraftPacket(kind='refund_request', tone='plain',
        facts='我让人给宠物做推车，前后给了2000。尺寸不对，商家说花了1800买材料，我没认。现在不想和他一次结清。',
        request='这次先要回200元，其他事继续核对，不放弃。')
    result = validate_composition(json.dumps(dict(
        facts='我委托商家为宠物制作推车，前后共计向商家支付了2000元。收到成品后发现尺寸不对。商家称其花了1800元购买材料，对此说法我不予认可。目前我不想与商家一次性结清全部款项。',
        request='本次先要求商家退还200元。其余事项继续核对，相关权利不予放弃。')), p)
    assert '200元' in result.request
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=result.facts, request='请退还2000元。')), p)


@pytest.mark.parametrize('facts,amount', [('给了2000张纸。', '2000'), ('花了1800美元买材料。', '1800'), ('订单号2000。', '2000'), ('给了2000件材料。', '2000')])
def test_document_cannot_convert_counts_foreign_currency_or_identifier_to_yuan(facts, amount):
    p = DocumentDraftPacket(kind='factual_statement', tone='plain', facts=facts)
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=f'支付{amount}元。', request='')), p)


def test_preposed_refund_keeps_separate_payment_role():
    p = DocumentDraftPacket(kind='refund_request', tone='plain', facts='已经支付2000元。', request='请退还200元并将500元支付给维修店。')
    assert validate_composition(json.dumps(dict(facts=p.facts, request='请把200元退还给我，并支付500元给维修店。')), p)
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=p.facts, request='请将500元退还给我。')), p)


def test_document_keeps_conditional_commitment_without_unconditional_expansion():
    p = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='如果有凭证，我来承担维修费。')
    assert validate_composition(json.dumps(dict(facts=p.facts, request='')), p)
    for output in ['我来承担维修费。', '如果有凭证，我来承担维修费。但我同意扣款。', '如果有凭证，我来承担维修费，但我同意扣款。']:
        with pytest.raises(ProviderOutputError):
            validate_composition(json.dumps(dict(facts=output, request='')), p)


@pytest.mark.parametrize('text', [
    '如果你方便，由我承担维修费。',
    '假如明天能联系上，我同意丢弃旧零件。',
])
def test_document_condition_cannot_hide_an_invented_commitment(text):
    p = DocumentDraftPacket(kind='factual_statement', tone='plain',
                            facts='相机没有修好，旧零件去向尚待核对。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=text, request='')), p)


@pytest.mark.parametrize('field,text', [
    ('request', '我同意放弃退款，并接受不再追究。'),
    ('facts', '我同意此前的零件处置，并愿意承担责任。'),
    ('request', '这200元我来承担。'),
])
def test_document_cannot_invent_user_commitment_in_either_field(field, text):
    values = dict(facts='我支付了200元，尚未收到商品。', request='请退款200元。')
    values[field] = text
    with pytest.raises(ProviderOutputError):
        assemble_document(DocumentGenerationRequest(kind='refund_request', facts=values['facts'] if field != 'facts' else '修相机的把零件扔了，我没同意。', request='请退款200元。', amount='200元'), DocumentComposition(**values))


@pytest.mark.parametrize('requirement', ['需经我同意', '需得我同意', '得我同意', '需要先征得我同意',
    '得经过我同意', '需要经过我同意', '必须得到我同意', '应当事先征得我的同意', '需要我的同意'])
def test_document_authorization_requirement_is_not_actual_consent(requirement):
    p = DocumentDraftPacket(kind='factual_statement', tone='plain',
        facts='协议上写扔之前得我同意，我没同意。')
    valid = f'丢弃旧零件前{requirement}，但我并未同意丢弃。'
    assert validate_composition(json.dumps(dict(facts=valid, request='')), p)
    for invented in ('我同意丢弃。', valid + '我同意丢弃。',
                     '丢弃旧零件前需经我同意，我同意丢弃。',
                     '丢弃旧零件前需经我同意并由我承担维修费。',
                     '已经取得我同意丢弃。', '已经获得我同意丢弃。', '已经征得我同意丢弃。'):
        with pytest.raises(ProviderOutputError):
            validate_composition(json.dumps(dict(facts=invented, request='')), p)


@pytest.mark.parametrize('facts,source_request,output', [
    ('我支付了2000元，其中已经消费1800元。', '请退还未消费部分200元。', '请退还2000元。'),
    ('押金3200元，对方提出维修500元。', '请退还押金3200元。', '请退还500元。'),
    ('我支付了2000元，其中已经消费1800元。我要求退还200元。', '', '请退还2000元。'),
])
def test_document_request_amount_must_come_from_actual_request(facts, source_request, output):
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=facts, request=output)), DocumentDraftPacket(kind='refund_request', tone='plain', facts=facts, request=source_request))


@pytest.mark.parametrize('facts,source_request', [
    ('我已付款2000元，已消费1800元。', '请退还未消费的200元。'),
    ('我只想先核对材料。', '请说明情况，并退还押金3200元和代垫维修费500元。'),
    ('我同意承担维修费200元。', '请核对后退款。'),
    ('我不同意承担维修费200元。', '请说明依据。'),
    ('如果我同意扣款200元，请先提供维修凭证。', '请提供材料。'),
])
def test_document_preserves_grounded_facts_and_explicit_choices(facts, source_request):
    result = validate_composition(json.dumps(dict(facts=facts, request=source_request)), DocumentDraftPacket(kind='refund_request', tone='plain', facts=facts, request=source_request))
    assert result.facts == facts and result.request == source_request


def test_ai_statement_is_a_deliverable_without_source_dump_or_irrelevant_blanks():
    original = '我在2026年3月9日办了一张健身卡2000元一年的，不到两个月健身房停运，老板不退款。'
    prose = '2026年3月9日，我办理了一张健身卡，费用为2000元一年。不到两个月，健身房停止营业，老板拒绝退款。'
    result = assemble_document(
        DocumentGenerationRequest(kind='factual_statement', facts=original),
        DocumentComposition(facts=prose, request=''),
    )
    assert prose in result['body']
    assert original not in result['body']
    assert '原始填写事实' not in result['body']
    for text in ('事项：', '具体请求：', '涉及金额', '期望处理时间'):
        assert text not in result['body']
    assert result['missing_fields'] == ['接收人', '提交人', '落款日期']
    assert '【待填写：提交人】' in result['body']


def test_ai_refund_preserves_explicit_request_without_inventing_amount_or_deadline():
    request = '请核算并退还未消费部分费用。'
    result = assemble_document(
        DocumentGenerationRequest(kind='refund_request', facts='已支付2000元年费，使用不到两个月后停业。', request=request),
        DocumentComposition(facts='已支付2000元年费，使用不到两个月后停业。', request=request),
    )
    assert request in result['body']
    assert '【待填写：金额】' not in result['body']
    assert '退还2000元' not in result['body']
    assert '期望处理时间' not in result['body']
    assert '金额' not in result['missing_fields']


def test_ai_incomplete_request_is_honest_and_explicit_fields_are_preserved():
    result = assemble_document(
        DocumentGenerationRequest(kind='complaint_letter', facts='商品未交付。', subject='订单交付', amount='200元', deadline='协商后确定'),
        DocumentComposition(facts='商品未交付。', request=''),
    )
    assert '【待填写：具体请求】' in result['body']
    assert '具体请求' in result['missing_fields']
    assert '订单交付' in result['body'] and '200元' in result['body']
    assert '协商后确定' in result['body']


@pytest.mark.parametrize('kind', ['refund_request', 'complaint_letter', 'payment_notice', 'factual_statement'])
def test_ai_document_delivers_prose_instead_of_template_field_labels(kind):
    source = DocumentGenerationRequest(
        kind=kind, facts='已经付款200元，商品没有交付。', request='请退还200元。',
        recipient='商家', sender='小王', subject='未交付商品', amount='200元',
        deadline='协商后确定', date='2026年10月30日',
    )
    prose = DocumentComposition(facts='我已支付200元，但尚未收到商品。', request='请退还200元。')
    result = assemble_document(source, prose)
    assert f'{prose.facts}\n\n{prose.request}' in result['body']
    assert '事实经过：' not in result['body'] and '具体请求：' not in result['body']
    for text in ('致：商家', '事项：未交付商品', '200元', '协商后确定', '提交人：小王', '2026年10月30日'):
        assert text in result['body']
    assert result['missing_fields'] == []


@pytest.mark.parametrize('text', ['请退款300元。', '退款-200元。', '退款伍佰元。', '我是受托律师。', '根据第十条处理。', '访问https://example.com', '<script>ok</script>', '保证胜诉', '律师事务所通知', '退款二百元。', 'sk-secret123456789012345678901234'])
def test_reject_unsupported_or_unsafe_composition(text):
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps({'facts': text, 'request': ''}), packet())


@pytest.mark.parametrize('raw', ['{}', '{"facts": 3,"request":""}', '{"facts":"事实","request":"","title":"律师函"}', 'not json'])
def test_strict_composition_schema(raw):
    with pytest.raises(ProviderOutputError):
        validate_composition(raw, packet())


def test_request_validation_and_complaint_kind():
    assert DocumentGenerationRequest(kind='complaint_letter', facts='已经提交材料').tone == 'plain'
    with pytest.raises(ValidationError):
        DocumentGenerationRequest(kind='refund_request', facts=' ')
    with pytest.raises(ValidationError):
        DocumentGenerationRequest(kind='refund_request', facts='事实', provider_id='qwen', custom_provider=dict(base_url='https://api.deepseek.com', model='model', api_key='fixture-key', data_processing_accepted=True))


def test_fake_never_claims_ai_generation():
    with pytest.raises(ProviderUnavailableError):
        asyncio.run(FakeProvider().generate_document(packet()))


def test_qwen_one_structured_request_and_usage():
    calls = []
    def handler(req):
        calls.append(req)
        return deepseek_response('{"facts":"我支付了200元，尚未收到商品。","request":"请退款200元。"}')
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = QwenProvider(api_key='fixture-key', model='qwen-fixture', base_url='https://maas.qianwenaiapi.com/compatible-mode/v1', client=client)
            result = await provider.generate_document(packet())
            assert result.usage.total_tokens > 0
            assert result.facts == packet().facts
    asyncio.run(run())
    assert len(calls) == 1
    body = json.loads(calls[0].content)
    assert body['response_format'] == {'type': 'json_object'}
    assert body['enable_thinking'] is False
    assert body['messages'][1]['content'].startswith('{')


@pytest.mark.parametrize('kind,purpose', [
    ('refund_request', '退款申请'),
    ('complaint_letter', '投诉申请'),
    ('payment_notice', '催款通知'),
    ('factual_statement', '情况说明'),
])
def test_qwen_document_instructions_use_kind_and_preserve_source_boundaries(kind, purpose):
    calls = []
    source = DocumentGenerationRequest(
        kind=kind, tone='firm', facts='代烧店说花瓶本来有裂纹，店里要求先签无争议才能取碎片。我没有同意。',
        request='先交还碎片，核对箱子押金。',
    )
    prose = dict(facts='代烧店称花瓶原本有裂纹，并要求签署无争议声明后才能领取碎片。我未同意签署。',
                 request='请先交还花瓶碎片，并核对箱子押金。')

    def handler(req):
        calls.append(json.loads(req.content))
        return deepseek_response(json.dumps(prose, ensure_ascii=False))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = QwenProvider(api_key='fixture-key', model='qwen-fixture', client=client)
            result = await provider.generate_document(source.packet())
            draft = assemble_document(source, result)
            assert prose['facts'] in draft['body']
            assert prose['request'] in draft['body']
            assert source.facts not in draft['body']
            assert '原始填写事实' not in draft['body']

    asyncio.run(run())
    assert len(calls) == 1
    instructions = calls[0]['messages'][0]['content']
    assert purpose in instructions
    assert '可直接发送' in instructions
    assert '对方说法' in instructions
    assert '不得把要求签署写成已经签署' in instructions
    sent_source = json.loads(calls[0]['messages'][1]['content'])
    assert sent_source.pop('用户提供的事情经过') == source.facts
    assert sent_source.pop('用户的原始诉求及写作要求') == source.request
    assert sent_source == source.packet().model_dump(exclude={'facts', 'request'})


def test_invalid_output_retains_usage_for_cost_accounting():
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: deepseek_response('{"facts":"新增999元","request":""}'))) as client:
            provider = QwenProvider(api_key='fixture', model='qwen-fixture', client=client)
            with pytest.raises(ProviderOutputError) as exc:
                await provider.generate_document(packet())
            assert exc.value.usage.total_tokens > 0
    asyncio.run(run())


@pytest.mark.parametrize('message', [{}, {'content': None}, {'content': '{"facts":"fixture-key","request":""}'}])
def test_rejected_paid_compatible_response_retains_usage(message):
    async def run():
        body = {'choices':[{'message':message}], 'usage':{'prompt_tokens':10,'completion_tokens':20,'total_tokens':30}}
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(200, json=body)

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = QwenProvider(api_key='fixture-key', model='qwen-fixture', client=client)
            with pytest.raises(ProviderOutputError) as exc:
                await provider.generate_document(packet())
            assert len(requests) == 2
            assert exc.value.usage.total_tokens == 30 * len(requests)
            assert 'fixture-key' not in str(exc.value)
    asyncio.run(run())
