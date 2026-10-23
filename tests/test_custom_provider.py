import asyncio
import json

import httpx
import pytest

from app.agent.errors import ProviderError, RequestInputError
from app.config import Settings
from app.providers.custom import OpenAICompatibleProvider, validate_custom_base_url
from tests.test_providers import EXTRACTION_CONTEXT, deepseek_response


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


@pytest.mark.parametrize("enabled", [False, True])
def test_qianwen_qwen_profile_controls_thinking_without_openrouter_fields(enabled):
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        return deepseek_response('{"ok":true}')
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(api_key="offline-fixture-key", model="qwen3.8-27b",
                base_url="https://maas.qianwenaiapi.com/compatible-mode/v1", reasoning_enabled=enabled, client=client)
            assert await provider.test_connection()
    asyncio.run(exercise())
    assert bodies[0]["enable_thinking"] is enabled
    assert "reasoning" not in bodies[0] and "thinking" not in bodies[0]
    assert bodies[0]["max_tokens"] == (2048 if enabled else 512)


def test_qianwen_kimi_probe_does_not_disable_mandatory_reasoning():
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
    assert "enable_thinking" not in bodies[0] and "thinking" not in bodies[0]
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
