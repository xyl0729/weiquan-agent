import asyncio
import json

import httpx
import pytest

from app.agent.errors import ProviderError, RequestInputError
from app.config import Settings
from app.providers.custom import OpenAICompatibleProvider, validate_custom_base_url
from app.providers.deepseek import DeepSeekProvider
from tests.test_providers import EXTRACTION_CONTEXT, deepseek_response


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
