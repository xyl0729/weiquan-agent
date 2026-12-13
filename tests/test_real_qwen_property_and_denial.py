import pytest
from app.agent.models import ExtractionResult
from app.agent.routing import ScenarioRouter
from app.agent.guidance import GuidanceBuilder
from tests.test_routing import make_registry
from tests.test_unverified_assent_boundary import source
from tests.test_consultation_composition_compat import validated
from app.providers.deepseek import _load_json_object
from app.agent.grounding import _numeric_values
from app.agent.errors import ProviderOutputError


@pytest.mark.parametrize('message', [
    '猫把朋友家沙发抓坏了，他让我赔三千才让我接走',
    '狗咬坏了邻居的鞋，邻居让我赔钱',
    '猫抓坏了沙发，没有人受伤，朋友要我赔钱',
])
def test_property_damage_alone_does_not_activate_medical_guidance(message):
    result=ScenarioRouter(make_registry(),min_confidence=.65).route(ExtractionResult(
        candidate_topic_id='personal_injury',topic_label='一般人身损害',
        confidence=.95,provider='qwen',model='captured'),message=message)
    assert result.coverage.topic_id != 'personal_injury'
    guidance=GuidanceBuilder().build(result.coverage,facts={'counterparty':'朋友'},message=message)
    assert not any('就医' in item or '伤情' in item for item in guidance.actions+guidance.evidence_now)


def test_property_damage_alone_does_not_supply_a_housing_contract():
    result=ScenarioRouter(make_registry(),min_confidence=.65).route(ExtractionResult(
        candidate_topic_id='general_rental',topic_label='一般房屋租赁',confidence=.9,
        provider='qwen',model='captured'),message='猫把朋友的沙发抓坏了，让我赔三千才给我接走')
    assert result.coverage.topic_id != 'general_rental'


def test_actual_injured_person_still_receives_medical_guidance():
    message='猫抓坏了沙发，也把店员抓伤了，店员在医院缝针'
    result=ScenarioRouter(make_registry(),min_confidence=.65).route(ExtractionResult(
        candidate_topic_id='personal_injury',confidence=.95,provider='qwen',model='captured'),message=message)
    assert result.coverage.topic_id == 'personal_injury'


def test_reported_denial_of_consent_is_not_an_assertion_of_consent():
    packet=source().model_copy(update={'letter_draft':'您好，我没有授权朋友替我答应赔偿，请核对情况。',
        'current_message':'我没授权他替我答应赔钱啊'})
    result=validated(packet,
        direct_reply='你本人并未授权朋友代为承诺赔偿，该微信记录不能直接作为你同意赔偿的凭证。',
        letter_body='您好，我本人从未授权我的朋友替我答应赔偿事宜，请核对情况。')
    assert '从未授权' in result.letter_body


def test_actual_field_value_envelope_is_only_a_unique_mapping():
    assert _load_json_object('[{"field":"actions","value":[]},{"field":"direct_reply","value":"核对照片"}]') == {'actions':[], 'direct_reply':'核对照片'}
    with pytest.raises(ProviderOutputError):
        _load_json_object('[{"field":"actions","value":[]},{"field":"actions","value":["覆写"]}]')


def test_numbered_lines_are_not_new_case_amounts_or_dates():
    assert _numeric_values('1. 核对协议\n2. 核对伤情\n3. 保留记录\n4. 沟通交接') == set()
    assert _numeric_values('1.5元；9999.00.；2099.12.31') == _numeric_values('1.5元 9999.00 2099年12月31日')


def test_cannot_automatically_represent_is_not_user_assent():
    assert validated(source(),direct_reply='朋友的单方承诺不能当然代表你同意赔偿。')


@pytest.mark.parametrize('text', ['赔偿金额：(300)','赔偿金额：(300)人民币','赔偿金额：300.人民币'])
def test_parentheses_and_colons_do_not_hide_new_money(text):
    from decimal import Decimal
    assert Decimal(300) in _numeric_values(text)


@pytest.mark.parametrize('connector', ['但','而是','却意味着'])
def test_a_denial_does_not_qualify_a_later_unconditional_liability(connector):
    from app.agent.grounding import build_local_answer, merge_grounded_answer
    value = source()
    claim = f'朋友的承诺不代表你同意赔偿{connector}你必须承担赔偿责任。'
    result = merge_grounded_answer(value, build_local_answer(value), validated(value, direct_reply=claim))
    assert claim not in result.direct_reply
    assert '你必须承担赔偿责任' not in result.direct_reply


def test_a_counterparty_demand_is_not_an_assertion_that_the_user_accepted():
    assert validated(source(),direct_reply='对方无权以扣留物品来强制你接受其提出的赔偿金额，建议先核对证据。')


def test_formal_case_context_survives_a_property_damage_followup():
    result=ScenarioRouter(make_registry(),min_confidence=.65).route(ExtractionResult(
        candidate_topic_id='deposit_deduction',confidence=.95,provider='qwen',model='captured'),
        message='他说沙发被抓坏了',contextual_formal_topic_id='deposit_deduction',previous_topic_id='deposit_deduction')
    assert result.coverage.topic_id == 'deposit_deduction'


def test_natural_paraphrases_keep_current_photo_and_authorization_context():
    packet=source().model_copy(update={'current_message':'我还没答应赔钱，先让他发照片吧',
        'current_goal':'我还没答应赔钱，先让他发照片吧','case_summary':'我还没答应赔钱，先让他发照片吧','topic_label':'你描述的这件事'})
    assert validated(packet,direct_reply='已明确您的诉求：暂缓支付3000元，并要求对方先提供沙发受损的实物证据。')
