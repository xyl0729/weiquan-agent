"""Bind unambiguous scalar replies to a single, still-unanswered formal slot."""
from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping
from typing import Any

from app.agent.progression import more_precise_question
from app.playbooks.schema import Playbook

_NUMBER = re.compile(r'(?:(?:人民币|[￥¥])\s*)?((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*(?:元|块钱|块)?[。.!！]?')
_YES = frozenset({'有', '有的', '是', '是的', '对', '对的'})
_NO = frozenset({'没有', '没', '无', '否', '不是', '不是的'})


def bind_pending_short_answer(
    message: str, *, playbook: Playbook, previous_response: Mapping[str, Any],
    previous_facts: Mapping[str, Any],
) -> dict[str, Any] | None:
    """No binding for a new topic, multiple questions, uncertainty or free prose.

    A previously stored question, rather than model-produced slot names, supplies
    the meaning of "2000" or "没有". Normal playbook validation still runs later.
    """
    coverage = previous_response.get('coverage')
    questions = previous_response.get('questions')
    if (previous_response.get('turn_kind') != 'fact_collection'
        or not isinstance(coverage, Mapping) or coverage.get('mode') != 'formal'
        or coverage.get('playbook_id') != playbook.id
        or not isinstance(questions, list) or len(questions) != 1):
        return None
    slots = [slot for slot in playbook.slots.required
             if previous_facts.get(slot.name) is None and slot.ask
             and questions[0] in (slot.ask, more_precise_question(str(slot.ask), slot_type=slot.type))]
    if len(slots) != 1:
        return None
    slot = slots[0]
    text = unicodedata.normalize('NFKC', message).strip()
    if slot.type in {'number', 'integer'}:
        match = _NUMBER.fullmatch(text)
        # Currency suffixes are meaningful only for a question about money.
        if match is None or (re.search(r'人民币|[￥¥元块]', text) and '元' not in str(slot.ask)):
            return None
        value = float(match[1].replace(',', ''))
        if not math.isfinite(value) or (slot.type == 'integer' and not value.is_integer()):
            return None
        if slot.minimum is not None and value < slot.minimum:
            return None
        if slot.maximum is not None and value > slot.maximum:
            return None
        return {slot.name: int(value) if slot.type == 'integer' else value}
    if slot.type == 'boolean':
        text = text.rstrip('。.!！').strip()
        if text in _YES:
            return {slot.name: True}
        if text in _NO:
            return {slot.name: False}
    return None
