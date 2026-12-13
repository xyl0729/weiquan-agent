"""Full approved library candidates supplement, never replace, core references."""
import re
import sqlite3
from datetime import date
from pathlib import Path
from app.agent.errors import DataIntegrityError
from app.retrieval.database import connect_database, get_metadata, lexical_tokens
from app.retrieval.search import _record_from_row, SearchHit

MAX_FTS_OR_TOKENS = 24
_CN_DIGITS = dict(zip('零〇一二两三四五六七八九', [0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9]))
_CN_UNITS = {'十': 10, '百': 100, '千': 1000}
_CN_NUMERALS = '零一二三四五六七八九'

# Vocabulary expansion, not a whitelist or mapping to legal conclusions/IDs.
VOCABULARY = (
    (('合同', '条款', '服务约定', '待签', '草稿'), ('民法典', '消费者权益保护法'), '合同 约定 格式条款 提示说明 排除主要权利'),
    (('保险', '拒赔', '保单'), ('保险法',), '保险合同 保险人 保险责任 提示说明 免责'),
    (('旅游', '跟团', '导游', '旅行社'), ('旅游法',), '旅游者 旅行社 导游 旅游行程 购物 强制交易'),
    (('物业', '物业费', '小区服务'), ('物业管理条例',), '物业服务 物业服务合同 业主'),
    (('工伤', '工伤认定'), ('工伤保险条例',), '工伤认定 申请 材料 用人单位'),
    (('个人信息', '隐私数据', '收集信息'), ('个人信息保护法',), '个人信息 处理 告知 同意 保存期限'),
    (('起诉', '民事诉讼', '举证', '证据提交'), ('民事诉讼法',), '举证 证据 当事人 提交'),
    (('执行异议', '执行复议'), ('执行异议复议司法解释',), '执行 异议 复议'),
    (('申请执行', '执行财产'), ('民事诉讼法', '执行变更追加司法解释'), '执行 申请 财产'),
    (('诉讼费', '起诉费用'), ('诉讼费用交纳办法',), '案件受理费 诉讼费用 交纳'),
    (('财产保全', '冻结财产'), ('财产保全司法解释',), '财产保全 申请 担保'),
    (('工程质量', '施工质量'), ('建设工程质量管理条例',), '建设工程 质量 施工 保修'),
    (('家暴', '家庭暴力'), ('反家庭暴力法', '人身保护令司法解释'), '家庭暴力 人身安全保护令'),
)
STOP = {'什么','怎么','如何','可以','是否','问题','需要','没有','我们','他们','这个','那个','相关','规定','处理','请问','法律','怎么办','为什么','是什么','能不能','应该','知道'}
ARTICLE = re.compile(r'第\s*([零〇一二三四五六七八九十百千万两\d]+)\s*条(?:\s*之\s*([零〇一二三四五六七八九十百两\d]+))?')
LAW_MENTION = re.compile(r'(?:^|[，。；：\s《])(?:我想问|我想了解|请问|请解释|想了解|根据|依据|关于|咨询|想问)?([\u4e00-\u9fff]{2,25}?(?:法|条例|司法解释))(?=中|的|第|》|[，。；？\s]|$)')
JUDICIAL_TITLE = re.compile(r'最高人民法院(?:、最高人民检察院)?关于[^。；，！？]{1,100}?(?:解释|规定|批复)(?:[（(][一二三四五六七八九十\d]+[）)])?(?=第|[，。；？\s]|$)')
INTENT_TERMS = (
    (('待签', '草稿', '签字', '签名', '盖章', '按指印', '合同成立', '口头约定', '口头合同'),
     ('口头形式', '数据电文', '合同书形式', '主要义务', '对方接受')),
    (('不得退款', '不退款', '自行更换', '自行变更'), ('格式条款', '未与对方协商', '提示或者说明义务', '显著方式', '排除', '主要权利', '不公平', '不合理')),
    (('举证', '证据提交'), ('提供证据', '有责任', '指定期限', '举证')),
    (('免责', '提示说明'), ('提示', '明确说明', '不承担责任', '格式条款')),
    (('服务没做好', '服务不到位', '不履行'), ('履行', '应当按照物业服务合同', '赔偿')),
    (('工伤认定',), ('工伤认定申请', '提交下列材料', '用人单位不认为')),
    (('告知', '保存期限'), ('告知下列事项', '保存期限')),
    (('购物', '不让上车'), ('购物', '强制交易', '中止服务', '另行付费')),
)


def _parse_article_number(text: str) -> int | None:
    if not text:
        return None
    if text.isascii():
        return int(text) if text.isdigit() else None
    if any(ch not in _CN_DIGITS and ch not in _CN_UNITS and ch != '万' for ch in text):
        return None
    if not any(ch in text for ch in '十百千万'):
        return int(''.join(str(_CN_DIGITS[ch]) for ch in text))
    total = section = digit = 0
    for ch in text:
        if ch in _CN_DIGITS:
            digit = _CN_DIGITS[ch]
        elif ch == '万':
            total += (section + digit) * 10000
            section = digit = 0
        else:
            section += (digit or 1) * _CN_UNITS[ch]
            digit = 0
    return total + section + digit


def _int_to_chinese(value: int) -> str:
    if value <= 0 or value >= 100_000:
        return str(value)
    if value < 10:
        return _CN_NUMERALS[value]
    if value < 20:
        return '十' + ('' if value == 10 else _CN_NUMERALS[value % 10])
    parts: list[str] = []
    units = ((10000, '万'), (1000, '千'), (100, '百'), (10, '十'), (1, ''))
    remaining = value
    need_zero = False
    for divisor, label in units:
        digit, remaining = divmod(remaining, divisor)
        if digit:
            if need_zero and parts:
                parts.append('零')
            need_zero = False
            parts.append(_CN_NUMERALS[digit] + label)
        elif parts:
            need_zero = True
    return ''.join(parts)


def _fts_phrase_tokens(phrase: str) -> list[str]:
    """Return FTS5-indexable tokens (2/3-grams or ASCII words) for a phrase."""
    tokens = [
        tok
        for tok in lexical_tokens(phrase)
        if tok not in STOP and (tok.isascii() or len(tok) <= 3)
    ]
    if not tokens:
        return []
    # Prefer 3-grams (most specific) and non-overlapping 2-grams (e.g. 提示/说明).
    three_grams = [tok for tok in tokens if not tok.isascii() and len(tok) == 3]
    two_grams = [tok for tok in tokens if not tok.isascii() and len(tok) == 2]
    ascii_tokens = [tok for tok in tokens if tok.isascii()]
    ordered: list[str] = []
    if ascii_tokens:
        ordered.extend(ascii_tokens)
    if three_grams:
        ordered.append(three_grams[0])
    if two_grams:
        ordered.append(two_grams[0])
        if len(two_grams) > 2:
            ordered.append(two_grams[-1])
    if len(three_grams) > 1:
        ordered.append(three_grams[-1])
    for tok in (*three_grams[1:-1], *two_grams[1:-1]):
        ordered.append(tok)
    return list(dict.fromkeys(ordered))


def build_bounded_match_query(
    message: str,
    *,
    priority_terms: list[str] | tuple[str, ...] = (),
    max_tokens: int = MAX_FTS_OR_TOKENS,
) -> str:
    """Build a bounded SQLite FTS5 OR query capped to at most max_tokens terms.

    Uses round-robin selection across priority phrases so multiple matched
    intent groups (e.g. contract formation + format clauses) each receive
    representation within the token cap.
    """
    selected: list[str] = []
    seen: set[str] = set()

    def _try_add(token: str) -> bool:
        if len(selected) >= max_tokens:
            return False
        if token in seen or token in STOP:
            return False
        seen.add(token)
        selected.append(token)
        return True

    phrases = [
        part
        for item in priority_terms
        for part in item.split()
        if part.strip()
    ]
    queues = [_fts_phrase_tokens(phrase) for phrase in phrases]
    # Round-robin across all priority phrases so no single intent group starves others.
    while len(selected) < max_tokens and any(queues):
        progressed = False
        for queue in queues:
            while queue:
                token = queue.pop(0)
                if _try_add(token):
                    progressed = True
                    break
            if len(selected) >= max_tokens:
                break
        if not progressed:
            break

    if len(selected) < max_tokens:
        message_tokens = [
            tok
            for tok in lexical_tokens(message)
            if tok not in STOP and (tok.isascii() or len(tok) <= 3)
        ]
        three_grams = [tok for tok in message_tokens if not tok.isascii() and len(tok) == 3]
        two_grams = [tok for tok in message_tokens if not tok.isascii() and len(tok) == 2]
        other = [tok for tok in message_tokens if tok.isascii() or len(tok) == 1]
        for group in (three_grams, two_grams, other):
            for tok in group:
                if len(selected) >= max_tokens:
                    break
                _try_add(tok)

    return ' OR '.join(f'"{token}"' for token in selected)


def focused_query(message):
    for marker in ('我只问', '只想问', '我问的是', '而是'):
        if marker in message:
            message = message.rsplit(marker, 1)[-1]
    segments = re.split(r'[，。；]', message)
    excluded = re.compile(r'^\s*(?:我(?:们)?(?:说的|问的)?|本案|此事|这次|本次|这件事|当前|现在|这|此|并)?(?:不是|不涉及|并非|不咨询|不要讨论|不问)')
    message = '，'.join(part for part in segments if not excluded.search(part))
    return message[-4000:]


def needs_previous_context(message):
    """Only elliptical followups may inherit the immediately preceding query."""
    current = focused_query(message).strip()
    if LAW_MENTION.search(current) or ARTICLE.search(current) or any(
        trigger in current for triggers, _, _ in VOCABULARY for trigger in triggers
    ):
        return False
    return len(current) <= 40 and bool(re.match(
        r'^(那|这|对方|他|她|然后|接下来|还有|为什么|怎么|可以|应该|是否|现在|我该|需要|材料|证据|多久|期限|如何|下一步|能否|能不能)', current))


def retrieve_expanded_statutes(path: Path, message: str, *, limit=4, require_machine_verification=True):
    message = focused_query(message)
    try:
        c = connect_database(path)
        try:
            meta = get_metadata(c)
            if (meta.get('placeholder_data') != 'false' or meta.get('schema_version') != '1'
                    or (require_machine_verification and meta.get('verification_mode') != 'machine_verified')):
                raise DataIntegrityError('consultation_library_unverified', '扩充法规库未通过核验门禁')
            names = c.execute('SELECT DISTINCT law_name,law_short FROM statutes').fetchall()
            canonical = lambda text: re.sub(r'\s+', '', text).translate(str.maketrans({'(': '（', ')': '）'}))
            known_titles = {canonical(row['law_name']) for row in names}
            if any(canonical(match.group(0)) not in known_titles for match in JUDICIAL_TITLE.finditer(message)):
                return []
            spans = sorted({(match.start(), match.end(), row['law_short']) for row in names
                for alias in (row['law_name'], row['law_short']) for match in re.finditer(re.escape(alias), message)},
                key=lambda item: (-(item[1]-item[0]), item[0]))
            positions = []
            for span in spans:
                if not any(span[0] >= old[0] and span[1] <= old[1] for old in positions):
                    positions.append(span)
            positions.sort()
            named = list(dict.fromkeys(span[2] for span in positions))
            if any(re.match(r'(?:的)?(?:司法解释|实施条例|实施细则|实施办法)', message[end:]) for _, end, _ in positions):
                # The parent law's name is not the requested uncollected
                # implementing instrument or numbered judicial interpretation.
                return []
            mentions = [m.group(1) for m in LAW_MENTION.finditer(message)]
            if not named and mentions:
                return []
            if ARTICLE.search(message):
                if not named:
                    return []
                rows = []
                for index, (_, end, name) in enumerate(positions):
                    segment = message[end:positions[index+1][0] if index+1 < len(positions) else len(message)]
                    for explicit in ARTICLE.finditer(segment):
                        clause = re.sub(r'\s+', '', explicit.group(0))
                        main_num = _parse_article_number(explicit.group(1))
                        sub_raw = explicit.group(2)
                        sub_num = _parse_article_number(sub_raw) if sub_raw else None
                        if sub_raw is not None:
                            canonical_clause = (
                                f'第{_int_to_chinese(main_num)}条之{_int_to_chinese(sub_num)}'
                                if main_num is not None and sub_num is not None
                                else clause
                            )
                            rows.extend(c.execute(
                                'SELECT * FROM statutes WHERE law_short=? AND article_no IN (?, ?) ORDER BY article_num LIMIT 1',
                                (name, clause, canonical_clause),
                            ).fetchall())
                        else:
                            canonical_clause = (
                                f'第{_int_to_chinese(main_num)}条'
                                if main_num is not None
                                else clause
                            )
                            number = main_num if main_num is not None else -1
                            rows.extend(c.execute(
                                "SELECT * FROM statutes WHERE law_short=? AND (article_no IN (?, ?) OR (article_num=? AND instr(article_no,'之')=0)) ORDER BY article_num LIMIT 1",
                                (name, clause, canonical_clause, number),
                            ).fetchall())
                records = [_record_from_row(row) for row in rows if row['effective_date'] <= date.today().isoformat()]
                return list({item.ref:item for item in records}.values())[:limit]
            expansions = [(laws, text) for triggers, laws, text in VOCABULARY if any(term in message for term in triggers)]
            preferred = named or list(dict.fromkeys(law for laws, _ in expansions for law in laws))
            intent_terms = list(dict.fromkeys(term for triggers, terms in INTENT_TERMS if any(trigger in message for trigger in triggers) for term in terms))
            priority_terms = [*intent_terms, *(text for _, text in expansions)]
            match_query = build_bounded_match_query(
                message,
                priority_terms=priority_terms,
                max_tokens=MAX_FTS_OR_TOKENS,
            )
            if not match_query:
                return []
            if preferred:
                # Scope before LIMIT; a global candidate cutoff can otherwise
                # bury the relevant article behind unrelated laws' common words.
                placeholders = ','.join('?' for _ in preferred)
                rows = c.execute(f'''SELECT s.*,bm25(statutes_fts,1.0,2.0,1.5) AS rank FROM statutes_fts
                    JOIN statutes s ON s.id=statutes_fts.rowid WHERE statutes_fts MATCH ? AND s.law_short IN ({placeholders})
                    ORDER BY rank ASC,s.article_num ASC LIMIT 150''', (match_query, *preferred)).fetchall()
                hits = [SearchHit(_record_from_row(row), -float(row['rank']), False) for row in rows]
            else:
                rows = c.execute('''SELECT s.*,bm25(statutes_fts,1.0,2.0,1.5) AS rank FROM statutes_fts
                    JOIN statutes s ON s.id=statutes_fts.rowid WHERE statutes_fts MATCH ?
                    ORDER BY rank ASC,s.article_num ASC LIMIT 80''', (match_query,)).fetchall()
                hits = [SearchHit(_record_from_row(row), -float(row['rank']), False) for row in rows]
            terms = {term for term in lexical_tokens(message) if len(term) >= 3 and term not in STOP and not any(x in term for x in ('什么', '怎么', '请问'))}
            short_terms = {term for term in lexical_tokens(message) if len(term) == 2 and term not in STOP}
            ranked = []
            for hit in hits:
                item = hit.statute
                if len(item.content) > 10000 or item.effective_date > date.today().isoformat():
                    continue
                if preferred and item.law_short not in preferred:
                    continue
                long_matches = sum(term in item.content for term in terms)
                short_matches = sum(term in item.content for term in short_terms)
                priority = sum(term in item.content for term in intent_terms) * 15
                if not named and long_matches < 1 and short_matches < 3 and not (preferred and priority):
                    continue
                if not preferred and long_matches < 2:
                    continue
                ranked.append((priority + long_matches * 4 + short_matches + hit.score, item))
            ranked.sort(key=lambda pair: (-pair[0], pair[1].law_short, pair[1].article_num))
            return [item for _, item in ranked[:limit]]
        finally:
            c.close()
    except DataIntegrityError:
        raise
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise DataIntegrityError('consultation_library_unavailable', '扩充法规检索暂不可用，请稍后重试') from exc
