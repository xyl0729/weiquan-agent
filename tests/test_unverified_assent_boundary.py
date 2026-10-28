import pytest
from app.agent.errors import ProviderOutputError
from app.agent.grounding import build_local_answer
from tests.test_grounding import packet
from tests.test_consultation_composition_compat import validated


def source(**updates):
    return packet(coverage_mode='unverified_guidance',topic_id='service_contract',
        current_message='朋友说猫抓坏沙发，让我赔三千，我还没有同意。',
        case_summary='猫寄养在朋友家，对方要求赔钱，用户尚未认可损坏或金额。',
        current_goal=None,confirmed_facts={'amount':3000},**updates)


@pytest.mark.parametrize('reply',[
    '关于沙发的损坏，你需要承担相应的赔偿责任。',
    '你认可沙发损坏需要承担合理的赔偿责任，可以告诉对方。',
    '关于寄养沙发的争议，你已同意赔偿3000元。',
    '关于沙发损坏，不要争吵，你需要承担相应赔偿责任。',
    '关于沙发损坏，你已同意赔偿3000元，可能明天接回猫。',
    '如果明天方便接猫，你已同意赔偿3000元。',
])
def test_no_unverified_liability_or_assent_is_invented(reply):
    with pytest.raises(ProviderOutputError): validated(source(),direct_reply=reply)


def test_local_fallback_does_not_recycle_the_same_unsupported_model_claim():
    result=build_local_answer(source(direct_answer_draft='关于沙发的损坏，你需要承担相应的赔偿责任。'))
    assert '你需要承担相应的赔偿责任' not in result.direct_reply


def test_agreeing_to_pay_does_not_authorize_an_ai_claim_of_waiving_rights():
    value=source().model_copy(update={'current_message':'我同意赔偿3000元，但不同意放弃其他权利。'})
    with pytest.raises(ProviderOutputError):
        validated(value,direct_reply='你已同意签署放弃其他权利的说明。')


def test_conditional_explanation_is_preserved():
    assert validated(source(),direct_reply='如果证据确认猫抓坏了沙发，你可能需要承担相应责任；目前仍应核对损坏和约定。')
    assert validated(source(),direct_reply='假如证据确认猫抓坏沙发，你需要承担相应赔偿责任。')


def test_a_friend_signing_is_not_proof_of_authority_to_represent_the_user():
    value=source().model_copy(update={'current_message':'协议是朋友签的，钱是我付的，我没有同意赔偿。'})
    with pytest.raises(ProviderOutputError):
        validated(value,direct_reply='朋友是代签协议的代理人，你作为付款人和委托人，应先联系店家。')
    reply=build_local_answer(value.model_copy(update={
        'direct_answer_draft':'朋友是代签协议的代理人，你作为付款人和委托人，应先联系店家。'}))
    assert '朋友是代签协议的代理人' not in reply.direct_reply


def test_explicit_user_assent_can_be_described_without_claiming_a_judgment():
    value=source().model_copy(update={'current_message':'我同意赔偿3000元后接回猫。'})
    assert validated(value,direct_reply='按你已同意赔偿3000元的安排，先与朋友确认接回猫的交接时间。')
