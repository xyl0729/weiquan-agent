import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.agent.errors import ProviderOutputError, ProviderUnavailableError
from app.providers.document_drafting import DocumentDraftPacket, validate_composition
from app.providers.fake import FakeProvider
from app.providers.qwen import QwenProvider
from app.tools.ai_documents import DocumentGenerationRequest
from tests.test_providers import deepseek_response


def packet():
    return DocumentDraftPacket(kind='refund_request', tone='plain', facts='我支付了200元，尚未收到商品。', request='请退款200元。')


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
