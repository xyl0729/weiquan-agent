from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.agent.grounding import GroundedAnswerComposition, build_local_answer, merge_grounded_answer
from app.agent.models import CoverageResult
from app.agent.pipeline import ConsultationPipeline
from app.db.models import TurnRecord
from tests.test_grounding import packet


def history(message, topic='service_contract'):
    return TurnRecord(id=str(uuid4()), owner_id=str(uuid4()), session_id=str(uuid4()),
        user_message=message, facts={}, created_at=datetime.now(UTC),
        response={'coverage': {'mode': 'unverified_guidance', 'topic_id': topic}})


def pipeline():
    value = object.__new__(ConsultationPipeline)
    value.settings = SimpleNamespace(law_library_db_path=None)
    return value


def grounding(message, *, turns=(), facts=None, intent='question'):
    return pipeline()._build_grounding_packet(message=message,
        coverage=CoverageResult(mode='unverified_guidance', topic_id='service_contract',
                                topic_label='服务合同', notice='一般说明'),
        facts=facts or {}, turns=turns, turn_intent=intent,
        actions=['要求对方保留尚存零件，避免继续处置影响取证。'],
        evidence=['保留沟通记录。'], limitations=[])


@pytest.mark.parametrize('mode', ['formal', 'unverified_guidance'])
def test_no_scene_can_invent_the_users_payment_consent(mode):
    source = packet(current_message='房东要我赔300元，我没有同意。',
        case_summary='房东索赔300元，用户未同意。', coverage_mode=mode,
        topic_id='deposit_deduction', letter_draft='请房东说明索赔依据。', letter_recipient='房东')
    draft = build_local_answer(source)
    composition = GroundedAnswerComposition(**{**draft.model_dump(),
        'direct_reply': '先核对房东提出的索赔依据。',
        'letter_body': '我同意承担赔偿责任并支付300元。'}, provider='fake', model='offline-audit')
    assert merge_grounded_answer(source, draft, composition).letter_body is None


def test_long_stated_goal_keeps_full_message_without_internal_length_error():
    message = '我希望取回手机，' + '这是相关经过和诉求。' * 65
    result = grounding(message, intent='stated_goal')
    assert result.current_message == message
    assert result.current_goal and len(result.current_goal) <= 500


def test_current_request_overrides_old_goal_after_correction():
    result = grounding('不修了，直接退钱。', turns=[history('我希望把相机修好。')],
                       facts={'request': '退还维修费'}, intent='correction')
    assert result.current_goal == '退还维修费'


def test_current_stated_goal_wins_when_extraction_omits_new_request():
    result = grounding('我希望退钱，不要维修了。', facts={'request': '继续维修'}, intent='stated_goal')
    assert '退钱' in result.current_goal and result.current_goal != '继续维修'


def test_explicit_goal_withdrawal_replaces_old_goal_even_without_a_new_positive_request():
    message = '我不要求退款了，先核对维修记录。'
    result = grounding(message, facts={'request': '要求退款'})
    assert '不要求退款' in result.current_goal
    current = pipeline()._guidance_facts({'request': '要求退款'}, message=message)
    assert '不要求退款' in current['request']


@pytest.mark.parametrize('message', ['如果我不要求退款了，会怎样？', '店家要求我不要求退款。',
                                   '我不确定还要不要要求退款。'])
def test_hypothetical_or_other_party_request_does_not_withdraw_the_users_goal(message):
    current = pipeline()._guidance_facts({'request': '要求退款'}, message=message)
    assert current['request'] == '要求退款'


@pytest.mark.parametrize('mode', ['formal', 'unverified_guidance'])
@pytest.mark.parametrize('retraction', ['我改主意了，我不同意支付300元。', '我改主意了，不同意支付300元。'])
def test_current_retraction_invalidates_historical_consent(mode, retraction):
    source = packet(case_summary='我同意支付300元。',
        current_message=retraction, coverage_mode=mode,
        topic_id='deposit_deduction', letter_draft='请说明费用依据。', letter_recipient='房东')
    draft = build_local_answer(source)
    composition = GroundedAnswerComposition(**{**draft.model_dump(),
        'direct_reply': '请先核对费用依据。', 'letter_body': '我同意支付300元。'},
        provider='fake', model='offline-audit')
    assert merge_grounded_answer(source, draft, composition).letter_body is None


@pytest.mark.parametrize('source, accepted', [
    ('我同意支付300元。我不同意支付300元。我后来决定支付300元。', True),
    ('我同意支付300元。如果我不同意支付300元，会怎么样？', True),
    ('我同意支付300元。对方不同意支付300元。', True),
])
def test_consent_retraction_keeps_chronology_and_speaker_scope(source, accepted):
    from app.agent.fact_assertions import explicit_commitment_actions
    assert ('payment' in explicit_commitment_actions(source)) is accepted


@pytest.mark.parametrize('message', [
    '维修费已付清，但相机还没修好，请保留剩余零件。',
    '第一笔押金已经退了，第二笔押金还没退。',
    '合同已完成签署，但店家尚未开始维修。',
])
def test_partial_completion_keeps_unresolved_actions(message):
    assert '要求对方保留尚存零件，避免继续处置影响取证。' in grounding(message).allowed_actions


def test_new_case_prompt_is_excluded_from_extraction_context():
    old = history('相机维修费已付清，我没同意丢弃旧件。')
    other = history('另外一件事，手机维修费未付，我同意丢弃旧件。').model_copy(
        update={'response': {'turn_kind': 'new_case', 'coverage': {
            'mode': 'unverified_guidance', 'topic_id': 'service_contract'}}})
    context = ConsultationPipeline._conversation_context(turns=[old, other],
        previous_topic={'topic_id': 'service_contract'}, message='继续刚才相机的事。', existing_facts={})
    assert [item['user_message'] for item in context['recent_conversation']] == [old.user_message]


def test_recovered_object_removes_only_its_own_search_action():
    result = pipeline()._build_grounding_packet(message='原带找到了，但U盘还没拿到。',
        coverage=CoverageResult(mode='unverified_guidance', topic_id='service_contract',
                                topic_label='服务合同', notice='一般说明'),
        facts={}, turns=[], actions=['请继续查找原带。', '要求交付U盘。'],
        evidence=['保留沟通记录。'], limitations=[])
    assert result.allowed_actions == ['要求交付U盘。']


def test_recovered_object_without_other_actions_still_has_a_valid_next_step():
    result = pipeline()._build_grounding_packet(message='原带找到了。',
        coverage=CoverageResult(mode='unverified_guidance', topic_id='service_contract',
                                topic_label='服务合同', notice='一般说明'),
        facts={}, turns=[], actions=['请继续查找原带。'],
        evidence=['保留沟通记录。'], limitations=[])
    assert result.allowed_actions and all('继续查找原带' not in action for action in result.allowed_actions)


def test_omitted_new_goal_updates_persisted_request_end_to_end(tmp_path):
    from app.agent.models import ExtractionResult
    from app.providers.fake import FakeProvider
    from tests.test_pipeline import make_pipeline, run
    provider = FakeProvider(responses=[
        ExtractionResult(candidate_topic_id='service_contract', confidence=.99,
            facts={'request': '继续维修'}, provider='fake', model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='service_contract', confidence=.99,
            facts={}, provider='fake', model='fake-deterministic-v1'),
    ])
    p, store = make_pipeline(tmp_path, provider=provider)
    first = run(p.consult(message='相机没修好，我希望继续维修。'))
    run(p.consult(session_id=first.session_id, message='我希望退钱，不要维修了。'))
    assert '退钱' in provider.composition_packet_calls[-1].confirmed_facts['request']
    assert '退钱' in store.get_session(first.session_id).facts['request']


@pytest.mark.parametrize('message', [
    '钱没有退。如果已经退了，还需要保留这些证据吗？',
    '不是全退了，只退了部分，剩余费用还没有核对。',
    '我不确定是否已经退了钱。',
])
def test_hypothetical_or_denied_resolution_does_not_remove_current_steps(message):
    assert '要求对方保留尚存零件，避免继续处置影响取证。' in grounding(message).allowed_actions


def test_named_saved_draft_is_retrieved_even_when_it_is_not_in_latest_three():
    p, turn = pipeline(), history('材料已核对')
    versions = [dict(id=str(uuid4()), source_turn_id=turn.id, title=title, body='已保存正文')
                for title in ['退款申请', '材料报告', '协商稿', '事实说明']]
    p.store = SimpleNamespace(get_case_workbench=lambda *args, **kwargs: {'versions': versions})
    found = p._saved_case_drafts('请根据已保存的退款申请改短', [turn])
    assert [item.title for item in found] == ['退款申请']


def test_explicit_same_case_topic_change_retains_denial_in_context():
    turn = history('我没答应删评价，维修费已经付清。')
    retained = ConsultationPipeline._topic_turns([turn], 'privacy_reputation',
        message='还是同一件事，现在对方要我删评价。')
    assert retained == [turn]


def test_same_case_topic_bridge_survives_the_next_short_followup():
    old = history('我没答应删评价，维修费已经付清。')
    bridge = history('还是同一件事，现在对方要我删评价。', 'privacy_reputation').model_copy(
        update={'session_id': old.session_id, 'owner_id': old.owner_id})
    assert ConsultationPipeline._topic_turns([old, bridge], 'privacy_reputation') == [old, bridge]


def test_unrelated_topic_change_keeps_original_isolation():
    old = history('维修费已经付清。')
    assert ConsultationPipeline._topic_turns([old], 'privacy_reputation') == []


def test_same_case_bridge_keeps_historical_material_scope():
    p, old = pipeline(), history('维修费已经付清，附件是付款记录。')
    p.evidence_context = SimpleNamespace(build_history=lambda turns, **kwargs: (tuple(turns), False))
    run = SimpleNamespace(persist=True, session=SimpleNamespace(owner_id=old.owner_id, id=old.session_id),
                          turns=[old])
    retained, _ = p._historical_materials(run, 'privacy_reputation',
        message='还是同一件事，现在对方公开我的个人信息。')
    assert retained == (old,)


@pytest.mark.parametrize('message', ['不是同一件事，现在问隐私问题。', '如果还是同一件事，会怎样？',
                                   '另外一件事，同一件事只是举例。'])
def test_denied_or_hypothetical_same_case_does_not_bridge(message):
    old = history('维修费已经付清。')
    assert ConsultationPipeline._topic_turns([old], 'privacy_reputation', message=message) == []


def test_same_case_topic_transition_and_followup_keep_user_denial_end_to_end(tmp_path):
    from app.agent.models import ExtractionResult
    from app.providers.fake import FakeProvider
    from tests.test_pipeline import make_pipeline, run
    provider = FakeProvider(responses=[ExtractionResult(candidate_topic_id=topic, confidence=.99,
        facts=facts, provider='fake', model='fake-deterministic-v1') for topic, facts in [
            ('service_contract', {'harm': '店家要签无异议，用户未同意', 'request': '取回U盘'}),
            ('privacy_reputation', {'harm': '店家把手机号发给他人', 'request': '删除手机号'}),
            ('privacy_reputation', {}),
        ]])
    p, store = make_pipeline(tmp_path, provider=provider)
    first = run(p.consult(message='店家让我签无异议才给U盘，我没同意，我想取回U盘。'))
    second = run(p.consult(session_id=first.session_id,
        message='还是同一件事，店家现在公开我的个人信息，我要求删除手机号。'))
    assert second.coverage.topic_id == 'privacy_reputation'
    assert '我没同意' in provider.composition_packet_calls[-1].case_summary
    run(p.consult(session_id=first.session_id, message='帮我写两句微信。'))
    assert '我没同意' in provider.composition_packet_calls[-1].case_summary
