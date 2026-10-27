"""Cross-document findings must be backed by immutable source references."""
import asyncio
import copy
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.errors import ProviderOutputError
from app.agent.models import UsageInfo
from app.main import create_app
from app.providers.fake import FakeProvider
from app.providers.qwen import QwenProvider
from app.providers.material_crosscheck import (
    CrossCheckComposition, prepare_crosscheck, validate_crosscheck, assemble_crosscheck,
)
from tests.test_pipeline import make_pipeline
from tests.test_providers import deepseek_response


SOURCES = [
    dict(source_id='text-1', attachment_id=None, name='合同', origin='pasted_text', text='约定押金3200元，核对交房后返还。'),
    dict(source_id='text-2', attachment_id=None, name='转账备注', origin='pasted_text', text='转账3000元，备注租房押金，实际用途待核对。'),
]


def prose():
    return dict(summary='材料记载的押金金额存在差异，需对照原件核对。', issues=[dict(
        kind='conflict', title='押金金额记载不同', explanation='合同记载3200元，转账记录记载3000元，不能直接认定欠付或退款余额。',
        question='是否还有补付款记录或对金额的另行约定？', suggestion='核对支付流水和签署原件，保留双方确认记录。',
        references=[dict(source_id='text-1', paragraph=1), dict(source_id='text-2', paragraph=1)])],
        next_steps=['核对完整付款流水和材料原件。'])


@pytest.mark.parametrize('caution', ['不能据此认定没有风险，仍需核对完整原件。', '未发现差异不代表没有风险。', '这不意味着可以放心签字。'])
def test_crosscheck_accepts_explicitly_negated_assurance(caution):
    raw = prose()
    raw['summary'] = caution
    result = validate_crosscheck(json.dumps(raw, ensure_ascii=False), prepare_crosscheck(SOURCES))
    assert result.summary == caution


def test_negated_caution_does_not_authorize_a_later_assurance():
    raw = prose()
    raw['summary'] = '未发现差异不代表没有风险。但此合同完全合法，可以放心签字。'
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(raw, ensure_ascii=False), prepare_crosscheck(SOURCES))


@pytest.mark.parametrize('summary', ['并不是不能保证完全合法。', '没有理由不能保证完全合法。'])
def test_double_negation_cannot_disguise_an_assurance(summary):
    raw = prose()
    raw['summary'] = summary
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(raw, ensure_ascii=False), prepare_crosscheck(SOURCES))


def test_crosscheck_hydrates_exact_quotes_and_does_not_compute_balance():
    packet = prepare_crosscheck(copy.deepcopy(SOURCES))
    result = assemble_crosscheck(CrossCheckComposition(**prose()), packet)
    assert result['source_count'] == 2 and not result['partial']
    assert [r['quote'] for r in result['issues'][0]['references']] == [s['text'] for s in SOURCES]
    assert result['issues'][0]['references'][0]['name'] == '合同'


@pytest.mark.parametrize('bad', ['unknown_source','unknown_paragraph','duplicate_ref','same_source','injected_quote','invented_value','law','html'])
def test_crosscheck_rejects_unverified_comparisons(bad):
    raw = prose(); issue = raw['issues'][0]
    if bad == 'unknown_source': issue['references'][0]['source_id'] = 'another'
    if bad == 'unknown_paragraph': issue['references'][0]['paragraph'] = 9
    if bad == 'duplicate_ref': issue['references'][1] = issue['references'][0]
    if bad == 'same_source': issue['references'] = [dict(source_id='text-1', paragraph=1)]
    if bad == 'injected_quote': issue['references'][0]['quote'] = '伪造原文'
    if bad == 'invented_value': issue['explanation'] = '应退200元。'
    if bad == 'law': issue['explanation'] = '根据虚构押金法必须退款。'
    if bad == 'html': issue['title'] = '<script>unsafe</script>'
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(raw, ensure_ascii=False), prepare_crosscheck(copy.deepcopy(SOURCES)))


class CrossCheckProvider(FakeProvider):
    name = 'qwen'
    model = 'synthetic-crosscheck'
    calls = []

    async def crosscheck_materials(self, packet, **kwargs):
        self.calls.append(packet)
        raw = prose()
        for ref, source in zip(raw['issues'][0]['references'], packet.sources):
            ref['source_id'] = source.source_id
        return CrossCheckComposition(**raw, usage=UsageInfo(input_tokens=8, output_tokens=9))


def test_freeform_crosscheck_api_does_not_mutate_consultation(tmp_path):
    provider = CrossCheckProvider(); provider.calls = []
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post('/api/tools/materials/crosscheck', json={
            'sources': [{'name': s['name'], 'text': s['text']} for s in SOURCES]})
        assert response.status_code == 200, response.text
        assert response.json()['provider_id'] == 'qwen'
        assert response.json()['usage']['total_tokens'] == 17
        assert client.get('/api/sessions').json()['sessions'] == []
        assert 'no-store' in response.headers['cache-control']
    assert len(provider.calls) == 1


def test_qwen_crosscheck_uses_one_json_request_and_preserves_measured_usage():
    async def exercise():
        calls = []
        def respond(request):
            calls.append(json.loads(request.content))
            return deepseek_response(json.dumps(prose(), ensure_ascii=False))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = QwenProvider(api_key='synthetic-key', model='qwen-fixture',
                base_url='https://maas.qianwenaiapi.com/compatible-mode/v1', client=client)
            result = await provider.crosscheck_materials(prepare_crosscheck(copy.deepcopy(SOURCES)))
        assert result.usage.total_tokens > 0
        assert len(calls) == 1 and calls[0]['response_format'] == {'type': 'json_object'}
        assert calls[0]['enable_thinking'] is False
    asyncio.run(exercise())


def test_partial_report_omits_numeric_claim_but_never_bad_references():
    packet = prepare_crosscheck(copy.deepcopy(SOURCES))
    raw = prose(); bad = copy.deepcopy(raw['issues'][0])
    bad['explanation'] = '应退200元。'; raw['issues'].append(bad)
    composition = validate_crosscheck(json.dumps(raw, ensure_ascii=False), packet, allow_omissions=True)
    result = assemble_crosscheck(composition, packet)
    assert result['partial'] and result['omitted_count'] == 1 and len(result['issues']) == 1
    assert '不完整' in result['summary']
    raw['issues'][1]['references'][0]['source_id'] = 'fabricated'
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(raw, ensure_ascii=False), packet, allow_omissions=True)


def test_third_source_does_not_authorize_an_unreferenced_numeric_claim():
    packet = prepare_crosscheck(copy.deepcopy(SOURCES) + [dict(source_id='text-3', name='其他订单',
        text='另一笔200元付款，与本案用途待核对。', origin='pasted_text', attachment_id=None)])
    raw = prose(); raw['issues'][0]['explanation'] = '已付款200元。'
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(raw, ensure_ascii=False), packet)


@pytest.mark.parametrize('summary', ['没有任何风险，可以放心签字。', '本合同完全合法。'])
def test_empty_findings_are_not_an_assurance_of_safety(summary):
    raw = dict(summary=summary, issues=[], next_steps=[])
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(raw, ensure_ascii=False), prepare_crosscheck(copy.deepcopy(SOURCES)))


def test_honest_empty_findings_remain_usable():
    raw = dict(summary='未形成可定位的比较线索，请核对原件并补充相关材料。', issues=[], next_steps=['补充双方完整约定和付款凭证。'])
    result = validate_crosscheck(json.dumps(raw, ensure_ascii=False), prepare_crosscheck(copy.deepcopy(SOURCES)))
    assert not result.issues


def test_cancellation_after_measured_result_preserves_usage():
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: deepseek_response(json.dumps(prose(), ensure_ascii=False)))) as client:
            provider = QwenProvider(api_key='synthetic-key', model='qwen-fixture', client=client)
            async def cancel_health(**kwargs):
                raise asyncio.CancelledError()
            provider._record_health = cancel_health
            with pytest.raises(asyncio.CancelledError) as exc:
                await provider.crosscheck_materials(prepare_crosscheck(copy.deepcopy(SOURCES)))
            assert exc.value.usage.total_tokens > 0
    asyncio.run(exercise())
