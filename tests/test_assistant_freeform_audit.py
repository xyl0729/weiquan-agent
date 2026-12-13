"""Regressions at public drafting, law-search and follow-up boundaries."""
import json

import pytest

from app.agent.errors import ProviderOutputError
from app.providers.document_drafting import DocumentComposition, validate_composition
from app.tools.ai_documents import DocumentGenerationRequest, assemble_document
from tests.test_case_management import case
from tests.test_material_followups import InspectingProvider
from tests.test_pipeline import create_confirmed_attachment, make_pipeline, run
from app.agent.models import CaseContinuationResult, ExtractionResult


@pytest.mark.parametrize('original,rephrased', [
    ('2026/8/14付款3,200元。', '2026年8月14日付款3200元。'),
    ('合同第七条约定交货后付款，对方要求先付款。', '合同第七条约定交货后付款，对方要求先付款。'),
])
def test_document_accepts_faithful_freeform_rephrasing(original, rephrased):
    payload = DocumentGenerationRequest(kind='factual_statement', facts=original)
    assert validate_composition(json.dumps({'facts': rephrased, 'request': ''}), payload.packet())


def test_document_cannot_turn_a_date_into_a_payment():
    payload = DocumentGenerationRequest(kind='factual_statement', facts='2026年8月14日交房。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps({'facts': '我已付款2026元。', 'request': ''}), payload.packet())


def test_request_in_narrative_does_not_require_retyping_a_separate_field():
    payload = DocumentGenerationRequest(kind='refund_request', facts='我买的东西一直没到，我要求退款。')
    result = assemble_document(payload, DocumentComposition(facts='购买的商品尚未交付。', request='请退还货款。'))
    assert '请退还货款。' in result['body']
    assert '具体请求' not in result['missing_fields']
    assert '【待填写：具体请求】' not in result['body']


@pytest.mark.parametrize('facts', [
    '商品没有到，商家要求我不要退款。', '我并不要求退款，只想知道进度。',
    '如果我要求退款，会怎么样？', '我不希望退款。',
    '我要求不退款，继续发货。', '我想问能不能退款。', '我要求退款？',
    '我想了解退款流程。', '我要求退款，不过后来决定不要退款了。',
])
def test_no_request_is_invented_from_denial_question_or_other_party(facts):
    payload = DocumentGenerationRequest(kind='refund_request', facts=facts)
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps({'facts': facts, 'request': '请退还货款。'}), payload.packet())


def test_document_rejects_candidates_that_omit_an_explicit_request():
    payload = DocumentGenerationRequest(kind='refund_request', facts='商品没有到货。', request='请退款。')
    with pytest.raises(ProviderOutputError):
        assemble_document(payload, DocumentComposition(facts=payload.facts, request=''))
    result = assemble_document(payload, DocumentComposition(facts=payload.facts, request=payload.request))
    assert '请退款。' in result['body'] and '具体请求' not in result['missing_fields']


def test_later_followup_applies_fact_from_previously_confirmed_receipt(tmp_path):
    provider = InspectingProvider(continuation_responses=[
        CaseContinuationResult(route='same_case', scenario_id='return_refused', facts={},
            answer='材料已保存，金额待核对。', confidence=.99, provider='fake', model='fake-deterministic-v1'),
        CaseContinuationResult(route='same_case', scenario_id='return_refused', facts={'purchase_amount': 1200},
            answer='已按上份收据更新金额。', confidence=.99, provider='fake', model='fake-deterministic-v1'),
    ])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='网购商品有质量问题，商家拒绝退货，价款800元'))
    attachment = create_confirmed_attachment(pipeline, text='订单商品价款1200元。')
    run(pipeline.consult(session_id=first.session_id, message='先保存材料，金额稍后再核对。', attachment_ids=[attachment]))
    result = run(pipeline.consult(session_id=first.session_id, message='请按上份收据更新金额可以吗？'))
    assert provider.continuation_contexts[-1].previous_attachment_evidence
    assert store.require_session(first.session_id).facts['purchase_amount'] == 1200
    assert result.turn_kind == 'plan_update' and not result.degraded


def test_collecting_facts_can_use_previous_material_without_reupload(tmp_path):
    from app.providers.fake import FakeProvider
    provider = FakeProvider(responses=[
        ExtractionResult(candidate_topic_id='deposit_deduction', facts={}, confidence=.99,
            provider='fake', model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='deposit_deduction', facts={'deposit_amount': 2000}, confidence=.99,
            provider='fake', model='fake-deterministic-v1'),
    ])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    attachment = create_confirmed_attachment(pipeline, text='租房押金2000元。')
    first = run(pipeline.consult(message='房东不退押金，材料先保存，金额还要核对', attachment_ids=[attachment]))
    result = run(pipeline.consult(session_id=first.session_id, message='请按上份材料更新押金金额。'))
    assert not result.degraded
    assert store.require_session(first.session_id).facts['deposit_amount'] == 2000
    assert provider.extraction_context_calls[-1]['previous_attachment_evidence']


@pytest.mark.parametrize('candidate', [9999, 2026, 500])
def test_consultation_does_not_confirm_a_conflicting_model_amount(tmp_path, candidate):
    from app.providers.fake import FakeProvider
    provider = FakeProvider(responses=[ExtractionResult(candidate_topic_id='deposit_deduction',
        facts={'deposit_amount': candidate, 'withheld_amount': 500, 'landlord_reason': 'no_reason',
            'contract_has_deduction_term': False}, confidence=.99,
        provider='fake', model='fake-deterministic-v1')])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    result = run(pipeline.consult(message='2026年8月14日交押金2000元，房东扣500元，没有理由，合同没有约定可以扣。'))
    assert not result.degraded and result.draft is None
    assert 'deposit_amount' not in store.require_session(result.session_id).facts
    assert result.status == 'need_more_facts'


@pytest.mark.parametrize('message', ['押金两千元', '2000元', '押金2,000.00元', '押金２０００元'])
def test_amount_conflict_guard_preserves_reasonable_freeform_amounts(message):
    from app.agent.fact_assertions import filter_asserted_facts
    assert filter_asserted_facts(message, {'deposit_amount': 2000}) == {'deposit_amount': 2000}


@pytest.mark.parametrize('query', ['民法典第577条', '《民法典》第５７７条', '民法典 第 577 条'])
def test_law_search_accepts_normal_article_reference_spelling(case, query):
    client, *_ = case
    expected = client.get('/api/tools/laws', params={'q': '民法典 第五百七十七条'}).json()
    assert expected['total'] > 0
    actual = client.get('/api/tools/laws', params={'q': query}).json()
    assert actual['total'] == expected['total']
    assert [item['ref'] for item in actual['items']] == [item['ref'] for item in expected['items']]


def test_impossible_large_article_reference_returns_no_results_not_500(case):
    client, *_ = case
    response = client.get('/api/tools/laws', params={'q': '第' + '9' * 60 + '条'})
    assert response.status_code == 200 and response.json()['total'] == 0


def test_explicit_different_person_same_topic_does_not_inherit_amount(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    first = run(pipeline.consult(message='借给朋友2000元，他一直不还钱'))
    before = store.require_session(first.session_id)
    result = run(pipeline.consult(session_id=first.session_id,
        message='另外一件事，另一位朋友借了钱一直不还'))
    assert result.turn_kind == 'new_case' and result.reply.new_case is not None
    assert result.draft is None and '2000' not in result.reply.text
    assert store.require_session(first.session_id).facts == before.facts


def test_new_case_may_use_same_formal_scenario(tmp_path):
    provider = InspectingProvider(continuation_responses=[CaseContinuationResult(
        route='new_case', scenario_id='deposit_deduction', confidence=.99,
        provider='fake', model='fake-deterministic-v1')])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='押金2000元，房东扣500元，没有理由，合同没有约定可以扣。'))
    before = store.require_session(first.session_id)
    result = run(pipeline.consult(session_id=first.session_id, message='另一位房东不退押金3000元。'))
    assert result.turn_kind == 'new_case' and not result.degraded
    assert result.reply.new_case['scenario_id'] == 'deposit_deduction'
    assert store.require_session(first.session_id).facts == before.facts


@pytest.mark.parametrize('message', ['另外一件事，房东不退押金', '另外一件事，另一个人给我带来了困扰'])
def test_new_case_after_emergency_history_does_not_crash(tmp_path, message):
    pipeline, _ = make_pipeline(tmp_path)
    first = run(pipeline.consult(message='有人拿刀威胁我'))
    result = run(pipeline.consult(session_id=first.session_id, message=message))
    assert not result.degraded and result.turn_id != first.turn_id


def test_retracting_required_fact_invalidates_plan_and_allows_later_reanalysis(tmp_path):
    provider = InspectingProvider(continuation_responses=[CaseContinuationResult(
        route='same_case', scenario_id='deposit_deduction',
        cleared_slots=['contract_has_deduction_term'], answer='合同条款待核对。',
        confidence=.99, provider='fake', model='fake-deterministic-v1')])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='押金2000元，房东扣500元，没有理由，合同没有约定可以扣。'))
    result = run(pipeline.consult(session_id=first.session_id,
        message='合同条款我不确定，撤回刚才说合同没有约定可以扣的信息'))
    assert not result.degraded and result.status == 'need_more_facts'
    assert result.turn_kind == 'fact_collection' and result.questions
    assert result.draft is None and result.reply_citations == ()
    assert 'contract_has_deduction_term' not in store.require_session(first.session_id).facts
    from app.agent.continuation import needs_fact_review_reanalysis
    assert needs_fact_review_reanalysis(store.list_turns(first.session_id))
    later = run(pipeline.consult(session_id=first.session_id, message='我核对了，合同确实没有约定可以扣。'))
    assert not later.degraded and later.draft is not None
    assert store.require_session(first.session_id).facts['contract_has_deduction_term'] is False
