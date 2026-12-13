import pytest

from app.agent.guidance import GuidanceBuilder
from app.agent.models import CoverageResult, ExtractionResult
from app.agent.fact_assertions import filter_asserted_facts
from app.agent.routing import ScenarioRouter
from app.agent.progression import classify_turn_intent
from app.providers.fake import FakeProvider
from app.retrieval.expansion import infer_topic
from tests.test_pipeline import make_pipeline, run
from tests.test_routing import make_registry


@pytest.mark.parametrize('message', ['先别给我算赔多少，我就想拿回碎片和箱子押金。', '门店没退周转箱押金', '租的工具押金还没退',
    '陶艺店烧裂花瓶，周转箱放回取件架，尚未签收。请核对300元押金。',
    '300元押金怎么核对？我已把周转箱放回店里。'])
def test_item_deposit_does_not_supply_housing_guidance_or_formal_routing(message):
    assert infer_topic(message) != 'general_rental'
    router = ScenarioRouter(make_registry(), min_confidence=.7)
    result = router.route(ExtractionResult(candidate_topic_id='deposit_deduction', confidence=.95,
        provider='fake', model='fake-deterministic-v1'), message=message)
    assert result.coverage.topic_id != 'deposit_deduction'
    result = GuidanceBuilder().build(CoverageResult(mode='unverified_guidance', topic_id='unknown',
        topic_label='物品服务争议', notice='一般指导'), facts={}, message=message)
    assert not any('租赁合同' in item or '退租' in item or '房屋' in item
        for item in [*result.actions, *result.evidence_now])


@pytest.mark.parametrize('message', ['房东扣了押金', '租房押金不退', '押金2000元房东说扣500元'])
def test_housing_deposit_keeps_existing_route(message):
    assert infer_topic(message) == 'general_rental'
    assert make_registry().infer_from_text(message).id == 'deposit_deduction'


def test_numeric_deposit_followup_keeps_the_item_service_context():
    router = ScenarioRouter(make_registry(), min_confidence=.7)
    prior = '陶艺店烧裂花瓶，周转箱放回取件架，押金尚未退。'
    result = router.route(ExtractionResult(candidate_topic_id='unknown', confidence=.95, provider='fake', model='fake-deterministic-v1'),
        message='写两句微信，问碎片什么时候能取、300元押金怎么核对。',
        previous_topic_id='service_contract', case_context=prior)
    assert result.coverage.topic_id == 'service_contract'
    housing = router.route(ExtractionResult(candidate_topic_id='deposit_deduction', confidence=.95, provider='fake', model='fake-deterministic-v1'),
        message='另一个事，房东扣我300元租房押金。', previous_topic_id='service_contract', case_context=prior)
    assert housing.coverage.topic_id == 'deposit_deduction'


def test_kiln_three_turns_do_not_turn_box_deposit_into_rental(tmp_path):
    messages = ['我做的花瓶拿去代烧，店里说烧裂了，本来就有裂纹，让我先签没争议才能拿碎片。',
        '我没答应那个，东西值一千六是我自己估的。',
        '先别给我算赔多少，我就想拿回碎片和箱子押金。']
    provider = FakeProvider(responses=[
        ExtractionResult(candidate_topic_id='unknown', confidence=.9, topic_label='代烧服务物品损坏争议', facts={'harm': '花瓶代烧损坏，店家要求先签无争议才能拿碎片', 'counterparty': '代烧店'}, provider='fake', model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='unknown', confidence=.9, topic_label='代烧服务物品损坏争议', turn_intent='new_fact', facts={'amount': 1600, 'harm': '花瓶代烧损坏，用户自估作品1600元'}, provider='fake', model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='unknown', confidence=.9, topic_label='代烧服务物品损坏争议', turn_intent='stated_goal', facts={'request': '拿回碎片和箱子押金'}, bounded_answer='先要求保留并交还碎片，核对箱子交还记录和押金退还安排。', provider='fake', model='fake-deterministic-v1'),
    ])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    session_id = None
    for message in messages:
        result = run(pipeline.consult(message=message, session_id=session_id))
        assert not result.degraded
        session_id = result.session_id
    assert not any('租赁合同' in item or '退租' in item or '房屋' in item
        for item in [*result.guidance.actions, *result.guidance.evidence_now])
    facts = store.list_turns(session_id)[-1].facts
    assert facts.get('amount') is None
    assert facts.get('request') == '我就想拿回碎片和箱子押金'


def test_self_estimated_item_value_is_not_a_generic_payment_or_claim_amount():
    facts = {'amount': 1600, 'harm': '用户自估作品1600元'}
    assert filter_asserted_facts('东西值一千六是我自己估的。', facts) == {'harm': '用户自估作品1600元'}
    assert filter_asserted_facts('我付了1600元代烧费。', {'amount': 1600}) == {'amount': 1600}
    assert filter_asserted_facts('作品是我自己估的，付了300元押金。', {'amount': 300}) == {'amount': 300}
    assert filter_asserted_facts('作品是我自己估的，我要求赔1600元。', {'amount': 1600}) == {'amount': 1600}


def test_recovery_goal_does_not_require_answering_the_declined_compensation_question():
    assert classify_turn_intent('先别给我算赔多少，我就想拿回碎片和箱子押金。') == 'stated_goal'
    assert classify_turn_intent('我就想知道赔多少') == 'question'

