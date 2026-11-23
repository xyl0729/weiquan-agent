"""Full approved library candidates supplement, never replace, core references."""
import re
import sqlite3
from datetime import date
from pathlib import Path
from app.agent.errors import DataIntegrityError
from app.retrieval.database import connect_database, get_metadata, lexical_tokens
from app.retrieval.search import _record_from_row, build_match_query, search_connection, SearchHit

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
ARTICLE = re.compile(r'第\s*([零〇一二三四五六七八九十百千万两\d]+)\s*条(?:之[零〇一二三四五六七八九十百\d]+)?')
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
                        numeric = explicit.group(1)
                        number = int(numeric) if numeric.isascii() and numeric.isdigit() and '之' not in clause else -1
                        rows.extend(c.execute("SELECT * FROM statutes WHERE law_short=? AND (article_no=? OR (article_num=? AND instr(article_no,'之')=0)) ORDER BY article_num LIMIT 1",
                            (name, clause, number)).fetchall())
                records = [_record_from_row(row) for row in rows if row['effective_date'] <= date.today().isoformat()]
                return list({item.ref:item for item in records}.values())[:limit]
            expansions = [(laws, text) for triggers, laws, text in VOCABULARY if any(term in message for term in triggers)]
            preferred = named or list(dict.fromkeys(law for laws, _ in expansions for law in laws))
            query = message + ' ' + ' '.join(text for _, text in expansions)
            intent_terms = list(dict.fromkeys(term for triggers, terms in INTENT_TERMS if any(trigger in message for trigger in triggers) for term in terms))
            query += ' ' + ' '.join(intent_terms)
            if preferred:
                # Scope before LIMIT; a global candidate cutoff can otherwise
                # bury the relevant article behind unrelated laws' common words.
                match_query = build_match_query(query)
                placeholders = ','.join('?' for _ in preferred)
                rows = c.execute(f'''SELECT s.*,bm25(statutes_fts,1.0,2.0,1.5) AS rank FROM statutes_fts
                    JOIN statutes s ON s.id=statutes_fts.rowid WHERE statutes_fts MATCH ? AND s.law_short IN ({placeholders})
                    ORDER BY rank ASC,s.article_num ASC LIMIT 150''', (match_query, *preferred)).fetchall()
                hits = [SearchHit(_record_from_row(row), -float(row['rank']), False) for row in rows]
            else:
                hits = search_connection(c, query, limit=80)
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
