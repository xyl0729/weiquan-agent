"""Read-only search over the maintained local statute corpus."""
import sqlite3
import re
import unicodedata
from pathlib import Path


# Expand common expressions with a clear equivalent in the corpus.
_QUERY_ALIASES = (
    (r'工资|薪水|(?:公司|单位|老板|用人单位)?(?:不发|未发|不给|拖欠)(?:工资|薪水|劳动报酬)|(?:工资|薪水)(?:没发|未发|被拖欠)',
     ('工资', '劳动报酬'), ('劳动法', '劳动合同法', '工资支付')),
    (r'(?:房东)?(?:押金不退|不退押金|扣押金)',
     ('押金', '保证金'), ('住房租赁条例', '民法典')),
    (r'(?:商家)?(?:不给退货|不让退货|拒绝退货)',
     ('退货', '退还商品'), ('消费者权益保护法', '民法典')),
)


def _literal(value: str) -> str:
    return value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def browse_laws(path: Path, *, query: str, law: str | None, offset: int, limit: int) -> dict:
    # mode=ro prevents a missing corpus from silently creating an empty file.
    connection = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
    connection.row_factory = sqlite3.Row
    try:
        metadata = dict(connection.execute('SELECT key,value FROM metadata').fetchall())
        laws = [dict(row) for row in connection.execute(
            'SELECT law_name,law_short,count(*) AS count FROM statutes GROUP BY law_name,law_short ORDER BY law_name')]
        clauses, values = [], []
        if law:
            clauses.append('law_name = ?'); values.append(law)
        # Accept article references without stored Chinese digits or spaces.
        search_text = unicodedata.normalize('NFKC', query)
        search_text = re.sub(r'《([^》]+)》', r'\1', search_text)
        pattern = re.compile(r'第\s*([零〇一二三四五六七八九十百千万两0-9]+)\s*条(?:\s*之\s*[零〇一二三四五六七八九十百千万两0-9]+)?')
        for article in pattern.finditer(search_text):
            compact = re.sub(r'\s+', '', article[0])
            if article[1].isascii() and article[1].isdigit() and '之' not in compact:
                number = int(article[1])
                if not 1 <= number <= 100_000:
                    clauses.append('0')
                else:
                    clauses.append("(article_num = ? AND instr(article_no, '之') = 0)")
                    values.append(number)
            else:
                clauses.append('article_no = ?'); values.append(compact)
        explicit_article = pattern.search(search_text) is not None
        search_text = pattern.sub(' ', search_text).strip()
        alias = next(((terms, preferred) for expression, terms, preferred in _QUERY_ALIASES
                      if not explicit_article and re.fullmatch(expression, search_text)), None)
        match = "(law_name || ' ' || law_short || ' ' || article_no || ' ' || content) LIKE ? ESCAPE '\\'"
        ranking, rank_values = '', []
        if alias:
            terms, preferred = alias
            clauses.append('(' + ' OR '.join(match for _ in terms) + ')')
            values.extend('%' + _literal(term) + '%' for term in terms)
            ranking = 'CASE WHEN ' + ' OR '.join('instr(law_short, ?) > 0' for _ in preferred) + ' THEN 0 ELSE 1 END, '
            rank_values.extend(preferred)
        else:
            for token in search_text.split():
                clauses.append(match)
                values.append('%' + _literal(token) + '%')
        where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
        total = connection.execute('SELECT count(*) FROM statutes' + where, values).fetchone()[0]
        rows = connection.execute(
            'SELECT * FROM statutes' + where + ' ORDER BY ' + ranking + 'law_name,article_num,id LIMIT ? OFFSET ?',
            [*values, *rank_values, limit, offset],
        ).fetchall()
        items = [{key: row[key] for key in ('law_name', 'article_no', 'content', 'chapter', 'effective_date', 'source_url')}
                 | {'ref': f"{row['law_short']}.{row['article_no']}"} for row in rows]
        # Operational verification notes can contain repository paths. Publish
        # a product-facing warning without exposing those implementation notes.
        warning = ('当前法规库含演示内容，不应作为实际法律依据，请先核对官方文本。'
                   if metadata.get('placeholder_data', '').lower() == 'true'
                   else '机器核验收录，查询结果请结合官方现行文本使用。'
                   if metadata.get('verification_mode') == 'machine_verified'
                   else '本地收录内容需随法规更新重新核验，请核对官方现行文本。')
        return dict(query=query, selected_law=law, offset=offset, limit=limit, total=total,
                    total_statutes=sum(item['count'] for item in laws), laws=laws, items=items,
                    ingested_at=metadata.get('ingested_at'), warning=warning,
                    verification_mode=metadata.get('verification_mode', 'maintained_seed'),
                    corpus_notice='仅搜索本地已收录法条，并非全国完整或实时法规库；适用前请核对官方现行文本。')
    finally:
        connection.close()
