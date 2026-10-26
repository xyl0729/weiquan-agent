import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.agent.errors import ProviderOutputError, ProviderUnavailableError
from app.providers.document_drafting import DocumentDraftPacket, validate_composition
from app.providers.fake import FakeProvider
from app.providers.qwen import QwenProvider
from app.tools.ai_documents import DocumentGenerationRequest, assemble_document
from app.providers.document_drafting import DocumentComposition
from tests.test_providers import deepseek_response


def packet():
    return DocumentDraftPacket(kind='refund_request', tone='plain', facts='我支付了200元，尚未收到商品。', request='请退款200元。')


def test_ai_statement_is_a_deliverable_without_source_dump_or_irrelevant_blanks():
    original = '我在2026年3月9日办了一张健身卡2000元一年的，不到两个月健身房停运，老板不退款。'
    prose = '2026年3月9日，我办理了一张健身卡，费用为2000元一年。不到两个月，健身房停止营业，老板拒绝退款。'
    result = assemble_document(
        DocumentGenerationRequest(kind='factual_statement', facts=original),
        DocumentComposition(facts=prose, request=''),
    )
    assert prose in result['body']
    assert original not in result['body']
    assert '原始填写事实' not in result['body']
    for text in ('事项：', '具体请求：', '涉及金额', '期望处理时间'):
        assert text not in result['body']
    assert result['missing_fields'] == ['接收人', '提交人', '落款日期']
    assert '【待填写：提交人】' in result['body']


def test_ai_refund_preserves_explicit_request_without_inventing_amount_or_deadline():
    request = '请核算并退还未消费部分费用。'
    result = assemble_document(
        DocumentGenerationRequest(kind='refund_request', facts='已支付2000元年费，使用不到两个月后停业。', request=request),
        DocumentComposition(facts='已支付2000元年费，使用不到两个月后停业。', request=request),
    )
    assert request in result['body']
    assert '【待填写：金额】' not in result['body']
    assert '退还2000元' not in result['body']
    assert '期望处理时间' not in result['body']
    assert '金额' not in result['missing_fields']


def test_ai_incomplete_request_is_honest_and_explicit_fields_are_preserved():
    result = assemble_document(
        DocumentGenerationRequest(kind='complaint_letter', facts='商品未交付。', subject='订单交付', amount='200元', deadline='协商后确定'),
        DocumentComposition(facts='商品未交付。', request=''),
    )
    assert '【待填写：具体请求】' in result['body']
    assert '具体请求' in result['missing_fields']
    assert '订单交付' in result['body'] and '200元' in result['body']
    assert '协商后确定' in result['body']


@pytest.mark.parametrize('text', ['请退款300元。', '退款-200元。', '退款伍佰元。', '我是受托律师。', '根据第十条处理。', '访问https://example.com', '<script>ok</script>', '保证胜诉', '律师事务所通知', '退款二百元。', 'sk-secret123456789012345678901234'])
def test_reject_unsupported_or_unsafe_composition(text):
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps({'facts': text, 'request': ''}), packet())


@pytest.mark.parametrize('raw', ['{}', '{"facts": 3,"request":""}', '{"facts":"事实","request":"","title":"律师函"}', 'not json'])
def test_strict_composition_schema(raw):
    with pytest.raises(ProviderOutputError):
        validate_composition(raw, packet())


def test_request_validation_and_complaint_kind():
    assert DocumentGenerationRequest(kind='complaint_letter', facts='已经提交材料').tone == 'plain'
    with pytest.raises(ValidationError):
        DocumentGenerationRequest(kind='refund_request', facts=' ')
    with pytest.raises(ValidationError):
        DocumentGenerationRequest(kind='refund_request', facts='事实', provider_id='qwen', custom_provider=dict(base_url='https://api.deepseek.com', model='model', api_key='fixture-key', data_processing_accepted=True))


def test_fake_never_claims_ai_generation():
    with pytest.raises(ProviderUnavailableError):
        asyncio.run(FakeProvider().generate_document(packet()))


def test_qwen_one_structured_request_and_usage():
    calls = []
    def handler(req):
        calls.append(req)
        return deepseek_response('{"facts":"我支付了200元，尚未收到商品。","request":"请退款200元。"}')
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = QwenProvider(api_key='fixture-key', model='qwen-fixture', base_url='https://maas.qianwenaiapi.com/compatible-mode/v1', client=client)
            result = await provider.generate_document(packet())
            assert result.usage.total_tokens > 0
            assert result.facts == packet().facts
    asyncio.run(run())
    assert len(calls) == 1
    body = json.loads(calls[0].content)
    assert body['response_format'] == {'type': 'json_object'}
    assert body['enable_thinking'] is False
    assert body['messages'][1]['content'].startswith('{')


def test_invalid_output_retains_usage_for_cost_accounting():
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: deepseek_response('{"facts":"新增999元","request":""}'))) as client:
            provider = QwenProvider(api_key='fixture', model='qwen-fixture', client=client)
            with pytest.raises(ProviderOutputError) as exc:
                await provider.generate_document(packet())
            assert exc.value.usage.total_tokens > 0
    asyncio.run(run())


@pytest.mark.parametrize('message', [{}, {'content': None}, {'content': '{"facts":"fixture-key","request":""}'}])
def test_rejected_paid_compatible_response_retains_usage(message):
    async def run():
        body = {'choices':[{'message':message}], 'usage':{'prompt_tokens':10,'completion_tokens':20,'total_tokens':30}}
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200,json=body))) as client:
            provider = QwenProvider(api_key='fixture-key', model='qwen-fixture', client=client)
            with pytest.raises(ProviderOutputError) as exc:
                await provider.generate_document(packet())
            assert exc.value.usage.total_tokens == 30
            assert 'fixture-key' not in str(exc.value)
    asyncio.run(run())
