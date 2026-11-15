import pytest

from app.agent.models import ExtractionResult
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run


@pytest.mark.parametrize('expanded_library', [False, True])
def test_exact_short_denial_is_available_to_extraction_and_composition(tmp_path, monkeypatch, expanded_library):
    class CapturingProvider(FakeProvider):
        async def extract_facts(self, message, context, evidence=(), **kwargs):
            self.messages = [*getattr(self, 'messages', []), message]
            return await super().extract_facts(message, context, evidence, **kwargs)

        async def compose_grounded_answer(self, packet, **kwargs):
            self.packets = [*getattr(self, 'packets', []), packet]
            return await super().compose_grounded_answer(packet, **kwargs)

    provider = CapturingProvider(responses=[
        extraction(facts={'counterparty': '维修方', 'harm': '相机没修好，零件被扔'}),
        extraction(facts={'evidence_status': '协议约定需要我同意才能废弃零件'}),
        extraction(), extraction(turn_intent='question', explicit_question='那我怎么问他',
            bounded_answer='可以请维修方说明处置记录和补救方案。'),
    ])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    if expanded_library:
        monkeypatch.setattr('app.retrieval.consultation.retrieve_expanded_statutes', lambda *args, **kwargs: [])
        pipeline.settings = pipeline.settings.model_copy(update={'law_library_db_path': tmp_path / 'expanded.db'})
    first = run(pipeline.consult(message='相机送修没修好，对方说零件扔了'))
    run(pipeline.consult(session_id=first.session_id, message='协议约定需要我同意才能废弃零件'))
    run(pipeline.consult(session_id=first.session_id, message='没有'))
    run(pipeline.consult(session_id=first.session_id, message='那我怎么问他'))
    assert provider.messages[2] == '我没有同意这次丢弃零件'
    assert provider.packets[2].current_message == '我没有同意这次丢弃零件'
    assert '我没有同意这次丢弃零件' in provider.packets[3].case_summary
    assert store.list_turns(first.session_id)[2].user_message == '没有'


def extraction(**kwargs):
    return ExtractionResult(candidate_topic_id='unknown', provider='fake', model='fake-deterministic-v1', **kwargs)


def test_colloquial_repair_description_uses_disposal_question(tmp_path):
    provider = FakeProvider(responses=[
        extraction(facts={'counterparty': '修相机的人员', 'harm': '修相机的人员将旧零件扔了'}),
        extraction(facts={'evidence_status': '协议写明需经我同意才能扔旧零件'}),
    ])
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='修相机的把旧零件扔了'))
    second = run(pipeline.consult(session_id=first.session_id, message='协议写了得我同意才能扔'))
    assert second.guidance.next_question == '你有没有同意这次丢弃？'


@pytest.mark.parametrize('message', ['我修改的合同里写了零件赔偿', '帮我修改的协议要加零件条款'])
def test_editing_a_contract_is_not_repair_service(message):
    from app.agent.guidance import GuidanceBuilder
    from app.agent.models import CoverageResult
    guidance = GuidanceBuilder().build(CoverageResult(mode='unverified_guidance', topic_id='unknown',
        topic_label='待确认问题', notice='一般指导'), facts={}, message=message)
    assert not any('维修方' in action or '送修' in action for action in guidance.actions)


@pytest.mark.parametrize('reply', ['没有', '没', '没同意', '不同意'])
@pytest.mark.parametrize('provider_failure', [False, True])
def test_short_disposal_denial_advances_and_is_remembered(tmp_path, reply, provider_failure):
    provider = FakeProvider(responses=[
        extraction(facts={'counterparty': '维修方', 'harm': '相机没修好，零件被扔'}),
        extraction(facts={'evidence_status': '协议约定需要我同意才能废弃零件'}),
        extraction(),
        extraction(turn_intent='question', explicit_question='那我该怎么跟他说', bounded_answer='可请维修方说明处置记录和补救方案。'),
    ])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='相机送修没修好，对方说零件扔了'))
    second = run(pipeline.consult(session_id=first.session_id, message='协议约定需要我同意才能废弃零件'))
    assert second.guidance.next_question == '你有没有同意这次丢弃？'
    third = run(pipeline.consult(session_id=first.session_id, message=reply))
    assert '未经我同意' in third.guidance.actions[0]
    assert '有没有同意' not in (third.guidance.next_question or '')
    if provider_failure:
        from app.agent.errors import ProviderError
        provider._error = ProviderError('provider_network')
    fourth = run(pipeline.consult(session_id=first.session_id, message='那我该怎么跟他说'))
    assert '未经我同意' in fourth.guidance.actions[0]
    assert store.list_turns(first.session_id)[2].user_message == reply


@pytest.mark.parametrize('reply', ['不记得', '记不清', '不确定'])
def test_uncertain_reply_does_not_become_denial(tmp_path, reply):
    from app.agent.pipeline import ConsultationPipeline
    from types import SimpleNamespace
    coverage = {'mode': 'unverified_guidance', 'topic_id': 'unknown'}
    turns = [SimpleNamespace(user_message='协议约定需要我同意才能废弃零件', response={
        'turn_kind': 'unverified_guidance', 'coverage': coverage,
        'guidance': {'next_question': '你有没有同意这次丢弃？'},
    })]
    message, context = ConsultationPipeline._guidance_user_context(turns, 'unknown', reply)
    from app.agent.guidance import GuidanceBuilder
    from app.agent.models import CoverageResult
    result = GuidanceBuilder().build(CoverageResult(**coverage, topic_label='维修争议', notice='一般指导'),
        facts={'counterparty': '维修方'}, message=message, case_context='相机送修\n' + context)
    assert not any('你所述“未经我同意”' in action for action in result.actions)


@pytest.mark.parametrize(('question', 'topic_id'), [
    ('你有没有同意这次丢弃，维修方对此怎样解释？', 'unknown'),
    ('你有没有付款凭证？', 'unknown'),
    ('你有没有同意这次丢弃？', 'general_rental'),
    (None, 'unknown'),
])
def test_short_reply_is_not_bound_without_same_case_single_question(question, topic_id):
    from app.agent.pipeline import ConsultationPipeline
    from types import SimpleNamespace
    turns = [SimpleNamespace(user_message='协议约定需要我同意才能废弃零件', response={
        'turn_kind': 'unverified_guidance',
        'coverage': {'mode': 'unverified_guidance', 'topic_id': topic_id},
        'guidance': {'next_question': question},
    })]
    message, _ = ConsultationPipeline._guidance_user_context(turns, 'unknown', '没有')
    assert message == '没有'
    assert ConsultationPipeline._guidance_user_context([], 'unknown', '没有')[0] == '没有'
