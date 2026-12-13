import pytest

from app.agent.fact_assertions import unsupported_completed_action, filter_asserted_facts


@pytest.mark.parametrize('source,claim', [
    ('我希望平台保留举报记录。', '本人此前就手机号被公开一事向平台举报。'),
    ('我准备申请仲裁。', '你已经申请仲裁。'),
    ('我想报警。', '用户自述已报警。'),
    ('我还没有投诉。', '你已经投诉了。'),
    ('如果我已经起诉了呢？', '你已经起诉了。'),
    ('对方已经举报我。', '你已经举报过。'),
    ('我投诉过，但没有报警。', '你已经报警。'),
    ('我已经报警了吗？', '你已经报警。'),
    ('对方说我已经起诉了。', '你已经起诉。'),
])
def test_intent_or_other_partys_action_does_not_establish_user_completion(source, claim):
    assert unsupported_completed_action(claim, source)
    assert 'evidence_status' not in filter_asserted_facts(source, {'evidence_status': claim})


@pytest.mark.parametrize('source,claim', [
    ('我已经向平台举报过。', '你已经举报。'),
    ('我向平台投诉了。', '你已经投诉。'),
    ('已报警。', '用户已经报警。'),
    ('我想投诉。', '请向平台提交投诉。'),
    ('我想投诉。', '如果你已投诉，请保留回执。'),
    ('我想投诉。', '不要写我已经投诉。'),
    ('我想投诉。', '你已经投诉了吗？'),
    ('我想投诉。', '今天向平台投诉并保留回执。'),
])
def test_confirmed_completion_or_conditional_advice_is_not_rejected(source, claim):
    assert not unsupported_completed_action(claim, source)


@pytest.mark.parametrize('source,claim', [
    ('我昨天向平台投诉，今天收到了回执。', '你已经向平台投诉。'),
    ('我上周报警，警察给了回执。', '你已经报警。'),
    ('我已经投诉。后来没有报警。', '你已经投诉。'),
])
def test_dated_completed_actions_are_supported(source, claim):
    assert not unsupported_completed_action(claim, source)


@pytest.mark.parametrize('source,claim', [
    ('我准备投诉。', '已经向平台投诉。'),
    ('我想报警。', '已报警。'),
    ('我已经劝朋友报警了。', '你已经报警。'),
    ('我已经陪朋友起诉了。', '你已经起诉。'),
    ('我已经报警。刚才说错了，我没有报警。', '你已经报警。'),
    ('我已经投诉。更正一下，我还没投诉。', '你已经投诉。'),
])
def test_completion_claims_require_the_users_current_confirmed_action(source, claim):
    from app.providers.prose_guards import unsafe_material_advice
    assert unsupported_completed_action(claim, source)
    assert unsafe_material_advice(claim, source)


@pytest.mark.parametrize('mode', ['formal', 'unverified_guidance'])
@pytest.mark.parametrize('source,claim,rejected', [
    ('我昨天向平台投诉，今天收到回执。', '你已经向平台投诉。', False),
    ('我准备投诉。', '已经向平台投诉。', True),
    ('我已经劝朋友报警了。', '你已经报警。', True),
    ('我已经报警。刚才说错了，我没有报警。', '你已经报警。', True),
])
def test_shared_consultation_guard_respects_action_provenance(mode, source, claim, rejected):
    from app.agent.grounding import _unverified_prose_overreach
    from tests.test_grounding import packet
    context = packet(coverage_mode=mode, case_summary='用户说明处理经过。', current_message=source)
    assert _unverified_prose_overreach(claim, context) is rejected


@pytest.mark.parametrize('source', [
    '我已经收到对方起诉我的通知。',
    '我接到了对方已经起诉的通知。',
    '我已经得知对方起诉了。',
    '我的朋友已经起诉了。',
    '我已经被对方起诉了。',
])
def test_other_persons_lawsuit_does_not_prove_the_user_filed_it(source):
    assert unsupported_completed_action('你已经起诉。', source)
    assert not unsupported_completed_action(source, '我想核对起诉通知。')


@pytest.mark.parametrize('source', [
    '我已经报警。我没有收到对方报警的通知。',
    '我已经报警。我没有劝朋友报警。',
    '我已经报警。我没有要求朋友报警。',
])
def test_negating_an_indirect_action_does_not_retract_the_users_own_action(source):
    assert not unsupported_completed_action('你已经报警。', source)


@pytest.mark.parametrize('correction', [
    '现在更正：我其实没有投诉。',
    '我真的没有投诉。',
    '不是我投诉的，是我朋友投诉的。',
    '其实不是我投诉，是我朋友。',
])
def test_explicit_colloquial_corrections_replace_old_completed_action(correction):
    source = '我已经投诉。' + correction
    assert unsupported_completed_action('你已经投诉。', source)
    assert 'evidence_status' not in filter_asserted_facts(source, {'evidence_status': '你已经投诉。'})


@pytest.mark.parametrize('source', [
    '我已经报警。没有报警的是我朋友。',
    '我已经报警。不是我没有报警，是平台没处理。',
    '我已经报警。对方说我其实没有报警。',
    '我没有报警。我后来已经报警了。',
])
def test_other_subjects_and_double_negatives_do_not_retract_user_completion(source):
    assert not unsupported_completed_action('你已经报警。', source)


def test_corrected_completion_is_removed_from_inherited_case_facts():
    from tests.test_audit_regressions import history, pipeline
    turn = history('有人公开手机号，我已经向平台投诉了。',topic='privacy_reputation')
    turn.facts.update(evidence_status='用户已经向平台投诉。', request='删除公开信息')
    facts = pipeline()._guidance_context_facts([turn], 'privacy_reputation', message='更正一下，我其实没有投诉。')
    assert 'evidence_status' not in facts
    assert facts['request'] == '删除公开信息'


def test_old_confirmed_case_fact_is_not_removed_just_because_user_did_not_repeat_it():
    from tests.test_audit_regressions import history, pipeline
    turn = history('有人公开手机号，材料里有处理回执。',topic='privacy_reputation')
    turn.facts.update(evidence_status='用户已经向平台投诉。', request='删除公开信息')
    assert pipeline()._guidance_context_facts([turn], 'privacy_reputation', message='把刚才消息改短。')['evidence_status'] == turn.facts['evidence_status']


def test_corrected_completion_does_not_return_on_the_next_followup(tmp_path):
    from app.agent.models import ExtractionResult
    from app.providers.fake import FakeProvider
    from tests.test_pipeline import make_pipeline, run
    provider = FakeProvider(responses=[
        ExtractionResult(candidate_topic_id='privacy_reputation',confidence=.99,
            facts={'evidence_status':'用户已经向平台投诉。','request':'删除公开手机号'},provider='fake',model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='privacy_reputation',confidence=.99,
            facts={},provider='fake',model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='privacy_reputation',confidence=.99,
            facts={},provider='fake',model='fake-deterministic-v1'),
    ])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='有人公开我的手机号，我已经向平台投诉了，怎么办？'))
    assert 'evidence_status' in store.require_session(first.session_id).facts
    run(pipeline.consult(session_id=first.session_id,message='更正一下，我其实没有投诉。'))
    assert 'evidence_status' not in store.require_session(first.session_id).facts
    run(pipeline.consult(session_id=first.session_id,message='帮我把那段话改短。'))
    assert 'evidence_status' not in store.require_session(first.session_id).facts
    assert 'evidence_status' not in provider.composition_packet_calls[-1].confirmed_facts


def test_current_correction_also_clears_completed_action_metadata_sent_to_model():
    from tests.test_audit_regressions import grounding, history
    context = grounding('更正一下，我其实没有投诉。',
        turns=[history('我已经向平台投诉了。')], intent='correction')
    assert not context.completed_actions


def test_completed_action_metadata_survives_an_unrelated_followup():
    from tests.test_audit_regressions import grounding, history
    context = grounding('帮我把那段话改短。',turns=[history('我已经向平台投诉了。')])
    assert context.completed_actions == ['我已经向平台投诉了。']


def test_long_current_statement_does_not_hide_correction_from_completion_metadata():
    from tests.test_audit_regressions import grounding, history
    message = '更正一下，我其实没有投诉。' + '这是补充经过。' * 430
    context = grounding(message,turns=[history('我已经向平台投诉了。')],intent='correction')
    assert not context.completed_actions


@pytest.mark.parametrize("source,unsupported", [
    ("对方欠我8000元货款，想走小额诉讼，需要准备什么？", True),
    ("我已经向法院提起诉讼。", False),
    ("我打算向法院提起诉讼。", True),
])
def test_letter_cannot_presuppose_a_filed_case(source, unsupported):
    assert unsupported_completed_action("关于我向贵院提起的8000元货款纠纷一案。", source) is unsupported
