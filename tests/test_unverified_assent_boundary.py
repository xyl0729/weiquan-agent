import pytest
from app.agent.grounding import build_local_answer, merge_grounded_answer
from tests.test_grounding import packet
from tests.test_consultation_composition_compat import validated


def merged(value, **updates):
    return merge_grounded_answer(value, build_local_answer(value), validated(value, **updates))


@pytest.mark.parametrize('claim', ['到账前你不会签离职确认单。', '到账前我不会签离职确认单。'])
def test_current_status_does_not_authorize_a_future_refusal_in_consultation(claim):
    from app.agent.grounding import _unverified_prose_overreach
    value = source().model_copy(update={'current_message':'我还没有签离职确认单，工资到账尚未核实。',
        'case_summary':'', 'review_sources':[]})
    assert _unverified_prose_overreach(claim, value)
    explicit = value.model_copy(update={'current_message':'到账前我不会签离职确认单。'})
    assert not _unverified_prose_overreach(claim, explicit)
    assert not _unverified_prose_overreach('我还没有签离职确认单，到账尚未核实。', value)


def test_legal_consequence_explanation_is_not_a_future_user_decision():
    from app.agent.grounding import GroundedAnswerDraft, _unverified_prose_overreach
    from app.providers.content_review import build_review_packet
    value = source().model_copy(update={'current_message': '拨打12348是否会影响以后起诉？',
        'case_summary': '', 'confirmed_facts': {}, 'review_sources': [], 'verified_statutes': []})
    text = '你不会因咨询12348就自动失去起诉权。'
    assert not _unverified_prose_overreach(text, value)
    candidate = GroundedAnswerDraft(direct_reply=text, actions=['保留咨询记录。'], evidence=['保留原始材料。'])
    assert build_review_packet('consultation', value, candidate)


@pytest.mark.parametrize('original,claim', [
    ('事项尚待核对。', '我不会到人事处签字。'),
    ('在未拿到结算明细的情况下，我不会签字。', '我不会签字。'),
    ('工资未到账的话，我不会签字。', '我不会签字。'),
])
def test_future_refusal_keeps_action_word_order_and_original_conditions(original, claim):
    from app.agent.grounding import GroundedAnswerDraft, _unverified_prose_overreach
    from app.providers.content_review import build_review_packet, ContentReviewRequired
    value = source().model_copy(update={'current_message': original, 'case_summary': '',
        'confirmed_facts': {}, 'review_sources': [], 'verified_statutes': []})
    assert _unverified_prose_overreach(claim, value)
    candidate = GroundedAnswerDraft(direct_reply=claim, actions=['索要结算记录。'], evidence=['保留沟通记录。'])
    with pytest.raises(ContentReviewRequired):
        build_review_packet('consultation', value, candidate)


@pytest.mark.parametrize('claim', ['我并未就此作出过授权，维修方仍丢弃了零件。',
    '对方未征得同意即丢弃旧零件。', '你没有同意丢弃旧零件，可以向店家提出异议。'])
def test_contractual_consent_requirement_does_not_prove_actual_denial(claim):
    from app.agent.fact_assertions import filter_asserted_facts
    user = '修相机的把旧零件扔了；协议写了得我同意才能扔'
    value = source().model_copy(update={'current_message': user, 'case_summary': user,
        'confirmed_facts': {}, 'letter_recipient': '维修店', 'letter_draft': '请维修店说明零件处置记录。'})
    assert filter_asserted_facts(user, {'harm': claim}) == {}
    assert claim not in merged(value, direct_reply=claim).direct_reply
    assert merged(value, letter_body=claim).letter_body is None
    assert claim not in build_local_answer(value.model_copy(update={'direct_answer_draft': claim})).direct_reply


@pytest.mark.parametrize('claim', ['尚未确认你是否同意丢弃旧零件，应先核对沟通记录。',
    '如果你没有同意丢弃零件，可以先要求维修方说明处置记录。'])
def test_disposal_denial_can_be_explained_conditionally(claim):
    value = source().model_copy(update={'current_message': '协议写了得我同意才能扔',
        'case_summary': '修相机的把旧零件扔了', 'confirmed_facts': {}})
    assert validated(value, direct_reply=claim)


def test_actual_disposal_denial_is_preserved_when_user_asserts_it():
    from app.agent.fact_assertions import filter_asserted_facts
    user = '我没有同意这次丢弃零件'
    claim = '维修方未经我同意丢弃零件。'
    assert filter_asserted_facts(user, {'harm': claim}) == {'harm': claim}
    value = source().model_copy(update={'current_message': user, 'case_summary': '修相机的把旧零件扔了',
        'confirmed_facts': {}})
    assert validated(value, direct_reply=claim)


@pytest.mark.parametrize('user', ['协议需要我同意，但我没有同意这次丢弃零件',
    '我不同意扔零件，他还是扔了'])
def test_actual_denial_after_protocol_or_explicit_objection_is_not_discarded(user):
    from app.agent.fact_assertions import filter_asserted_facts
    facts = {'harm': '维修方未经我同意丢弃零件'}
    assert filter_asserted_facts(user, facts) == facts


@pytest.mark.parametrize('user', ['协议说未经我同意不得扔零件',
    '如果我没有同意丢弃零件该怎么办', '我不确定是否同意丢弃零件'])
def test_permission_clause_or_uncertainty_is_not_actual_denial(user):
    from app.agent.fact_assertions import filter_asserted_facts
    assert filter_asserted_facts(user, {'harm': '维修方未经我同意丢弃零件'}) == {}
    value = source().model_copy(update={'current_message': user, 'case_summary': '维修方丢弃零件',
        'confirmed_facts': {}})
    assert '维修方未经我同意丢弃零件' not in merged(value, direct_reply='维修方未经我同意丢弃零件').direct_reply


@pytest.mark.parametrize('user', ['我没有同意退款，协议写了得我同意才能扔零件',
    '我没有同意退款且他把零件扔了',
    '我没有同意给他退款而他把零件扔了',
    '店员说：“我没有同意丢弃零件”，这不是我的话',
    '协议写我没有同意的情况下维修方不得扔零件',
    '我不确定我没同意扔零件'])
def test_denial_of_refund_or_reported_clause_does_not_authorize_disposal_denial(user):
    from app.agent.fact_assertions import filter_asserted_facts
    claim = '维修方未经我同意丢弃零件'
    assert filter_asserted_facts(user, {'harm': claim}) == {}
    value = source().model_copy(update={'current_message': user, 'case_summary': user, 'confirmed_facts': {}})
    assert claim not in merged(value, direct_reply=claim).direct_reply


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
    assert reply not in merged(source(), direct_reply=reply).direct_reply


def test_local_fallback_does_not_recycle_the_same_unsupported_model_claim():
    result=build_local_answer(source(direct_answer_draft='关于沙发的损坏，你需要承担相应的赔偿责任。'))
    assert '你需要承担相应的赔偿责任' not in result.direct_reply


def test_agreeing_to_pay_does_not_authorize_an_ai_claim_of_waiving_rights():
    value=source().model_copy(update={'current_message':'我同意赔偿3000元，但不同意放弃其他权利。'})
    assert '你已同意签署放弃其他权利' not in merged(value, direct_reply='你已同意签署放弃其他权利的说明。').direct_reply


def test_conditional_explanation_is_preserved():
    assert validated(source(),direct_reply='如果证据确认猫抓坏了沙发，你可能需要承担相应责任；目前仍应核对损坏和约定。')
    assert validated(source(),direct_reply='假如证据确认猫抓坏沙发，你需要承担相应赔偿责任。')


def test_a_friend_signing_is_not_proof_of_authority_to_represent_the_user():
    value=source().model_copy(update={'current_message':'协议是朋友签的，钱是我付的，我没有同意赔偿。'})
    assert '朋友是代签协议的代理人' not in merged(value,direct_reply='朋友是代签协议的代理人，你作为付款人和委托人，应先联系店家。').direct_reply
    reply=build_local_answer(value.model_copy(update={
        'direct_answer_draft':'朋友是代签协议的代理人，你作为付款人和委托人，应先联系店家。'}))
    assert '朋友是代签协议的代理人' not in reply.direct_reply


def test_explicit_user_assent_can_be_described_without_claiming_a_judgment():
    value=source().model_copy(update={'current_message':'我同意赔偿3000元后接回猫。'})
    assert validated(value,direct_reply='按你已同意赔偿3000元的安排，先与朋友确认接回猫的交接时间。')
