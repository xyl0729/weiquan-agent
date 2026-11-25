"""Server-configured Qwen, sharing strict fact and grounded-answer validation."""
from copy import deepcopy

from app.providers.custom import OpenAICompatibleProvider


QWEN_PLATFORM_MODELS = {
    "qwen_flash": "qwen3.8-flash",
    "qwen_glm": "glm-5.3",
    "qwen_kimi": "kimi-k3",
}
_QWEN_MODEL_HEALTH_KEYS = {
    model: provider_id
    for provider_id, model in QWEN_PLATFORM_MODELS.items()
}


class QwenProvider(OpenAICompatibleProvider):
    name = "qwen"

    def __init__(self, **kwargs):
        # Gateway thinking controls remain model-specific.
        if kwargs.get("health_provider_id") is None:
            model = str(kwargs.get("model", ""))
            kwargs["health_provider_id"] = _QWEN_MODEL_HEALTH_KEYS.get(
                model,
                self.name,
            )
        super().__init__(reasoning_enabled=False, **kwargs)

    def _prepare_request_payload(self, payload):
        body = super()._prepare_request_payload(payload)
        if self._host == 'maas.qianwenaiapi.com' and self.model == 'glm-5.3':
            body['enable_thinking'] = True
            body['reasoning_effort'] = 'low'
        if self.model.startswith('qwen') and 'temperature' in payload:
            body['temperature'] = payload['temperature']
        return body

    def _json_response_format(self, schema, *, name):
        if self.model != 'qwen3.8-flash':
            return super()._json_response_format(schema, name=name)
        schema = deepcopy(schema)
        def require_fields(node):
            if isinstance(node, dict):
                if node.get('type') == 'object' and 'properties' in node:
                    node['required'] = list(node['properties'])
                    node['additionalProperties'] = False
                for child in node.values():
                    require_fields(child)
            elif isinstance(node, list):
                for child in node:
                    require_fields(child)
        require_fields(schema)
        return {'type': 'json_schema', 'json_schema': {'name': name, 'strict': True, 'schema': schema}}
