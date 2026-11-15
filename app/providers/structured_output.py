"""Decode unambiguous JSON envelopes before task-specific validation."""
import json
from typing import Any

from app.agent.errors import ProviderOutputError


def load_json_object(content: str) -> dict[str, Any]:
    normalized = content.strip()
    if normalized.startswith('```') and normalized.endswith('```'):
        normalized = '\n'.join(normalized.splitlines()[1:-1]).strip()
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ProviderOutputError('JSON对象包含重复字段，请每个字段只输出一次。')
            result[key] = value
        return result
    try:
        raw = json.loads(normalized, object_pairs_hook=unique_object)
    except json.JSONDecodeError as exc:
        raise ProviderOutputError() from exc
    if isinstance(raw, list) and raw and all(
        isinstance(item, dict) and set(item) == {'field', 'value'}
        and isinstance(item['field'], str) and item['field'] for item in raw
    ):
        fields = [item['field'] for item in raw]
        if len(set(fields)) != len(fields):
            raise ProviderOutputError()
        raw = {item['field']: item['value'] for item in raw}
    elif isinstance(raw, list) and len(raw) == 1 and isinstance(raw[0], dict):
        raw = raw[0]
    if not isinstance(raw, dict):
        raise ProviderOutputError()
    return raw
