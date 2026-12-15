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


def test_valid_source_ids_in_prose_are_reference_metadata_not_new_amounts():
    raw = prose()
    raw['issues'][0]['explanation'] = 'text-1中记载3200元，text-2记载3000元。'
    result = validate_crosscheck(json.dumps(raw), prepare_crosscheck(SOURCES))
    assert 'text-1' not in result.issues[0].explanation
    raw['issues'][0]['explanation'] += 'text-99记载9900元。'
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(raw), prepare_crosscheck(SOURCES))


def test_one_source_disagreement_is_a_gap_not_cross_source_corroboration():
    raw = prose()
    raw['issues'][0].update(references=[dict(source_id='text-1', paragraph=1)],
        explanation='这份材料中的交接安排仍需补充其他记录核对。')
    packet = prepare_crosscheck(SOURCES)
    result = validate_crosscheck(json.dumps(raw), packet, allow_omissions=True)
    assert result.issues[0].kind == 'gap' and '单份材料' in result.issues[0].explanation
    raw['issues'][0]['kind'] = 'support'
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(raw), packet, allow_omissions=True)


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


def test_crosscheck_schema_failure_gives_existing_retry_field_limits_only():
    calls = []
    def handler(request):
        calls.append(json.loads(request.content))
        raw = prose()
        if len(calls) == 1:
            raw['next_steps'] = ['不得转送的原始占位内容'] * 10
        return deepseek_response(json.dumps(raw,ensure_ascii=False))
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await QwenProvider(api_key='fixture',model='qwen-fixture',client=client).crosscheck_materials(
                prepare_crosscheck(SOURCES))
            assert result.summary == prose()['summary']
    asyncio.run(exercise())
    assert len(calls) == 2
    feedback = calls[1]['messages'][-1]['content']
    assert 'next_steps' in feedback and 'too_long' in feedback and '6' in feedback
    assert '不得转送的原始占位内容' not in feedback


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


def test_single_source_support_requires_targeted_repair_without_relabeling():
    packet = prepare_crosscheck(copy.deepcopy(SOURCES))
    draft = prose()
    issue = draft['issues'][0]
    issue.update(kind='support', title='双方相互印证', references=issue['references'][:1])
    with pytest.raises(ProviderOutputError) as error:
        validate_crosscheck(json.dumps(draft), packet, allow_omissions=True)
    assert 'support' in error.value.retry_hint and '不同材料' in error.value.retry_hint


def test_many_paragraphs_keep_exact_references_without_authorizing_uncited_amounts():
    sources = copy.deepcopy(SOURCES)
    sources[0]['text'] += ''.join(f'\n补充条款{n}' for n in range(1, 12))
    sources[1]['text'] += '\n另有押金900元'
    packet = prepare_crosscheck(sources)
    draft = prose()
    refs = draft['issues'][0]['references']
    refs.extend(dict(source_id='text-1', paragraph=n) for n in range(2, 12))
    result = assemble_crosscheck(validate_crosscheck(json.dumps(draft), packet), packet)
    assert len(result['issues'][0]['references']) == 12
    assert result['issues'][0]['references'][-1]['quote'] == '补充条款10'
    refs.append(dict(source_id='text-1', paragraph=12))
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(draft), packet)
    refs.pop()
    draft['issues'][0]['question'] = '是否另有押金900元？'
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(draft), packet)


def test_exact_excerpt_only_adds_unique_paragraph_of_already_cited_material():
    sources = copy.deepcopy(SOURCES)
    sources[1]['text'] += '\n本页仅作课堂展示。'
    draft = prose()
    draft['issues'][0]['explanation'] += '备注写有“本页仅作课堂展示”。'
    def references():
        return validate_crosscheck(json.dumps(draft), prepare_crosscheck(sources)).issues[0].references
    assert [(r.source_id, r.paragraph) for r in references()] == [('text-1', 1), ('text-2', 1), ('text-2', 2)]
    sources[0]['text'] += '\n本页仅作课堂展示。'
    assert len(references()) == 2
    sources[0]['text'] = SOURCES[0]['text']
    draft['issues'][0]['references'].pop()
    with pytest.raises(ProviderOutputError):
        references()


def test_focused_request_keeps_full_sources_and_separates_the_question():
    sources = copy.deepcopy(SOURCES)
    sources[1]['text'] += '\n流水仅供课堂展示。'
    packet = prepare_crosscheck(sources, '核对“付款”记载，不推算差额。')
    seen = []

    def respond(request):
        seen.append(json.loads(request.content)['messages'][1]['content'])
        return deepseek_response(json.dumps(prose()))

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            return await QwenProvider(api_key='fixture', client=client).crosscheck_materials(packet)

    asyncio.run(exercise())
    goal, raw = seen[0].split('\n原始材料：')
    assert json.loads(goal.split('\n核对目标：')[1]) == packet.focus
    assert json.loads(raw)['sources'] == packet.model_dump()['sources']
