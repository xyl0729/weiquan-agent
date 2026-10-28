from app.agent.guidance import GuidanceBuilder
from app.agent.models import CoverageResult, ExtractionResult
from app.agent.fact_summary import summarize_case_facts
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run
import pytest
from app.agent.errors import ProviderOutputError
from app.agent.grounding import build_local_answer
from tests.test_grounding import packet
from tests.test_consultation_composition_compat import validated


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
        with pytest.raises(ProviderOutputError):
            validated(value, letter_body=text)


def test_disposal_report_is_not_an_automatic_breach_finding_in_answer_or_fallback():
    value = packet(coverage_mode='unverified_guidance', topic_id='service_contract',
                   current_message='相机没修好，他说旧零件扔了', case_summary='相机送修，维修方称丢弃旧零件',
                   current_goal='优先修好相机', direct_answer_draft='相机的旧零件被丢弃，这属于违约行为。')
    with pytest.raises(ProviderOutputError):
        validated(value, direct_reply='相机的旧零件被丢弃，这属于违约行为。')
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
