"""An isolated SQLite candidate catalog. This module never activates statutes."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from app.retrieval.candidates import audit_batch

_SCHEMA = """
CREATE TABLE IF NOT EXISTS candidate_batches (
 batch_id TEXT PRIMARY KEY, digest TEXT NOT NULL, integrity_ok INTEGER NOT NULL CHECK(integrity_ok IN (0,1)), manifest_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS candidate_documents (
 batch_id TEXT NOT NULL REFERENCES candidate_batches(batch_id), version_id TEXT NOT NULL,
 document_id TEXT NOT NULL, payload_json TEXT NOT NULL, PRIMARY KEY(batch_id, version_id)
);
CREATE TABLE IF NOT EXISTS candidate_articles (
 batch_id TEXT NOT NULL, article_id TEXT NOT NULL, version_id TEXT NOT NULL,
 law_short TEXT NOT NULL, article_no TEXT NOT NULL, content TEXT NOT NULL, payload_json TEXT NOT NULL,
 PRIMARY KEY(batch_id,article_id), FOREIGN KEY(batch_id,version_id) REFERENCES candidate_documents(batch_id,version_id)
);
CREATE TABLE IF NOT EXISTS candidate_issues (
 batch_id TEXT NOT NULL REFERENCES candidate_batches(batch_id), ordinal INTEGER NOT NULL,
 payload_json TEXT NOT NULL, PRIMARY KEY(batch_id,ordinal)
);
PRAGMA user_version=1;
"""


def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _connect_readonly(path: Path):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError('catalog does not exist')
    connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    connection.execute('PRAGMA query_only=ON')
    return connection


def import_batches(batch_dirs: list[Path], catalog_path: Path) -> dict:
    """Audit all inputs before any write; immutable batch digests make retries safe.

    Imports with issues remain quarantined. Raw review_status fields are preserved
    as source data and do not constitute approval for release.
    """
    if not isinstance(batch_dirs, list) or not batch_dirs:
        raise ValueError('provide at least one batch directory')
    audited = [audit_batch(Path(path)) for path in batch_dirs]
    unique = {}
    for batch in audited:
        existing = unique.get(batch['batch_id'])
        if existing and existing['input_digest'] != batch['input_digest']:
            raise ValueError('conflicting input batch IDs')
        unique[batch['batch_id']] = batch
    path = Path(catalog_path).resolve()
    if any(path.is_relative_to(Path(directory).resolve()) for directory in batch_dirs):
        raise ValueError('catalog must be outside all input batches')
    # Check immutable identities read-only before opening a writer or running DDL.
    known = {}
    if path.exists():
        with closing(_connect_readonly(path)) as connection:
            if connection.execute('PRAGMA user_version').fetchone()[0] != 1:
                raise ValueError('unsupported candidate catalog schema')
            known = dict(connection.execute('SELECT batch_id,digest FROM candidate_batches'))
        for batch in unique.values():
            if batch['batch_id'] in known and known[batch['batch_id']] != batch['input_digest']:
                raise ValueError('existing batch ID has different input digest')
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    report = []
    try:
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute('PRAGMA foreign_keys=ON')
            # All input validation and immutable checks precede schema creation.
            if new_file:
                connection.executescript(_SCHEMA)
            connection.execute('BEGIN IMMEDIATE')
            for batch in unique.values():
                batch_id = batch['batch_id']
                current = connection.execute('SELECT digest FROM candidate_batches WHERE batch_id=?', (batch_id,)).fetchone()
                if current:
                    if current[0] != batch['input_digest']:
                        raise ValueError('existing batch ID has different input digest')
                    status = 'unchanged'
                else:
                    connection.execute('INSERT INTO candidate_batches VALUES (?,?,?,?)', (batch_id, batch['input_digest'], int(batch['integrity_ok']), _encode(batch['manifest'])))
                    connection.executemany('INSERT INTO candidate_documents VALUES (?,?,?,?)', [(batch_id, doc['version_id'], doc['document_id'], _encode(doc)) for doc in batch['documents']])
                    connection.executemany('INSERT INTO candidate_articles VALUES (?,?,?,?,?,?,?)', [(batch_id, art['article_id'], art['version_id'], art['law_short'], art['article_no'], art['content'], _encode(art)) for art in batch['articles']])
                    connection.executemany('INSERT INTO candidate_issues VALUES (?,?,?)', [(batch_id, n, _encode(issue)) for n, issue in enumerate(batch['issues'])])
                    status = 'imported' if batch['integrity_ok'] else 'quarantined'
                report.append(dict(batch_id=batch_id, status=status, integrity_ok=batch['integrity_ok'], input_digest=batch['input_digest'], documents=len(batch['documents']), articles=len(batch['articles']), issues=len(batch['issues'])))
    except Exception:
        if new_file:
            path.unlink(missing_ok=True)
        raise
    return dict(batches=report, documents=sum(b['documents'] for b in report), articles=sum(b['articles'] for b in report), issues=sum(b['issues'] for b in report))


def read_candidates(catalog_path: Path, query: str = '', limit: int = 20) -> list[dict]:
    """Read candidate articles with original document and batch integrity context.

    Search is literal substring matching, parameterized and read-only. This API is
    deliberately separate from the application's authoritative statute search.
    """
    if not isinstance(query, str) or len(query) > 10_000 or type(limit) is not int or not 1 <= limit <= 10_000:
        raise ValueError('invalid query or limit')
    with closing(_connect_readonly(catalog_path)) as connection:
        rows = connection.execute('''SELECT a.batch_id,a.payload_json,d.payload_json,b.integrity_ok
          FROM candidate_articles a JOIN candidate_documents d USING(batch_id,version_id)
          JOIN candidate_batches b USING(batch_id)
          WHERE ?='' OR instr(a.content,?)>0 OR instr(a.law_short,?)>0 OR instr(a.article_no,?)>0
          ORDER BY a.batch_id,a.article_id LIMIT ?''', (query, query, query, query, limit)).fetchall()
        result = []
        for batch_id, article_json, document_json, integrity_ok in rows:
            article = json.loads(article_json)
            article.update(batch_id=batch_id, document=json.loads(document_json), integrity_ok=bool(integrity_ok),
                           issues=[json.loads(row[0]) for row in connection.execute('SELECT payload_json FROM candidate_issues WHERE batch_id=? ORDER BY ordinal', (batch_id,))])
            result.append(article)
        return result
