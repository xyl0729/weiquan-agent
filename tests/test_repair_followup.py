from app.agent.guidance import GuidanceBuilder
from app.agent.models import CoverageResult, ExtractionResult
from app.agent.fact_summary import summarize_case_facts
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run
import pytest
from app.agent.errors import ProviderOutputError
from app.agent.grounding import build_local_answer, merge_grounded_answer
from tests.test_grounding import packet
from tests.test_consultation_composition_compat import validated


@pytest.mark.parametrize('goal', ['先把窗帘拿回来', '取回修好的手表'])
def test_collection_message_requests_actual_arrangements_without_claiming_free_release(goal):
    result = GuidanceBuilder().build(
        CoverageResult(mode='unverified_guidance', topic_id='service_contract',
                       topic_label='服务合同', notice='一般指导'),
        facts={'request': goal}, message='我想' + goal)
    body = result.communication_guide.message
    assert goal in body
    assert '什么时候' in body and '在哪里' in body
    assert '条件' in body
    assert '怎么处理' not in body
    assert '不用付' not in body and '同意付款' not in body


@pytest.mark.parametrize('goal,harm', [
    ('先把做好的窗帘拿回来', '窗帘做短，剩余布料被扔，未付尾款不交付'),
    ('先找回两张原照片', '相馆少还原照片，要求先签无争议声明'),
])
def test_service_guidance_centres_actions_and_message_on_stated_goal(goal, harm):
    result = GuidanceBuilder().build(
        CoverageResult(mode='unverified_guidance', topic_id='service_contract',
                       topic_label='服务合同', notice='一般指导'),
        facts={'request': goal, 'harm': harm}, message=harm + '，我想' + goal)
    assert goal in result.actions[0]
    assert goal in result.communication_guide.objective
    assert '对方' not in result.communication_guide.message
    assert '目前能够确认的信息是' not in result.communication_guide.message
    assert '不代表已经结清' not in result.communication_guide.message
    assert '平台客服' not in result.communication_guide.recipient
    assert '微信' in result.communication_guide.channels[0]
    assert '费用' in '；'.join(result.actions)
    assert not any(text in result.communication_guide.message
                   for text in ('我没有同意', '我同意付款', '必须先交给我'))


def test_service_letter_does_not_copy_third_person_case_summary_into_message():
    result = GuidanceBuilder().build(
        CoverageResult(mode='unverified_guidance', topic_id='service_contract',
                       topic_label='服务合同', notice='一般指导'),
        facts={'request': '先拿回窗帘',
               'harm': '对方说不付尾款就不给拿', 'counterparty': '承揽做窗帘的人'},
        message='他不让我拿窗帘，我想先拿回来')
    assert '对方说' not in result.communication_guide.message
    assert '承揽做窗帘的人' not in result.communication_guide.message
    assert '先拿回窗帘' in result.communication_guide.message


def test_ordinary_repair_does_not_imply_reported_disposal_of_parts():
    result = GuidanceBuilder().build(
        CoverageResult(mode='unverified_guidance', topic_id='service_contract', topic_label='服务合同', notice='一般指导'),
        facts={'harm': '相机未修好，维修方不回应'}, message='相机送修没修好，维修方不回应')
    assert not any('对已称丢弃' in action for action in result.actions)
    assert any('如涉及' in action and '零件' in action for action in result.actions)


def test_repair_guidance_addresses_parts_and_does_not_repeat_answered_goal():
    result = GuidanceBuilder().build(
        CoverageResult(mode='unverified_guidance', topic_id='service_contract', topic_label='服务合同', notice='一般指导'),
        facts={'harm': '相机没修好，旧零件被扔', 'request': '优先完成维修'},
        message='维修费2000，有证据证明他扔掉了旧零件',
    )
    assert any('零件' in item for item in result.actions)
    assert '平台正式客服工单' not in result.communication_guide.channels
    assert result.next_question
    assert '优先完成服务、重新处理，还是核对退款' not in result.next_question


def test_repair_followup_keeps_a_usable_letter_and_current_facts(tmp_path):
    provider = FakeProvider(responses=[
        ExtractionResult(candidate_topic_id='service_contract', facts={'harm': '相机没修好，旧零件被扔', 'counterparty': '维修方'}, provider='fake', model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='service_contract', turn_intent='stated_goal', facts={'request': '优先完成维修', 'amount': 2000, 'evidence_status': '有书面协议和丢弃零件的聊天记录'}, bounded_answer='可以先要求维修方书面说明能否修好和零件去向，核对维修约定后再确定后续处理。', provider='fake', model='fake-deterministic-v1'),
    ])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='我把相机送去修，没修好，他还说旧零件扔了'))
    followup = run(pipeline.consult(session_id=first.session_id, message='我希望优先完成维修，维修费2000，有书面协议和丢弃零件的聊天记录'))
    assert not followup.degraded
    assert followup.guidance is not None
    assert followup.guidance.communication_guide.message
    assert provider.composition_packet_calls[-1].letter_draft
    rows = {row['key']: row['value'] for row in followup.case_facts}
    assert rows['amount'] == '2000'
    assert rows['request'] == '优先完成维修'
    assert store.require_session(first.session_id).facts['amount'] == 2000


def test_generic_fact_summary_is_bounded_and_does_not_assume_currency():
    rows = summarize_case_facts(None, None, {'request': '拿回相机', 'amount': '三千二', 'harm': '相机没修好', 'private_identity': 'secret', 'evidence_status': ['not a scalar']})
    assert {row['key']: row['value'] for row in rows} == {'request': '拿回相机', 'amount': '三千二', 'harm': '相机没修好'}


def test_letter_numbered_lines_are_allowed_but_inline_numbers_remain_checked():
    value = packet(letter_recipient='商家', letter_draft='请核对订单和发货记录。')
    assert validated(value, letter_body='请说明：\n1. 订单目前的情况\n2. 发货记录是否完整。')
    for text in ('另需支付：1. 人民币。', '金额：5. 欧元', '期限：5. 分钟'):
        # 含依据包外数字的正文被丢弃，保留模板正文。
        draft = build_local_answer(value)
        assert merge_grounded_answer(value, draft, validated(value, letter_body=text)).letter_body is None


def test_disposal_report_is_not_an_automatic_breach_finding_in_answer_or_fallback():
    value = packet(coverage_mode='unverified_guidance', topic_id='service_contract',
                   current_message='相机没修好，他说旧零件扔了', case_summary='相机送修，维修方称丢弃旧零件',
                   current_goal='优先修好相机', direct_answer_draft='相机的旧零件被丢弃，这属于违约行为。')
    draft = build_local_answer(value)
    merged = merge_grounded_answer(value, draft, validated(value, direct_reply='相机的旧零件被丢弃，这属于违约行为。'))
    assert '这属于违约' not in merged.direct_reply
    assert '这属于违约' not in build_local_answer(value).direct_reply
    assert validated(value, direct_reply='相机的旧零件被丢弃，但不能认定这属于违约，还需核对授权与约定。')
    assert validated(value, direct_reply='相机的旧零件被丢弃，现有信息不能直接认定这属于违约。')
    assert validated(value, direct_reply='相机的旧零件被丢弃，尚无法认定这属于违约。')


@pytest.mark.parametrize('stage,text', [(6, '通过上一级或主管渠道升级反映'), (7, '现有处理渠道已经走完，寻求专业协助')])
def test_rich_guidance_followup_preserves_stage_and_exhaustion(stage, text):
    from types import SimpleNamespace
    from app.agent.progression import derive_unverified_stage
    coverage = {'mode': 'unverified_guidance', 'topic_id': 'service_contract'}
    turns = [SimpleNamespace(response={'turn_kind': 'unverified_guidance', 'coverage': coverage, 'guidance': {'actions': ['先核对情况']}}),
             SimpleNamespace(response={'turn_kind': 'unverified_guidance', 'coverage': coverage, 'guidance': {'direct_answer': text, 'actions': [text]}})]
    assert derive_unverified_stage(turns, topic_id='service_contract') == stage


def test_conditional_escalation_in_letter_does_not_exhaust_guidance_stages():
    from types import SimpleNamespace
    from app.agent.progression import derive_unverified_stage
    coverage = CoverageResult(mode='unverified_guidance', topic_id='traffic_accident', topic_label='交通事故', notice='一般指导')
    guidance = GuidanceBuilder().build(coverage, facts={}, message='交通事故对方不配合处理')
    response = {'turn_kind': 'unverified_guidance', 'coverage': coverage.model_dump(), 'guidance': guidance.model_dump()}
    assert derive_unverified_stage([SimpleNamespace(response=response), SimpleNamespace(response=response)], topic_id='traffic_accident') == 1


def test_unknown_repair_followup_uses_reported_consent_clause(tmp_path):
    provider = FakeProvider(responses=[
        ExtractionResult(candidate_topic_id='unknown', facts={'counterparty': '维修方'}, provider='fake', model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='unknown', turn_intent='new_fact', facts={'evidence_status': '用户自述双方有书面协议，约定需要用户同意才能废弃旧零件'}, provider='fake', model='fake-deterministic-v1'),
    ])
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='我把相机送去修，没修好，他还说旧零件扔了'))
    second = run(pipeline.consult(session_id=first.session_id, message='双方有书面协议，协议中有约定需要我同意才能废弃'))
    assert second.guidance is not None
    assert second.guidance.actions != first.guidance.actions
    assert any('授权记录' in action for action in second.guidance.actions)
    assert '同意' in (second.guidance.next_question or '')
    assert '维修' in second.guidance.communication_guide.recipient
    assert not any('紧急风险' in action for action in second.guidance.actions)


def test_repair_followup_explicit_no_consent_advances_question():
    coverage = CoverageResult(mode='unverified_guidance', topic_id='unknown', topic_label='维修争议', notice='一般指导')
    result = GuidanceBuilder().build(coverage,
        facts={'harm': '相机没修好，旧零件被扔', 'evidence_status': '书面协议约定需要我同意才能废弃'},
        message='我没同意过，他说已经扔了找不回来了',
        case_context='我把相机送去修，没修好，他还说旧零件扔了')
    assert '未经我同意' in result.actions[0]
    assert '能否找回' not in result.actions[0]
    assert '有没有同意' not in (result.next_question or '')
    assert not any('构成违约' in action for action in result.actions)


def test_rental_repair_does_not_use_shop_parts_profile():
    coverage = CoverageResult(mode='unverified_guidance', topic_id='general_rental', topic_label='租房', notice='一般指导')
    result = GuidanceBuilder().build(coverage, facts={}, message='房东维修热水器，说旧零件扔了')
    assert '门店' not in result.communication_guide.recipient


def test_short_followup_remembers_previously_denied_disposal_consent():
    coverage = CoverageResult(mode='unverified_guidance', topic_id='unknown', topic_label='维修争议', notice='一般指导')
    result = GuidanceBuilder().build(coverage, facts={}, message='那我该怎么跟他说',
        case_context='我把相机送去修，没修好\n双方有书面协议，协议中有约定需要我同意才能废弃\n我没同意过，他说已经扔了找不回来了')
    assert '未经我同意' in result.actions[0]
    assert '有没有同意' not in (result.next_question or '')


def test_hypothetical_no_consent_is_not_recorded_as_an_objection():
    coverage = CoverageResult(mode='unverified_guidance', topic_id='unknown', topic_label='维修争议', notice='一般指导')
    result = GuidanceBuilder().build(coverage, facts={}, message='如果我没同意呢',
        case_context='我把相机送去修\n协议约定需要我同意才能废弃零件')
    assert not any('你所述“未经我同意”' in action for action in result.actions)


def test_provider_failure_keeps_disposal_objection_from_previous_turns(tmp_path):
    from app.agent.errors import ProviderError
    provider = FakeProvider(responses=[
        ExtractionResult(candidate_topic_id='unknown', facts={'counterparty': '维修方'}, provider='fake', model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='unknown', turn_intent='new_fact', facts={'evidence_status': '书面协议约定需要我同意才能废弃零件'}, provider='fake', model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='unknown', turn_intent='new_fact', facts={}, provider='fake', model='fake-deterministic-v1'),
    ])
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='我把相机送去修，没修好，他还说旧零件扔了'))
    run(pipeline.consult(session_id=first.session_id, message='协议约定需要我同意才能废弃零件'))
    run(pipeline.consult(session_id=first.session_id, message='我没同意过，他说已经扔了找不回来了'))
    provider._error = ProviderError('provider_network')
    fourth = run(pipeline.consult(session_id=first.session_id, message='那我该怎么跟他说'))
    assert fourth.degraded
    assert '未经我同意' in fourth.guidance.actions[0]


@pytest.mark.parametrize('message', ['我没同意他涨价，但是我同意他扔掉旧零件了', '我后来同意他扔掉旧零件了'])
def test_disposal_consent_correction_is_not_treated_as_denial(message):
    coverage = CoverageResult(mode='unverified_guidance', topic_id='unknown', topic_label='维修争议', notice='一般指导')
    result = GuidanceBuilder().build(coverage, facts={}, message=message,
        case_context='我把相机送去修\n协议约定需要我同意才能废弃零件\n我没同意过')
    assert not any('你所述“未经我同意”' in action for action in result.actions)
    assert '有没有同意' not in (result.next_question or '')


def test_denial_of_price_change_does_not_assert_denial_of_disposal():
    coverage = CoverageResult(mode='unverified_guidance', topic_id='unknown', topic_label='维修争议', notice='一般指导')
    result = GuidanceBuilder().build(coverage, facts={}, message='我没同意他涨价',
        case_context='我把相机送去修\n协议约定需要我同意才能废弃零件')
    assert not any('你所述“未经我同意”' in action for action in result.actions)


def test_retracted_agreement_clause_is_not_presented_as_existing():
    coverage = CoverageResult(mode='unverified_guidance', topic_id='unknown', topic_label='维修争议', notice='一般指导')
    result = GuidanceBuilder().build(coverage, facts={}, message='我刚才说错了，协议没有约定需要我同意才能废弃零件',
        case_context='我把相机送去修\n协议约定需要我同意才能废弃零件')
    assert not any('你所述需要同意才能废弃零件的协议' in action for action in result.actions)


def test_uncertain_consent_correction_does_not_keep_old_definite_denial():
    coverage = CoverageResult(mode='unverified_guidance', topic_id='unknown', topic_label='维修争议', notice='一般指导')
    result = GuidanceBuilder().build(coverage, facts={}, message='我不确定当时有没有同意扔零件了',
        case_context='我把相机送去修\n协议约定需要我同意才能废弃零件\n我没同意过')
    assert not any('你所述“未经我同意”' in action for action in result.actions)


@pytest.mark.parametrize('message', ['我没同意他扔掉维修报价单', '未经我同意就扔掉了维修报价单'])
def test_disposal_of_other_object_is_not_parts_objection(message):
    coverage = CoverageResult(mode='unverified_guidance', topic_id='unknown', topic_label='维修争议', notice='一般指导')
    result = GuidanceBuilder().build(coverage, facts={}, message=message,
        case_context='我把相机送去修\n协议约定需要我同意才能废弃零件')
    assert not any('你所述“未经我同意”' in action for action in result.actions)


@pytest.mark.parametrize('message', ['我同意他扔零件的话，他是不是就不用赔了', '我同意修好以后再扔，不是说现在能扔'])
def test_conditional_consent_does_not_replace_actual_denial(message):
    coverage = CoverageResult(mode='unverified_guidance', topic_id='unknown', topic_label='维修争议', notice='一般指导')
    result = GuidanceBuilder().build(coverage, facts={}, message=message,
        case_context='我把相机送去修\n协议约定需要我同意才能废弃零件\n我没同意过')
    assert '未经我同意' in result.actions[0]


@pytest.mark.parametrize('message', ['我刚才说错了，协议没写这个', '协议是不是约定需要我同意才能废弃零件，我还没看清'])
def test_unconfirmed_or_retracted_clause_is_not_asserted(message):
    coverage = CoverageResult(mode='unverified_guidance', topic_id='unknown', topic_label='维修争议', notice='一般指导')
    result = GuidanceBuilder().build(coverage, facts={}, message=message,
        case_context='我把相机送去修' + ('\n协议约定需要我同意才能废弃零件' if '说错' in message else ''))
    assert not any('你所述需要同意才能废弃零件的协议' in action for action in result.actions)
