import asyncio
import json

import httpx
import pytest

from app.agent.errors import ProviderError, RequestInputError
from app.config import Settings
from app.providers.custom import OpenAICompatibleProvider, validate_custom_base_url
from app.providers.deepseek import DeepSeekProvider
from tests.test_providers import EXTRACTION_CONTEXT, deepseek_response


def test_kado_custom_key_uses_managed_free_request_format():
    captured = []

    def receive(request):
        captured.append(request)
        return httpx.Response(401, json={'error': {'code': 'invalid_api_key'}})

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
            provider = OpenAICompatibleProvider(api_key='test-only', model='kado',
                                                base_url='https://api.kado.so/v1', client=client)
            with pytest.raises(ProviderError):
                await provider.test_connection()

    asyncio.run(exercise())
    request, = captured
    assert request.headers.get('x-api-key') == 'test-only'
    assert 'authorization' not in request.headers
    assert request.headers.get('x-kado-web-search') == 'off'
    assert json.loads(request.content)['safety_identifier'] == 'weiquan_custom'

@pytest.mark.parametrize(('failure', 'code', 'expected_calls'), [
    (httpx.ConnectTimeout, 'provider_timeout', 2), (httpx.ConnectError, 'provider_network', 2),
    (httpx.ReadTimeout, 'provider_timeout', 1), (httpx.ReadError, 'provider_network', 1),
])
def test_kado_trial_reconnects_only_for_unsent_connection_errors(failure, code, expected_calls):
    from app.providers.custom import KadoFreeTrialProvider

    calls = []

    def receive(request):
        calls.append(request)
        raise failure('simulated timeout', request=request)

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
            provider = KadoFreeTrialProvider(api_key='test-only', client=client)
            with pytest.raises(ProviderError) as caught:
                await provider.test_connection()
            assert caught.value.code == code

    asyncio.run(exercise())
    assert len(calls) == expected_calls


def test_free_quota_failure_does_not_instruct_user_to_change_credentials():
    response = httpx.Response(403, json={'error':{'code':'insufficient_quota', 'message':'Free quota exhausted.'}})
    with pytest.raises(ProviderError) as caught:
        OpenAICompatibleProvider._raise_for_status(response)
    assert '额度' in caught.value.safe_message
    assert '密钥' not in caught.value.safe_message
    assert not caught.value.retryable
    with pytest.raises(ProviderError) as auth:
        OpenAICompatibleProvider._raise_for_status(httpx.Response(401, json={'error':{'code':'invalid_api_key'}}))
    assert '认证' in auth.value.safe_message


@pytest.mark.parametrize('name', ['content_review', 'material_review', 'crosscheck_result', 'document_draft', 'skill_result'])
def test_openrouter_nemotron_tool_requests_bind_schema_and_zero_price(name):
    from app.providers.content_review import review_response_schema
    from app.providers.document_drafting import DocumentProse
    from app.providers.material_analysis import MaterialAnalysisProse
    from app.providers.material_crosscheck import CrossCheckProse
    from app.providers.practical_skills import skill_output_schema

    schemas = {
        'content_review': review_response_schema(),
        'material_review': MaterialAnalysisProse.model_json_schema(),
        'crosscheck_result': CrossCheckProse.model_json_schema(),
        'document_draft': DocumentProse.model_json_schema(),
        'skill_result': skill_output_schema('timeline'),
    }
    provider = OpenAICompatibleProvider(api_key='fixture-key', model='nvidia/nemotron-3.5-super-vl:free',
                                        base_url='https://openrouter.ai/api/v1')
    response_format = provider._json_response_format(schemas[name], name=name)
    body = provider._prepare_request_payload({'model': provider.model, 'models': ['paid-route'],
                                              'response_format': response_format})
    assert 'models' not in body
    assert body['provider'] == {'max_price': {'prompt': 0, 'completion': 0, 'request': 0},
                                'allow_fallbacks': False, 'require_parameters': True}
    assert response_format['type'] == 'json_schema' and response_format['json_schema']['strict'] is True
    wire = response_format['json_schema']['schema']
    for item in (wire, *wire.get('$defs', {}).values()):
        if 'properties' in item:
            assert set(item['required']) == set(item['properties'])
            assert item['additionalProperties'] is False
    assert 'comparisons' not in schemas['content_review']['required']
    assert 'statute_refs' not in schemas['material_review']['$defs']['AnalysisFinding']['required']


def test_review_schema_error_gets_retry_feedback_before_any_content_is_published():
    from app.providers.content_review import ContentReviewProtocolError, ReviewPacket, parse_review

    packet = ReviewPacket('materials', (), (), ())
    with pytest.raises(ContentReviewProtocolError) as error:
        parse_review('{"units":[{"status":"supported"}],"unresolved_needs":[]}', packet)
    assert error.value.repair_feedback == {'reason': 'invalid_review_schema', 'unit_id': ''}


def test_partitioned_review_retries_one_remaining_required_evidence_omission():
    from app.providers.content_review import ReviewPacket, ReviewSource, ReviewUnit, review_partitioned_plan

    source = ReviewSource("s1", "current_message", "user_statement", "我已交还钥匙。")
    units = tuple(ReviewUnit(f"u{n}", f"review_outputs[{n}]", source.text, ("s1",), (("s1",),))
                  for n in range(4))
    packet = ReviewPacket("consultation", (source,), units, ())
    repairs = []

    async def request(targets, feedback, *, use_second_slot):
        if feedback:
            repairs.append(tuple(unit.unit_id for unit in targets))
        return json.dumps({"units": [
            {"unit_id": unit.unit_id, "status": "not_applicable", "category": None,
             "references": [], "explanation": "未列出引文。"}
            if unit.unit_id == "u0" and len(repairs) < 2 else
            {"unit_id": unit.unit_id, "status": "supported", "category": None,
             "references": ["s1.e1"], "explanation": "用户原话确认已交还钥匙。"}
            for unit in targets
        ], "unresolved_needs": []})

    asyncio.run(review_partitioned_plan(packet, request, lambda: True))
    assert repairs == [("u0",), ("u0",)]


@pytest.mark.parametrize("recover", [True, False])
@pytest.mark.parametrize("failure", ["truncated", "provider_server_error", "provider_timeout", "provider_network"])
def test_partition_with_transient_failure_requires_complete_reassessment(recover, failure):
    from app.providers.content_review import (
        ContentReviewUnavailable, ReviewPacket, ReviewSource, ReviewUnit, review_partitioned_plan,
    )

    source = ReviewSource("s1", "current_message", "user_statement", "我已交还钥匙。")
    units = tuple(ReviewUnit(f"u{n}", f"review_outputs[{n}]", source.text, ("s1",), (("s1",),))
                  for n in range(2))
    calls = []

    async def request(targets, feedback, *, use_second_slot):
        unit_id = targets[0].unit_id
        calls.append(unit_id)
        if unit_id == "u1" and (not recover or calls.count("u1") == 1):
            if failure != 'truncated':
                raise ProviderError(failure, retryable=True)
            return '{"units":['
        return json.dumps({"units": [{"unit_id": unit_id, "status": "supported", "category": None,
                           "references": ["s1.e1"], "explanation": "用户原话确认已交还钥匙。"}],
                           "unresolved_needs": []})

    review = review_partitioned_plan(ReviewPacket("consultation", (source,), units, ()), request, lambda: True)
    if recover:
        asyncio.run(review)
    else:
        with pytest.raises(ContentReviewUnavailable if failure == "truncated" else ProviderError):
            asyncio.run(review)
    assert calls.count("u0") == 1 and calls.count("u1") == 2


def test_kado_composition_can_use_spare_time_while_reserving_audit_budget(monkeypatch):
    from app.providers.custom import KadoFreeTrialProvider

    provider = KadoFreeTrialProvider(api_key='fixture', timeout_seconds=45,
                                     review_budget_reserve_seconds=30)
    payload = {'response_format': {'json_schema': {'name': 'consultation_composition'}}}
    monkeypatch.setattr(provider, '_remaining_budget', lambda: 140)
    assert provider._nonstream_timeout(payload, reserve_review=True) == 70
    assert provider._nonstream_timeout({}, reserve_review=True) == 45
    monkeypatch.setattr(provider, '_remaining_budget', lambda: 65)
    assert provider._nonstream_timeout(payload, reserve_review=True) <= 35


def test_kado_tool_review_requests_native_schema_without_switching_models():
    from app.providers.content_review import review_response_schema

    provider = OpenAICompatibleProvider(api_key='fixture-key', model='kado',
                                        base_url='https://api.kado.so/v1')
    schema = provider._json_response_format(review_response_schema(), name='content_review')
    payload = provider._prepare_request_payload({'model': provider.model, 'response_format': schema,
        'stream': True, 'stream_options': {'include_usage': True}})
    assert payload['model'] == 'kado'
    assert 'models' not in payload
    assert payload['temperature'] == 0
    assert schema['type'] == 'json_schema' and schema['json_schema']['strict'] is True
    assert not payload.get('stream') and 'stream_options' not in payload
    assert {'units', 'comparisons', 'unresolved_needs'} <= set(schema['json_schema']['schema']['required'])


@pytest.mark.parametrize('task', ['materials', 'crosscheck', 'document', 'skill'])
def test_audit_records_a_skipped_substantive_tool_unit_as_requiring_evidence(task):
    from app.providers.content_review import ContentReviewProtocolError, ReviewPacket, ReviewSource, ReviewUnit, parse_review

    source = ReviewSource('s1', 'sources[0].paragraphs[0].text', 'material_statement', '记录显示租赁押金2000元。')
    unit = ReviewUnit('u1', 'summary', '押金记载为2000元。', ('s1',), (('s1',),))
    packet = ReviewPacket(task, (source,), (unit,), ())
    row = {'unit_id':'u1', 'status':'not_applicable', 'references':[], 'category':None, 'explanation':'无需审查。'}
    with pytest.raises(ContentReviewProtocolError) as error:
        parse_review(json.dumps({'units':[row], 'unresolved_needs':[]}), packet)
    assert error.value.repair_feedback['reason'] == 'required_evidence_not_reviewed'
    assert error.value.repair_feedback['unit_id'] == 'u1'
    assert error.value.repair_feedback['missing_sources'][0]['source_id'] == 's1'


@pytest.mark.parametrize('task', ['consultation', 'crosscheck', 'materials', 'document', 'skill'])
def test_review_schema_uses_only_the_units_in_this_packet(task):
    from app.providers.content_review import ReviewPacket, ReviewUnit, review_payload, review_response_schema

    packet = ReviewPacket(task, (), (
        ReviewUnit('u1', 'direct_reply', '说明已知事项', ()),
        ReviewUnit('u2', 'actions[0]', '核对交接记录', ()),
    ), ())
    schema = review_response_schema(packet)
    units = schema['properties']['units']
    assert units['minItems'] == units['maxItems'] == 2
    assert schema['$defs']['_UnitAssessment']['properties']['unit_id']['enum'] == ['u1', 'u2']
    wire = json.loads(review_payload(packet)['messages'][1]['content'])
    assert wire['response_schema'] == schema


def test_native_crosscheck_review_bounds_output_and_keeps_all_evidence_and_dimensions():
    from app.providers.content_review import ReviewComparison, ReviewPacket, ReviewSource, ReviewUnit, review_payload, review_response_schema

    sources = (ReviewSource('s1', 'sources[0].paragraphs[0].text', 'material_statement', '已支付租赁押金。'),)
    units = (ReviewUnit('u1', 'summary', '材料记载已支付押金。', ('s1',), (('s1',),)),)
    comparisons = (ReviewComparison('c1', 'summary', '材料记载已支付押金。', '', ('s1',)),)
    packet = ReviewPacket('crosscheck', sources, units, (), comparisons)
    payload = review_payload(packet, native_schema=True)
    wire = json.loads(payload['messages'][1]['content'])
    assert payload['max_tokens'] < 8000
    assert 'response_schema' not in wire
    assert wire['units'][0]['required_source_groups'] == [['s1']]
    assert wire['comparisons'][0]['comparison_id'] == 'c1'
    assert wire['sources'][0]['excerpts'][0]['text'] == sources[0].text
    schema = review_response_schema(packet)
    assert schema['properties']['units']['maxItems'] == 1
    assert schema['properties']['comparisons']['minItems'] == schema['properties']['comparisons']['maxItems'] == 1
    assert set(schema['$defs']['_ComparisonAssessment']['properties']) >= {'subject', 'object', 'stage', 'time'}
    assert 'response_schema' in json.loads(review_payload(packet)['messages'][1]['content'])


def test_compact_formal_review_uses_only_original_excerpt_ids_and_preserves_scope():
    from app.providers.content_review import (
        ContentReviewProtocolError, ReviewPacket, ReviewSource, ReviewUnit, parse_review,
        review_payload, review_response_schema,
    )

    sources = (ReviewSource('s1', 'current_message', 'user_statement', '已支付押金。'),
               ReviewSource('s2', 'review_sources[0]', 'material_statement', '双方尚未核对押金。'))
    unit = ReviewUnit('u1', 'direct_reply', '用户表示已支付押金。', ('s1',), (('s1',),))
    packet = ReviewPacket('consultation', sources, (unit,), ())
    schema = review_response_schema(packet, compact_references=True)
    assert schema['$defs']['_UnitAssessment']['properties']['references']['items']['type'] == 'string'
    payload = review_payload(packet, native_schema=True, compact_references=True)
    assert payload['stream'] is True and 'response_schema' not in json.loads(payload['messages'][1]['content'])
    entry = {'unit_id': 'u1', 'status': 'supported', 'category': None,
             'explanation': '原文记载支付。', 'references': ['s1.e1']}
    assessment = {'units': [entry], 'unresolved_needs': [], 'comparisons': []}
    parse_review(json.dumps(assessment), packet, compact_references=True)
    entry['references'] = ['s2.e1']
    with pytest.raises(ContentReviewProtocolError) as error:
        parse_review(json.dumps(assessment), packet, compact_references=True)
    assert error.value.repair_feedback['reason'] == 'candidate_reference_scope'


@pytest.mark.parametrize('outcome', ['repair', 'wrong_unit', 'negative', 'bad_retry', 'transport_error',
    'bounded_executor', 'skipped_claim', 'skipped_again'])
def test_free_formal_review_checks_both_parts_then_repairs_only_affected_units(monkeypatch, outcome):
    from app.agent.grounding import GroundedAnswerComposition
    from app.agent.models import UsageInfo
    from app.execution.bounded import BoundedExecutor
    from app.providers import content_review
    from tests.test_grounding import packet as grounding_packet

    case = grounding_packet(review_plan=True)
    sources = (content_review.ReviewSource('s1', 'current_message', 'user_statement', '原文记载支付押金。'),
               content_review.ReviewSource('s2', 'unrelated', 'material_statement', '其他事项的原文。'))
    units = tuple(content_review.ReviewUnit(f'u{i}', f'actions[{i}]', f'待审表达{i}', ('s1',), (('s1',),))
                  for i in range(1, 27))
    review = content_review.ReviewPacket('consultation', sources, units, ())
    monkeypatch.setattr(content_review, 'build_review_packet', lambda *args: review)
    candidate = GroundedAnswerComposition(direct_reply='押金支付情况待核对。', actions=['查找凭证'],
        evidence=['押金凭证'], provider='custom', model='fixture', usage=UsageInfo(total_tokens=7))
    executor = BoundedExecutor(name='shared', max_concurrency=2, max_waiting=2) if outcome == 'bounded_executor' else None
    provider = OpenAICompatibleProvider(api_key='fixture-key', model='nvidia/nemotron-3.5-super-vl:free',
        base_url='https://openrouter.ai/api/v1', content_review_enabled=True, executor=executor)
    calls = []
    measured = []

    async def request(payload):
        wire = json.loads(payload['messages'][1]['content'])
        ids = [unit['unit_id'] for unit in wire['units']]
        calls.append(ids)
        assert set(ids + [u['unit_id'] for u in wire['other_units_for_context']]) == {u.unit_id for u in units}
        assert {source['source_id'] for source in wire['sources']} == {'s1', 's2'}
        schema = payload['response_format']['json_schema']['schema']
        assert schema['$defs']['_UnitAssessment']['properties']['unit_id']['enum'] == ids
        repairing = 'repair_feedback' in wire
        if not repairing:
            await asyncio.sleep(0.03 if executor else 0)
            assert len(calls) == 2  # Both requests start before either replies.
        if outcome == 'transport_error' and 'u1' in ids:
            error = ProviderError('provider_timeout')
            error.usage = UsageInfo(total_tokens=3)
            raise error
        rows = [dict(unit_id=unit_id, status='supported', category=None, explanation='核对了原文。',
            references=['s1.e1']) for unit_id in ids]
        for row in rows:
            if row['unit_id'] in {'u2', 'u20'}:
                if outcome in {'skipped_claim', 'skipped_again'}:
                    if not repairing or outcome == 'skipped_again':
                        row.update(status='not_applicable', references=[])
                elif not repairing:
                    row['references'] = ['s2.e1'] if row['unit_id'] == 'u2' else []
            if outcome == 'negative' and row['unit_id'] == 'u18':
                row.update(status='unsupported', category='unsupported_fact')
        if (outcome == 'wrong_unit' and 'u1' in ids) or (outcome == 'bad_retry' and repairing):
            rows[-1]['unit_id'] = 'u26'
        return json.dumps({'units': rows, 'unresolved_needs': [], 'comparisons': []}), UsageInfo(total_tokens=5), None

    if executor:
        async def send_attempt(**kwargs):
            return await request(kwargs['payload'])

        monkeypatch.setattr(provider, '_send_attempt', send_attempt)
    else:
        monkeypatch.setattr(provider, '_request', request)

    async def review_operation():
        return await provider._review_candidate('consultation', case, candidate, measured)

    def run():
        if executor:
            return asyncio.run(provider._run_provider_call(review_operation, timeout_seconds=10, request_slots=True))
        return asyncio.run(review_operation())
    expected = {'wrong_unit': content_review.ContentReviewUnavailable, 'negative': content_review.ContentReviewRequired,
                'bad_retry': content_review.ContentReviewUnavailable, 'transport_error': content_review.ContentReviewUnavailable,
                'skipped_again': content_review.ContentReviewUnavailable}
    if outcome in expected:
        with pytest.raises(expected[outcome]) as caught:
            run()
        assert caught.value.usage == measured[0]
    else:
        result = run()
        assert result.model_dump(exclude={'usage'}) == candidate.model_dump(exclude={'usage'})
        assert result.usage == measured[0]
    assert len(calls) == {'repair': 3, 'bad_retry': 3, 'bounded_executor': 3,
                          'skipped_claim': 3, 'skipped_again': 4}.get(outcome, 2)
    for repaired in calls[2:]:
        assert repaired == ['u2', 'u20']
    assert measured[0].total_tokens == 7 + 5 * len(calls) - (2 if outcome == 'transport_error' else 0)


def test_review_cannot_use_a_material_name_as_fact_evidence():
    from app.providers.content_review import ContentReviewProtocolError, ReviewPacket, ReviewSource, ReviewUnit, parse_review

    packet = ReviewPacket('materials', (
        ReviewSource('s1', 'sources[0].name', 'material_name', '粘贴的材料'),
        ReviewSource('s2', 'sources[0].paragraphs[0].text', 'material_statement', '已支付押金2000元。'),
    ), (ReviewUnit('u1', 'findings[0].title', '押金支付记录', ('s2',), (('s2',),)),), ())
    assessment = {'units': [{'unit_id': 'u1', 'status': 'supported', 'category': None, 'explanation': '找到记录。',
                              'references': [{'source_id': 's1', 'excerpt_id': 's1.e1'}]}], 'unresolved_needs': []}
    with pytest.raises(ContentReviewProtocolError) as error:
        parse_review(json.dumps(assessment), packet)
    assert error.value.repair_feedback['reason'] == 'review_reference_scope'
    assessment['units'][0]['references'] = [{'source_id': 's2', 'excerpt_id': 's2.e1'}]
    parse_review(json.dumps(assessment), packet)


def test_missing_review_comparison_dimensions_request_a_new_assessment():
    from app.providers.content_review import ContentReviewProtocolError, ReviewComparison, ReviewPacket, ReviewSource, ReviewUnit, parse_review

    packet = ReviewPacket('crosscheck', (ReviewSource('s1', 'sources[0].paragraphs[0].text', 'material_statement', '已支付押金。'),),
        (ReviewUnit('u1', 'summary', '材料记载押金支付。', ('s1',)),), (),
        (ReviewComparison('c1', 'issues[0]', '两份报告互相印证。', 'support', ('s1',)),))
    assessment = {'units': [{'unit_id': 'u1', 'status': 'supported', 'category': None, 'explanation': '原文记载押金支付。',
                              'references': [{'source_id': 's1', 'excerpt_id': 's1.e1'}]}], 'unresolved_needs': [],
        'comparisons': [{'comparison_id': 'c1', 'asserted_relation': 'support', 'subject': None, 'object': None, 'stage': None, 'time': None}]}
    with pytest.raises(ContentReviewProtocolError) as error:
        parse_review(json.dumps(assessment), packet)
    assert error.value.repair_feedback['reason'] == 'incomplete_comparison_alignment'
    assert error.value.repair_feedback['unit_id'] == 'c1'


def test_review_comparison_missing_a_material_requests_an_evidence_recheck():
    from app.providers.content_review import ContentReviewProtocolError, ReviewComparison, ReviewPacket, ReviewSource, ReviewUnit, parse_review

    packet = ReviewPacket('crosscheck', (
        ReviewSource('s1', 'sources[0].paragraphs[0].text', 'material_statement', '3月5日房东收到押金。'),
        ReviewSource('s2', 'sources[1].paragraphs[0].text', 'material_statement', '3月5日房东收到押金。'),
    ), (ReviewUnit('u1', 'summary', '材料记载房东收到押金。', ('s1', 's2')),), (),
        (ReviewComparison('c1', 'issues[0]', '两份报告互相印证。', 'support', ('s1', 's2'), (('s1',), ('s2',))),))
    first = {'source_id': 's1', 'excerpt_id': 's1.e1'}
    second = {'source_id': 's2', 'excerpt_id': 's2.e1'}
    aligned = {'status': 'same', 'references': [first, second]}
    comparison = {'comparison_id': 'c1', 'asserted_relation': 'support', 'subject': aligned,
                  'object': aligned, 'stage': aligned, 'time': {'status': 'same', 'references': [first]}}
    assessment = {'units': [{'unit_id': 'u1', 'status': 'supported', 'category': None, 'explanation': '房东收到押金。',
                              'references': [first, second]}], 'unresolved_needs': [], 'comparisons': [comparison]}

    with pytest.raises(ContentReviewProtocolError) as error:
        parse_review(json.dumps(assessment), packet)
    assert error.value.repair_feedback['reason'] == 'incomplete_comparison_alignment'
    assert error.value.repair_feedback['unit_id'] == 'c1'
    assert error.value.repair_feedback['reference_fault'] == {'axis': 'time', 'missing_source_groups': (('s2',),)}
    comparison['time'] = aligned
    parse_review(json.dumps(assessment), packet)


def test_siliconflow_xing_preview_uses_non_reasoning_and_a_strict_document_schema():
    from app.providers.document_drafting import DocumentProse

    provider = OpenAICompatibleProvider(api_key='fixture-key', model='XingChenAGI/Xing4.1-Preview',
                                        base_url='https://api.siliconflow.cn/v1')
    response_format = provider._json_response_format(DocumentProse.model_json_schema(), name='document_draft')
    body = provider._prepare_request_payload({'model': provider.model, 'temperature': 0.1,
                                              'response_format': response_format})
    assert body['enable_thinking'] is False
    assert body['temperature'] == 0.1
    assert response_format['type'] == 'json_schema'
    assert response_format['json_schema']['schema']['required'] == ['facts', 'request']


def test_free_xing_review_can_use_remaining_operation_time_beyond_the_request_timeout():
    from app.providers.content_review import review_response_schema

    timeouts = []

    def handler(request):
        timeouts.append(request.extensions['timeout']['read'])
        return deepseek_response('{"ok":true}')

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key='fixture', model='XingChenAGI/Xing4.1-Preview',
                base_url='https://api.siliconflow.cn/v1', client=client, timeout_seconds=45, total_timeout_seconds=90)

            async def operation():
                payload = {'model': provider.model, 'messages': [{'role': 'user', 'content': 'Return JSON.'}]}
                await provider._request(payload)
                response_format = provider._json_response_format(review_response_schema(), name='content_review')
                await provider._request({**payload, 'response_format': response_format})

            await provider._run_provider_call(operation)

    asyncio.run(exercise())
    assert timeouts[0] == 45
    assert 45 < timeouts[1] <= 90


def test_document_retry_explains_an_unrequested_amount_without_echoing_the_failed_draft():
    from app.providers.document_drafting import DocumentDraftPacket

    facts = '租期结束后我已交还钥匙，已经交过押金2000元。'
    rejected = '我已向房东交还钥匙并支付押金2000元，请房东提供书面押金扣款明细。请问什么时候可以发给我？'
    corrected = '请提供书面押金扣款明细。请问什么时候可以发给我？'
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        draft = rejected if len(sent) == 1 else corrected
        return deepseek_response(json.dumps({'facts': facts, 'request': draft}, ensure_ascii=False))

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key='fixture', model='XingChenAGI/Xing4.1-Preview',
                                                base_url='https://api.siliconflow.cn/v1', client=client)
            packet = DocumentDraftPacket(kind='factual_statement', tone='plain', facts=facts, output_format='communication',
                                         document_use='negotiation', request='请写两句微信，索要书面押金扣款明细并询问发送时间。')
            result = await provider.generate_document(packet)
            assert result.request == corrected

    asyncio.run(exercise())
    assert len(sent) == 2
    assert all(message['role'] != 'assistant' for message in sent[1]['messages'])
    assert '核对已付款和请求金额' in sent[1]['messages'][-1]['content']


def test_crosscheck_numeric_retry_does_not_repeat_the_calculated_difference():
    from app.providers.material_crosscheck import prepare_crosscheck

    packet = prepare_crosscheck([
        {'source_id': 'text-1', 'name': '凭证', 'text': '付款凭证记载押金为2000元。', 'origin': 'pasted_text', 'attachment_id': None},
        {'source_id': 'text-2', 'name': '确认书', 'text': '押金确认书记载金额为1800元。', 'origin': 'pasted_text', 'attachment_id': None},
    ])
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body['messages'])
        rejected = len(sent) == 1 or any(msg['role'] == 'assistant' for msg in body['messages'])
        summary = '两份材料分别记载2000元和1800元。' + ('差额200元。' if rejected else '')
        return deepseek_response(json.dumps({'summary': summary, 'issues': [], 'next_steps': []}))

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key='fixture', model='XingChenAGI/Xing4.1-Preview',
                base_url='https://api.siliconflow.cn/v1', client=client)
            result = await provider.crosscheck_materials(packet)
            assert result.summary == '两份材料分别记载2000元和1800元。'

    asyncio.run(exercise())
    assert len(sent) == 2
    assert '逐份转述原文金额' in sent[0][0]['content']
    assert '不要计算差额' in sent[-1][-1]['content']
    assert sent[-1][:-1] == sent[0]


def test_document_scope_repair_uses_original_request_without_replaying_rejected_sentence():
    from app.providers.document_drafting import DocumentDraftPacket

    rejected = '请向房东提供书面押金扣款明细，并询问什么时候可以发给我。'
    corrected = '请提供书面押金扣款明细。请问什么时候可以发给我？'
    facts = '租期结束后我已交还钥匙，已经交过押金2000元。'
    sent = []

    def handler(request):
        body = json.loads(request.content)
        if body['response_format']['json_schema']['name'] == 'document_draft':
            sent.append(body['messages'])
            draft = rejected if len(sent) == 1 or rejected in request.content.decode() else corrected
            return deepseek_response(json.dumps({'facts': facts, 'request': draft}, ensure_ascii=False))
        review = json.loads(body['messages'][1]['content'])
        units = []
        for unit in review['units']:
            available = [s for s in review['sources'] if s['source_id'] in unit['allowed_source_ids']]
            refs = [e['excerpt_id'] for s in available for e in s['excerpts']]
            units.append({'unit_id': unit['unit_id'], 'status': 'supported', 'references': refs,
                          'category': None, 'explanation': '措辞保留原请求。'})
        return deepseek_response(json.dumps({'units': units, 'unresolved_needs': [], 'comparisons': []}))

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key='fixture', model='XingChenAGI/Xing4.1-Preview',
                base_url='https://api.siliconflow.cn/v1', client=client, content_review_enabled=True)
            packet = DocumentDraftPacket(kind='factual_statement', tone='plain', facts=facts, output_format='communication',
                document_use='negotiation', request='请写两句微信，向房东索要书面押金扣款明细，询问什么时候可以发给我。')
            result = await provider.generate_document(packet)
            assert result.request == corrected

    asyncio.run(exercise())
    assert len(sent) == 2
    assert sent[1][:-1] == sent[0]
    assert '少于用户要求的2句' in sent[1][-1]['content']
    assert rejected not in sent[1][-1]['content']


@pytest.mark.parametrize('has_partial_content', [False, True])
def test_zero_price_document_review_retries_once_only_before_the_first_content(has_partial_content):
    from app.providers.content_review import ContentReviewUnavailable
    from app.providers.document_drafting import DocumentDraftPacket

    stages = []

    class InterruptedReview(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"{"}}]}\n\n'
            raise httpx.ReadTimeout('upstream stopped after sending content')

    def handler(request):
        wire = json.loads(request.content)
        stage = wire['response_format']['json_schema']['name']
        stages.append((stage, wire.get('stream', False)))
        if stage == 'document_draft':
            return deepseek_response(json.dumps({'facts': '已交还钥匙。', 'request': '请提供书面交接记录。'}))
        if len(stages) == 2:
            if has_partial_content:
                return httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=InterruptedReview())
            raise httpx.ReadTimeout('upstream did not start', request=request)
        packet = json.loads(wire['messages'][1]['content'])
        sources = {source['source_id']: source for source in packet['sources']}
        units = []
        for unit in packet['units']:
            refs = [ref for sid in unit['allowed_source_ids'] for ref in sources[sid]['excerpts']]
            units.append({'unit_id': unit['unit_id'], 'status': 'supported', 'category': None,
                          'references': [ref['excerpt_id'] for ref in refs], 'explanation': '原文支持。'})
        return deepseek_response(json.dumps({'units': units, 'comparisons': [], 'unresolved_needs': []}))

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key='fixture', model='nvidia/nemotron-3.5-super-vl:free',
                base_url='https://openrouter.ai/api/v1', client=client, content_review_enabled=True)
            packet = DocumentDraftPacket(kind='factual_statement', tone='plain', document_use='negotiation',
                output_format='communication', facts='已交还钥匙。', request='请提供书面交接记录。')
            if has_partial_content:
                with pytest.raises(ContentReviewUnavailable):
                    await provider.generate_document(packet)
                return
            result = await provider.generate_document(packet)
            assert result.request == '请提供书面交接记录。'

    asyncio.run(exercise())
    expected = [('document_draft', False), ('content_review', True)]
    assert stages == (expected if has_partial_content else [*expected, ('content_review', True)])


def test_consultation_grounding_retry_starts_from_original_sources():
    from app.agent.errors import ProviderOutputError

    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return deepseek_response('{"ok":true}')

    def validate(content, usage, request_id):
        if len(sent) == 1:
            raise ProviderOutputError('正文超出事实或依据边界，需要重新成稿')
        return content

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key='fixture', model='XingChenAGI/Xing4.1-Preview',
                                                base_url='https://api.siliconflow.cn/v1', client=client)
            await provider._request_structured({'model': provider.model,
                'messages': [{'role': 'user', 'content': '本轮原始来源'}]}, validate, attempts=2)

    asyncio.run(exercise())
    assert sent[1]['messages'][0]['content'] == '本轮原始来源'
    assert all(message['role'] != 'assistant' for message in sent[1]['messages'])
    assert '每处条号都写全法律名称' in sent[1]['messages'][-1]['content']


@pytest.mark.parametrize("url", [
    "http://api.openai.com/v1", "https://127.0.0.1/v1", "https://[::1]/v1",
    "https://localhost/v1", "https://169.254.169.254/v1", "https://unlisted.example/v1",
    "https://api.openai.com.evil.example/v1", "https://user:secret@api.openai.com/v1",
    "https://api.openai.com:444/v1", "https://api.openai.com/v1?api_key=secret",
    "https://api.openai.com/v1#secret", "https://api.openai.com/../../v1",
    "https://api.openai.com/v1/chat/completions", "https://api.openai.com/%2e%2e/v1",
    "https://ps.air-outer.com/v1", "https://openrouter.ai/api/v1",
    "https://api.openai.com/compatible-mode/v1",
    "https://maas.qianwenaiapi.com/compatible-mode/v1/../../v1",
])
def test_custom_url_is_rejected_before_any_network(url):
    with pytest.raises(RequestInputError):
        validate_custom_base_url(url, Settings(_env_file=None))


@pytest.mark.parametrize("url,expected", [
    ("https://api.openai.com/v1/", "https://api.openai.com/v1"),
    ("https://api.deepseek.com", "https://api.deepseek.com"),
    ("https://maas.qianwenaiapi.com/compatible-mode/v1/", "https://maas.qianwenaiapi.com/compatible-mode/v1"),
])
def test_custom_base_url_accepts_only_configured_https_hosts(url, expected):
    assert validate_custom_base_url(url, Settings(_env_file=None)) == expected


@pytest.mark.parametrize("model,token_key", [("gpt-6.1-sol", "max_completion_tokens"), ("custom-chat", "max_tokens")])
def test_compatible_request_omits_vendor_parameters_and_caps_output(model, token_key):
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        assert request.headers["Authorization"] == "Bearer test-user-secret"
        return deepseek_response('{"ok":true}')
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key="test-user-secret", model=model, base_url="https://api.openai.com/v1", client=client)
            assert await provider.test_connection()
    asyncio.run(exercise())
    assert len(bodies) == 1
    assert "thinking" not in bodies[0] and "temperature" not in bodies[0]
    assert bodies[0][token_key] == 512
    assert bodies[0]["model"] == model


def test_custom_deepseek_probe_explicitly_disables_default_thinking():
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        return deepseek_response('{"ok":true}')
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await OpenAICompatibleProvider(api_key="offline-fixture-key", model="deepseek-flash", base_url="https://api.deepseek.com", client=client).test_connection()
    asyncio.run(exercise())
    assert bodies[0]["thinking"] == {"type": "disabled"}


def test_zhipu_uses_free_model_standard_endpoint_and_non_thinking_json():
    from app.providers.zhipu import ZhipuProvider
    bodies = []
    def handler(request):
        assert str(request.url) == 'https://open.bigmodel.cn/api/paas/v4/chat/completions'
        bodies.append(json.loads(request.content))
        return deepseek_response('{"ok":true}')
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            assert await ZhipuProvider(api_key='test-zhipu-only', client=client).test_connection()
    asyncio.run(exercise())
    assert bodies[0]['model'] == 'glm-4.7-flash'
    assert bodies[0]['thinking'] == {'type': 'disabled'}
    assert bodies[0]['response_format'] == {'type': 'json_object'}


@pytest.mark.parametrize('enabled', [False, True])
def test_siliconflow_xing_respects_requested_thinking_mode(enabled):
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        return deepseek_response('{"ok":true}')
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key='offline-fixture-key',
                model='XingChenAGI/Xing4.0-29B', base_url='https://api.siliconflow.cn/v1',
                reasoning_enabled=enabled, client=client)
            assert await provider.test_connection()
    asyncio.run(exercise())
    assert bodies[0]['enable_thinking'] is enabled
    if enabled:
        assert bodies[0]['thinking_budget'] == 2048
    else:
        assert 'thinking_budget' not in bodies[0]
    assert 'reasoning' not in bodies[0] and 'thinking' not in bodies[0]


@pytest.mark.parametrize('temperature', [0, 0.1])
def test_siliconflow_xing_preserves_task_sampling_temperature(temperature):
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        return deepseek_response('{"ok":true}')
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key='offline-fixture-key',
                model='XingChenAGI/Xing4.0-29B', base_url='https://api.siliconflow.cn/v1', client=client)
            await provider._request({'model': provider.model, 'temperature': temperature,
                'messages': [{'role': 'user', 'content': 'Return JSON.'}], 'max_tokens': 8192})
    asyncio.run(exercise())
    assert bodies[0]['temperature'] == temperature
    assert bodies[0]['max_tokens'] == 8192
    assert bodies[0]['enable_thinking'] is False


@pytest.mark.parametrize('host,model,expected', [
    ('api.siliconflow.cn', 'XingChenAGI/Xing4.0-29B', 'json_schema'),
    ('api.siliconflow.cn', 'other-model', 'json_object'),
    ('api.openai.com', 'XingChenAGI/Xing4.0-29B', 'json_object'),
])
def test_document_output_contract_is_sent_only_on_verified_route(host, model, expected):
    from app.providers.document_drafting import DocumentDraftPacket, DocumentProse
    sent = []
    def handler(request):
        sent.append(json.loads(request.content))
        return deepseek_response('{"facts":"已付200元，尚未交付。","request":"请退还200元。"}')
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key='fixture',model=model,base_url=f'https://{host}/v1',client=client)
            result = await provider.generate_document(DocumentDraftPacket(kind='refund_request',tone='plain',
                facts='已付200元，尚未交付。',request='请退还200元。'))
            assert result.request == '请退还200元。'
    asyncio.run(exercise())
    actual = sent[0]['response_format']
    assert actual['type'] == expected
    if expected == 'json_schema':
        assert actual['json_schema']['strict'] is True
        assert actual['json_schema']['schema'] == DocumentProse.model_json_schema()
    assert len(sent) == 1


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("model", ["qwen3.8-27b", "deepseek-v4-pro-0813"])
def test_qianwen_profile_controls_thinking_without_openrouter_fields(enabled, model):
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        return deepseek_response('{"ok":true}')
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key="offline-fixture-key", model=model,
                base_url="https://maas.qianwenaiapi.com/compatible-mode/v1", reasoning_enabled=enabled, client=client)
            assert await provider.test_connection()
    asyncio.run(exercise())
    assert bodies[0]["enable_thinking"] is enabled
    assert "reasoning" not in bodies[0] and "thinking" not in bodies[0]
    assert bodies[0]["max_tokens"] == (2048 if enabled or model.startswith("deepseek") else 512)


def test_platform_deepseek_on_qianwen_uses_gateway_thinking_control():
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        return deepseek_response('{"ok":true}')
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = DeepSeekProvider(api_key="offline-fixture-key", model="deepseek-v4-pro-0813",
                base_url="https://maas.qianwenaiapi.com/compatible-mode/v1", client=client)
            await provider._request({"model": provider.model,
                "messages": [{"role": "user", "content": "ping"}]})
    asyncio.run(exercise())
    assert bodies[0]["enable_thinking"] is False
    assert "thinking" not in bodies[0]


def test_qianwen_kimi_probe_uses_verified_non_thinking_route():
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        return deepseek_response('{"ok":true}')
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key="offline-fixture-key", model="kimi-k3",
                base_url="https://maas.qianwenaiapi.com/compatible-mode/v1", reasoning_enabled=False, client=client)
            assert await provider.test_connection()
    asyncio.run(exercise())
    assert bodies[0]["enable_thinking"] is False and "thinking" not in bodies[0]
    assert bodies[0]["max_tokens"] == 2048


def test_custom_provider_keeps_the_shared_fact_whitelist():
    async def exercise():
        def handler(request):
            return deepseek_response(json.dumps({"scenario_id": "deposit_deduction", "facts": {"not_a_slot": "invented"}, "unknown_slots": [], "confidence": 0.99}))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key="test", model="gpt-6.1-sol", base_url="https://api.openai.com/v1", client=client)
            with pytest.raises(ProviderError):
                await provider.extract_facts("房东不退押金", EXTRACTION_CONTEXT)
    asyncio.run(exercise())


@pytest.mark.parametrize("status", [302, 401, 429, 500])
def test_custom_auth_errors_never_retry_follow_redirects_or_echo_upstream_secret(status):
    calls = []
    async def exercise():
        def handler(request):
            calls.append(request)
            return httpx.Response(status, json={"error": "test-user-secret"}, headers={"Location": "http://127.0.0.1/"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key="test-user-secret", model="gpt-6.1-sol", base_url="https://api.openai.com/v1", client=client)
            with pytest.raises(ProviderError) as error:
                await provider.test_connection()
            assert "test-user-secret" not in str(error.value)
    asyncio.run(exercise())
    assert len(calls) == 1


def test_openrouter_free_model_enables_reasoning_without_leaking_it_to_text():
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "response-safe", "choices": [{"message": {
            "content": '{"ok":true}', "reasoning_details": [{"type": "reasoning.text", "text": "not an answer"}],
        }}]})
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key="offline-fixture-key", model="xingchen-agi/xing4.0-29b-a4b:free", base_url="https://openrouter.ai/api/v1", reasoning_enabled=True, client=client)
            assert await provider.test_connection()
    asyncio.run(exercise())
    assert bodies[0]["reasoning"] == {"enabled": True, "effort": "low"}
    assert bodies[0]["max_tokens"] == 2048


@pytest.mark.parametrize("field", ["id", "content", "escaped_content"])
def test_even_successful_upstream_cannot_echo_credential_into_history(field):
    async def exercise():
        def handler(request):
            body = {"id": "request-safe", "choices": [{"message": {"content": '{"ok":true}'}}]}
            if field == "id":
                body["id"] = "private-user-api-sentinel"
            elif field == "content":
                body["choices"][0]["message"]["content"] = '{"ok":true,"leak":"private-user-api-sentinel"}'
            else:
                body["choices"][0]["message"]["content"] = '{"ok":true,"leak":"pr\\u0069vate-user-api-sentinel"}'
            return httpx.Response(200, json=body)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key="private-user-api-sentinel", model="custom-chat", base_url="https://api.openai.com/v1", client=client)
            with pytest.raises(ProviderError) as error:
                await provider.test_connection()
            assert "private-user-api-sentinel" not in str(error.value)
            assert "安全校验" in str(error.value)
    asyncio.run(exercise())


def test_concurrent_request_providers_keep_headers_models_and_endpoints_isolated():
    seen = []
    async def handler(request):
        await asyncio.sleep(0)
        seen.append((str(request.url), request.headers["authorization"], json.loads(request.content)["model"]))
        return deepseek_response('{"ok":true}')
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            first = OpenAICompatibleProvider(api_key="isolated-user-one", model="first-chat", base_url="https://api.openai.com/v1", client=client)
            second = OpenAICompatibleProvider(api_key="isolated-user-two", model="second-chat", base_url="https://openrouter.ai/api/v1", client=client)
            assert await asyncio.gather(first.test_connection(), second.test_connection()) == [True, True]
    asyncio.run(exercise())
    assert sorted(seen) == sorted([
        ("https://api.openai.com/v1/chat/completions", "Bearer isolated-user-one", "first-chat"),
        ("https://openrouter.ai/api/v1/chat/completions", "Bearer isolated-user-two", "second-chat"),
    ])


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]", "https://api.openai.com", "example.local", "wildcard.*.com", "a..com"])
def test_operator_host_permission_cannot_be_configured_as_ip_or_wildcard(host):
    with pytest.raises(ValueError):
        Settings(_env_file=None, custom_llm_allowed_hosts=host)


def test_qianwen_kimi_fast_route_and_glm_required_reasoning():
    from app.providers.qwen import QwenProvider
    for model, expected in (("kimi-k3", False), ("glm-5.3", True)):
        provider = QwenProvider(api_key="test-only", model=model, base_url="https://maas.qianwenaiapi.com/compatible-mode/v1")
        body = provider._prepare_request_payload({"model": model, "max_tokens": 8192})
        assert body.get("enable_thinking") is expected


def test_platform_flash_preserves_low_sampling_but_kimi_does_not_receive_unsupported_temperature():
    from app.providers.qwen import QwenProvider
    for model in ('qwen3.8-flash', 'kimi-k3', 'glm-5.3'):
        provider = QwenProvider(api_key='test-only', model=model,
                                base_url='https://maas.qianwenaiapi.com/compatible-mode/v1')
        body = provider._prepare_request_payload({'model': model, 'temperature': 0.1})
        if model == 'qwen3.8-flash':
            assert body['temperature'] == 0.1
        else:
            assert 'temperature' not in body


def test_platform_flash_structured_tools_require_grounded_output_fields():
    from app.providers.qwen import QwenProvider
    from app.providers.material_analysis import MaterialAnalysisProse
    schema = MaterialAnalysisProse.model_json_schema()
    for model in ('qwen3.8-flash', 'kimi-k3'):
        provider = QwenProvider(api_key='test-only', model=model)
        format = provider._json_response_format(schema, name='material_review')
        if model == 'qwen3.8-flash':
            assert format['type'] == 'json_schema'
            definition = format['json_schema']['schema']['$defs']['AnalysisFinding']
            assert 'paragraph' in definition['required']
            assert definition['additionalProperties'] is False
            assert 'statute_refs' in definition['required']
        else:
            assert format == {'type': 'json_object'}
    assert 'statute_refs' not in schema['$defs']['AnalysisFinding']['required']


def test_flash_material_schema_keeps_one_description_per_actual_source():
    from app.providers.qwen import QwenProvider
    from app.tools.ai_materials import prepare_material_analysis
    from tests.test_ai_material_analysis import source, prose
    packet, _ = prepare_material_analysis(source(), task='materials')
    sent = []
    def handler(request):
        sent.append(json.loads(request.content))
        return deepseek_response(json.dumps(prose(packet), ensure_ascii=False))
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await QwenProvider(api_key='test-only', model='qwen3.8-flash', client=client).analyze_materials(packet)
    asyncio.run(exercise())
    schema = sent[0]['response_format']['json_schema']['schema']
    assert schema['properties']['sources']['maxItems'] == len(packet.sources)
    assert schema['properties']['sources']['minItems'] == len(packet.sources)
    finding = schema['$defs']['AnalysisFinding']['properties']
    description = schema['$defs']['SourceDescription']['properties']
    assert finding['source_id']['enum'] == description['source_id']['enum'] == ['pasted-text']
    assert finding['paragraph']['enum'] == description['paragraphs']['items']['enum'] == [1, 2, 3]


def test_supported_openrouter_continuation_sends_bounded_schema_and_still_validates_output():
    from tests.test_providers import continuation_context
    sent = []
    answer = {'route':'same_case', 'scenario_id':'return_refused', 'facts':{},
        'cleared_slots':[], 'answer':'继续核对订单和商家回复。',
        'action_refs':[], 'citation_refs':[], 'confidence':.9}
    def handler(request):
        sent.append(json.loads(request.content))
        return deepseek_response(json.dumps(answer, ensure_ascii=False))
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key='test-only',
                model='nvidia/nemotron-3.5-super-vl:free', base_url='https://openrouter.ai/api/v1', client=client)
            result = await provider.continue_case('商家还是不回复', continuation_context())
            assert result.answer == answer['answer']
            answer['action_refs'] = ['A999']
            with pytest.raises(ProviderError):
                await provider.continue_case('商家还是不回复', continuation_context())
    asyncio.run(exercise())
    schema = sent[0]['response_format']['json_schema']['schema']
    assert schema['additionalProperties'] is False
    assert schema['properties']['action_refs']['maxItems'] == 3
    assert schema['properties']['citation_refs']['maxItems'] == 3
    assert not {'provider', 'model', 'usage', 'request_id'} & schema['properties'].keys()
