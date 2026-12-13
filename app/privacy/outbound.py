"""Project model messages onto a minimized copy. The source stays local."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from datetime import date


_ID = re.compile(r"(?<![A-Za-z0-9])[0-9]{17}[0-9Xx](?![A-Za-z0-9])")
_DIGIT_SEPARATORS = r"[ \t\u00a0\u3000\-‐‑–－−]*"
_CARD = re.compile(r"(?<![A-Za-z0-9])[0-9](?:" + _DIGIT_SEPARATORS + r"[0-9]){15,18}(?![A-Za-z0-9])")
_DIGIT_TRANSLATION = str.maketrans("０１２３４５６７８９Ｘｘ", "0123456789Xx")
_ID_LABEL = re.compile(r"(?:身份证|证件)(?:号码|号)?$")
_CARD_LABEL = re.compile(r"(?:银行卡|储蓄卡|借记卡|信用卡|收款卡|付款卡)(?:号码|卡号|号)?$")
_BUSINESS_PREFIX = re.compile(
    r"(?:订单|订购|运单|快递|物流|交易|支付|流水|合同|凭证|发票|票据|商品|案件|工单|证据|单据|"
    r"order|tracking|shipment|invoice|reference)(?:\s*(?:编号|号码|号|单号|ID|No\.?))?"
    r"|(?:编号|单号|金额|价款|总价|付款|支付|退款|押金|赔偿|比例|日期|时间|人民币|¥|￥|RMB|CNY)"
    r"|(?:元|万元|美元|%|％|[0-9][.,，．])",
    re.IGNORECASE,
)
_LABEL_END = re.compile(r"[\s:：#=【（(]*(?:(?:为|是|如下(?:所示)?|见下(?:文|方|列)?)[\s:：#=【（(]*)?$")
_BUSINESS_SUFFIX = re.compile(r"\s*(?:万?元|美元|人民币|[%％]|年|月|日|点|小时|分钟|秒)")
_DATE_TIME = re.compile(
    r"(?<![0-9])(?:19|20)[0-9]{2}[-/.][01]?[0-9][-/.][0-3]?[0-9]"
    r"(?:[ T][0-2]?[0-9](?::[0-5][0-9]){1,2})?(?![0-9])"
)
_LONG_NUMBER = re.compile(r"(?<![0-9])[0-9](?:" + _DIGIT_SEPARATORS + r"[0-9]){19,}(?![0-9])")
_MATERIAL_HEADER = re.compile(r"^材料《([^\r\n]{1,255}?)》原文：")
_REVIEW_MATERIAL = re.compile(r"^sources\[([0-9]{1,3})\]\.name$")
_REVIEW_PARAGRAPH = re.compile(r"^sources\[([0-9]{1,3})\]\.paragraphs\[[0-9]+\]\.text$")
_REVIEW_SOURCE = re.compile(r"^review_sources\[([0-9]{1,3})\]$")
_FILE_SUFFIX = r"(?i:pdf|jpe?g|png|bmp|gif|webp|heic|tiff?|docx?|xlsx?|pptx?|txt|csv|zip|eml)"
_PATH_COMPONENT = r"""[^\s\\/<>\[\]"'“”‘’《》【】，。；：、！？|,:;!?]"""
_PATH_WORDS = rf"{_PATH_COMPONENT}+(?:[ \t]+(?![0-9]{{4}}[-/.]){_PATH_COMPONENT}+)*"
_PATH_START = (
    r"(?:[A-Za-z]:[\\/]|\\\\|(?<![:/\w])/(?!/)|\.{1,2}[\\/]|"
    r"/(?:Users|home|tmp|var|private|mnt|data|Volumes|opt|srv|root|workspace)/)"
)
_PATH_DIRS = rf"(?:{_PATH_WORDS}[\\/])*"
_LOCAL_PATH = re.compile(
    rf"""(?<=["'“‘《【]){_PATH_START}{_PATH_DIRS}{_PATH_WORDS}(?=["'”’》】])|"""
    rf"{_PATH_START}{_PATH_DIRS}"
    rf"(?:{_PATH_WORDS}?\.[A-Za-z][A-Za-z0-9]{{0,9}}(?![A-Za-z0-9./\\])|{_PATH_COMPONENT}+)[\\/]?"
)
_FILE_NAME = re.compile(r"(?<![\w()（）\-])[\w()（）\-]+\." + _FILE_SUFFIX + r"(?![A-Za-z0-9])")
_URL = re.compile(r"https?://[^\s<>《》。，；]+", re.IGNORECASE)
_BUSINESS_FIELDS = frozenset({
    "order_id", "order_number", "order_no", "tracking_number", "tracking_no", "waybill_no",
    "date", "amount", "price", "percentage", "ratio", "订单号", "运单号", "金额", "日期", "比例",
})
_CREDENTIAL_FIELDS = frozenset({
    "id_number", "identity_number", "id_card_number", "card_number", "bank_card_number",
    "身份证号", "身份证号码", "银行卡号", "银行卡号码",
})
_NUMERIC_FIELD_VALUE = re.compile(r"[0-9０-９XxＸｘ.,，．%％¥￥ \t\-‐‑–－−/]+")


def _valid_id(number: str) -> bool:
    if number[0] == "0":
        return False
    try:
        birthday = date.fromisoformat(f"{number[6:10]}-{number[10:12]}-{number[12:14]}")
    except ValueError:
        return False
    if not 1800 <= birthday.year <= 2099:
        return False
    weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    return number[-1].upper() == "10X98765432"[sum(int(n) * w for n, w in zip(number, weights)) % 11]


def _luhn(number: str) -> bool:
    total = 0
    for index, digit in enumerate(reversed(number)):
        value = int(digit) * (2 if index % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def _number_prefix(text: str, start: int) -> str:
    return _LABEL_END.sub("", text[max(0, start - 40):start])


def _business_number(text: str, start: int, end: int, prefix: str) -> bool:
    if _ID_LABEL.search(prefix) or _CARD_LABEL.search(prefix):
        return False
    return (
        any(match.end() == len(prefix) for match in _BUSINESS_PREFIX.finditer(prefix))
        or _BUSINESS_SUFFIX.match(text, end) is not None
        or re.match(r"[.,，．][0-9]", text[end:]) is not None
    )


def _edits(text: str, aliases: Mapping[str, str]) -> list[tuple[int, int, str]]:
    matches: list[tuple[int, int, str]] = []
    urls = [match.span() for match in _URL.finditer(text)]
    if aliases:
        names = "|".join(map(re.escape, sorted(aliases, key=len, reverse=True)))
        matches.extend((m.start(), m.end(), aliases[m.group()]) for m in re.finditer(names, text)
                       if not any(low < m.end() and m.start() < high for low, high in urls))
    for match in _LOCAL_PATH.finditer(text):
        if any(low < match.end() and match.start() < high for low, high in urls):
            continue
        path = match.group()
        matches.append((match.start(), match.end(), aliases.get(path, aliases.get(_basename(path), "[本地材料]"))))
    for match in _FILE_NAME.finditer(text):
        # Known names already have an alias. Unknown names get no raw basename.
        if not any(low < match.end() and match.start() < high
                   for low, high in [*urls, *((a, b) for a, b, _ in matches)]):
            matches.append((match.start(), match.end(), aliases.get(match.group(), "[本地材料]")))
    digits = text.translate(_DIGIT_TRANSLATION)
    identity_spans = []
    for match in _ID.finditer(digits):
        start, end = match.span()
        if _valid_id(match.group()):
            identity_spans.append((start, end))
            if not _business_number(text, start, end, _number_prefix(text, start)):
                matches.append((start, end, "[已脱敏身份证号]"))
    dates = [match.span() for match in _DATE_TIME.finditer(digits)]
    numeric_text = _project(digits, [(start, end, ":" * (end - start)) for start, end in dates])
    protected = [*identity_spans, *(m.span() for m in _LONG_NUMBER.finditer(numeric_text))]
    for match in _CARD.finditer(numeric_text):
        start, end = match.span()
        number = re.sub(r"[^0-9]", "", match.group())
        prefix = _number_prefix(text, start)
        if (number[0] != "0" and len(set(number)) > 1 and _luhn(number)
                and not _business_number(text, start, end, prefix)
                and not _ID_LABEL.search(prefix)
                and not any(start < high and low < end for low, high in protected)):
            matches.append((start, end, "[已脱敏银行卡号]"))
    # Prefer whole paths over their component names and overlapping numbers.
    result = []
    end = 0
    for start, stop, replacement in sorted(matches, key=lambda item: (item[0], -item[1])):
        if start >= end:
            result.append((start, stop, replacement))
            end = stop
    return result


def _project(text: str, edits: list[tuple[int, int, str]]) -> str:
    parts = []
    cursor = 0
    for start, end, replacement in edits:
        parts.extend((text[cursor:start], replacement))
        cursor = end
    return "".join((*parts, text[cursor:]))


def restore_quote(text: str, quote: str, aliases: Mapping[str, str] | None = None) -> str:
    """Recover a redacted verbatim match only when it has one original value."""
    return _restore_quote(text, quote, _edits(text, aliases or {}))


def _restore_quote(text: str, quote: str, edits: list[tuple[int, int, str]]) -> str:
    if not edits or not quote:
        return quote
    projected = _project(text, edits)

    def original_offset(position: int) -> int | None:
        shift = 0
        for start, end, mark in edits:
            low = start + shift
            high = low + len(mark)
            if low < position < high:
                return None
            if position < low:
                break
            if position == low:
                return start
            if position == high:
                return end
            shift += len(mark) - (end - start)
        return position - shift

    matches = set()
    for match in re.finditer(f"(?={re.escape(quote)})", projected):
        low = original_offset(match.start())
        high = original_offset(match.start() + len(quote))
        if low is not None and high is not None:
            matches.add(text[low:high])
    return matches.pop() if len(matches) == 1 else quote


def restore_review_quotes(content: str, sources) -> str:
    # Current reviewers use excerpt IDs. Keep compatibility with raw quote
    # responses while retaining duplicate-field checks in the normal parser.
    if '"quote"' not in content:
        return content
    from app.agent.errors import ProviderOutputError
    from app.providers.structured_output import load_json_object

    try:
        data = load_json_object(content, allow_list_envelope=False)
    except ProviderOutputError:
        return content
    originals = {source.source_id: source for source in sources}
    names = dict(material for source in sources
                 if (material := _review_material(source.path, source.role, source.text)))
    aliases = _material_aliases(names.items())

    changed = False

    def visit(value):
        nonlocal changed
        if isinstance(value, dict):
            quote, source_id = value.get("quote"), value.get("source_id")
            if isinstance(quote, str) and isinstance(source_id, str) and source_id in originals:
                source = originals[source_id]
                edits = _review_source_edits(source.text, source.path, source.role, names, aliases)
                original = _restore_quote(source.text, quote, edits)
                if original != quote:
                    value["quote"] = original
                    changed = True
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(data)
    return json.dumps(data, ensure_ascii=False) if changed else content


def _material_name(value: dict) -> str | None:
    if "confirmed_text" in value and isinstance(value.get("original_name"), str):
        return value["original_name"]
    if "paragraphs" in value and "source_id" in value and isinstance(value.get("name"), str):
        return value["name"]
    return None


def _basename(name: str) -> str:
    return re.split(r"[\\/]", name)[-1]


def _prose_names(name: str) -> set[str]:
    # Short display labels can also be party names or roles in the original prose.
    if _FILE_NAME.search(name) or "/" in name or "\\" in name:
        return {name, _basename(name)} - {""}
    return set()


def _material_aliases(materials: Iterable[tuple[int, str]]) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for index, name in materials:
        for key in _prose_names(name):
            aliases[key] = "[本地材料]" if key in aliases else f"材料{index}"
    return aliases


def _with_own_material(aliases: Mapping[str, str], index: int, name: str) -> dict[str, str]:
    return {**aliases, **dict.fromkeys(_prose_names(name), f"材料{index}")}


def material_prose_aliases(names: list[str], own_index: int) -> dict[str, str]:
    """Return prose aliases for an item in a source list, using its one-based index."""
    return _with_own_material(_material_aliases(enumerate(names, 1)), own_index, names[own_index - 1])


def _excerpt_text(excerpts) -> str | None:
    if isinstance(excerpts, list) and excerpts and all(
        isinstance(excerpt, dict) and isinstance(excerpt.get("text"), str)
        for excerpt in excerpts
    ):
        return "".join(excerpt["text"] for excerpt in excerpts)
    return None


def _review_material(path, role, text) -> tuple[int, str] | None:
    if not isinstance(path, str) or not text:
        return None
    if role == "material_name" and (match := _REVIEW_MATERIAL.fullmatch(path)):
        return int(match[1]) + 1, text
    if (match := _REVIEW_SOURCE.fullmatch(path)) and (header := _MATERIAL_HEADER.match(text)):
        return int(match[1]) + 1, header[1]
    return None


def _material_text_edits(text, index, name, aliases):
    edits = _edits(text, _with_own_material(aliases, index, name))
    if header := _MATERIAL_HEADER.match(text):
        start, end = header.span(1)
        return [(start, end, f"材料{index}"), *(edit for edit in edits if edit[0] >= end)]
    return edits


def _review_source_edits(text, path, role, names, aliases):
    if material := _review_material(path, role, text):
        index, name = material
        if role == "material_name":
            return [(0, len(text), f"材料{index}")]
        return _material_text_edits(text, index, name, aliases)
    if isinstance(path, str) and (paragraph := _REVIEW_PARAGRAPH.fullmatch(path)):
        index = int(paragraph[1]) + 1
        if index in names:
            return _edits(text, _with_own_material(aliases, index, names[index]))
    return _edits(text, aliases)


def _collect_names(value: object) -> Iterator[tuple[int, str]]:
    if isinstance(value, dict):
        if material := _review_material(value.get("path"), value.get("role"), _excerpt_text(value.get("excerpts"))):
            yield material
        for key, child in value.items():
            if key in {"attachment_evidence", "previous_attachment_evidence", "sources"} and isinstance(child, list):
                for index, item in enumerate(child, 1):
                    if isinstance(item, dict) and (name := _material_name(item)):
                        yield index, name
            if key == "review_sources" and isinstance(child, list):
                for index, item in enumerate(child, 1):
                    if isinstance(item, str) and (match := _MATERIAL_HEADER.match(item)):
                        yield index, match[1]
            yield from _collect_names(child)
    elif isinstance(value, list):
        for child in value:
            yield from _collect_names(child)


def _project_value(value, aliases: Mapping[str, str], review_names: Mapping[int, str] | None = None):
    if isinstance(value, str):
        return _project(value, _edits(value, aliases))
    if isinstance(value, list):
        return [_project_value(item, aliases) for item in value]
    if not isinstance(value, dict):
        return value

    result = {}
    for key, child in value.items():
        if key == "excerpts" and value.get("source_id") and (text := _excerpt_text(child)) is not None:
            # Preserve each excerpt ID even when a redacted span straddles two
            # excerpt boundaries. The reviewer still selects original spans.
            edits = _review_source_edits(text, value.get("path"), value.get("role"), review_names or {}, aliases)
            projected = []
            offset = 0
            for excerpt in child:
                end = offset + len(excerpt["text"])
                local = [(max(low - offset, 0), min(high, end) - offset, mark if low >= offset else "")
                         for low, high, mark in edits if low < end and offset < high]
                projected.append({**excerpt, "text": _project(excerpt["text"], local)})
                offset = end
            result[key] = projected
        elif key in {"attachment_evidence", "previous_attachment_evidence", "sources"} and isinstance(child, list):
            items = []
            source_names = dict(material for item in child if isinstance(item, dict)
                                if (material := _review_material(item.get("path"), item.get("role"),
                                                                _excerpt_text(item.get("excerpts")))))
            for index, item in enumerate(child, 1):
                if isinstance(item, dict) and (name := _material_name(item)):
                    projected = _project_value(item, _with_own_material(aliases, index, name))
                    name_key = "original_name" if "original_name" in item else "name"
                    projected[name_key] = f"材料{index}"
                else:
                    projected = _project_value(item, aliases, source_names)
                items.append(projected)
            result[key] = items
        elif key == "review_sources" and isinstance(child, list):
            result[key] = [
                _project(item, _material_text_edits(item, index, match[1], aliases))
                if isinstance(item, str) and (match := _MATERIAL_HEADER.match(item))
                else _project_value(item, aliases)
                for index, item in enumerate(child, 1)
            ]
        elif key.lower() in _BUSINESS_FIELDS and isinstance(child, str) and _NUMERIC_FIELD_VALUE.fullmatch(child):
            result[key] = child
        elif key.lower() in _CREDENTIAL_FIELDS and type(child) is int:
            projected = _project_value(str(child), aliases)
            result[key] = child if projected == str(child) else projected
        else:
            result[key] = _project_value(child, aliases)
    return result


def _decode(content: str):
    def unique_fields(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate fields")
        return result

    try:
        return json.loads(content, object_pairs_hook=unique_fields) if content.lstrip().startswith(("{", "[")) else content
    except (ValueError, RecursionError):
        return content


def minimize_payload(payload: Mapping) -> dict:
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return dict(payload)
    values = [_decode(message["content"]) for message in messages]
    aliases = _material_aliases(material for value in values for material in _collect_names(value))
    projected = []
    for message, value in zip(messages, values):
        updated = _project_value(value, aliases)
        if updated == value:
            projected.append(message)
        else:
            content = updated if isinstance(value, str) else json.dumps(updated, ensure_ascii=False, separators=(",", ":"))
            projected.append({**message, "content": content})
    return {**payload, "messages": projected}
