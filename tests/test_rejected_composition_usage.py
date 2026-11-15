from time import monotonic
from types import SimpleNamespace
import json

import pytest

from app.agent.errors import ProviderError, ProviderOutputError
from app.agent.grounding import GroundedAnswerComposition, build_local_answer
from app.agent.models import ExtractionResult, UsageInfo
from app.agent.pipeline import ConsultationPipeline, _RunState
from app.providers.deepseek import DeepSeekProvider
from tests.test_grounding import packet
from tests.test_providers import deepseek_response, make_client, run
from tests.test_pipeline import make_pipeline
from app.providers.fake import FakeProvider


@pytest.mark.parametrize('is_followup', [False, True])
def test_first_description_is_not_an_unauthorized_case_switch(is_followup):
    provider = DeepSeekProvider(api_key='test-placeholder')
    context = {'allowed_topic_ids': ['service_contract'],
               'topic_definitions': {'service_contract': {'coverage': 'unverified_guidance'}},
               'generic_fact_names': ['harm'], 'is_followup': is_followup,
               'previous_topic_id': 'service_contract' if is_followup else None}
    import json
    content = json.dumps({'candidate_topic_id': 'service_contract', 'turn_intent': 'new_case',
                          'facts': {'harm': '相机未修好，维修方不回应'}, 'unknown_slots': [],
                          'risk_flags': [], 'explicit_question': None,
                          'bounded_answer': '请先说明希望继续修好还是交还相机。',
                          'facts_to_verify': [], 'confidence': .5}, ensure_ascii=False)
    if is_followup:
        with pytest.raises(ProviderOutputError):
            provider._validate_extraction_output(content, UsageInfo(), None, context, '相机送修没修好，维修方不回应')
    else:
        result = provider._validate_extraction_output(content, UsageInfo(), None, context, '相机送修没修好，维修方不回应')
        assert result.turn_intent == 'new_fact'
        assert result.facts['harm'] == '相机未修好，维修方不回应'


@pytest.mark.parametrize('with_controls', [False, True])
@pytest.mark.parametrize('failure', ['provider', 'missing_question', 'identity'])
def test_extraction_persists_measured_usage_once(tmp_path, with_controls, failure):
    class RejectingProvider(FakeProvider):
        async def extract_facts(self, *args, **kwargs):
            if failure != 'provider':
                return ExtractionResult(candidate_topic_id='unknown',
                    turn_intent='new_fact', bounded_answer='请先核对送修单。',
                    provider='wrong' if failure == 'identity' else self.name, model=self.model,
                    usage=UsageInfo(input_tokens=12, output_tokens=8))
            error = ProviderOutputError()
            error.usage = UsageInfo(input_tokens=12, output_tokens=8)
            raise error
    tracked = []
    controls = SimpleNamespace(provider='fake', before_call=lambda _: None,
        after_call=lambda _, usage: tracked.append(usage) or usage) if with_controls else None
    pipeline, store = make_pipeline(tmp_path, provider=RejectingProvider(), usage_controls=controls)
    result = run(pipeline.consult(message='相机送修没修好，怎么取回来？'))
    assert result.public_payload()['degraded'] is (failure != 'missing_question')
    tokens = 0 if failure == 'identity' else 20
    assert result.usage.total_tokens == tokens
    assert store.list_turns(result.session_id)[-1].response['usage']['total_tokens'] == tokens
    assert sum(item.total_tokens for item in tracked) == (tokens if with_controls else 0)
    assert sum(item.total_tokens > 0 for item in tracked) == int(with_controls and failure != 'identity')


def test_structured_validation_failure_keeps_measured_usage():
    async def exercise():
        async with make_client(lambda request: deepseek_response('not-json')) as client:
            provider = DeepSeekProvider(api_key='test-placeholder', client=client)
            with pytest.raises(ProviderOutputError) as failure:
                await provider.compose_grounded_answer(packet())
            assert failure.value.usage.total_tokens == 40
    run(exercise())


@pytest.mark.parametrize('repaired', [True, False])
def test_discarded_answer_is_repaired_once_instead_of_silently_returning_template(repaired):
    source = packet(current_message='押金1200元没退。', confirmed_facts={'deposit_amount': 1200},
                    direct_answer_draft='请核对1200元押金的扣款依据。')
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        body = build_local_answer(source).model_dump(mode='json')
        body['direct_reply'] = '请核对1200元押金的扣款依据。' if repaired and len(bodies) == 2 else '房东必须退还9999元。'
        return deepseek_response(json.dumps(body, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            provider = DeepSeekProvider(api_key='test-placeholder', client=client)
            if repaired:
                result = await provider.compose_grounded_answer(source)
                assert '1200' in result.direct_reply and result.usage.total_tokens == 40
            else:
                with pytest.raises(ProviderOutputError) as failure:
                    await provider.compose_grounded_answer(source)
                assert failure.value.usage.total_tokens == 40
    run(exercise())
    assert len(bodies) == 2


def test_tool_validation_repair_is_bounded_and_combines_actual_usage():
    seen = []
    def handler(request):
        seen.append(json.loads(request.content))
        return deepseek_response('bad' if len(seen) == 1 else 'corrected')
    def validate(content, usage, request_id):
        if content != 'corrected':
            raise ProviderOutputError()
        return content
    async def exercise():
        async with make_client(handler) as client:
            provider = DeepSeekProvider(api_key='test-placeholder', client=client)
            usage_state = []
            value = await provider._request_structured({'model': provider.model, 'messages': []}, validate, attempts=2, measured_usage=usage_state)
            assert value == 'corrected' and usage_state[-1].total_tokens == 40
    run(exercise())
    assert len(seen) == 2
    assert seen[1]['messages'][-2]['content'] == 'bad'


def test_tool_validation_repair_does_not_repeat_forever():
    seen = []
    def handler(request):
        seen.append(request)
        return deepseek_response('bad')
    def validate(content, usage, request_id):
        raise ProviderOutputError()
    async def exercise():
        async with make_client(handler) as client:
            provider = DeepSeekProvider(api_key='test-placeholder', client=client)
            with pytest.raises(ProviderOutputError) as failure:
                await provider._request_structured({'model': provider.model, 'messages': []}, validate, attempts=2)
            assert failure.value.usage.total_tokens == 40
    run(exercise())
    assert len(seen) == 2


def test_tool_timeout_keeps_usage_already_measured_before_repair():
    import asyncio
    provider = DeepSeekProvider(api_key='test-placeholder')
    measured = []
    async def operation():
        measured.append(UsageInfo(input_tokens=12, output_tokens=8))
        await asyncio.sleep(.1)
    async def exercise():
        with pytest.raises(ProviderError) as failure:
            await provider._run_provider_call(operation, timeout_seconds=.01, measured_usage=measured)
        assert failure.value.category == 'provider_timeout'
        assert failure.value.usage.total_tokens == 20
    run(exercise())


def test_structured_request_failure_preserves_existing_usage(monkeypatch):
    measured = UsageInfo(input_tokens=12, output_tokens=8)
    provider = DeepSeekProvider(api_key='test-placeholder')
    async def reject_request(payload):
        error = ProviderOutputError()
        error.usage = measured
        raise error
    monkeypatch.setattr(provider, '_request', reject_request)
    async def exercise():
        with pytest.raises(ProviderOutputError) as failure:
            await provider._request_structured({}, lambda *args: None)
        assert failure.value.usage == measured
    run(exercise())


@pytest.mark.parametrize('failure', ['provider_validation', 'merge', 'success', 'identity', 'timeout'])
@pytest.mark.parametrize('with_controls', [False, True])
def test_composition_accounting_preserves_failure_and_counts_once(monkeypatch, failure, with_controls):
    source = packet()
    draft = build_local_answer(source)
    measured = UsageInfo(input_tokens=12, output_tokens=8)
    tracked = []
    controls = SimpleNamespace(
        before_call=lambda identifier: None,
        after_call=lambda identifier, usage: tracked.append(usage) or usage,
    ) if with_controls else None

    async def compose(*args, **kwargs):
        if failure == 'provider_validation':
            error = ProviderOutputError()
            error.usage = measured
            raise error
        if failure == 'timeout':
            raise ProviderError('provider_timeout')
        return GroundedAnswerComposition(
            **draft.model_dump(), provider='wrong' if failure == 'identity' else 'qwen',
            model='test-model', usage=measured, request_id='measured-call',
        )

    if failure == 'merge':
        def reject(*args):
            raise ValueError('unsafe content')
        monkeypatch.setattr('app.agent.pipeline.merge_grounded_answer', reject)
    provider = SimpleNamespace(name='qwen', model='test-model', compose_grounded_answer=compose)
    state = _RunState(provider_deadline=monotonic() + 30)
    pipeline = object.__new__(ConsultationPipeline)
    result, usage, _ = run(pipeline._compose_grounded_answer(
        run=state, packet=source, draft=draft, is_followup=True, provider=provider,
        usage_controls=controls, client_identifier='test-client',
        base_usage=UsageInfo(input_tokens=3, output_tokens=2), base_request_id='extraction',
    ))
    accounted = failure not in {'identity', 'timeout'}
    assert usage.total_tokens == (25 if accounted else 5)
    assert len(tracked) == int(with_controls and accounted)
    assert state.provider_degraded == (failure != 'success')
    assert state.events[-1].status == ('ok' if failure == 'success' else 'degraded')
    if failure != 'success':
        assert result == draft
