"""Offline, explicit human-review gate from an isolated catalog to a new snapshot.

Ledger JSON format (strict keys): ``{"schema_version": 1, "approvals": [...]}``.
Each approval has batch_id, article_id, source_sha256, content_sha256, reviewer,
reviewed_at (ISO timestamp with timezone), and evidence: {path, sha256}. Content
hashes cover the exact unnormalized UTF-8 article text. Evidence paths are bounded
regular files relative to the ledger directory, without traversal or symlinks.
One record approves exactly one article; invalid records abort the entire build.
Ledgers are limited to 8 MiB/100,000 records, evidence files to 16 MiB and
32 path components/1024 characters. Hidden and credential-like evidence paths
and ledger filenames are rejected before their content is read. Digests use
lowercase hexadecimal. Existing seed text is preserved when references match
after whitespace runs are collapsed to one space (with outer whitespace stripped).

The ledger must be supplied by the organization after actual human review. These
checks bind a record to bytes; they cannot establish the reviewer's identity or
prove that review occurred. This module never generates approvals or activates a
snapshot. Source review_status, including "approved", is never authorization.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from app.retrieval.candidates import _sensitive_path
from app.retrieval.database import rebuild_database
from app.retrieval.schema import SeedBundle, StatuteSeed, load_seed_bundle

_SHA = re.compile(r'[0-9a-f]{64}\Z')
_APPROVAL_KEYS = {'batch_id', 'article_id', 'source_sha256', 'content_sha256', 'reviewer', 'reviewed_at', 'evidence'}
_TABLES = {
    'candidate_batches': {'batch_id', 'digest', 'integrity_ok', 'manifest_json'},
    'candidate_documents': {'batch_id', 'version_id', 'document_id', 'payload_json'},
    'candidate_articles': {'batch_id', 'article_id', 'version_id', 'law_short', 'article_no', 'content', 'payload_json'},
    'candidate_issues': {'batch_id', 'ordinal', 'payload_json'},
}


class ReleaseError(ValueError):
    """A fixed, payload-free gate reason safe for offline JSON reporting."""

    def __init__(self, message):
        super().__init__(message)
        self.code = re.sub(r'[^a-z0-9]+', '_', message.lower()).strip('_')


def _json(text):
    if not isinstance(text, (str, bytes, bytearray)):
        raise ReleaseError('invalid review/catalog JSON')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ReleaseError('duplicate JSON key')
            result[key] = value
        return result
    try:
        return json.loads(text, object_pairs_hook=unique,
                          parse_constant=lambda value: (_ for _ in ()).throw(ReleaseError('invalid JSON constant')))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ReleaseError('invalid review/catalog JSON') from exc


def _text(value, *, max_length=16_384):
    if not isinstance(value, str) or not value.strip() or len(value) > max_length or '\x00' in value:
        raise ReleaseError('invalid approval or candidate string')
    try:
        value.encode('utf-8')
    except UnicodeError as exc:
        raise ReleaseError('invalid Unicode') from exc
    return value


def _sha(value):
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise ReleaseError('invalid SHA256')
    return value


def _day(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ReleaseError('missing or invalid candidate date')
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ReleaseError('missing or invalid candidate date') from exc


def _article_number(article):
    number = article.get('article_num')
    match = re.fullmatch(r'第([0-9一二三四五六七八九十百千万零〇两]+)条(?:之[0-9一二三四五六七八九十百千万零〇两]+)?', article['article_no'])
    if type(number) is not int or not 1 <= number <= 100_000 or not match:
        raise ReleaseError('invalid article number')
    text = match[1]
    if any(c.isascii() for c in text) and not text.isascii():
        raise ReleaseError('invalid article number')
    digits = {'零':0, '〇':0, '一':1, '二':2, '两':2, '三':3, '四':4, '五':5, '六':6, '七':7, '八':8, '九':9}
    if text.isascii():
        parsed = int(text)
    elif not any(c in text for c in '十百千万'):
        parsed = int(''.join(str(digits[c]) for c in text))
    else:
        total = section = digit = 0
        for char in text:
            if char in digits:
                digit = digits[char]
            elif char in '十百千':
                section += (digit or 1) * {'十':10, '百':100, '千':1000}[char]
                digit = 0
            elif char == '万':
                total += (section + digit) * 10_000
                section = digit = 0
            else:
                raise ReleaseError('invalid article number')
        parsed = total + section + digit
    if parsed != number:
        raise ReleaseError('article number does not match reference')


def _evidence(ledger, record):
    if not isinstance(record, dict) or set(record) != {'path', 'sha256'}:
        raise ReleaseError('invalid evidence record')
    relative = _text(record['path'])
    if _sensitive_path(relative):
        raise ReleaseError('sensitive evidence path is not accepted')
    expected_sha = _sha(record['sha256'])
    parts = relative.split('/')
    if len(relative) > 1024 or len(parts) > 32 or any(part in ('', '.', '..') for part in parts) or ':' in relative or '\\' in relative:
        raise ReleaseError('unsafe evidence path')
    root = ledger.parent.resolve()
    target = root
    for part in parts:
        target = target / part
        if target.is_symlink() or not target.resolve().is_relative_to(root):
            raise ReleaseError('unsafe evidence link')
    if not target.is_file() or target.stat().st_size > 16 * 1024 * 1024:
        raise ReleaseError('missing or oversized evidence')
    if hashlib.sha256(target.read_bytes()).hexdigest() != expected_sha:
        raise ReleaseError('evidence hash mismatch')


def _approvals(path, as_of):
    if path is None:
        return []
    path = Path(path)
    if path.is_symlink():
        raise ReleaseError('approval ledger symlinks are not accepted')
    if _sensitive_path(path.name) or _sensitive_path(path.resolve().name):
        raise ReleaseError('sensitive approval ledger path is not accepted')
    if not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
        raise ReleaseError('missing or oversized approval ledger')
    ledger = _json(path.read_text(encoding='utf-8'))
    if not isinstance(ledger, dict) or set(ledger) != {'schema_version', 'approvals'} or type(ledger['schema_version']) is not int or ledger['schema_version'] != 1:
        raise ReleaseError('unsupported approval ledger schema')
    records = ledger['approvals']
    if not isinstance(records, list) or len(records) > 100_000:
        raise ReleaseError('invalid approval list')
    seen = set()
    for record in records:
        if not isinstance(record, dict) or set(record) != _APPROVAL_KEYS:
            raise ReleaseError('invalid approval fields')
        for key in ('batch_id', 'article_id', 'reviewer', 'reviewed_at'):
            _text(record[key])
        for key in ('source_sha256', 'content_sha256'):
            _sha(record[key])
        timestamp = record['reviewed_at']
        try:
            reviewed = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
        except ValueError as exc:
            raise ReleaseError('invalid human review timestamp') from exc
        if 'T' not in timestamp or reviewed.tzinfo is None or reviewed.date() > as_of:
            raise ReleaseError('invalid or future human review timestamp')
        key = record['batch_id'], record['article_id']
        if key in seen:
            raise ReleaseError('duplicate approval')
        seen.add(key)
        _evidence(path, record['evidence'])
    return records


def _selected(catalog, approvals, as_of):
    if not catalog.is_file():
        raise ReleaseError('catalog does not exist')
    result = []
    try:
        with closing(sqlite3.connect(catalog.resolve().as_uri() + '?mode=ro', uri=True)) as connection:
            connection.execute('PRAGMA query_only=ON')
            connection.execute('BEGIN')
            if connection.execute('PRAGMA user_version').fetchone()[0] != 1:
                raise ReleaseError('unsupported candidate catalog schema')
            for table, columns in _TABLES.items():
                row = connection.execute("SELECT type FROM sqlite_master WHERE name=?", (table,)).fetchone()
                if row != ('table',) or {r[1] for r in connection.execute(f'PRAGMA table_info({table})')} != columns:
                    raise ReleaseError('not a candidate catalog schema')
            for approval in approvals:
                row = connection.execute('''SELECT a.version_id,a.law_short,a.article_no,a.content,a.payload_json,
                    d.document_id,d.payload_json,b.integrity_ok
                    FROM candidate_articles a JOIN candidate_documents d USING(batch_id,version_id)
                    JOIN candidate_batches b USING(batch_id)
                    WHERE a.batch_id=? AND a.article_id=?''', (approval['batch_id'], approval['article_id'])).fetchall()
                if len(row) != 1:
                    raise ReleaseError('approval does not identify exactly one candidate')
                version, law_short, article_no, content, art_json, document_id, doc_json, integrity = row[0]
                if integrity != 1 or connection.execute('SELECT 1 FROM candidate_issues WHERE batch_id=? LIMIT 1', (approval['batch_id'],)).fetchone():
                    raise ReleaseError('approved batch is quarantined or has issues')
                art, doc = _json(art_json), _json(doc_json)
                if not isinstance(art, dict) or not isinstance(doc, dict):
                    raise ReleaseError('invalid candidate payload')
                if (art.get('article_id'), art.get('version_id'), art.get('law_short'), art.get('article_no'), art.get('content')) != (approval['article_id'], version, law_short, article_no, content):
                    raise ReleaseError('catalog article payload mismatch')
                if doc.get('version_id') != version or doc.get('document_id') != document_id:
                    raise ReleaseError('catalog document payload mismatch')
                for key in ('document_id', 'version_id', 'law_name', 'law_short', 'effective_date', 'source_sha256', 'source_url'):
                    if art.get(key) != doc.get(key):
                        raise ReleaseError('article/document mismatch')
                for item in (art, doc):
                    if item.get('quality_flags') != [] or 'reject' in _text(item.get('review_status')).lower():
                        raise ReleaseError('candidate carries quality flags or rejection')
                if doc.get('validity_status') != 'effective' or doc.get('jurisdiction') != '全国':
                    raise ReleaseError('candidate must be effective and national')
                if _day(doc.get('publication_date')) > as_of or _day(doc.get('effective_date')) > as_of:
                    raise ReleaseError('candidate not yet published/effective')
                if doc.get('expiry_date') is not None and _day(doc['expiry_date']) <= as_of:
                    raise ReleaseError('candidate expired')
                _article_number(art)
                if _sha(art.get('source_sha256')) != approval['source_sha256'] or hashlib.sha256(_text(content, max_length=1_000_000).encode('utf-8')).hexdigest() != approval['content_sha256']:
                    raise ReleaseError('approval content/source hash mismatch')
                result.append((art, doc))
    except sqlite3.DatabaseError as exc:
        raise ReleaseError('invalid candidate catalog') from exc
    return result


def build_release(catalog_path: Path, seed_path: Path, output_path: Path, *, as_of: date, approvals_path: Path | None = None) -> dict:
    """Build a new legacy-compatible SQLite snapshot; never replace or activate one.

    Missing/empty approvals produce only the original seed. Every supplied record
    must validate, even if another record already coalesces with a seed reference.
    The private build is published with an exclusive atomic hard link, so a target
    created concurrently is preserved. A filesystem without hard links fails safe.
    """
    if type(as_of) is not date:
        raise ReleaseError('as_of must be a date')
    catalog, seed, output = Path(catalog_path), Path(seed_path), Path(output_path)
    if os.path.lexists(output):
        raise ReleaseError('output must be a new path')
    # Resolve only the parent: resolving the leaf would conceal a dangling link.
    output = output.parent.resolve() / output.name
    inputs = [catalog, seed] + ([Path(approvals_path)] if approvals_path is not None else [])
    if any(output == item.resolve() for item in inputs):
        raise ReleaseError('output aliases an input')
    approvals = _approvals(approvals_path, as_of)
    candidates = _selected(catalog, approvals, as_of)
    bundle = load_seed_bundle(seed)
    statutes = list(bundle.statutes)
    refs = {s.ref: s for s in statutes}
    versions = {}
    seed_versions = {}
    for statute in statutes:
        for law in (('name', statute.law_name), ('short', statute.law_short)):
            seed_versions.setdefault(law, set()).add(statute.effective_date)
    for article, document in candidates:
        signature = tuple(document.get(k) for k in ('version_id', 'law_name', 'law_short', 'publication_date', 'effective_date', 'expiry_date', 'source_sha256', 'source_url'))
        for law in (('name', document['law_name']), ('short', document['law_short'])):
            if law in versions and versions[law] != signature:
                raise ReleaseError('ambiguous selected versions for the same law')
            versions[law] = signature
            if law in seed_versions and seed_versions[law] != {_day(document['effective_date'])}:
                raise ReleaseError('candidate version conflicts with seed law')
        statute = StatuteSeed.model_validate({key: article.get(key) for key in StatuteSeed.model_fields})
        if statute.ref in refs:
            existing = refs[statute.ref]
            if existing.law_name != statute.law_name or ' '.join(existing.content.split()) != ' '.join(statute.content.split()):
                raise ReleaseError('conflicting content for existing reference')
            continue
        refs[statute.ref] = statute
        statutes.append(statute)
    release = SeedBundle(placeholder_data=bundle.placeholder_data, warning=bundle.warning, statutes=statutes)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.statute-release-', dir=output.parent) as private:
        built = Path(private) / 'snapshot.db'
        count = rebuild_database(release, built)
        os.link(built, output)
    return dict(status='built', output=str(output), statute_count=count, seed_count=len(bundle.statutes), approved_count=len(approvals), added_count=count-len(bundle.statutes))
