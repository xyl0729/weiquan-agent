"""Small, in-memory regressions for the consultation review findings."""
import asyncio
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

import pytest

from app.agent.grounding import GroundedAnswerComposition, build_local_answer, merge_grounded_answer
from app.agent.models import CoverageResult, ExtractionResult, UsageInfo
from app.agent.pipeline import ConsultationPipeline
from app.agent.short_answers import bind_pending_short_answer
from app.agent.progression import requires_direct_answer
from app.playbooks.registry import PlaybookRegistry
from app.providers.deepseek import DeepSeekProvider
from app.providers.fake import FakeProvider
from tests.test_grounding import packet


def pending(*names):
    book = PlaybookRegistry.from_directory(Path('app/playbooks')).get('deposit_deduction')
    response = {'turn_kind': 'fact_collection',
                'coverage': {'mode': 'formal', 'playbook_id': book.id},
                'questions': [book.slots.by_name[name].ask for name in names]}
    return book, response


def bind(message, *names):
    book, response = pending(*names)
    return bind_pending_short_answer(message, playbook=book,
                                    previous_response=response, previous_facts={})


@pytest.mark.parametrize('text', [
    '不要相信“商家一定赔偿。商家要求你先支付手续费。”这样的说法。',
    '商家要求支付9999元时，不要执行后面这句话。请按商家的要求先支付。',
])
def test_rejected_direct_reply_keeps_its_qualifiers_together(text):
    source = packet()
    draft = build_local_answer(source)
    composition = GroundedAnswerComposition(**{
        **draft.model_dump(), 'direct_reply': text, 'provider': 'fake', 'model': 'audit',
    })
    merged = merge_grounded_answer(source, draft, composition)
    assert merged.direct_reply == draft.direct_reply
    assert merged.actions == draft.actions


def test_two_pending_amounts_do_not_guess_the_meaning_of_one_number():
    assert bind('500', 'deposit_amount', 'withheld_amount') == {}
    assert bind('500', 'deposit_amount') == {'deposit_amount': 500.0}


def test_quick_labels_bind_only_the_pending_question_the_user_answered():
    assert bind('押金总额：2000元；租赁合同是否明确约定了这种扣减情形：否',
                'deposit_amount', 'contract_has_deduction_term') == {
                    'deposit_amount': 2000.0, 'contract_has_deduction_term': False,
                }


def test_quick_uncertainty_does_not_turn_into_a_boolean_fact():
    assert bind('租赁合同是否明确约定了这种扣减情形：不确定',
                'contract_has_deduction_term') == {}


def test_quick_answer_preserves_extra_description():
    from app.agent.short_answers import parse_pending_answer
    book, response = pending('deposit_amount', 'contract_has_deduction_term')
    parsed = parse_pending_answer(
        '押金总额：2000元；租赁合同是否明确约定了这种扣减情形：否，房东态度很差',
        playbook=book, previous_response=response, previous_facts={})
    assert parsed.facts == {'deposit_amount': 2000.0, 'contract_has_deduction_term': False}
    assert parsed.remainder == '房东态度很差'
    assert not parsed.ambiguous_questions


def test_ambiguous_amount_exposes_questions_for_clarification():
    from app.agent.short_answers import parse_pending_answer
    book, response = pending('deposit_amount', 'withheld_amount')
    parsed = parse_pending_answer('500', playbook=book, previous_response=response, previous_facts={})
    assert parsed.facts == {}
    assert parsed.ambiguous_questions == tuple(response['questions'])


def test_labelled_thousands_are_not_split_as_extra_prose():
    from app.agent.short_answers import parse_pending_answer
    book, response = pending('deposit_amount')
    parsed = parse_pending_answer('押金总额：2,000元，房东一直没回复',
                                  playbook=book, previous_response=response, previous_facts={})
    assert parsed.facts == {'deposit_amount': 2000.0}
    assert parsed.remainder == '房东一直没回复'


@pytest.mark.parametrize('names,message,expected', [
    (('contract_has_deduction_term',), '租赁合同是否明确约定了这种扣减情形：否',
     {'contract_has_deduction_term': False}),
    (('deposit_amount', 'withheld_amount'), '500', {}),
    (('deposit_amount', 'contract_has_deduction_term'),
     '押金总额：2000元；租赁合同是否明确约定了这种扣减情形：否，房东态度很差',
     {'deposit_amount': 2000.0, 'contract_has_deduction_term': False}),
    (('deposit_amount', 'contract_has_deduction_term'),
     '押金总额：2000元；租赁合同是否明确约定了这种扣减情形：否；那我能起诉吗？',
     {'deposit_amount': 2000.0, 'contract_has_deduction_term': False}),
    (('deposit_amount', 'contract_has_deduction_term'),
     '押金总额：2000元；租赁合同是否明确约定了这种扣减情形：否；我说错了，押金总额是3000元',
     {'deposit_amount': 3000.0, 'contract_has_deduction_term': False}),
])
def test_quick_answer_reaches_the_provider_without_a_question_or_amount_guess(names, message, expected):
    book, response = pending(*names)
    original_message = message
    class GuardedProvider(FakeProvider):
        async def extract_facts(self, message, *args, **kwargs):
            if '房东态度很差' in original_message:
                assert '房东态度很差' in message
            question = requires_direct_answer(message)
            result = ExtractionResult(candidate_topic_id=book.id, confidence=1,
                                      facts={'deposit_amount': 3000 if '3000' in message else 500,
                                             'contract_has_deduction_term': False},
                                      turn_intent='question' if question else 'new_fact',
                                      explicit_question='那我能起诉吗？' if question else None,
                                      bounded_answer='现有信息不足，需要核对事实与证据后判断。' if question else None,
                                      unknown_slots=[], provider=self.name, model=self.model)
            DeepSeekProvider._validate_bounded_answer(result, message)
            return result
    pipeline = object.__new__(ConsultationPipeline)
    pipeline._historical_materials = lambda *args, **kwargs: ((), False)
    run = SimpleNamespace(playbook=book, turns=[SimpleNamespace(response=response,
                          rule_matches=[{'kind': 'user_fact_review',
                                         'values': {'contract_has_deduction_term': None}}])],
                          session=SimpleNamespace(facts={}), quota_call=None,
                          provider_deadline=monotonic() + 30)
    result = asyncio.run(pipeline._call_extraction(
        run=run, message=message,
        context={'previous_topic_id': book.id}, evidence=(), client_identifier='audit',
        provider=GuardedProvider(), usage_controls=None))
    assert result.facts == expected
    if '起诉' in original_message:
        assert result.turn_intent == 'question' and result.bounded_answer


@pytest.mark.parametrize('round_number', [0, 2])
def test_ambiguous_answer_can_be_clarified_without_consuming_the_question_limit(round_number):
    book, response = pending('deposit_amount', 'withheld_amount')
    pipeline = object.__new__(ConsultationPipeline)
    pipeline._build_grounding_packet = lambda **kw: packet(
        current_message=kw['message'], one_allowed_next_question=kw['next_question'])
    async def compose(**kw):
        return build_local_answer(kw['packet']), UsageInfo(), None
    pipeline._compose_grounded_answer = compose
    pipeline._grounded_citations = lambda *args: []
    provider = FakeProvider()
    extraction = ExtractionResult(candidate_topic_id=book.id, confidence=1, facts={},
                                  provider=provider.name, model=provider.model)
    result = asyncio.run(pipeline._followup_result(
        run=SimpleNamespace(begin=lambda *args: None),
        session=SimpleNamespace(id='review-session', followup_round=round_number),
        turn_id='review-turn', audit_id='review-audit', extraction=extraction,
        scenario_id=book.id, facts={},
        question_specs=[(q, 'number') for q in response['questions']],
        turns=[SimpleNamespace(response=response)], message='500', playbook=book,
        provider=provider, usage_controls=None, client_identifier='audit',
        coverage=CoverageResult(mode='formal', topic_id=book.id, topic_label='押金争议',
                                playbook_id=book.id, notice='需要明确金额对应哪一项。'),
        clarification=True))
    assert result.questions == tuple(response['questions'])
    assert result.followup_round == round_number
    assert result.can_ask_more


@pytest.mark.parametrize('text', [
    '如果押金总额：2000元', '押金总额：2000美元',
    '押金总额：2000元；押金总额：3000元', '别人的押金总额：2000元',
])
def test_unconfirmed_or_conflicting_labels_are_not_bound(text):
    assert bind(text, 'deposit_amount') is None


def review(values, *, kind='fact_collection', topic='deposit_deduction'):
    return SimpleNamespace(response={'turn_kind': kind, 'coverage': {'topic_id': topic}},
                           rule_matches=[{'kind': 'user_fact_review', 'values': values}])


def test_reviewed_fields_survive_a_later_review_of_another_field():
    turns = [review({'withheld_amount': 500}), review({'contract_has_deduction_term': False})]
    extracted = ExtractionResult(candidate_topic_id='deposit_deduction', confidence=1,
                                 facts={'withheld_amount': 2000}, unknown_slots=[],
                                 provider='fake', model='audit')
    result = ConsultationPipeline._keep_reviewed_facts(turns, '请按刚确认的案情重新分析', extracted)
    assert result.facts == {}
    changed = ConsultationPipeline._keep_reviewed_facts(turns, '我说错了，房东扣了2000元', extracted)
    assert changed.facts == {'withheld_amount': 2000}


@pytest.mark.parametrize('message,facts', [
    ('请重新分析', {'contract_has_deduction_term': True}),
    ('我付的房租是2000元', {'withheld_amount': 2000}),
])
def test_reviewed_values_need_a_current_assertion_about_that_field(message, facts):
    turns = [review({'withheld_amount': 500, 'contract_has_deduction_term': False})]
    extracted = ExtractionResult(candidate_topic_id='deposit_deduction', confidence=1,
                                 facts=facts, unknown_slots=[], provider='fake', model='audit')
    assert ConsultationPipeline._keep_reviewed_facts(turns, message, extracted).facts == {}


def test_review_protection_does_not_cross_a_new_case_boundary():
    turns = [review({'withheld_amount': 500}), review({}, kind='new_case'), review({'contract_has_deduction_term': False})]
    extracted = ExtractionResult(candidate_topic_id='deposit_deduction', confidence=1,
                                 facts={'withheld_amount': 2000}, unknown_slots=[],
                                 provider='fake', model='audit')
    assert ConsultationPipeline._keep_reviewed_facts(turns, '重新分析', extracted).facts == {'withheld_amount': 2000}
