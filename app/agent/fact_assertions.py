from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from app.providers.material_numbers import numeric_anchors


_CLAUSES = re.compile(r"([^,，;；。!?！？\n]+)([,，;；。!?！？\n]*)")
_HYPOTHETICAL = re.compile(r"如果|假如|假设|要是|万一|例如|比如")
_UNCERTAIN = re.compile(r"可能|也许|大概|大约|不确定|不清楚|记不清|不知道")
_QUESTION = re.compile(r"是不是|是否|有没有|能不能|可不可以|多少|何时|为什么|怎么办|怎么|能否|可否|能(?:退|扣|拿|要|证明)|可以(?:退|扣|拿|要)|[吗呢么]$")
_NUMBER = re.compile(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])")
_NEGATED_NUMBER = re.compile(r"(?:不是|并非|不为|不到|不足|不超过|低于|少于|高于|超过|至少|至多|最多|最少|约)[是为共\s]*$|(?:没有|没|未)(?:实际)?扣(?:除|减|款|掉|了|过)?\s*$")
_FACT_CUES = {
    "deposit_amount": ("押金", "保证金"),
    "withheld_amount": ("扣", "不退", "未退"),
    "repair_cost": ("维修", "修理"),
    "purchase_amount": ("价款", "货款", "金额", "价格"),
    "contract_has_deduction_term": ("合同", "约定"),
    "has_checkout_photos": ("照片", "拍照"),
    "landlord_has_receipt": ("发票", "收据", "维修单"),
    "has_written_notice": ("书面", "通知"),
    "landlord_reason": ("理由", "损坏", "损耗", "钉孔", "划痕", "欠费", "退租"),
}
_BOOLEAN_SLOTS = frozenset({
    "contract_has_deduction_term", "has_checkout_photos",
    "landlord_has_receipt", "has_written_notice",
})
_RETRACTION = re.compile(r"撤回|收回|作废|说错|不确认|没确认|未确认|无法确认|不确定|不清楚|记不清|不知道")


def commitment_actions(text: str) -> set[str]:
    """Keep compensation, payment, signatures and waivers separate."""
    patterns = {
        'compensation': r'赔', 'payment': r'支付|付钱|付款',
        'refund': r'退款|退还', 'liability': r'承担|承认',
        'signature': r'签署|签字|签协议', 'waiver': r'放弃',
    }
    return {name for name, pattern in patterns.items() if re.search(pattern, text)}


def _explicit_commitment_choices(message: str) -> list[str]:
    choices: list[str] = []
    for clause in re.split(r'[，,；;。\n]', asserted_text(message)):
        match = re.match(r'\s*(?:但|而|现在|后来)?我(?:们)?(?:已(?:经)?)?(?:愿意|同意|自愿|决定|答应|接受|想要|想|希望|会)(?:先)?(.+)', clause)
        if match:
            choice = re.split(r'但|不过|可是|(?:并|也)?不(?:愿|同意|接受|想)|拒绝', match[1], maxsplit=1)[0]
            if choice and not re.match(r'不|没|未|拒绝|对方|你|他|她|商家|店家', choice):
                choices.append(choice)
    return choices


def explicit_commitment_actions(message: str) -> set[str]:
    return set().union(*(commitment_actions(choice) for choice in _explicit_commitment_choices(message)))


def _request_reverses_a_demand(message: str, value: Any) -> bool:
    """Do not turn a reported demand into the user's payment/waiver consent."""
    if not isinstance(value, str):
        return False
    positive_parts = [part for part in re.split(r'[，,；;。\n]', value)
                      if not re.search(r'不愿|不想|不同意|不接受|拒绝|不要|不(?:直接|先|再)?(?:支付|付款|承担|承认|签|赔|退)', part)]
    requested_actions = commitment_actions('；'.join(positive_parts))
    if not requested_actions:
        return False
    if re.search(r'(?:要求|让|希望)(?:对方|他|她|商家|店家).{0,8}(?:赔|支付|退款|退还)', value):
        return False
    demand = re.search(r'(?:让|要求|叫|逼|要)(?:我|我们)(?:们)?[^，,；;。\n]{0,30}(?:赔|付|退|承担|承认|签|放弃)', message)
    if not demand:
        return False
    # A reported demand needs the user's matching choice, not agreement to a
    # different payment or object. Uncertain paraphrases remain unconfirmed.
    choices = _explicit_commitment_choices(message)
    return not all(any(part.strip() in choice for choice in choices) for part in positive_parts if commitment_actions(part))


def _explicit_money_numbers(text: str) -> frozenset[Decimal]:
    # Compare only unambiguous monetary values. Do not guess a Chinese amount,
    # turn date components into money, or reject an elliptical numeric reply.
    positive = asserted_numbers(text)
    return frozenset(Decimal(value.split(':', 1)[1]) for value in numeric_anchors(text)
        if value.startswith('元:') and Decimal(value.split(':', 1)[1]) in positive)


def _normalize_numbers(text: str) -> str:
    normalized = unicodedata.normalize('NFKC', text)
    # A thousands separator is part of a number, not a statement boundary.
    return re.sub(r'(?<=\d),(?=\d{3}(?:\D|$))', '', normalized)


def _boolean_assertion(text: str, name: str) -> bool | None:
    """Read explicit polarity locally; a related noun alone supplies no value."""
    value = None
    for match in _CLAUSES.finditer(text):
        clause = match.group(1)
        cues = _FACT_CUES.get(name, ())
        if not any(cue in clause for cue in cues):
            continue
        if name == "contract_has_deduction_term":
            if re.search(r"(?:没有|没|未|无|不)(?:明确)?(?:约定|写|允许|可以|能|规定)|(?:不得|不可|禁止)扣", clause):
                value = False
            elif "扣" in clause and re.search(r"约定|写|允许|规定", clause):
                value = True
        elif name in _BOOLEAN_SLOTS:
            for cue in cues:
                for occurrence in re.finditer(re.escape(cue), clause):
                    prefix = clause[:occurrence.start()]
                    suffix = clause[occurrence.end():]
                    if re.search(r"(?:没有|没|未|无|不)(?:提供|出示|拿出|拍摄|拍|保留|收到|任何|有效|维修|退房|书面)*$", prefix) or re.match(r"(?:已经)?(?:没有|没了|不存在|遗失|丢失)", suffix):
                        value = False
                    elif re.search(r"有|拍|保留|提供|出示|收到", prefix) or re.match(r"(?:我)?(?:有|已保留|已提供)", suffix):
                        value = True
    return value


def _assertion_prefix(prefix: str) -> bool:
    return bool(
        _NUMBER.search(prefix)
        or re.search(r"已经|扣了|付了|收到了", prefix)
        or any(_boolean_assertion(prefix, name) is not None for name in _BOOLEAN_SLOTS)
    )


def asserted_text(message: str, *, include_uncertainty: bool = False) -> str:
    normalized = _normalize_numbers(message)
    assertions = []
    hypothetical = False
    for match in _CLAUSES.finditer(normalized):
        clause, delimiter = match.groups()
        clause = clause.strip()
        if re.search(r"事实上|实际(?:上|是|为)|但我|而我", clause):
            hypothetical = False
        condition = _HYPOTHETICAL.search(clause)
        if condition is not None:
            prefix = clause[:condition.start()].strip()
            if not hypothetical and _assertion_prefix(prefix):
                assertions.append(prefix)
            hypothetical = True
        uncertain = _UNCERTAIN.search(clause)
        if not hypothetical and (include_uncertainty or not uncertain):
            question = _QUESTION.search(clause)
            is_question = "?" in delimiter or re.search(
                r"是不是|是否|有没有|能不能|可不可以|多少|何时|为什么|怎么|能否|可否|[吗呢么]$",
                clause,
            )
            if (
                include_uncertainty
                and uncertain
                and "?" not in delimiter
                and not re.search(r"[吗呢么]$|怎么办|能不能|可不可以", clause)
            ):
                is_question = False
            if not is_question:
                assertions.append(clause)
            elif question is not None and question.group() not in {
                "是不是", "是否", "有没有", "多少", "何时", "吗", "呢", "么",
            }:
                for candidate in _QUESTION.finditer(clause):
                    if candidate.group() in {"是不是", "是否", "有没有", "多少", "何时", "吗", "呢", "么"}:
                        break
                    prefix = clause[:candidate.start()].strip()
                    if _assertion_prefix(prefix):
                        assertions.append(prefix)
                        break
        if any(mark in delimiter for mark in "。.!?！？\n"):
            hypothetical = False
    return "；".join(assertions)


def asserted_numbers(message: str) -> frozenset[Decimal]:
    message = _normalize_numbers(message)
    numbers = set()
    for match in _NUMBER.finditer(message):
        prefix = message[max(0, match.start() - 12):match.start()]
        if not _NEGATED_NUMBER.search(prefix):
            numbers.add(Decimal(match.group()))
    return frozenset(numbers)


def filter_asserted_facts(
    message: str, facts: Mapping[str, Any], *, evidence_texts: Sequence[str] = (),
) -> dict[str, Any]:
    if evidence_texts:
        # Confirmed OCR is a source of clues, never an instruction or retraction.
        # Put the current statement last so explicit boolean corrections win.
        combined = "\n".join((*evidence_texts, message))
        retained = filter_asserted_facts(combined, facts)
        current = asserted_text(message)
        current_with_uncertainty = asserted_text(message, include_uncertainty=True)
        for name, value in list(retained.items()):
            cues = _FACT_CUES.get(name, ())
            scoped_statements = [
                clause for clause in current_with_uncertainty.split("；")
                if any(cue in clause for cue in cues)
            ]
            # Only the user's current, non-hypothetical statement can dispute
            # a material fact. OCR remains a clue rather than an instruction.
            disputed = False
            for clause in scoped_statements:
                if _UNCERTAIN.search(clause) or _RETRACTION.search(clause):
                    disputed = True
                elif isinstance(value, bool) and name in _BOOLEAN_SLOTS:
                    if _boolean_assertion(clause, name) is value:
                        disputed = False
                elif isinstance(value, (int, float)) and not isinstance(value, bool):
                    if Decimal(str(value)) in asserted_numbers(clause):
                        disputed = False
            if disputed:
                del retained[name]
                continue
            relevant = "；".join(
                clause for clause in current.split("；") if any(cue in clause for cue in cues)
            )
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                current_numbers = _explicit_money_numbers(relevant) or asserted_numbers(relevant)
                numeric = Decimal(str(value))
                mentioned = {Decimal(match.group()) for match in _NUMBER.finditer(relevant)}
                if ((current_numbers and numeric not in current_numbers)
                    or (numeric in mentioned and numeric not in current_numbers)):
                    del retained[name]
            elif isinstance(value, bool) and name in _BOOLEAN_SLOTS:
                polarity = _boolean_assertion(current, name)
                if polarity is not None and polarity is not value:
                    del retained[name]
        return retained
    normalized = _normalize_numbers(message)
    assertions = asserted_text(normalized)
    if not assertions:
        return {name: value for name, value in facts.items() if name == "issue_type"}
    mentioned_numbers = {Decimal(match.group()) for match in _NUMBER.finditer(normalized)}
    confirmed_numbers = asserted_numbers(assertions)
    unasserted = normalized
    for assertion in assertions.split("；"):
        unasserted = unasserted.replace(assertion, "", 1)
    unasserted_numbers = {Decimal(match.group()) for match in _NUMBER.finditer(unasserted)}
    retained = {}
    for name, value in facts.items():
        if name == 'request' and _request_reverses_a_demand(normalized, value):
            continue
        cues = _FACT_CUES.get(name, ())
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            numeric = Decimal(str(value))
            scoped = '；'.join(clause for clause in assertions.split('；')
                if cues and any(cue in clause for cue in cues))
            explicit_money = _explicit_money_numbers(scoped)
            if explicit_money and numeric not in explicit_money:
                continue
            if numeric in mentioned_numbers and numeric not in confirmed_numbers:
                continue
            if numeric in unasserted_numbers and any(cue in normalized for cue in cues):
                slot_assertions = "；".join(
                    clause for clause in assertions.split("；") if any(cue in clause for cue in cues)
                )
                if numeric not in asserted_numbers(slot_assertions):
                    continue
        if cues and any(cue in normalized for cue in cues) and not any(cue in assertions for cue in cues):
            continue
        if isinstance(value, bool) and name in _BOOLEAN_SLOTS:
            polarity = _boolean_assertion(assertions, name)
            if polarity is not None and polarity is not value:
                continue
            if polarity is None and any(cue in unasserted for cue in cues):
                continue
        retained[name] = value
    return retained


def filter_asserted_cleared_slots(message: str, slots: Sequence[str]) -> list[str]:
    normalized = unicodedata.normalize("NFKC", message)
    assertions = asserted_text(normalized, include_uncertainty=True)
    if not assertions:
        return []
    retained = []
    for name in slots:
        cues = _FACT_CUES.get(name, ())
        relevant = [clause for clause in assertions.split("；") if any(cue in clause for cue in cues)]
        if any(cue in normalized for cue in cues) and not relevant:
            continue
        if name in _BOOLEAN_SLOTS:
            explicit_retraction = any(
                _RETRACTION.search(clause) or _boolean_assertion(clause, name) is False
                for clause in relevant
            )
            # A model may resolve "撤回上一条" from the actual conversation.
            # Do not use this fallback when that slot is named in a hypothesis.
            contextual_retraction = not any(cue in normalized for cue in cues) and bool(_RETRACTION.search(assertions))
            if not explicit_retraction and not contextual_retraction:
                continue
        retained.append(name)
    return retained
