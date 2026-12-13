"""Bind unambiguous short replies only to explicitly pending questions."""
from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.agent.progression import more_precise_question
from app.playbooks.schema import Playbook

_NUMBER = re.compile(r'(?:(?:人民币|[￥¥])\s*)?((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*(?:元|块钱|块)?[。.!！]?')
_YES = frozenset({'有', '有的', '是', '是的', '对', '对的'})
_NO = frozenset({'没有', '没', '无', '否', '不是', '不是的'})
DISPOSAL_CONSENT_QUESTION = '你有没有同意这次丢弃？'


def bind_disposal_short_answer(message: str, *, previous_response: Mapping[str, Any], topic_id: str) -> str:
    coverage = previous_response.get('coverage')
    guidance = previous_response.get('guidance')
    if (previous_response.get('turn_kind') != 'unverified_guidance'
        or not isinstance(coverage, Mapping) or coverage.get('mode') != 'unverified_guidance'
        or coverage.get('topic_id') != topic_id
        or not isinstance(guidance, Mapping)
        or guidance.get('next_question') != DISPOSAL_CONSENT_QUESTION):
        return message
    text = unicodedata.normalize('NFKC', message).strip().rstrip('。.!！').strip()
    if text in {'没有', '没', '没同意', '不同意'}:
        return '我没有同意这次丢弃零件'
    if text in {'不记得', '记不清', '不确定'}:
        return '我不确定有没有同意这次丢弃零件'
    return message


@dataclass(frozen=True)
class PendingAnswer:
    facts: dict[str, Any]
    remainder: str = ''
    ambiguous_questions: tuple[str, ...] = ()


def bind_pending_short_answer(
    message: str, *, playbook: Playbook, previous_response: Mapping[str, Any],
    previous_facts: Mapping[str, Any],
) -> dict[str, Any] | None:
    parsed = parse_pending_answer(message, playbook=playbook,
                                  previous_response=previous_response, previous_facts=previous_facts)
    return parsed.facts if parsed is not None else None


def parse_pending_answer(
    message: str, *, playbook: Playbook, previous_response: Mapping[str, Any],
    previous_facts: Mapping[str, Any],
) -> PendingAnswer | None:
    """Keep verified scalar answers separate from additional user prose.

    A previously stored question, rather than model-produced slot names, supplies
    the meaning of "2000" or "没有". A lone value must match exactly one
    pending slot; quick-answer labels must name an actual pending question.
    Normal playbook validation still runs later.
    """
    coverage = previous_response.get('coverage')
    questions = previous_response.get('questions')
    if (previous_response.get('turn_kind') != 'fact_collection'
        or not isinstance(coverage, Mapping) or coverage.get('mode') != 'formal'
        or coverage.get('playbook_id') != playbook.id
        or not isinstance(questions, list) or not 1 <= len(questions) <= 3):
        return None
    text = unicodedata.normalize('NFKC', message).strip()
    pending = []
    for question in questions:
        slots = [slot for slot in playbook.slots.required
                 if previous_facts.get(slot.name) is None and slot.ask
                 and question in (slot.ask, more_precise_question(str(slot.ask), slot_type=slot.type))]
        if len(slots) != 1:
            continue
        pending.append((question, slots[0]))
    candidates = [(question, slot, bound) for question, slot in pending
                  if (bound := _bind_value(text, slot)) is not None]
    if candidates:
        if len(candidates) == 1:
            return PendingAnswer(candidates[0][2])
        return PendingAnswer({}, ambiguous_questions=tuple(question for question, _, _ in candidates))

    # Commas inside a grouped amount are not prose separators.
    answers, seen, remainder = {}, set(), []
    for part in re.split(r'[;；\n]|,(?!\d{3}(?:\D|$))', text):
        label, separator, value = part.strip().partition(':')
        matches = [slot for question, slot in pending
                   if label in _question_labels(question)]
        if not separator or len(matches) != 1:
            if part.strip():
                remainder.append(part.strip())
            continue
        if matches[0].name in seen:
            return None
        slot = matches[0]
        seen.add(slot.name)
        value = value.strip()
        if value in {'不确定', '不清楚', '不知道', '记不清'}:
            continue
        bound = _bind_value(value, slot)
        if bound is None:
            return None
        answers.update(bound)
    return PendingAnswer(answers, '；'.join(remainder)) if seen else None


def _question_labels(question: str) -> set[str]:
    """Mirror the displayed quick-answer title without inferring a new slot."""
    full = unicodedata.normalize('NFKC', question).strip().rstrip('？?。！! ')
    clean = re.sub(r'^[0-9一二三四五六七八九十]+[.、\s]*', '', full)
    clean = re.sub(r'^(?:请问|请确认|请说明|请提供|麻烦说明|麻烦提供)[:：\s]*', '', clean)
    title = re.sub(r'(?:的具体金额|的金额|金额|费用)?(?:是多少元|是多少钱|是多少|多大|多少)?$', '', clean)
    return {full, title if len(title) >= 2 else clean}


def _bind_value(text: str, slot: Any) -> dict[str, Any] | None:
    if slot.type == 'enum':
        answer = text.rstrip('。.!！').strip()
        matches = [value for value, labels in slot.value_labels.items() if answer in labels]
        if len(matches) == 1:
            return {slot.name: matches[0]}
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
