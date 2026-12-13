"""Read-only search over the maintained local statute corpus."""
from __future__ import annotations

from collections import OrderedDict
from datetime import date
from pathlib import Path
import re
import sqlite3
import threading
import unicodedata

from app.retrieval.consultation import STOP as _CONSULTATION_STOP, VOCABULARY as _CONSULTATION_VOCABULARY
from app.retrieval.database import lexical_tokens
from app.retrieval.expansion import expand_query, infer_topic


_ARTICLE_PATTERN = re.compile(
    r"第\s*([零〇一二三四五六七八九十百千万两0-9]+)\s*条"
    r"(?:\s*之\s*[零〇一二三四五六七八九十百千万两0-9]+)?"
)
_CJK_RUN = re.compile(r"[\u3400-\u9fff]+")

_STOP_TOKENS = frozenset(
    {
        *_CONSULTATION_STOP,
        "公司",
        "单位",
        "老板",
        "商家",
        "不给",
        "不发",
        "没发",
        "未发",
        "不退",
        "不让",
        "拒绝",
        "两个",
        "两个月",
        "个月",
        "一个月",
        "三个月",
        "一直",
        "现在",
        "已经",
        "如果",
        "或者",
        "以及",
        "因为",
        "所以",
        "但是",
        "就是",
        "还是",
        "怎么",
        "咋办",
        "办啊",
    }
)

# Topic -> ordered preferred law_short groups (primary laws first, general fallback last).
_TOPIC_LAW_GROUPS: dict[str, tuple[tuple[str, ...], ...]] = {
    "wage_social_insurance": (
        ("劳动法", "劳动合同法"),
        ("劳动争议调解仲裁法", "劳动争议司法解释（一）"),
    ),
    "labor_termination": (
        ("劳动合同法", "劳动法"),
        ("劳动争议调解仲裁法", "劳动争议司法解释（一）"),
    ),
    "workplace_harassment": (
        ("妇女权益保障法", "民法典"),
        ("劳动法", "劳动争议调解仲裁法"),
    ),
    "general_rental": (
        ("住房租赁条例", "民法典"),
    ),
    "property_neighbor": (
        ("物业管理条例", "民法典"),
    ),
    "personal_injury": (
        ("民法典",),
    ),
    "traffic_accident": (
        ("道路交通安全法", "机动车交通事故责任强制保险条例", "民法典"),
    ),
    "medical_service_dispute": (
        ("医疗纠纷预防和处理条例", "民法典"),
    ),
    "education_minor_safety": (
        ("未成年人保护法", "民法典"),
    ),
    "logistics_travel_food": (
        ("食品安全法", "食品安全法实施条例", "旅游法"),
        ("消费者权益保护法", "民法典"),
    ),
    "service_contract": (
        ("消费者权益保护法", "消费者权益保护法实施条例", "预付式消费司法解释"),
        ("电子商务法", "产品质量法", "民法典", "民法典合同编通则解释"),
    ),
    "debt_collection": (
        ("民法典",),
    ),
    "payment_fraud": (
        ("消费者权益保护法", "电子商务法", "民法典"),
    ),
    "privacy_reputation": (
        ("个人信息保护法", "民法典"),
    ),
    "family_support_property": (
        ("民法典", "反家庭暴力法", "老年人权益保障法", "未成年人保护法"),
    ),
    "game_account_dispute": (
        ("消费者权益保护法", "电子商务法", "民法典"),
    ),
}

# Focused colloquial intents where specific terms & laws should lead results
# even when broad lexicon triggers overlap (e.g. "不退" in "房东不退押金" or
# "健身房" in "健身房跑路退卡").
_INTENT_PROFILES: tuple[
    tuple[tuple[str, ...], tuple[str, ...], tuple[tuple[str, ...], ...]],
    ...,
] = (
    (
        ("加班费", "加班工资", "加班", "延长工作时间", "调休"),
        ("延长工作时间", "加班费", "工资报酬", "休息日", "法定休假日", "劳动报酬"),
        (("劳动法", "劳动合同法"), ("劳动争议司法解释（一）", "劳动争议调解仲裁法")),
    ),
    (
        ("工资", "薪水", "薪资", "欠薪", "发工资", "拖欠工资", "劳动报酬"),
        ("工资", "劳动报酬", "拖欠", "足额支付", "克扣", "用人单位"),
        (("劳动法", "劳动合同法"), ("劳动争议调解仲裁法", "劳动争议司法解释（一）")),
    ),
    (
        ("劳动合同", "经济补偿", "辞退", "开除", "解雇", "裁员", "离职", "试用期"),
        ("解除劳动合同", "经济补偿", "劳动合同", "用人单位", "劳动者", "赔偿金"),
        (("劳动合同法", "劳动法"), ("劳动争议调解仲裁法", "劳动争议司法解释（一）")),
    ),
    (
        ("押金", "退租", "房租", "租房", "房东"),
        ("押金", "住房租赁", "出租人", "承租人", "扣减", "返还", "租赁物"),
        (("住房租赁条例", "民法典"),),
    ),
    (
        ("退卡", "办卡", "预付", "储值", "充值", "会员卡", "课时", "退费", "跑路", "关门", "倒闭"),
        ("预收款", "预付款", "退回预付款", "未按照约定提供", "解除合同", "预付式消费", "经营者"),
        (("预付式消费司法解释", "消费者权益保护法", "消费者权益保护法实施条例"), ("民法典", "民法典合同编通则解释")),
    ),
    (
        ("退货", "换货", "假货", "质量问题", "七天无理由"),
        ("退货", "更换", "修理", "质量要求", "欺诈", "经营者", "消费者"),
        (("消费者权益保护法", "消费者权益保护法实施条例", "产品质量法"), ("电子商务法", "民法典")),
    ),
)

_FACET_CACHE_MAX = 16
_FACET_CACHE_LOCK = threading.Lock()
_FACET_CACHE: OrderedDict[
    tuple[str, int, int, str],
    tuple[dict[str, str], tuple[dict[str, object], ...], int, bool],
] = OrderedDict()


def _literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _fts_quote(token: str) -> str:
    escaped = token.replace('"', '""')
    return f'"{escaped}"'


def _load_corpus_summary(
    connection: sqlite3.Connection,
    resolved_path: Path,
    today_iso: str,
) -> tuple[dict[str, str], list[dict[str, object]], int, bool]:
    stat = resolved_path.stat()
    cache_key = (str(resolved_path), stat.st_mtime_ns, stat.st_size, today_iso)
    with _FACET_CACHE_LOCK:
        cached = _FACET_CACHE.get(cache_key)
        if cached is not None:
            _FACET_CACHE.move_to_end(cache_key)
            metadata, laws_tuple, total_statutes, has_fts5 = cached
            return (
                dict(metadata),
                [dict(item) for item in laws_tuple],
                total_statutes,
                has_fts5,
            )

    metadata = {
        str(key): str(value)
        for key, value in connection.execute(
            "SELECT key, value FROM metadata"
        ).fetchall()
    }
    laws_rows = connection.execute(
        """
        SELECT law_name, MIN(law_short) AS law_short, count(*) AS count
        FROM statutes
        WHERE effective_date <= ?
        GROUP BY law_name
        ORDER BY law_name
        """,
        (today_iso,),
    ).fetchall()
    laws_tuple = tuple(
        {
            "law_name": str(row["law_name"]),
            "law_short": str(row["law_short"]),
            "count": int(row["count"]),
        }
        for row in laws_rows
    )
    total_statutes = sum(int(item["count"]) for item in laws_tuple)
    has_fts5 = (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'statutes_fts'"
        ).fetchone()
        is not None
    )

    with _FACET_CACHE_LOCK:
        _FACET_CACHE[cache_key] = (metadata, laws_tuple, total_statutes, has_fts5)
        _FACET_CACHE.move_to_end(cache_key)
        while len(_FACET_CACHE) > _FACET_CACHE_MAX:
            _FACET_CACHE.popitem(last=False)

    return (
        dict(metadata),
        [dict(item) for item in laws_tuple],
        total_statutes,
        has_fts5,
    )


def _law_priority_groups(search_text: str) -> tuple[tuple[str, ...], ...]:
    groups: list[tuple[str, ...]] = []
    seen_laws: set[str] = set()

    def add_group(laws: tuple[str, ...]) -> None:
        fresh = tuple(law for law in laws if law not in seen_laws)
        if fresh:
            groups.append(fresh)
            seen_laws.update(fresh)

    for triggers, _, intent_groups in _INTENT_PROFILES:
        if any(trigger in search_text for trigger in triggers):
            for group in intent_groups:
                add_group(group)

    for triggers, vocab_laws, _ in _CONSULTATION_VOCABULARY:
        if any(trigger in search_text for trigger in triggers):
            add_group(vocab_laws)

    topic = infer_topic(search_text)
    if topic and topic in _TOPIC_LAW_GROUPS:
        for group in _TOPIC_LAW_GROUPS[topic]:
            add_group(group)

    return tuple(groups)


def _law_tier_sql(
    groups: tuple[tuple[str, ...], ...],
    table_alias: str = "",
) -> tuple[str, list[str]]:
    if not groups:
        return "", []
    prefix = f"{table_alias}." if table_alias else ""
    parts = ["CASE"]
    values: list[str] = []
    for index, group in enumerate(groups):
        condition = " OR ".join(f"{prefix}law_short = ?" for _ in group)
        parts.append(f"WHEN {condition} THEN {index}")
        values.extend(group)
    parts.append(f"ELSE {len(groups)} END, ")
    return " ".join(parts), values


def _expanded_terms(search_text: str) -> tuple[str, ...]:
    terms: list[str] = []
    matched_intent = False
    for triggers, intent_terms, _ in _INTENT_PROFILES:
        if any(trigger in search_text for trigger in triggers):
            matched_intent = True
            terms.extend(intent_terms)

    for triggers, _, vocab_text in _CONSULTATION_VOCABULARY:
        if any(trigger in search_text for trigger in triggers):
            terms.extend(vocab_text.split())

    if not matched_intent:
        expanded = expand_query(search_text)
        terms.extend(expanded.added_terms)
    else:
        # Keep non-conflicting topic-consistent terms from the general lexicon.
        expanded = expand_query(search_text)
        # Avoid consumer return terms leaking into rental-deposit queries and
        # venue-safety terms leaking into prepaid-card refund queries.
        is_rental = any(k in search_text for k in ("房东", "押金", "租房", "退租", "房租"))
        is_prepaid = any(k in search_text for k in ("退卡", "办卡", "跑路", "预付", "储值", "充值", "会员"))
        excluded: set[str] = set()
        if is_rental:
            excluded.update({"退货", "更换", "修理", "质量要求", "经营者", "消费者"})
        if is_prepaid:
            excluded.update({"经营场所", "公共场所", "安全保障义务", "管理者"})
        for term in expanded.added_terms:
            if term not in excluded:
                terms.append(term)

    return tuple(dict.fromkeys(term for term in terms if term))


def _substantive_query_tokens(search_text: str) -> tuple[list[str], list[str]]:
    """Return (trigrams_or_longer, bigrams_or_ascii) excluding stopwords."""
    long_tokens: list[str] = []
    short_tokens: list[str] = []
    for token in lexical_tokens(search_text):
        if token in _STOP_TOKENS:
            continue
        if token.isascii():
            if len(token) >= 2 and token.isalnum():
                short_tokens.append(token)
            continue
        if len(token) >= 3:
            long_tokens.append(token)
        elif len(token) == 2:
            short_tokens.append(token)
    return long_tokens, short_tokens


def _literal_search(
    connection: sqlite3.Connection,
    *,
    base_clauses: list[str],
    base_values: list[object],
    search_text: str,
    has_fts5: bool,
    preferred_groups: tuple[tuple[str, ...], ...],
    offset: int,
    limit: int,
) -> tuple[int, list[sqlite3.Row]]:
    clauses = list(base_clauses)
    values: list[object] = list(base_values)
    match_expr = (
        "(s.law_name || ' ' || s.law_short || ' ' || s.article_no || ' ' || s.content)"
        " LIKE ? ESCAPE '\\'"
    )

    for token in search_text.split():
        lex = lexical_tokens(token)
        if has_fts5 and lex:
            # FTS5 indexes all 2-3 char CJK n-grams and ASCII words for
            # content, law_short, and article_no. Narrow candidates with the
            # inverted index (plus law_name check) before exact substring check.
            fts_terms = [t for t in lex if len(t) <= 3 or t.isascii()][:16]
            if fts_terms:
                fts_match = " AND ".join(_fts_quote(t) for t in fts_terms)
                clauses.append(
                    "(s.id IN (SELECT rowid FROM statutes_fts WHERE statutes_fts MATCH ?)"
                    " OR s.law_name LIKE ? ESCAPE '\\')"
                )
                values.append(fts_match)
                values.append("%" + _literal(token) + "%")
        clauses.append(match_expr)
        values.append("%" + _literal(token) + "%")

    where = " WHERE " + " AND ".join(clauses)
    total = int(
        connection.execute(
            "SELECT count(*) FROM statutes AS s" + where,
            values,
        ).fetchone()[0]
    )
    if total == 0:
        return 0, []

    ranking, rank_values = _law_tier_sql(preferred_groups, table_alias="s")
    rows = connection.execute(
        "SELECT s.* FROM statutes AS s"
        + where
        + " ORDER BY "
        + ranking
        + "s.law_name, s.article_num, s.id LIMIT ? OFFSET ?",
        [*values, *rank_values, limit, offset],
    ).fetchall()
    return total, rows


def _fts_expanded_search(
    connection: sqlite3.Connection,
    *,
    base_clauses: list[str],
    base_values: list[object],
    search_text: str,
    preferred_groups: tuple[tuple[str, ...], ...],
    offset: int,
    limit: int,
) -> tuple[int, list[sqlite3.Row]]:
    expanded = _expanded_terms(search_text)
    long_tokens, short_tokens = _substantive_query_tokens(search_text)

    if not expanded and not preferred_groups:
        # Pure punctuation / SQL-like gibberish has no usable Chinese terms.
        if not _CJK_RUN.search(search_text):
            return 0, []
        query_terms = list(dict.fromkeys([*long_tokens, *short_tokens]))[:24]
        if not query_terms:
            return 0, []
        fts_match = " OR ".join(_fts_quote(t) for t in query_terms)
        where_extra = " AND ".join(base_clauses)
        try:
            candidates = connection.execute(
                f"""
                SELECT s.*, bm25(statutes_fts, 1.0, 2.0, 1.5) AS rank
                FROM statutes_fts
                JOIN statutes AS s ON s.id = statutes_fts.rowid
                WHERE statutes_fts MATCH ? AND {where_extra}
                ORDER BY rank ASC, s.law_name, s.article_num, s.id
                LIMIT 200
                """,
                [fts_match, *base_values],
            ).fetchall()
        except sqlite3.OperationalError:
            return 0, []

        # Precision gate for unexpanded natural queries: measure distinct
        # character coverage across the query's CJK runs (ignoring overlapping
        # n-grams over the same single substring) so nonsense phrases like
        # "不存在的原文词语" that only share a prefix return 0 hits.
        cjk_text = "".join(_CJK_RUN.findall(search_text))
        all_query_tokens = [
            tok
            for tok in dict.fromkeys([*long_tokens, *short_tokens])
            if not tok.isascii()
        ]
        filtered: list[tuple[float, sqlite3.Row]] = []
        for row in candidates:
            haystack = f"{row['law_name']} {row['law_short']} {row['content']}"
            matched = [tok for tok in all_query_tokens if tok in haystack]
            if not matched:
                continue
            covered = [False] * len(cjk_text)
            for tok in matched:
                start = cjk_text.find(tok)
                while start != -1:
                    for idx in range(start, start + len(tok)):
                        covered[idx] = True
                    start = cjk_text.find(tok, start + 1)
            covered_count = sum(covered)
            if len(cjk_text) <= 4:
                accepted = covered_count == len(cjk_text)
            else:
                accepted = (
                    covered_count >= 4
                    and covered_count * 100 >= len(cjk_text) * 65
                )
            if accepted:
                long_hits = sum(1 for tok in long_tokens if tok in haystack)
                short_hits = sum(1 for tok in short_tokens if tok in haystack)
                score = (
                    covered_count * 4.0
                    + long_hits * 5.0
                    + short_hits * 2.0
                    - float(row["rank"])
                )
                filtered.append((score, row))
        filtered.sort(
            key=lambda item: (
                -item[0],
                str(item[1]["law_name"]),
                int(item[1]["article_num"]),
                int(item[1]["id"]),
            )
        )
        total = len(filtered)
        page = [row for _, row in filtered[offset : offset + limit]]
        return total, page

    # Expanded colloquial query: gather FTS5 tokens from expansion terms plus
    # substantive query tokens, then score candidates by law affinity + exact
    # expansion-term hits + FTS5 BM25.
    fts_tokens: list[str] = []
    for term in expanded:
        fts_tokens.extend(lexical_tokens(term))
    fts_tokens.extend(long_tokens)
    fts_tokens.extend(short_tokens)
    unique_fts = list(dict.fromkeys(tok for tok in fts_tokens if tok not in _STOP_TOKENS))[:48]
    if not unique_fts:
        return 0, []

    fts_match = " OR ".join(_fts_quote(tok) for tok in unique_fts)
    where_extra = " AND ".join(base_clauses)
    try:
        candidates = connection.execute(
            f"""
            SELECT s.*, bm25(statutes_fts, 1.0, 2.0, 1.5) AS rank
            FROM statutes_fts
            JOIN statutes AS s ON s.id = statutes_fts.rowid
            WHERE statutes_fts MATCH ? AND {where_extra}
            ORDER BY rank ASC, s.law_name, s.article_num, s.id
            LIMIT 400
            """,
            [fts_match, *base_values],
        ).fetchall()
    except sqlite3.OperationalError:
        return 0, []

    law_tier_map: dict[str, int] = {}
    for tier_index, group in enumerate(preferred_groups):
        for law_short in group:
            law_tier_map.setdefault(law_short, tier_index)
    default_tier = len(preferred_groups)

    # Identify core query terms (the first few high-signal expansion terms and
    # substantive query tokens) to filter out weak incidental FTS5 noise.
    core_terms = tuple(dict.fromkeys([*expanded[:8], *long_tokens, *short_tokens]))
    ranked: list[tuple[int, float, sqlite3.Row]] = []
    for row in candidates:
        haystack = f"{row['law_name']} {row['law_short']} {row['content']}"
        exact_expanded_hits = sum(1 for term in expanded if term in haystack)
        query_hits = sum(1 for tok in (*long_tokens, *short_tokens) if tok in haystack)
        tier = law_tier_map.get(str(row["law_short"]), default_tier)
        if exact_expanded_hits == 0 and query_hits < 2:
            continue
        # Keep results focused when high-affinity domain laws matched well.
        if tier == default_tier and exact_expanded_hits < 2 and query_hits == 0:
            continue
        core_hits = sum(1 for term in core_terms if term in haystack)
        score = (
            exact_expanded_hits * 8.0
            + core_hits * 4.0
            + query_hits * 3.0
            - float(row["rank"])
        )
        ranked.append((tier, score, row))

    ranked.sort(
        key=lambda item: (
            item[0],
            -item[1],
            str(item[2]["law_name"]),
            int(item[2]["article_num"]),
            int(item[2]["id"]),
        )
    )
    total = len(ranked)
    page = [row for _, _, row in ranked[offset : offset + limit]]
    return total, page


def browse_laws(
    path: Path,
    *,
    query: str,
    law: str | None,
    offset: int,
    limit: int,
    today: date | None = None,
) -> dict:
    # mode=ro prevents a missing corpus from silently creating an empty file.
    resolved_path = path.resolve()
    connection = sqlite3.connect(resolved_path.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        today_iso = (today or date.today()).isoformat()
        metadata, laws, total_statutes, has_fts5 = _load_corpus_summary(
            connection,
            resolved_path,
            today_iso,
        )

        base_clauses: list[str] = ["s.effective_date <= ?"]
        base_values: list[object] = [today_iso]
        if law:
            base_clauses.append("s.law_name = ?")
            base_values.append(law)

        # Accept article references without stored Chinese digits or spaces.
        search_text = unicodedata.normalize("NFKC", query)
        search_text = re.sub(r"《([^》]+)》", r"\1", search_text)
        explicit_article = False
        for article in _ARTICLE_PATTERN.finditer(search_text):
            explicit_article = True
            compact = re.sub(r"\s+", "", article[0])
            if article[1].isascii() and article[1].isdigit() and "之" not in compact:
                number = int(article[1])
                if not 1 <= number <= 100_000:
                    base_clauses.append("0")
                else:
                    base_clauses.append(
                        "(s.article_num = ? AND instr(s.article_no, '之') = 0)"
                    )
                    base_values.append(number)
            else:
                base_clauses.append("s.article_no = ?")
                base_values.append(compact)
        search_text = _ARTICLE_PATTERN.sub(" ", search_text).strip()

        if not search_text:
            where = " WHERE " + " AND ".join(base_clauses)
            total = int(
                connection.execute(
                    "SELECT count(*) FROM statutes AS s" + where,
                    base_values,
                ).fetchone()[0]
            )
            rows = connection.execute(
                "SELECT s.* FROM statutes AS s"
                + where
                + " ORDER BY s.law_name, s.article_num, s.id LIMIT ? OFFSET ?",
                [*base_values, limit, offset],
            ).fetchall()
        else:
            preferred_groups = (
                () if explicit_article else _law_priority_groups(search_text)
            )
            total, rows = _literal_search(
                connection,
                base_clauses=base_clauses,
                base_values=base_values,
                search_text=search_text,
                has_fts5=has_fts5,
                preferred_groups=preferred_groups,
                offset=offset,
                limit=limit,
            )
            if total == 0 and not explicit_article and has_fts5:
                total, rows = _fts_expanded_search(
                    connection,
                    base_clauses=base_clauses,
                    base_values=base_values,
                    search_text=search_text,
                    preferred_groups=preferred_groups,
                    offset=offset,
                    limit=limit,
                )

        items = [
            {
                key: row[key]
                for key in (
                    "law_name",
                    "article_no",
                    "content",
                    "chapter",
                    "effective_date",
                    "source_url",
                )
            }
            | {"ref": f"{row['law_short']}.{row['article_no']}"}
            for row in rows
        ]
        # Operational verification notes can contain repository paths. Publish
        # a product-facing warning without exposing those implementation notes.
        warning = (
            "当前法规库含演示内容，不应作为实际法律依据，请先核对官方文本。"
            if metadata.get("placeholder_data", "").lower() == "true"
            else "机器核验收录，查询结果请结合官方现行文本使用。"
            if metadata.get("verification_mode") == "machine_verified"
            else "本地收录内容需随法规更新重新核验，请核对官方现行文本。"
        )
        return dict(
            query=query,
            selected_law=law,
            offset=offset,
            limit=limit,
            total=total,
            total_statutes=total_statutes,
            laws=laws,
            items=items,
            ingested_at=metadata.get("ingested_at"),
            warning=warning,
            verification_mode=metadata.get("verification_mode", "maintained_seed"),
            corpus_notice="仅搜索本地已收录法条，并非全国完整或实时法规库；适用前请核对官方现行文本。",
        )
    finally:
        connection.close()
