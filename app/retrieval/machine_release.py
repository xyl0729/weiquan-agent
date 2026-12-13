"""Offline reconstruction of saved official statutes; no human approval is invented.

Original candidate packages are immutable evidence. Only deterministic boundary
repairs are permitted; unverified documents are excluded in their entirety.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import unicodedata
import zipfile
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

from app.retrieval.database import rebuild_database
from app.retrieval.candidates import _sensitive_path
from app.retrieval.schema import SeedBundle, StatuteSeed, load_seed_bundle

NUM = '零〇一二三四五六七八九十百千万两0-9'
ARTICLE = re.compile(rf'^(第([{NUM}]+)条(?:之[{NUM}]+)?)(.*)$')
HEADING = re.compile(rf'^第[{NUM}]+(分编|编|章|节)(?:\s+\S.*)?$')
NATIONAL_PAIRS = {('全国人民代表大会', '法律'), ('全国人民代表大会常务委员会', '法律'),
                  ('国务院', '行政法规'), ('最高人民法院', '司法解释')}
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
FIELDS = tuple(StatuteSeed.model_fields)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _compact(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text))


def _content_key(text):
    # Width/punctuation equivalence is only a title rule, never a body repair.
    return re.sub(r'\s+', '', text)


def _read(path, root=None):
    path = Path(path)
    relative = str(path.relative_to(root)).replace('\\', '/') if root is not None and path.is_relative_to(root) else path.name
    if _sensitive_path(relative):
        raise ValueError('sensitive_input_path')
    if len(relative) > 1024 or len(relative.split('/')) > 32 or any(p in ('..', '') for p in relative.split('/')):
        raise ValueError('unsafe_input_path')
    if root is not None and not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('unsafe_input_path')
    for ancestor in [path, *path.parents]:
        if ancestor.is_symlink():
            raise ValueError('symlink_input')
    if not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError('missing_or_oversized_input')
    return path.read_bytes()


def _json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate_json_key')
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('invalid_json_constant')))


def _lines(data):
    return [_json(line) for line in data.decode('utf-8').splitlines() if line.strip()]


def _day(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('invalid_date')
    return date.fromisoformat(value)


def _number(text):
    if not isinstance(text, str) or not text:
        raise ValueError('invalid_article_number')
    if text.isascii():
        if not text.isdigit():
            raise ValueError('invalid_article_number')
        return int(text)
    digits = dict(zip('零〇一二两三四五六七八九', [0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9]))
    units = {'十': 10, '百': 100, '千': 1000}
    if any(c not in digits and c not in units and c != '万' for c in text):
        raise ValueError('invalid_article_number')
    if not any(c in text for c in '十百千万'):
        return int(''.join(str(digits[c]) for c in text))
    total = section = digit = 0
    for char in text:
        if char in digits:
            digit = digits[char]
        elif char == '万':
            total += (section + digit) * 10000; section = digit = 0
        else:
            section += (digit or 1) * units[char]; digit = 0
    return total + section + digit


def _parse_word(data):
    if not data.startswith(b'PK'):
        raise ValueError('unsupported_legacy_word_format')
    with zipfile.ZipFile(__import__('io').BytesIO(data)) as archive:
        info = archive.getinfo('word/document.xml')
        if info.file_size > 32 * 1024 * 1024:
            raise ValueError('oversized_word_xml')
        xml = archive.read(info)
    if b'<!DOCTYPE' in xml or b'<!ENTITY' in xml:
        raise ValueError('unsafe_word_xml')
    tree = ET.fromstring(xml)
    paragraphs = [''.join(t.text or '' for t in p.iter(W + 't')).strip() for p in tree.iter(W + 'p')]
    paragraphs = [p for p in paragraphs if p]
    articles = []; current = None; chapters = {}; following_headings = {}
    def flush():
        nonlocal current
        if current:
            articles.append(current); current = None
    for paragraph in paragraphs:
        heading = HEADING.match(paragraph)
        if heading:
            flush()
            if articles:
                following_headings.setdefault(articles[-1]['article_no'], []).append(paragraph)
            level = {'编': 0, '分编': 1, '章': 2, '节': 3}[heading[1]]
            chapters = {k: v for k, v in chapters.items() if k < level}
            chapters[level] = paragraph
            continue
        match = ARTICLE.match(paragraph)
        if match:
            # Standalone references in a table of contents are not article bodies.
            if not match[3].strip():
                continue
            flush()
            current = dict(article_no=match[1], article_num=_number(match[2]), content=paragraph,
                           chapter=' / '.join(chapters[k] for k in sorted(chapters)) or None)
        elif current:
            current['content'] += '\n' + paragraph
    flush()
    if not articles or len({a['article_no'] for a in articles}) != len(articles):
        raise ValueError('duplicate_or_missing_word_articles')
    base = [a['article_num'] for a in articles if '之' not in a['article_no']]
    if base != list(range(1, max(base or [0]) + 1)):
        raise ValueError('noncontiguous_word_articles')
    return paragraphs, articles, following_headings


def _metadata(batch, document, inputs):
    version = document['version_id'].removeprefix('flkv-')
    candidates = []
    detail = batch / 'sources' / f'detail-{version}.json'
    if detail.is_file():
        data = _read(detail, batch); inputs[detail.relative_to(batch).as_posix()] = _sha(data)
        candidates.append((_json(data), detail.relative_to(batch).as_posix()))
    for path in sorted((batch / 'raw').glob('*.json')):
        data = _read(path, batch)
        raw = _json(data); result = raw.get('result', {})
        if result.get('bbbs') == version:
            inputs[path.relative_to(batch).as_posix()] = _sha(data)
            for key in ['detail', 'chosen']:
                if isinstance(result.get(key), dict):
                    candidates.append((result[key], path.relative_to(batch).as_posix() + '#' + key))
    same_version = [(m, path) for m, path in candidates if m.get('bbbs') == version]
    statuses = {str(m.get('sxx')) for m, _ in same_version if m.get('sxx') is not None}
    if len(statuses) > 1:
        raise ValueError('official_status_conflict')
    valid = [(m, path) for m, path in same_version if m.get('sxx') in (3, '3')]
    if not valid:
        raise ValueError('official_evidence_missing')
    for metadata, _ in valid:
        if _compact(metadata.get('title', '')) != _compact(document['law_name']):
            raise ValueError('official_title_mismatch')
    issuers = {m.get('zdjgName') for m, _ in same_version if m.get('zdjgName')}
    kinds = {m.get('flxz') for m, _ in same_version if m.get('flxz')}
    if len(issuers) != 1 or not issuers <= {issuer for issuer, _ in NATIONAL_PAIRS} or len(kinds) > 1:
        raise ValueError('national_scope_unconfirmed')
    national_pair = (next(iter(issuers)), next(iter(kinds), None))
    # Missing type is retained as missing. Exact official national issuer proves
    # national legislative origin independently of candidate jurisdiction/type.
    if kinds and national_pair not in NATIONAL_PAIRS:
        raise ValueError('national_scope_unconfirmed')
    dates = {m.get('sxrq') for m, _ in valid if m.get('sxrq')}
    if len(dates) > 1:
        raise ValueError('official_date_conflict')
    return valid, next(iter(dates), None), national_pair


def _verify_document(batch, doc, candidate_articles, inputs, as_of):
    result = dict(batch_id=batch.name, document_id=doc.get('document_id'), version_id=doc.get('version_id'),
                  law_name=doc.get('law_name'), original_review_status=doc.get('review_status'),
                  original_quality_flags=doc.get('quality_flags', []), outcome='excluded', errors=[], corrected_headings=[])
    try:
        if doc.get('jurisdiction') != '全国':
            raise ValueError('non_national')
        if doc.get('validity_status') != 'effective' or doc.get('expiry_date'):
            raise ValueError('not_current_effective')
        url = urlsplit(doc['source_url'])
        version = doc['version_id'].removeprefix('flkv-')
        if url.scheme != 'https' or url.netloc != 'flk.npc.gov.cn' or parse_qs(url.query).get('id') != [version]:
            raise ValueError('official_source_url_mismatch')
        source_name = doc['source_file']
        if Path(source_name).name != source_name or '\\' in source_name or ':' in source_name:
            raise ValueError('unsafe_source_path')
        source = batch / 'sources' / source_name
        data = _read(source, batch); digest = _sha(data)
        inputs[source.relative_to(batch).as_posix()] = digest
        if digest != doc.get('source_sha256'):
            raise ValueError('source_hash_mismatch')
        paragraphs, articles, following_headings = _parse_word(data)
        if _compact(doc['law_name']) not in _compact(''.join(paragraphs[:20])):
            raise ValueError('word_title_mismatch')
        metadata, effective, national_pair = _metadata(batch, doc, inputs)
        date_basis = 'official_sxrq'
        if not effective:
            matches = re.findall(r'(?:本法|本条例|本规定|本解释|本办法|本决定)自(\d{4})年(\d{1,2})月(\d{1,2})日起施行[。；;]?', _compact(articles[-1]['content']))
            if len(set(matches)) != 1:
                raise ValueError('effective_date_unconfirmed')
            effective = date(*map(int, matches[0])).isoformat(); date_basis = 'official_word_final_article'
        effective_day = _day(effective)
        if effective_day > as_of:
            raise ValueError('future_effective_date')
        if _day(doc.get('effective_date')) != effective_day:
            raise ValueError('effective_date_mismatch')
        publication_dates = {m.get('gbrq') for m, _ in metadata if m.get('gbrq')}
        if not publication_dates:
            raise ValueError('publication_date_unconfirmed')
        if len(publication_dates) > 1 or any(_day(d) > as_of for d in publication_dates):
            raise ValueError('publication_date_conflict_or_future')
        if publication_dates != {doc.get('publication_date')}:
            raise ValueError('publication_date_mismatch')
        result.update(effective_date=effective, effective_date_basis=date_basis,
                      evidence_paths=sorted({p for _, p in metadata}), source_sha256=digest,
                      official_issuer=national_pair[0], official_document_type=national_pair[1], publication_date=next(iter(publication_dates)),
                      national_scope_basis='official_issuer_and_type' if national_pair[1] else 'official_issuer_only')
        if len({a['article_no'] for a in candidate_articles}) != len(candidate_articles):
            raise ValueError('duplicate_candidate_article')
        by_no = {a['article_no']: a for a in candidate_articles}
        if set(by_no) != {a['article_no'] for a in articles}:
            raise ValueError('candidate_word_article_set_mismatch')
        rows = []
        for article in articles:
            old = by_no[article['article_no']]
            if old.get('article_num') != article['article_num'] or old.get('source_sha256') != digest:
                raise ValueError('candidate_article_metadata_mismatch')
            if old.get('law_name') != doc['law_name'] or old.get('law_short') != doc['law_short']:
                raise ValueError('candidate_article_title_mismatch')
            if _content_key(old['content']) != _content_key(article['content']):
                lines = old['content'].splitlines()
                source_boundaries = following_headings.get(article['article_no'], [])
                removed = []
                while lines and lines[-1].strip() in source_boundaries:
                    removed.insert(0, lines.pop().strip())
                if removed and removed != [h for h in source_boundaries if h in removed]:
                    raise ValueError('candidate_heading_boundary_mismatch')
                if _content_key('\n'.join(lines)) != _content_key(article['content']):
                    raise ValueError('candidate_word_content_mismatch')
                result['corrected_headings'].append(article['article_no'])
            row = dict(article, law_name=doc['law_name'], law_short=doc['law_short'], effective_date=effective,
                       source_url=doc['source_url'], review_status='machine_verified',
                       original_review_status=old.get('review_status'), original_batch_ids=[batch.name],
                       document_id=doc['document_id'], version_id=doc['version_id'], article_id=old.get('article_id'),
                       source_sha256=digest, content_sha256=_sha(article['content'].encode()),
                       official_issuer=national_pair[0], official_document_type=national_pair[1], publication_date=next(iter(publication_dates)),
                       national_scope_basis=result['national_scope_basis'],
                       machine_checks=['official_identity', 'source_sha256', 'independent_word_xml', 'complete_article_sequence', 'content_consistency', 'national_current_effective'],
                       effective_date_basis=date_basis)
            StatuteSeed.model_validate({key: row[key] for key in FIELDS})
            rows.append(row)
        result.update(outcome='verified', article_count=len(rows))
        return result, rows
    except (ValueError, KeyError, TypeError, zipfile.BadZipFile, ET.ParseError) as exc:
        result['errors'].append(str(exc) if isinstance(exc, ValueError) else 'malformed_document_evidence')
        return result, []


def _write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + '\n', encoding='utf-8')


def _snapshot_metadata(path, as_of):
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE metadata SET value=? WHERE key='ingested_at'", (as_of,))
        connection.executemany('INSERT OR REPLACE INTO metadata(key,value) VALUES (?,?)',
                               [('verification_mode', 'machine_verified'), ('verification_as_of', as_of)])


def _new_output(path, inputs):
    path = Path(path).absolute()
    if path.exists() or path.is_symlink():
        raise ValueError('output_must_be_new')
    for parent in path.parents:
        if parent.is_symlink():
            raise ValueError('symlink_output_parent')
    resolved = path.resolve()
    if any(resolved == p.resolve() or resolved.is_relative_to(p.resolve()) for p in inputs):
        raise ValueError('output_aliases_input')
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _publish_directory(temporary: Path, output: Path):
    """Exclusively reserve output; manifest is the final readable commit point.

    Directory rename can replace an empty concurrent directory on POSIX. mkdir
    reserves this namespace without replacement; each completed file is then
    hardlinked exclusively on the same volume. Readers require the manifest.
    """
    os.mkdir(output)
    published = []
    try:
        files = sorted(p for p in temporary.iterdir() if p.name != 'manifest.json')
        for source in [*files, temporary / 'manifest.json']:
            target = output / source.name
            os.link(source, target)
            published.append((source, target))
    except BaseException:
        for source, target in reversed(published):
            # Preserve any concurrent replacement of our published filename.
            try:
                if target.samefile(source):
                    target.unlink()
            except OSError:
                pass
        try:
            output.rmdir()  # Only removes our reservation when still empty.
        except OSError:
            pass
        raise


def build_machine_release(batch_dirs: list[Path], seed_path: Path, output_dir: Path, *, as_of: date) -> dict:
    batches = [Path(p) for p in batch_dirs]; seed_path = Path(seed_path)
    if not batches or len({p.resolve() for p in batches}) != len(batches):
        raise ValueError('missing_or_duplicate_batches')
    output = _new_output(output_dir, [*batches, seed_path])
    _read(seed_path)
    seed = load_seed_bundle(seed_path)
    rows = [dict(s.model_dump(mode='json'), review_status='machine_baseline', provenance='unchanged_seed',
                 content_sha256=_sha(s.content.encode())) for s in seed.statutes]
    report = dict(schema_version=1, as_of=as_of.isoformat(), seed_articles=len(rows), documents=[],
                  checksum_deviations=[], inputs=[], authorization='machine verification; original human status preserved')
    verified = []
    for batch in batches:
        inputs = {}
        for name in ['manifest.json', 'documents.jsonl', 'articles.jsonl']:
            data = _read(batch / name, batch); inputs[name] = _sha(data)
        documents = _lines(_read(batch / 'documents.jsonl', batch))
        candidates = _lines(_read(batch / 'articles.jsonl', batch))
        if len({d['version_id'] for d in documents}) != len(documents):
            raise ValueError('duplicate_document_version')
        known = {d['version_id'] for d in documents}
        if any(a['version_id'] not in known for a in candidates):
            raise ValueError('orphan_candidate_article')
        checksums = batch / 'checksums.sha256'
        inventory = {}
        if checksums.is_file():
            data = _read(checksums, batch); inputs['checksums.sha256'] = _sha(data)
            for line in data.decode('utf-8').splitlines():
                expected, relative = line.split(None, 1); relative = relative.strip()
                if relative in inventory or not re.fullmatch(r'[0-9a-f]{64}', expected):
                    raise ValueError('invalid_original_inventory')
                inventory[relative] = expected
                actual = _sha(_read(batch / relative, batch))
                inputs[relative] = actual
                if actual != expected:
                    if relative != 'review-report.md':
                        raise ValueError('original_inventory_hash_mismatch')
                    report['checksum_deviations'].append(dict(batch_id=batch.name, path=relative, expected=expected, actual=actual))
        for doc in documents:
            outcome, article_rows = _verify_document(batch, doc, [a for a in candidates if a['version_id'] == doc['version_id']], inputs, as_of)
            report['documents'].append(outcome)
            if article_rows:
                verified.append((outcome, article_rows))
        if inventory and set(inputs) - set(inventory) - {'checksums.sha256'}:
            raise ValueError('original_inventory_missing_entries')
        if not inventory and any(re.fullmatch(r'flkv-[0-9a-f]{32}', d.get('version_id', '')) for d in documents):
            raise ValueError('official_package_inventory_required')
        report['inputs'].append(dict(batch_id=batch.name, files=dict(sorted(inputs.items())),
                                    inventory_policy='complete_original_inventory_verified_except_report_deviation' if inventory else 'synthetic_fixture_without_original_inventory'))
    # Choose one verified effective version per law; never mix dates.
    selected = {}
    for outcome, article_rows in verified:
        law = _compact(article_rows[0]['law_name'])
        previous = selected.get(law)
        if previous:
            if previous[0]['effective_date'] == outcome['effective_date']:
                if [(r['article_no'], _content_key(r['content'])) for r in previous[1]] != [(r['article_no'], _content_key(r['content'])) for r in article_rows]:
                    previous[0].update(outcome='excluded', errors=['ambiguous_same_date_version'])
                    outcome.update(outcome='excluded', errors=['ambiguous_same_date_version']); selected[law] = (outcome, [])
                else:
                    outcome.update(outcome='excluded', errors=['duplicate_verified_version'])
                continue
            older, newer = (previous, (outcome, article_rows)) if previous[0]['effective_date'] < outcome['effective_date'] else ((outcome, article_rows), previous)
            older[0].update(outcome='excluded', errors=['superseded_verified_version'])
            selected[law] = newer
        else:
            selected[law] = (outcome, article_rows)
    keys = {(r['law_short'], r['article_no']): r for r in rows}
    names = {(r['law_name'], r['article_no']): r for r in rows}
    seed_law_shorts = {
        _compact(r['law_name']): r['law_short']
        for r in rows[:len(seed.statutes)]
    }
    for outcome, article_rows in selected.values():
        if not article_rows:
            continue
        duplicates = []
        conflict = False
        law_key = _compact(article_rows[0]['law_name'])
        canonical_short = seed_law_shorts.get(law_key)
        seed_law_dates = {r['effective_date'] for r in rows[:len(seed.statutes)] if _compact(r['law_name']) == law_key}
        if seed_law_dates and seed_law_dates != {outcome['effective_date']}:
            outcome.update(outcome='excluded', errors=['seed_law_version_conflict']); continue
        for r in article_rows:
            short = canonical_short or r['law_short']
            existing = keys.get((short, r['article_no'])) or keys.get((r['law_short'], r['article_no'])) or names.get((r['law_name'], r['article_no']))
            if existing:
                if _content_key(existing['content']) != _content_key(r['content']) or existing['effective_date'] != r['effective_date']:
                    conflict = True; break
                duplicates.append(r['article_no'])
        if conflict:
            outcome.update(outcome='excluded', errors=['seed_or_release_reference_conflict']); continue
        for r in article_rows:
            if r['article_no'] not in duplicates:
                if canonical_short and r['law_short'] != canonical_short:
                    r = dict(r, law_short=canonical_short)
                rows.append(r); keys[(r['law_short'], r['article_no'])] = r; names[(r['law_name'], r['article_no'])] = r
        outcome.update(outcome='activated', preserved_seed_references=duplicates, added_articles=len(article_rows) - len(duplicates))
    report.update(source_documents=len(report['documents']), source_candidate_articles=sum(len(_lines(_read(p / 'articles.jsonl', p))) for p in batches),
                  activated_documents=sum(d['outcome'] == 'activated' for d in report['documents']),
                  excluded_documents=sum(d['outcome'] == 'excluded' for d in report['documents']),
                  total_articles=len(rows), added_articles=len(rows) - len(seed.statutes))
    temporary = Path(tempfile.mkdtemp(prefix='.machine-release-', dir=output.parent))
    try:
        (temporary / 'machine-statutes.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False, sort_keys=True) + '\n' for r in rows), encoding='utf-8')
        _write_json(temporary / 'verification-report.json', report)
        bundle = SeedBundle(statutes=[StatuteSeed.model_validate({k: r[k] for k in FIELDS}) for r in rows])
        rebuild_database(bundle, temporary / 'statutes.db')
        # Stable metadata makes equivalent offline builds byte reproducible.
        _snapshot_metadata(temporary / 'statutes.db', as_of.isoformat())
        manifest = dict(schema_version=1, as_of=as_of.isoformat(), total_articles=len(rows), seed_articles=len(seed.statutes),
                        seed_sha256=_sha(_read(seed_path)), files={p.name: _sha(p.read_bytes()) for p in sorted(temporary.iterdir())})
        _write_json(temporary / 'manifest.json', manifest)
        _publish_directory(temporary, output)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    return report


def _load_machine_bundle(bundle_dir: Path, *, as_of: date | None = None):
    root = Path(bundle_dir)
    manifest = _json(_read(root / 'manifest.json', root))
    if manifest.get('schema_version') != 1 or _day(manifest.get('as_of')) > (as_of or date.today()):
        raise ValueError('invalid_bundle_manifest')
    for name in ['machine-statutes.jsonl', 'verification-report.json']:
        if _sha(_read(root / name, root)) != manifest.get('files', {}).get(name):
            raise ValueError('bundle_hash_mismatch')
    if (root / 'statutes.db').exists() and _sha(_read(root / 'statutes.db', root)) != manifest.get('files', {}).get('statutes.db'):
        raise ValueError('bundle_database_hash_mismatch')
    rows = _lines(_read(root / 'machine-statutes.jsonl', root))
    report = _json(_read(root / 'verification-report.json', root))
    if len(rows) != manifest['total_articles'] or report.get('total_articles') != len(rows) or report.get('as_of') != manifest['as_of']:
        raise ValueError('bundle_count_mismatch')
    outcomes = {(d.get('batch_id'), d.get('version_id')): d for d in report.get('documents', []) if d.get('outcome') == 'activated'}
    baseline = 0
    for row in rows:
        if row.get('review_status') not in ['machine_verified', 'machine_baseline'] or row.get('content_sha256') != _sha(row['content'].encode()):
            raise ValueError('invalid_machine_provenance')
        if row['review_status'] == 'machine_baseline':
            baseline += 1
        elif not all(row.get(k) for k in ['version_id', 'document_id', 'source_sha256', 'original_batch_ids', 'machine_checks']):
            raise ValueError('missing_machine_provenance')
        else:
            url = urlsplit(row['source_url'])
            version = row['version_id'].removeprefix('flkv-')
            if url.scheme != 'https' or url.netloc != 'flk.npc.gov.cn' or parse_qs(url.query).get('id') != [version]:
                raise ValueError('invalid_source_url_provenance')
            evidence = [outcomes.get((batch, row['version_id'])) for batch in row['original_batch_ids']]
            if not evidence or any(not d or d.get('document_id') != row['document_id'] or d.get('source_sha256') != row['source_sha256'] or d.get('effective_date') != row['effective_date'] for d in evidence):
                raise ValueError('report_provenance_mismatch')
            if any(any(d.get(key) != row.get(key) for key in ['official_issuer', 'official_document_type', 'publication_date', 'national_scope_basis']) for d in evidence):
                raise ValueError('report_official_metadata_mismatch')
            if _day(row.get('publication_date')) > (as_of or date.today()):
                raise ValueError('future_bundle_publication')
        if _day(row['effective_date']) > (as_of or date.today()):
            raise ValueError('future_bundle_article')
    if baseline != manifest['seed_articles'] or baseline != report.get('seed_articles'):
        raise ValueError('baseline_count_mismatch')
    return SeedBundle(statutes=[StatuteSeed.model_validate({k: r[k] for k in FIELDS}) for r in rows]), manifest


def verify_machine_release(bundle_dir: Path, *, as_of: date | None = None) -> dict:
    bundle, manifest = _load_machine_bundle(bundle_dir, as_of=as_of)
    return dict(valid=True, total_articles=len(bundle.statutes), as_of=manifest['as_of'])


def install_machine_bundle(bundle_dir: Path, output_path: Path, *, as_of: date) -> dict:
    """Install a hash-bound saved report and JSONL; original Word is not rechecked."""
    bundle, manifest = _load_machine_bundle(bundle_dir, as_of=as_of)
    output = _new_output(output_path, [Path(bundle_dir)])
    temporary = Path(tempfile.mkdtemp(prefix='.machine-install-', dir=output.parent))
    try:
        rebuild_database(bundle, temporary / 'statutes.db')
        _snapshot_metadata(temporary / 'statutes.db', manifest['as_of'])
        # Same-volume hardlink publishes a complete file exclusively and atomically.
        os.link(temporary / 'statutes.db', output)
    finally:
        shutil.rmtree(temporary)
    return dict(total_articles=len(bundle.statutes), as_of=manifest['as_of'], verification='saved_machine_bundle_hashes_and_schema')
