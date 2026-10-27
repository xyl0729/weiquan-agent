"""Read-only, literal search over the maintained local statute corpus."""
import sqlite3
import re
import unicodedata
from pathlib import Path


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
        search_text = pattern.sub(' ', search_text)
        for token in search_text.split():
            clauses.append("(law_name || ' ' || law_short || ' ' || article_no || ' ' || content) LIKE ? ESCAPE '\\'")
            values.append('%' + _literal(token) + '%')
        where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
        total = connection.execute('SELECT count(*) FROM statutes' + where, values).fetchone()[0]
        rows = connection.execute('SELECT * FROM statutes' + where + ' ORDER BY law_name,article_num,id LIMIT ? OFFSET ?',
                                  [*values, limit, offset]).fetchall()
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
