"""Decode unambiguous JSON envelopes before task-specific validation."""
import json
import re
from copy import deepcopy
from typing import Any

from app.agent.errors import ProviderOutputError


_FENCED_JSON = re.compile(
    r"^```(?:[a-zA-Z0-9_-]+)?\s*(.*?)\s*```$",
    re.DOTALL,
)


def strict_json_response_format(schema, *, name):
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

    schema = deepcopy(schema)
    require_fields(schema)
    return {'type': 'json_schema', 'json_schema': {'name': name, 'strict': True, 'schema': schema}}


def _reject_non_finite_constant(token: str) -> Any:
    raise ProviderOutputError("JSON包含非有限数值")


def load_json_object(
    content: str,
    *,
    allow_list_envelope: bool = True,
) -> dict[str, Any]:
    normalized = content.strip()
    fenced = _FENCED_JSON.match(normalized)
    if fenced is not None:
        normalized = fenced.group(1).strip()

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ProviderOutputError('JSON对象包含重复字段，请每个字段只输出一次。')
            result[key] = value
        return result

    try:
        raw = json.loads(
            normalized,
            object_pairs_hook=unique_object,
            parse_constant=_reject_non_finite_constant,
        )
    except json.JSONDecodeError as exc:
        raise ProviderOutputError() from exc
    if allow_list_envelope and isinstance(raw, list) and raw and all(
        isinstance(item, dict) and set(item) == {'field', 'value'}
        and isinstance(item['field'], str) and item['field'] for item in raw
    ):
        fields = [item['field'] for item in raw]
        if len(set(fields)) != len(fields):
            raise ProviderOutputError()
        raw = {item['field']: item['value'] for item in raw}
    elif allow_list_envelope and isinstance(raw, list) and len(raw) == 1 and isinstance(raw[0], dict):
        raw = raw[0]
    if not isinstance(raw, dict):
        raise ProviderOutputError()
    return raw
