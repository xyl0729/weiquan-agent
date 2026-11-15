from __future__ import annotations

import pytest
import sqlite3

from app.agent.errors import CaseNoProgressError
from app.agent.models import ExtractionResult
from app.agent.progression import classify_turn_intent, requested_unverified_stage
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run


@pytest.mark.parametrize('message', [
    '我没有投诉过', '我还没有联系过维修店', '我没提交过材料',
    '我已经没有投诉了', '我已经不再联系对方',
    '如果我已经投诉过了呢',
])
def test_denied_or_hypothetical_action_does_not_advance(message):
    assert classify_turn_intent(message) != 'completed_action'
    assert requested_unverified_stage(message, 1, turn_intent='completed_action') == 1


def test_user_objection_is_not_a_counterparty_refusal():
    message = '我已经拍照了，但我不同意他扔零件'
    assert classify_turn_intent(message) == 'completed_action'
    assert requested_unverified_stage(message, 1) == 2
    assert requested_unverified_stage('对方明确拒绝处理', 1) == 6


@pytest.mark.parametrize('message', ['我没收到回复', '我没有收到回复'])
def test_not_receiving_reply_is_a_pending_result(message):
    assert classify_turn_intent(message) == 'completed_action'
    assert requested_unverified_stage(message, 3) == 5


def test_already_stated_user_objection_is_not_counterparty_refusal():
    message = '我已经明确不同意对方扔零件'
    assert requested_unverified_stage(message, 1) == 2
    assert requested_unverified_stage('对方已经明确不同意处理', 1) == 6


def test_complaint_submission_is_not_channel_exhaustion():
    assert requested_unverified_stage('我已经向平台投诉，正在等处理', 1) == 4
    assert requested_unverified_stage('我已经向平台投诉并拿到受理编号', 6) == 6


@pytest.mark.parametrize(('message', 'stage'), [
    ('我已经投诉，平台明确拒绝处理', 6),
    ('我已经投诉，平台一直没回复', 5),
    ('对方未回复，我已经投诉', 5),
    ('我已经投诉，但没结果', 4),
])
def test_complaint_keeps_more_specific_processing_status(message, stage):
    assert requested_unverified_stage(message, 1) == stage


def _provider(*followups):
    return FakeProvider(responses=[
        ExtractionResult(candidate_topic_id='unknown', facts={'counterparty': '维修方', 'harm': '相机没修好'}, provider='fake', model='fake-deterministic-v1'),
        *followups,
    ])


def _extraction(intent, **kwargs):
    return ExtractionResult(candidate_topic_id='unknown', turn_intent=intent,
                            provider='fake', model='fake-deterministic-v1', **kwargs)


def test_new_question_remains_answerable_after_complaint(tmp_path):
    provider = _provider(
        _extraction('completed_action'),
        _extraction('question', explicit_question='照片该怎么整理给平台看', bounded_answer='可以按时间整理照片，保留原文件。'),
    )
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='相机送修没修好，维修方不回应'))
    second = run(pipeline.consult(session_id=first.session_id, message='我已经向平台投诉，正在等处理'))
    assert '现有处理渠道已经走完' not in second.guidance.direct_answer
    third = run(pipeline.consult(session_id=first.session_id, message='照片该怎么整理给平台看'))
    assert third.guidance is not None
    assert '照片' in third.guidance.direct_answer


def test_old_terminal_stage_does_not_reject_new_question(tmp_path):
    provider = _provider(
        _extraction('completed_action'),
        _extraction('question', explicit_question='照片怎么整理', bounded_answer='照片按时间排序，保留原文件。'),
        _extraction('continue_case'),
    )
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='相机送修没修好'))
    # An existing persisted terminal answer remains readable, but is not a
    # reason to reject a genuinely new question in the same case.
    second = run(pipeline.consult(session_id=first.session_id, message='我已经联系维修店'))
    turn = store.list_turns(first.session_id)[-1]
    turn.response['guidance']['direct_answer'] = '现有处理渠道已经走完，寻求专业协助。'
    with sqlite3.connect(tmp_path / 'app.db') as conn:
        import json
        conn.execute('UPDATE turns SET response_json = ? WHERE id = ?',
                     (json.dumps(turn.response, ensure_ascii=False), turn.id))
    third = run(pipeline.consult(session_id=first.session_id, message='照片怎么整理'))
    assert third.guidance is not None
    with pytest.raises(CaseNoProgressError):
        run(pipeline.consult(session_id=first.session_id, message='继续'))
