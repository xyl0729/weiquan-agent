"""Request-scoped compatible JSON chat; no credential/profile persistence."""
from __future__ import annotations

import json
from urllib.parse import urlsplit

from app.agent.errors import ProviderError, ProviderOutputError, RequestInputError
from app.config import Settings
from app.providers.deepseek import DeepSeekProvider


def validate_custom_base_url(value: str, settings: Settings) -> str:
    try:
        raw = value.strip()
        url = urlsplit(raw)
        if (any(ord(char) < 33 for char in raw) or url.scheme != "https"
            or not url.hostname or url.hostname not in settings.custom_llm_hosts
            or url.username is not None or url.password is not None
            or url.port not in (None, 443) or url.query or url.fragment
            or url.path.rstrip("/") not in (
                {"", "/v1", "/api/v1", "/compatible-mode/v1"}
                if url.hostname == "maas.qianwenaiapi.com" else {"", "/v1", "/api/v1"}
            )):
            raise ValueError()
        return f"https://{url.hostname}{url.path.rstrip('/')}"
    except (ValueError, TypeError, AttributeError):
        raise RequestInputError("接口地址需为已获许可域名的HTTPS地址及受支持的API路径") from None


class OpenAICompatibleProvider(DeepSeekProvider):
    name = "custom"

    def __init__(self, *, reasoning_enabled=False, **kwargs):
        kwargs.setdefault("max_retries", 0)
        super().__init__(**kwargs)
        self._host = urlsplit(kwargs.get("base_url", "")).hostname
        self._reasoning_enabled = bool(reasoning_enabled)

    def _prepare_request_payload(self, payload):
        body = dict(payload)
        body.pop("thinking", None)
        if not (self._host == 'api.siliconflow.cn' and self.model == 'XingChenAGI/Xing4.0-29B'):
            body.pop("temperature", None)
        maximum = min(body.pop("max_tokens", 8192), 8192)
        if self._host == "api.deepseek.com":
            body["thinking"] = {"type": "disabled"}
        if self._host == "maas.qianwenaiapi.com" and self.model.startswith(("qwen", "deepseek-v4", "kimi-k3")):
            body["enable_thinking"] = self._reasoning_enabled
        if self._host == 'api.siliconflow.cn' and self.model == 'XingChenAGI/Xing4.0-29B':
            body['enable_thinking'] = self._reasoning_enabled
            if self._reasoning_enabled:
                body['thinking_budget'] = 2048
        if self._host == "openrouter.ai":
            body["reasoning"] = {"enabled": self._reasoning_enabled}
            if self._reasoning_enabled:
                body["reasoning"]["effort"] = "low"
            body["max_tokens"] = maximum
        elif self.model.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4")):
            body["max_completion_tokens"] = maximum
            body["reasoning_effort"] = "low"
        else:
            body["max_tokens"] = maximum
        return body

    def _json_response_format(self, schema, *, name):
        if (self._host == 'api.siliconflow.cn' and self.model == 'XingChenAGI/Xing4.0-29B'
                and name == 'document_draft'):
            return {'type':'json_schema', 'json_schema':{'name':name, 'strict':True, 'schema':schema}}
        if (self._host == 'openrouter.ai' and self.model == 'nvidia/nemotron-3.5-super-vl:free'
                and name == 'case_continuation'):
            return {'type':'json_schema', 'json_schema':{'name':name, 'strict':True, 'schema':schema}}
        return super()._json_response_format(schema, name=name)

    @staticmethod
    def _raise_for_status(response):
        if response.status_code in (402, 403, 429):
            try:
                body = response.json()
            except ValueError:
                body = None
            error = body.get('error') if isinstance(body, dict) else None
            if isinstance(error, dict) and error.get('code') == 'insufficient_quota':
                raise ProviderError('provider_rejected', '当前模型可用额度已用尽，请选择仍有免费额度的模型；不会自动切换付费。')
        if 300 <= response.status_code < 400:
            raise ProviderError("provider_rejected", "接口发生重定向，请核对Base URL")
        if response.status_code in (401, 403):
            raise ProviderError("provider_rejected", "接口认证未通过，请核对密钥及接口访问权限")
        if response.status_code == 429:
            raise ProviderError("provider_rate_limited", "接口触发限流，请稍后重试", retryable=True)
        return DeepSeekProvider._raise_for_status(response)

    def _verify_parsed_output(self, content, usage, request_id):
        secret = self._api_key.get_secret_value() if self._api_key is not None else ""
        # Structured JSON can disguise a credential with unicode escapes. Check
        # decoded values before extraction/composition may store them as text.
        try:
            decoded = json.dumps(json.loads(content), ensure_ascii=False)
        except (ValueError, TypeError):
            decoded = content
        if secret and (secret in content or secret in decoded or secret in (request_id or "")):
            error = ProviderOutputError("接口返回内容未通过安全校验")
            error.usage = usage
            raise error

    def _parse_response(self, response, *, max_output_tokens=None):
        return super()._parse_response(response, max_output_tokens=max_output_tokens)

    async def test_connection(self):
        async def probe():
            content, _, _ = await self._request({
                "model": self.model,
                "messages": [{"role": "user", "content": 'Return exactly one JSON object: {"ok":true}.'}],
                "response_format": {"type": "json_object"},
                "max_tokens": 2048 if self._reasoning_enabled or (
                    self._host == "maas.qianwenaiapi.com" and not self.model.startswith("qwen")
                ) else 512,
            })
            try:
                if json.loads(content) != {"ok": True}:
                    raise ValueError()
            except (ValueError, TypeError):
                raise ProviderOutputError("接口已响应，但未通过所需的JSON输出检查") from None
            return True
        return await self._run_provider_call(probe, timeout_seconds=min(20, self._total_timeout))


def build_custom_provider(profile, settings: Settings, *, executor=None, client=None):
    if not settings.custom_llm_enabled:
        raise RequestInputError("当前服务未开放自有API")
    return OpenAICompatibleProvider(
        content_review_enabled=True,
        api_key=profile.api_key, model=profile.model,
        base_url=validate_custom_base_url(profile.base_url, settings),
        reasoning_enabled=profile.reasoning_enabled,
        timeout_seconds=settings.llm_timeout_seconds,
        total_timeout_seconds=settings.llm_total_timeout_seconds,
        first_content_timeout_seconds=settings.llm_stream_first_content_timeout_seconds,
        content_idle_timeout_seconds=settings.llm_stream_content_idle_timeout_seconds,
        review_budget_reserve_seconds=settings.llm_review_budget_reserve_seconds,
        min_attempt_window_seconds=settings.llm_min_attempt_window_seconds,
        max_retries=0,
        executor=executor, client=client,
    )
