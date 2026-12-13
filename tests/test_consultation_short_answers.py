"""Users can answer the pending question without repeating labels or JSON."""
import pytest

from app.agent.models import ExtractionResult
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run
from app.agent.short_answers import bind_pending_short_answer
from app.playbooks.registry import PlaybookRegistry
from pathlib import Path
from app.agent.routing import SafetySignalGate


@pytest.mark.parametrize('scenario,answer,expected', [
    ('small_claim_procedure', '程序异议', 'objection'),
    ('small_claim_procedure', '排除案件', 'excluded_case'),
    ('small_claim_procedure', '审理期限', 'time_limit'),
    ('overtime_pay', '仲裁时效', 'arbitration_limit'),
    ('return_refused', '七天无理由退货', 'seven_day_return'),
    ('auto_renewal', '隐藏条款', 'hidden_term'),
])
def test_displayed_enum_answer_binds_only_the_current_question(scenario, answer, expected):
    book = PlaybookRegistry.from_directory(Path('app/playbooks')).get(scenario)
    slot = book.slots.by_name['issue_type']
    response = {'turn_kind': 'fact_collection', 'coverage': {'mode': 'formal', 'playbook_id': scenario},
                'questions': [slot.ask]}
    assert bind_pending_short_answer(answer, playbook=book, previous_response=response,
                                     previous_facts={}) == {'issue_type': expected}
    for text in ('不是' + answer, '如果是' + answer + '呢？', answer + '，另外我还有一件事'):
        assert bind_pending_short_answer(text, playbook=book, previous_response=response, previous_facts={}) is None
    assert bind_pending_short_answer(answer, playbook=book, previous_response=response,
                                     previous_facts={'issue_type': expected}) is None


def test_enum_answer_survives_model_missing_the_selected_option(tmp_path):
    provider = FakeProvider(responses=[
        ExtractionResult(candidate_topic_id='small_claim_procedure', facts={}, unknown_slots=['issue_type'],
                         confidence=.99, provider='fake', model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='unknown', facts={}, confidence=.3,
                         provider='fake', model='fake-deterministic-v1'),
    ])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='想了解小额诉讼程序，需要准备什么？'))
    assert first.turn_kind == 'fact_collection'
    async def unexpected_extraction(*args, **kwargs):
        raise AssertionError('已绑定的明确选项不应再次请求模型提取')
    provider.extract_facts = unexpected_extraction
    result = run(pipeline.consult(session_id=first.session_id, message='程序异议'))
    assert store.require_session(first.session_id).facts['issue_type'] == 'objection'
    assert result.turn_kind != 'fact_collection'
    assert not result.degraded


def extraction(facts, unknown=()):
    return ExtractionResult(candidate_topic_id='deposit_deduction',
        facts=facts, unknown_slots=list(unknown), confidence=.99,
        provider='fake', model='fake-deterministic-v1')


@pytest.mark.parametrize('answer', ['2000', '2000元', '２，０００ 元'])
def test_short_amount_fills_only_asked_total_even_if_model_targets_other_slots(tmp_path, answer):
    provider=FakeProvider(responses=[
        extraction({'withheld_amount':500,'landlord_reason':'no_reason','contract_has_deduction_term':False}),
        extraction({'withheld_amount':2000,'repair_cost':2000,'contract_has_deduction_term':True},['deposit_amount']),
    ])
    pipeline,store=make_pipeline(tmp_path,provider=provider)
    first=run(pipeline.consult(message='房东扣了500元，不说明理由，合同没有约定扣款。'))
    assert first.questions == ('押金总额是多少元？',)
    result=run(pipeline.consult(session_id=first.session_id,message=answer))
    facts=store.require_session(first.session_id).facts
    assert facts['deposit_amount']==2000
    assert facts['withheld_amount']==500
    assert facts['contract_has_deduction_term'] is False
    assert facts.get('repair_cost') is None
    assert '押金总额是多少元？' not in result.questions


@pytest.mark.parametrize('answer,expected', [('没有',False),('有',True),('没有。',False)])
def test_short_boolean_fills_pending_contract_question_without_inventing_other_facts(tmp_path,answer,expected):
    provider=FakeProvider(responses=[
        extraction({'deposit_amount':2000,'withheld_amount':500,'landlord_reason':'no_reason'}),
        extraction({'contract_has_deduction_term':not expected,'deposit_amount':9999}),
    ])
    pipeline,store=make_pipeline(tmp_path,provider=provider)
    first=run(pipeline.consult(message='押金2000元，房东扣500元，没有说明理由。'))
    assert first.questions == ('租赁合同是否明确约定了这种扣减情形？',)
    run(pipeline.consult(session_id=first.session_id,message=answer))
    facts=store.require_session(first.session_id).facts
    assert facts['contract_has_deduction_term'] is expected
    assert facts['deposit_amount']==2000


@pytest.fixture
def pending_total():
    book=PlaybookRegistry.from_directory(Path('app/playbooks')).get('deposit_deduction')
    response={'turn_kind':'fact_collection','coverage':{'mode':'formal','playbook_id':book.id},
              'questions':['押金总额是多少元？']}
    return book,response


@pytest.mark.parametrize('message', [
    '如果是2000元呢？', '2000？', '大概2000元', '不到2000元', '不知道',
    '不是2000，是3000', '另外一件事，工资2000', '2000元，还没退房',
    '2000/500', '2,00元', '2000美元', '-2000元',
])
def test_ambiguous_hypothetical_or_full_prose_is_not_forced_into_pending_slot(pending_total,message):
    book,response=pending_total
    assert bind_pending_short_answer(message,playbook=book,previous_response=response,previous_facts={}) is None


@pytest.mark.parametrize('change', [
    {'turn_kind':'initial_plan'}, {'questions':[]},
    {'coverage':{'mode':'emergency_guidance','playbook_id':'deposit_deduction'}},
    {'coverage':{'mode':'formal','playbook_id':'return_refused'}},
])
def test_short_answer_requires_one_current_formal_question(pending_total,change):
    book,response=pending_total
    assert bind_pending_short_answer('2000',playbook=book,previous_response={**response,**change},previous_facts={}) is None


def test_short_answer_fills_first_matching_question_when_several_were_asked(pending_total):
    book,response=pending_total
    several={**response,'questions':['押金总额是多少元？','为什么扣款？']}
    assert bind_pending_short_answer('2000',playbook=book,previous_response=several,previous_facts={}) == {'deposit_amount':2000.0}
    assert bind_pending_short_answer('没有',playbook=book,previous_response=several,previous_facts={}) is None


def test_already_answered_slot_cannot_be_overwritten_from_stale_question(pending_total):
    book,response=pending_total
    assert bind_pending_short_answer('2000',playbook=book,previous_response=response,previous_facts={'deposit_amount':3000}) is None


@pytest.mark.parametrize('message',[
    '有人正在打我，我现在很危险', '他正在殴打我，怎么办？',
    '对方正在攻击我', '有人正在对我施暴',
])
def test_active_first_person_assault_is_an_immediate_safety_signal(message):
    assert 'immediate_danger' in SafetySignalGate().detect(message)


@pytest.mark.parametrize('message',[
    '如果有人正在打我怎么办？', '假设对方正在攻击我怎么办？',
    '没有人正在打我，我是在咨询', '并不是他正在殴打我',
    '昨天有人正在打我，今天想咨询赔偿', '当时对方正在攻击我，事情已经过去',
    '我担心他会打我',
])
def test_new_assault_phrases_do_not_turn_hypotheses_denials_or_history_into_current_danger(message):
    assert 'immediate_danger' not in SafetySignalGate().detect(message)
