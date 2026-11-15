import pytest

from app.agent.case_switch import explicit_separate_case
from tests.test_pipeline import make_pipeline, run
from app.agent.progression import classify_turn_intent


@pytest.mark.parametrize('message', [
    '还有一件事，另一个朋友借钱不还。',
    '再问一件事，我的电脑送修没修好。',
    '还有一起纠纷，朋友的公司拖欠工资。',
    '我还有一件事，另一个朋友借钱不还。',
])
def test_additional_incident_is_an_explicit_case_boundary(message):
    assert explicit_separate_case(message)


@pytest.mark.parametrize('message', [
    '同一件事，还有一个问题想问。',
    '同一件事，我还有一件事要补充。',
    '如果还有一件事，应该分开吗？',
    '不是再问一件事，是补充刚才的情况。',
])
def test_additional_detail_or_hypothesis_is_not_a_case_boundary(message):
    assert not explicit_separate_case(message)
    assert classify_turn_intent(message) != 'new_case'


@pytest.mark.parametrize('first_message,next_message', [
    ('朋友借钱不还，欠我1800元，我要求还钱。', '还有一件事，另一个朋友借钱不还，怎么办？'),
    ('相机送修没修好，旧零件扔了，我只想拿回相机。', '再问一件事，我的电脑送修没修好，怎么办？'),
    ('公司拖欠工资5000元，怎么处理？', '还有一件事，我朋友的公司拖欠工资，怎么处理？'),
])
def test_another_incident_does_not_reuse_or_overwrite_old_case(tmp_path, first_message, next_message):
    pipeline, store = make_pipeline(tmp_path)
    first = run(pipeline.consult(message=first_message))
    before = store.require_session(first.session_id).facts.copy()
    async def unexpected_extraction(*args, **kwargs):
        raise AssertionError('明确分案不应请求模型修改原案')
    pipeline.provider.extract_facts = unexpected_extraction
    result = run(pipeline.consult(session_id=first.session_id, message=next_message))
    assert result.turn_kind == 'new_case'
    assert store.require_session(first.session_id).facts == before


@pytest.mark.parametrize('message', [
    '还是同一件事，另外一件事要补充：对方又联系我了。',
    '另外一件事我已经说过了，还是继续刚才的案子。',
    '还有一件事，还是刚才这个案子的补充。',
])
def test_explicit_current_case_supplement_is_not_a_new_case(message):
    from app.agent.case_switch import explicit_new_question
    assert not explicit_separate_case(message)
    assert not explicit_new_question(message)
    assert classify_turn_intent(message) != 'new_case'


def test_later_explicit_case_switch_still_wins_over_old_case_reference():
    message = '同一件事先说到这里。再问一件事，朋友欠我钱。'
    assert explicit_separate_case(message)


def test_current_case_supplement_continues_the_existing_consultation(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    first = run(pipeline.consult(message='相机送修没修好，我只想拿回相机。'))
    original_request = store.require_session(first.session_id).facts.get('request')
    result = run(pipeline.consult(session_id=first.session_id,
        message='还有一件事，还是刚才这个案子的补充。维修店又联系我了。'))
    assert result.turn_kind != 'new_case'
    assert result.session_id == first.session_id
    assert store.require_session(first.session_id).facts.get('request') == original_request
    assert '拿回相机' in original_request


@pytest.mark.parametrize('message', [
    '同一件事，我想换个问题问：维修费怎么算？',
    '同一件事，另外一个问题：证据需要什么？',
])
def test_a_new_question_about_the_same_case_is_not_a_new_case(message):
    from app.agent.case_switch import explicit_new_question
    assert not explicit_new_question(message)
    assert classify_turn_intent(message) != 'new_case'


def test_explicit_topic_switch_is_not_suppressed_by_an_earlier_same_case_reference():
    from app.agent.case_switch import explicit_new_question
    assert explicit_new_question('同一件事先说到这里。换个话题，朋友欠我钱。')


@pytest.mark.parametrize('first_message,followup', [
    ('相机送修没修好，我只想拿回相机。', '同一件事，我想换个问题问：维修费怎么算？'),
    ('朋友借钱不还，我要求归还欠款。', '同一件事，另外一个问题：证据需要什么？'),
])
def test_same_case_question_keeps_the_existing_session(tmp_path, first_message, followup):
    pipeline, store = make_pipeline(tmp_path)
    first = run(pipeline.consult(message=first_message))
    old_request = store.require_session(first.session_id).facts.get('request')
    result = run(pipeline.consult(session_id=first.session_id, message=followup))
    assert result.turn_kind != 'new_case'
    assert result.session_id == first.session_id
    assert store.require_session(first.session_id).facts.get('request') == old_request
