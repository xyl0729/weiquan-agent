"""Offline, non-authoritative validation of quarantined statute collection batches."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path, PureWindowsPath

_SHA = re.compile(r'[0-9a-fA-F]{64}\Z')
_MAX_FILE = 128 * 1024 * 1024
_MAX_ROWS = 100_000
_MAX_FILES = 10_000
_MAX_BATCH_BYTES = 1024 * 1024 * 1024


def _check_unicode(value):
    """JSON permits escaped surrogates which SQLite/UTF-8 cannot represent."""
    if isinstance(value, str):
        try:
            value.encode('utf-8')
        except UnicodeEncodeError as exc:
            raise ValueError('JSON contains invalid Unicode') from exc
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_unicode(key)
            _check_unicode(item)
    elif isinstance(value, list):
        for item in value:
            _check_unicode(item)


def _sensitive_path(relative: str) -> bool:
    for part in relative.split('/'):
        lowered = part.lower()
        if lowered.startswith('.') and relative != '.gitignore':
            return True
        if (any(word in lowered for word in ('credential', 'secret', 'private_key', 'access_token'))
                or lowered.endswith(('.key', '.pem', '.p12', '.pfx'))
                or lowered in ('id_rsa', 'id_ed25519', 'kubeconfig')):
            return True
    return False


def _safe(root: Path, relative: str) -> Path:
    if (not isinstance(relative, str) or not relative or '\\' in relative
            or ':' in relative or Path(relative).is_absolute()
            or PureWindowsPath(relative).is_absolute()
            or any(p in ('..', '.', '') for p in relative.split('/'))):
        raise ValueError(f'unsafe batch path: {relative!r}')
    target = root.joinpath(relative)
    if not target.resolve().is_relative_to(root):
        raise ValueError(f'batch path escapes root: {relative}')
    return target


def _bytes(path: Path) -> bytes:
    if path.stat().st_size > _MAX_FILE:
        raise ValueError(f'file too large: {path.name}')
    return path.read_bytes()


def _json(data: bytes, path: str):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'duplicate JSON key in {path}: {key}')
            result[key] = value
        return result
    try:
        result = json.loads(data.decode('utf-8-sig'), object_pairs_hook=unique,
                          parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f'invalid JSON constant {value}')))
        _check_unicode(result)
        return result
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f'invalid JSON in {path}') from exc


def _text(record: dict, key: str, *, optional=False, max_length=16_384):
    value = record.get(key)
    if optional and value is None:
        return
    if not isinstance(value, str) or not value.strip() or len(value) > max_length or '\x00' in value:
        raise ValueError(f'invalid {key}')


def _date(record: dict, key: str):
    value = record.get(key)
    if value is None:
        return
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError(f'invalid {key}')
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f'invalid {key}') from exc


def _common(record: dict):
    if not isinstance(record, dict):
        raise ValueError('record must be an object')
    for key in ('document_id', 'version_id', 'law_name', 'law_short', 'source_url', 'review_status'):
        _text(record, key)
    if not isinstance(record.get('quality_flags'), list) or any(not isinstance(x, str) or not x for x in record['quality_flags']):
        raise ValueError('quality_flags must contain strings')
    if not isinstance(record.get('source_sha256'), str) or not _SHA.fullmatch(record['source_sha256']):
        raise ValueError('invalid source_sha256')
    for key in ('publication_date', 'effective_date', 'expiry_date', 'amendment_date'):
        _date(record, key)


def audit_batch(batch_dir: Path) -> dict:
    """Validate without network access or input mutation; structural damage raises ValueError.

    Readable integrity/quality failures are retained as issues, never as human approval.
    The digest binds every input file, including unlisted provenance files.
    """
    root = Path(batch_dir).resolve()
    if not root.is_dir():
        raise ValueError('batch directory does not exist')
    files = []
    total_size = 0
    # Preflight every path and size before reading any content. Unexpected
    # credentials are rejected by path only; their content must never be read.
    for item in sorted(root.rglob('*')):
        rel = item.relative_to(root).as_posix()
        _check_unicode(rel)
        if _sensitive_path(rel):
            raise ValueError(f'sensitive input path is not accepted: {rel}')
        safe = _safe(root, rel)
        if item.is_symlink():
            raise ValueError(f'symlinks are not accepted in batch: {rel}')
        if safe.is_file():
            size = safe.stat().st_size
            if size > _MAX_FILE:
                raise ValueError(f'file too large: {rel}')
            total_size += size
            files.append((rel, safe))
            if len(files) > _MAX_FILES or total_size > _MAX_BATCH_BYTES:
                raise ValueError('batch exceeds size bounds')
        elif not safe.is_dir():
            raise ValueError(f'non-regular input path: {rel}')
    contents = {rel: _bytes(path) for rel, path in files}
    digest = hashlib.sha256()
    for rel, data in contents.items():
        digest.update(rel.encode('utf-8') + b'\0' + hashlib.sha256(data).digest())
    for required in ('manifest.json', 'documents.jsonl', 'articles.jsonl'):
        if required not in contents:
            raise ValueError(f'missing required {required}')
    manifest = _json(contents['manifest.json'], 'manifest.json')
    if not isinstance(manifest, dict):
        raise ValueError('manifest must be an object')
    _text(manifest, 'batch_id', max_length=200)
    if type(manifest.get('format_version')) is not int or manifest['format_version'] != 1:
        raise ValueError('unsupported format_version')
    for key in ('documents', 'versions', 'articles', 'source_files'):
        if type(manifest.get(key)) is not int or not 0 <= manifest[key] <= _MAX_ROWS:
            raise ValueError(f'invalid manifest count {key}')
    # Raw collector responses are data, never executable input. Reject corrupt
    # JSON evidence rather than treating an unreadable file as validated proof.
    evidence = {}
    for rel, data in contents.items():
        if rel.startswith(('sources/', 'raw/')) and rel.endswith('.json'):
            parsed = _json(data, rel)
            if not isinstance(parsed, (dict, list)):
                raise ValueError(f'invalid raw response {rel}')
            evidence[rel] = parsed
    records = {}
    for name in ('documents', 'articles'):
        lines = contents[name + '.jsonl'].splitlines()
        if len(lines) > _MAX_ROWS:
            raise ValueError('too many records')
        rows = [_json(line, f'{name}.jsonl:{n}') for n, line in enumerate(lines, 1) if line.strip()]
        if len(rows) != manifest[name]:
            raise ValueError(f'manifest {name} count mismatch')
        records[name] = rows
    issues = []

    def issue(code, path, message, **locator):
        issues.append(dict(code=code, severity='error', path=path, message=message, **locator))

    source_count = sum(rel.startswith('sources/') for rel in contents)
    if source_count != manifest['source_files']:
        issue('source_file_count_mismatch', 'manifest.json',
              f"Source inventory declares {manifest['source_files']} files; found {source_count}")

    expected = {}
    if 'checksums.sha256' not in contents:
        issue('checksums_missing', 'checksums.sha256', 'Checksum inventory is absent')
    else:
        for number, line in enumerate(contents['checksums.sha256'].decode('utf-8-sig').splitlines(), 1):
            if not line.strip():
                continue
            match = re.fullmatch(r'([0-9a-fA-F]{64}) [ *](.+)', line)
            if not match:
                raise ValueError(f'malformed checksum line {number}')
            sha, rel = match.groups()
            _safe(root, rel)
            if rel == 'checksums.sha256' or rel in expected:
                raise ValueError('duplicate or recursive checksum entry')
            expected[rel] = sha.lower()
            if rel not in contents:
                issue('file_missing', rel, 'Checksummed file is absent', line=number)
            elif hashlib.sha256(contents[rel]).hexdigest() != sha.lower():
                issue('checksum_mismatch', rel, 'File differs from checksum inventory', line=number)
        for rel in contents:
            if rel not in expected and rel not in ('checksums.sha256', '.gitignore'):
                issue('checksum_unlisted', rel, 'Input file is absent from checksum inventory')
    documents = {}
    for number, doc in enumerate(records['documents'], 1):
        _common(doc)
        version = doc['version_id']
        if version in documents:
            raise ValueError(f'duplicate version_id {version}')
        documents[version] = doc
        for key in ('document_type', 'issuer', 'jurisdiction', 'validity_status', 'source_file', 'retrieved_at'):
            _text(doc, key)
        for key in ('document_number', 'canonical_url', 'validity_basis', 'extraction_method', 'priority'):
            _text(doc, key, optional=True)
        if 'other_versions_seen' in doc and (not isinstance(doc['other_versions_seen'], list)
                or any(not isinstance(item, dict) for item in doc['other_versions_seen'])):
            raise ValueError('other_versions_seen must contain objects')
        try:
            retrieved = datetime.fromisoformat(doc['retrieved_at'].replace('Z', '+00:00'))
            if 'T' not in doc['retrieved_at'] or retrieved.tzinfo is None:
                raise ValueError('retrieved_at must include time and timezone')
        except ValueError as exc:
            raise ValueError('invalid retrieved_at') from exc
        if doc.get('expected_id_match') is not None and type(doc['expected_id_match']) is not bool:
            raise ValueError('expected_id_match must be boolean or null')
        for path_key, hash_key in (('source_file', 'source_sha256'), ('source_pdf', 'source_pdf_sha256')):
            filename, sha = doc.get(path_key), doc.get(hash_key)
            if filename is None and sha is None:
                continue
            _text(doc, path_key)
            if not isinstance(sha, str) or not _SHA.fullmatch(sha):
                raise ValueError(f'invalid {hash_key}')
            # Existing collector records filenames relative to sources/.
            _safe(root, filename)
            rel = filename if filename.startswith('sources/') else 'sources/' + filename
            _safe(root, rel)
            if rel not in contents:
                issue('file_missing', rel, 'Document source is absent', version_id=version)
            elif hashlib.sha256(contents[rel]).hexdigest() != sha.lower():
                issue('source_hash_mismatch', rel, 'Document source hash does not match record', version_id=version)
        if version.startswith('flkv-'):
            # Both saved detail and collector-selected official search rows can
            # supply machine-checkable provenance. Neither is human review.
            candidates = [evidence.get(f'sources/detail-{version[5:]}.json')]
            for rel, raw in evidence.items():
                if rel.startswith('raw/') and isinstance(raw, dict):
                    result = raw.get('result')
                    if isinstance(result, dict):
                        candidates.append(result.get('chosen'))
            proven = any(isinstance(item, dict)
                         and item.get('bbbs') == version[5:]
                         and item.get('title') == doc['law_name']
                         and type(item.get('sxx')) is int and item['sxx'] == 3
                         and item.get('gbrq') == doc.get('publication_date')
                         and item.get('sxrq') == doc.get('effective_date')
                         for item in candidates)
            if not proven:
                has_version = any(isinstance(item, dict) and item.get('bbbs') == version[5:]
                                  for item in candidates)
                issue('metadata_evidence_mismatch' if has_version else 'metadata_evidence_missing', 'documents.jsonl',
                      ('Saved version evidence differs from title/date/effectiveness metadata; needs review'
                       if has_version else 'No saved official detail/selected search row for this version; effective metadata is unverified'),
                      version_id=version, line=number)
        if doc['quality_flags']:
            issue('quality_flags', 'documents.jsonl', 'Source document carries quality flags', version_id=version, line=number)
    if len(documents) != manifest['versions']:
        raise ValueError('manifest versions count mismatch')
    articles = set()
    for number, article in enumerate(records['articles'], 1):
        _common(article)
        for key in ('article_id', 'article_no', 'content', 'source_locator'):
            _text(article, key, max_length=1_000_000 if key == 'content' else 16_384)
        if type(article.get('article_num')) is not int or not 1 <= article['article_num'] <= 100_000:
            raise ValueError('invalid article_num')
        if article['article_id'] in articles:
            raise ValueError('duplicate article_id')
        articles.add(article['article_id'])
        doc = documents.get(article['version_id'])
        if doc is None or any(article[k] != doc[k] for k in ('document_id', 'law_name', 'law_short', 'source_sha256', 'effective_date', 'source_url')):
            raise ValueError('article document reference mismatch')
        if article['article_id'] != article['version_id'] + ':' + article['article_no']:
            raise ValueError('article_id does not match version/article number')
        locator = article['source_locator']
        if not locator.startswith('docx://') or '#' not in locator:
            raise ValueError('invalid source_locator')
        source, anchor = locator[7:].rsplit('#', 1)
        _safe(root, source)
        if source != doc['source_file'] or anchor != article['article_no']:
            raise ValueError('source_locator mismatch')
        if re.search(r'(?:^|\n)\s*第[一二三四五六七八九十百千万零〇两0-9]+(?:分编|编|章|节)\s', article['content']):
            issue('embedded_heading', 'articles.jsonl', 'Article contains a structural heading', article_id=article['article_id'], version_id=article['version_id'], line=number)
        if article['quality_flags']:
            issue('quality_flags', 'articles.jsonl', 'Article carries quality flags', article_id=article['article_id'], line=number)
    return dict(batch_id=manifest['batch_id'], documents=records['documents'], articles=records['articles'],
                issues=issues, integrity_ok=not issues, input_digest=digest.hexdigest(), manifest=manifest)
