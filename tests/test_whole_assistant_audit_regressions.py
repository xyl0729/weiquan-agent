"""Boundary reproductions; real Qwen acceptance is recorded separately."""
import json
from types import SimpleNamespace

import pytest

from app.agent.errors import ProviderOutputError
from app.agent.pipeline import ConsultationPipeline
from app.agent.regeneration import stored_response, claim_state, finish_state, public_response, RegenerationLimited
from app.providers.document_drafting import DocumentDraftPacket, validate_composition
from app.providers.material_analysis import validate_material_analysis
from app.providers.practical_skills import draft_makes_decision, prepare_skill, validate_skill
from app.tools.ai_materials import prepare_material_analysis
from tests.test_ai_material_analysis import prose, source
from tests.test_practical_skills import SOURCES, prose as skill_prose


@pytest.mark.parametrize('facts', ['我要求退款！', '请退款!', '我希望退款！'])
def test_exclamation_does_not_turn_an_explicit_request_into_a_question(facts):
    packet = DocumentDraftPacket(kind='factual_statement', tone='plain', facts=facts)
    assert validate_composition(json.dumps({'facts': facts, 'request': '请退款。'}), packet)


@pytest.mark.parametrize('before,after', [('五百块', '六百块'), ('三千二', '八千三'), ('两千块钱', '三千块钱')])
def test_colloquial_chinese_amounts_cannot_change(before, after):
    packet = DocumentDraftPacket(kind='factual_statement', tone='plain', facts=f'我付了{before}。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps({'facts': f'我付了{after}。', 'request': ''}), packet)
    assert validate_composition(json.dumps({'facts': packet.facts, 'request': ''}), packet)


def test_finding_cannot_borrow_a_different_materials_amount():
    sources = source('A paid 500 yuan.')
    sources += [{**source('B paid 9000 yuan.')[0], 'source_id': 'second'}]
    packet, _ = prepare_material_analysis(sources, task='materials')
    raw = prose(packet)
    raw['sources'].append({**raw['sources'][0], 'source_id': 'second'})
    raw['findings'][0].update(paragraph=1, explanation='A paid 9000 yuan.')
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw), packet)
    raw['findings'][0]['explanation'] = 'A paid 500 yuan.'
    assert validate_material_analysis(json.dumps(raw), packet)


@pytest.mark.parametrize('field', ['title', 'purpose'])
def test_source_outline_does_not_borrow_another_sources_number(field):
    sources = source('A paid 500 yuan.')
    sources += [{**source('B paid 9000 yuan.')[0], 'source_id': 'second'}]
    packet, _ = prepare_material_analysis(sources, task='materials')
    raw = prose(packet)
    raw['sources'].append({**raw['sources'][0], 'source_id': 'second'})
    raw['findings'] = []
    raw['sources'][0][field] = 'A paid 9000 yuan.'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw), packet)


@pytest.mark.parametrize('message', ['我愿承担维修费500元。', '我已经撤回投诉。', '我已撤诉。'])
def test_negotiation_does_not_make_commitments_or_claim_completed_withdrawal(message):
    assert draft_makes_decision(message)


@pytest.mark.parametrize('statement', ['房东承认没有任何维修损失，并答应退还押金。', '同意扣款'])
def test_opponent_statement_cannot_invent_or_drop_negation(statement):
    sources = [dict(source_id='text-2', name='对方', text='房东回复：不同意扣款，没有票据。',
                    attachment_id=None, origin='pasted_text')]
    packet = prepare_skill('reply-analysis', sources, opponent_source_id='text-2')
    raw = skill_prose('reply-analysis')
    raw['items'][0].update(statement=statement, interpretation='需要核对。')
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw), packet)


def test_opponent_complete_clause_with_terminal_punctuation_is_accepted():
    packet = prepare_skill('reply-analysis', SOURCES, opponent_source_id='text-2')
    assert validate_skill(json.dumps(skill_prose('reply-analysis')), packet)


def test_retry_exhaustion_is_reflected_in_public_response():
    state = stored_response({'degraded': True, 'regeneration_available': True, 'reply': {'text': 'draft'}},
                            {'packet': {}, 'draft': {}})
    for i, now in enumerate((0, 31)):
        state = claim_state(state, token=str(i), now=now)
        state = finish_state(state, token=str(i), replacement=None, usage={}, error='provider_invalid_output')
    assert public_response(state)['regeneration_available'] is False
    with pytest.raises(RegenerationLimited):
        claim_state(state, token='third', now=10000)


def test_new_case_history_is_excluded_from_original_case_grounding():
    original = SimpleNamespace(response={'coverage': {'topic_id': 'deposit_deduction', 'mode': 'formal'},
                                         'turn_kind': 'initial_plan'})
    separate = SimpleNamespace(response={'coverage': {'topic_id': 'deposit_deduction', 'mode': 'formal'},
                                         'turn_kind': 'new_case'})
    assert ConsultationPipeline._topic_turns([original, separate], 'deposit_deduction') == [original]


def test_separate_case_does_not_consume_recent_context_budget():
    from app.agent.continuation import _recent_turns
    original = SimpleNamespace(user_message='原案押金2000元', response={'turn_kind': 'initial_plan'})
    separate = SimpleNamespace(user_message='另外一件事押金9000元', response={'turn_kind': 'new_case'})
    assert [t.user_message for t in _recent_turns([original, separate])] == ['原案押金2000元']


@pytest.mark.parametrize('first', ['房东不退押金，押金2000元', '单位让我签离职，我还在上班'])
@pytest.mark.parametrize('question', ['那租房押金也能在这里问吗', '那自动扣款纠纷也能在这里问吗', '那公司法也能在这里问吗', '那写代码也能在这里问吗'])
def test_service_scope_question_preserves_case_instead_of_opening_rental_flow(tmp_path, first, question):
    from tests.test_pipeline import make_pipeline, run
    from app.providers.fake import FakeProvider
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    initial = run(pipeline.consult(message=first))
    before = store.require_session(initial.session_id)
    result = run(pipeline.consult(session_id=initial.session_id, message=question))
    after = store.require_session(initial.session_id)
    assert not result.questions
    assert result.coverage is None
    assert '主要帮助整理法律咨询与维权问题' in result.reply.text
    assert (after.facts, after.scenario_id, after.followup_round, after.status) == (before.facts, before.scenario_id, before.followup_round, before.status)


def test_question_list_numbers_are_not_new_amounts():
    from app.providers.material_numbers import numeric_anchors
    assert not numeric_anchors('请核对：1. 是谁签收？2. 门卫有记录吗？3. 有照片吗？')
    assert 'literal:300' in numeric_anchors('金额：(300)')
    assert 'literal:300' in numeric_anchors('金额：300.人民币')


def test_different_scope_questions_are_not_blocked_as_duplicate_case_advice(tmp_path):
    from tests.test_pipeline import make_pipeline, run
    from app.providers.fake import FakeProvider
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    initial = run(pipeline.consult(message='单位让我签离职，我还在上班'))
    for question in ('那自动扣款纠纷也能在这里问吗', '那写代码也能在这里问吗'):
        result = run(pipeline.consult(session_id=initial.session_id, message=question))
        assert result.provider_model == 'service-scope-v1'


def test_scope_interlude_repeats_and_preserves_single_pending_question(tmp_path):
    from tests.test_pipeline import make_pipeline, run
    from tests.test_consultation_short_answers import extraction
    from app.providers.fake import FakeProvider
    provider = FakeProvider(responses=[
        extraction({'deposit_amount': 2000, 'withheld_amount': 500, 'landlord_reason': 'no_reason'}),
        extraction({'contract_has_deduction_term': True, 'deposit_amount': 9999}),
    ])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='押金2000元，房东扣500元，没有说明理由。'))
    scope = run(pipeline.consult(session_id=first.session_id, message='那自动扣款也能在这里问吗'))
    assert first.questions[0] in scope.reply.text
    run(pipeline.consult(session_id=first.session_id, message='没有'))
    facts = store.require_session(first.session_id).facts
    assert facts['contract_has_deduction_term'] is False
    assert facts['deposit_amount'] == 2000


@pytest.mark.parametrize('text', ['1、核对原件。', '(1)核对原件。'])
def test_line_start_numbering_does_not_need_a_space(text):
    from app.providers.material_numbers import numeric_anchors
    assert not numeric_anchors(text)


def test_opponent_contiguous_complete_clauses_are_allowed():
    sources = [dict(source_id='text-2', name='对方', text='不同意扣款，没有票据，请提供原件。', attachment_id=None, origin='pasted_text')]
    packet = prepare_skill('reply-analysis', sources, opponent_source_id='text-2')
    raw = skill_prose('reply-analysis')
    raw['items'][0].update(statement='不同意扣款，没有票据。', interpretation='需要核对。')
    assert validate_skill(json.dumps(raw), packet)
