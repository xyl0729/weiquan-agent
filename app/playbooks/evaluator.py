from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.playbooks.schema import (
    Condition,
    Playbook,
    condition_slot_names,
    validate_facts,
)


_MISSING = object()


class ConditionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    matched: bool
    inputs: list[str] = Field(default_factory=list)


class RuleMatch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str
    matched: bool
    inputs: list[str]
    verdict: str | None = None
    key_point: str | None = None


class EvaluationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    verdict: str
    verdict_label: str
    status: str
    selected_rule_id: str
    key_point: str
    facts: dict[str, Any]
    matches: list[RuleMatch]


def evaluate_condition(
    condition: Condition,
    facts: Mapping[str, Any],
    *,
    unknown_slots: frozenset[str] | set[str] = frozenset(),
) -> ConditionResult:
    inputs = condition_slot_names(condition)
    truth = _evaluate_truth(condition, facts, unknown_slots=unknown_slots)
    return ConditionResult(matched=(truth is True), inputs=inputs)


def _evaluate_truth(
    condition: Condition,
    facts: Mapping[str, Any],
    *,
    unknown_slots: frozenset[str] | set[str],
) -> bool | None:
    """Three-valued condition evaluation (True / False / None=unknown).

    Using Kleene 3-valued logic prevents missing optional/required slots from
    falsely flipping to True under `not:`, while allowing an `any:` branch
    whose own slots are known and satisfied to succeed even when a sibling
    branch references a missing slot.
    """
    if condition.exists is not None:
        if condition.exists in unknown_slots:
            return None
        value = facts.get(condition.exists, _MISSING)
        return value is not _MISSING and value is not None
    if condition.eq is not None:
        return _binary_truth(
            condition.eq.slot,
            condition.eq.value,
            facts,
            lambda left, right: left == right,
            unknown_slots=unknown_slots,
        )
    if condition.neq is not None:
        return _binary_truth(
            condition.neq.slot,
            condition.neq.value,
            facts,
            lambda left, right: left != right,
            unknown_slots=unknown_slots,
        )
    if condition.in_ is not None:
        slot = condition.in_.slot
        if slot in unknown_slots:
            return None
        value = facts.get(slot, _MISSING)
        if value is _MISSING or value is None:
            return None
        return value in condition.in_.values
    if condition.gte is not None:
        return _ordered_truth(
            condition.gte.slot,
            condition.gte.value,
            facts,
            greater=True,
            unknown_slots=unknown_slots,
        )
    if condition.lte is not None:
        return _ordered_truth(
            condition.lte.slot,
            condition.lte.value,
            facts,
            greater=False,
            unknown_slots=unknown_slots,
        )
    if condition.contains is not None:
        slot = condition.contains.slot
        if slot in unknown_slots:
            return None
        value = facts.get(slot, _MISSING)
        if value is _MISSING or value is None:
            return None
        try:
            return condition.contains.value in value
        except TypeError:
            return False
    if condition.all_ is not None:
        results = [
            _evaluate_truth(child, facts, unknown_slots=unknown_slots)
            for child in condition.all_
        ]
        if any(item is False for item in results):
            return False
        if all(item is True for item in results):
            return True
        return None
    if condition.any_ is not None:
        results = [
            _evaluate_truth(child, facts, unknown_slots=unknown_slots)
            for child in condition.any_
        ]
        if any(item is True for item in results):
            return True
        if all(item is False for item in results):
            return False
        return None
    if condition.not_ is not None:
        child = _evaluate_truth(
            condition.not_,
            facts,
            unknown_slots=unknown_slots,
        )
        return None if child is None else (not child)
    raise ValueError("条件没有可执行操作符")


def evaluate_playbook(
    playbook: Playbook,
    facts: dict[str, Any],
    *,
    allow_missing: bool = False,
) -> EvaluationResult:
    """allow_missing=True 时缺失槽位不再报错：依赖缺失槽位的分支视为未知，
    若某条规则的已知分支已充分满足则可命中，否则落到保守默认规则。"""
    validated = validate_facts(playbook, facts, apply_defaults=True)
    missing = frozenset(validated.missing_required)
    if missing and not allow_missing:
        joined = ", ".join(validated.missing_required)
        raise ValueError(f"规则求值前仍缺少必填槽位: {joined}")

    matches: list[RuleMatch] = []
    selected = None
    for rule in playbook.rules:
        if rule.default:
            matched = selected is None
            result = ConditionResult(matched=matched, inputs=[])
        elif selected is None:
            result = evaluate_condition(
                rule.when,  # type: ignore[arg-type]
                validated.facts,
                unknown_slots=missing,
            )
            matched = result.matched
        else:
            continue

        match = RuleMatch(
            rule_id=rule.id,
            matched=matched,
            inputs=result.inputs,
            verdict=rule.verdict if matched else None,
            key_point=rule.key_point if matched else None,
        )
        matches.append(match)
        if matched:
            selected = rule
            break

    if selected is None:
        raise ValueError("Playbook 没有可用的默认规则")
    verdict = playbook.verdict_by_code[selected.verdict]
    return EvaluationResult(
        verdict=verdict.code,
        verdict_label=verdict.label,
        status=verdict.status,
        selected_rule_id=selected.id,
        key_point=selected.key_point,
        facts=validated.facts,
        matches=matches,
    )


def matching_escalations(
    playbook: Playbook,
    facts: Mapping[str, Any],
) -> list[str]:
    return [
        item.message
        for item in playbook.escalation
        if evaluate_condition(item.when, facts).matched
    ]


def _binary_truth(
    slot: str,
    expected: Any,
    facts: Mapping[str, Any],
    operation: Any,
    *,
    unknown_slots: frozenset[str] | set[str],
) -> bool | None:
    if slot in unknown_slots:
        return None
    value = facts.get(slot, _MISSING)
    if value is _MISSING or (value is None and expected is not None):
        return None
    return bool(operation(value, expected))


def _ordered_truth(
    slot: str,
    expected: Any,
    facts: Mapping[str, Any],
    *,
    greater: bool,
    unknown_slots: frozenset[str] | set[str],
) -> bool | None:
    if slot in unknown_slots:
        return None
    value = facts.get(slot, _MISSING)
    if value is _MISSING or value is None:
        return None
    try:
        return bool(value >= expected if greater else value <= expected)
    except TypeError:
        return False
