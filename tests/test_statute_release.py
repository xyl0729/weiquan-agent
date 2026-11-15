import hashlib
import importlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from app.retrieval.candidate_store import import_batches
from app.retrieval.database import connect_database, get_statute_by_ref
from tests.test_statute_candidates import batch, dump, mutate, seal

AS_OF = date(2026, 10, 25)
ROOT = Path(__file__).resolve().parents[1]


def api():
    assert importlib.util.find_spec('app.retrieval.statute_release'), 'release implementation missing'
    return importlib.import_module('app.retrieval.statute_release')


@pytest.fixture
def setup(batch, tmp_path):
    catalog = tmp_path / 'catalog.db'
    import_batches([batch], catalog)
    seed = tmp_path / 'seed.yaml'
    seed.write_text('''statutes:
  - law_name: 旧法
    law_short: 旧法
    article_no: 第一条
    article_num: 1
    content: 第一条 旧正文。
    effective_date: 2020-02-01
    source_url: https://example.test/old
''', encoding='utf-8')
    evidence = tmp_path / 'review.txt'; evidence.write_bytes(b'human evidence fixture')
    article = json.loads((batch / 'articles.jsonl').read_text(encoding='utf-8'))
    approval = dict(batch_id='batch', article_id=article['article_id'], source_sha256=article['source_sha256'], content_sha256=hashlib.sha256(article['content'].encode('utf-8')).hexdigest(), reviewer='fixture reviewer', reviewed_at='2026-10-24T10:00:00+08:00', evidence=dict(path='review.txt', sha256=hashlib.sha256(evidence.read_bytes()).hexdigest()))
    ledger = tmp_path / 'approvals.json'; dump(ledger, dict(schema_version=1, approvals=[approval]))
    return catalog, seed, tmp_path / 'release.db', ledger


def build(setup, approved=True):
    catalog, seed, output, ledger = setup
    return api().build_release(catalog, seed, output, as_of=AS_OF, approvals_path=ledger if approved else None)


def alter_ledger(setup, **changes):
    ledger = setup[3]; data = json.loads(ledger.read_text(encoding='utf-8'))
    data['approvals'][0].update(changes); dump(ledger, data)


def change_catalog(setup, table, **changes):
    with closing(sqlite3.connect(setup[0])) as connection, connection:
        payload = json.loads(connection.execute(f'SELECT payload_json FROM {table}').fetchone()[0])
        payload.update(changes)
        connection.execute(f'UPDATE {table} SET payload_json=?', (json.dumps(payload, ensure_ascii=False),))


def test_no_approval_releases_complete_seed_and_keeps_inputs(setup):
    catalog, _, output, _ = setup
    before = catalog.read_bytes()
    report = api().build_release(catalog, ROOT/'data/seed_statutes.yaml', output, as_of=AS_OF)
    from app.retrieval.schema import load_seed_bundle
    expected_count = len(load_seed_bundle(ROOT/'data/seed_statutes.yaml').statutes)
    assert report['statute_count'] == expected_count and report['approved_count'] == 0
    with closing(connect_database(output)) as connection:
        assert connection.execute('SELECT count(*) FROM statutes').fetchone()[0] == expected_count
        assert connection.execute('SELECT count(*) FROM statutes_fts').fetchone()[0] == expected_count
    assert catalog.read_bytes() == before


def test_exact_external_approval_allows_pending_source_and_legacy_lookup(setup):
    before = [p.read_bytes() for p in (setup[0], setup[1], setup[3])]
    assert build(setup)['statute_count'] == 2
    with closing(connect_database(setup[2])) as connection:
        assert get_statute_by_ref(connection, '法律.第一条').content == '第一条 法律正文。'
        assert connection.execute("SELECT count(*) FROM statutes_fts WHERE statutes_fts MATCH '法律'").fetchone()[0] == 1
    assert [p.read_bytes() for p in (setup[0], setup[1], setup[3])] == before


@pytest.mark.parametrize('table,changes', [
    ('candidate_documents', {'review_status':'rejected'}),
    ('candidate_articles', {'review_status':'rejected'}),
    ('candidate_documents', {'publication_date':'2026-10-26'}),
    ('candidate_documents', {'effective_date':'2026-10-26'}),
    ('candidate_documents', {'publication_date':None}),
    ('candidate_documents', {'expiry_date':'2026-10-25'}),
    ('candidate_documents', {'validity_status':'repealed'}),
    ('candidate_documents', {'jurisdiction':'上海'}),
    ('candidate_documents', {'quality_flags':['bad']}),
    ('candidate_articles', {'quality_flags':['bad']}),
    ('candidate_articles', {'content':'第一条 changed'}),
    ('candidate_documents', {'source_sha256':'0'*64}),
])
def test_bad_selected_candidate_fails_whole_release(setup, table, changes):
    change_catalog(setup, table, **changes)
    with pytest.raises(ValueError): build(setup)
    assert not setup[2].exists()


@pytest.mark.parametrize('changes', [dict(batch_id='missing'),dict(article_id='missing'),dict(source_sha256='0'*64),dict(content_sha256='0'*64),dict(reviewer=''),dict(reviewed_at='2026-10-24'),dict(reviewed_at='2026-10-26T00:00:00Z'),dict(evidence={'path':'../review.txt','sha256':'0'*64}),dict(evidence={'path':'C:/review.txt','sha256':'0'*64}),dict(evidence={'path':'review.txt','sha256':'0'*64})])
def test_invalid_approval_never_silently_skipped(setup, changes):
    alter_ledger(setup, **changes)
    with pytest.raises(ValueError): build(setup)
    assert not setup[2].exists()


@pytest.mark.parametrize('kind', ['integrity','issues','schema','active_schema'])
def test_catalog_gates_are_separate_from_legacy_schema(setup, kind):
    with closing(sqlite3.connect(setup[0])) as connection, connection:
        if kind == 'integrity': connection.execute('UPDATE candidate_batches SET integrity_ok=0')
        if kind == 'issues': connection.execute("INSERT INTO candidate_issues VALUES ('batch',0,'{}')")
        if kind == 'schema': connection.execute('PRAGMA user_version=2')
        if kind == 'active_schema': connection.execute('DROP TABLE candidate_articles')
    with pytest.raises(ValueError): build(setup)
    assert not setup[2].exists()


def test_partial_invalid_approval_and_duplicate_record_rejected(setup):
    data = json.loads(setup[3].read_text(encoding='utf-8')); second = dict(data['approvals'][0]); second['article_id'] = 'missing'
    data['approvals'].append(second); dump(setup[3], data)
    with pytest.raises(ValueError): build(setup)
    data['approvals'][1] = data['approvals'][0]; dump(setup[3], data)
    with pytest.raises(ValueError): build(setup)
    assert not setup[2].exists()


@pytest.mark.parametrize('conflict', [False, True])
def test_same_ref_coalesces_only_whitespace_identical_seed(setup, conflict):
    text = setup[1].read_text(encoding='utf-8').replace('旧法','法律').replace('第一条 旧正文。', '第一条 不同。' if conflict else '第一条  法律正文。')
    setup[1].write_text(text, encoding='utf-8')
    if conflict:
        with pytest.raises(ValueError): build(setup)
        assert not setup[2].exists()
    else:
        assert build(setup)['statute_count'] == 1
        with closing(connect_database(setup[2])) as connection:
            assert get_statute_by_ref(connection, '法律.第一条').content == '第一条  法律正文。'


def test_selected_same_law_different_versions_different_articles_rejected(batch, setup):
    doc = json.loads((batch/'documents.jsonl').read_text(encoding='utf-8')); doc['version_id'] = 'ver2'
    art = json.loads((batch/'articles.jsonl').read_text(encoding='utf-8')); art.update(version_id='ver2', article_id='ver2:第二条', article_no='第二条', article_num=2, content='第二条 其他正文。')
    with closing(sqlite3.connect(setup[0])) as connection, connection:
        connection.execute('INSERT INTO candidate_documents VALUES (?,?,?,?)', ('batch','ver2','doc',json.dumps(doc)))
        connection.execute('INSERT INTO candidate_articles VALUES (?,?,?,?,?,?,?)', ('batch',art['article_id'],'ver2','法律','第二条',art['content'],json.dumps(art)))
    data = json.loads(setup[3].read_text(encoding='utf-8')); second = dict(data['approvals'][0]); second.update(article_id=art['article_id'],content_sha256=hashlib.sha256(art['content'].encode()).hexdigest()); data['approvals'].append(second); dump(setup[3],data)
    with pytest.raises(ValueError): build(setup)
    assert not setup[2].exists()


@pytest.mark.parametrize('kind', ['existing','catalog','seed','ledger','evidence','dangling'])
def test_output_never_overwrites_existing_or_alias(setup, kind):
    output = setup[2]
    if kind in ('catalog','seed','ledger'): output = setup[{'catalog':0,'seed':1,'ledger':3}[kind]]
    elif kind == 'evidence': output = setup[3].parent/'review.txt'
    elif kind == 'existing': output.write_bytes(b'keep')
    else:
        try: output.symlink_to(output.parent/'missing')
        except OSError: pytest.skip('symlink not permitted')
    before = output.read_bytes() if output.is_file() else None
    with pytest.raises((ValueError, FileExistsError)): api().build_release(setup[0], setup[1], output, as_of=AS_OF, approvals_path=setup[3])
    if before is not None: assert output.read_bytes() == before


def test_publish_race_cannot_overwrite_winner(setup, monkeypatch):
    module = api(); real_link = module.os.link
    def raced(source, target, *args, **kwargs):
        Path(target).write_bytes(b'winner')
        return real_link(source, target, *args, **kwargs)
    monkeypatch.setattr(module.os, 'link', raced)
    with pytest.raises(FileExistsError): build(setup)
    assert setup[2].read_bytes() == b'winner'


def test_sql_build_failure_leaves_no_output_or_building_file(setup, monkeypatch):
    module = api(); real = module.rebuild_database
    def broken(bundle, output):
        real(bundle, output)
        raise sqlite3.OperationalError('simulated SQL failure')
    monkeypatch.setattr(module, 'rebuild_database', broken)
    with pytest.raises(sqlite3.Error): build(setup)
    assert not setup[2].exists() and not list(setup[2].parent.glob('*.building'))


def cli(*args):
    return subprocess.run([sys.executable,str(ROOT/'scripts/manage_statute_candidates.py'),*map(str,args)],capture_output=True,text=True,encoding='utf-8')


def test_cli_offline_operations_and_required_date(batch, setup, tmp_path):
    result = cli('audit',batch); assert result.returncode == 0 and json.loads(result.stdout)['status'] == 'pass'
    result = cli('import',batch,'--catalog',tmp_path/'cli.db'); assert result.returncode == 0
    result = cli('list','--catalog',tmp_path/'cli.db'); assert result.returncode == 0 and len(json.loads(result.stdout)['candidates']) == 1
    result = cli('build','--catalog',setup[0],'--seed',setup[1],'--output',setup[2],'--as-of','2026-10-25'); assert result.returncode == 0 and json.loads(result.stdout)['statute_count'] == 1
    result = cli('build','--catalog',setup[0],'--output',tmp_path/'no-date.db'); assert result.returncode != 0


def test_cli_quarantine_and_errors_do_not_dump_source(batch, tmp_path):
    (batch/'review-report.md').write_text('DO NOT ECHO RAW', encoding='utf-8')
    result = cli('audit',batch)
    assert result.returncode != 0 and json.loads(result.stdout)['status'] == 'quarantined'
    assert 'DO NOT ECHO RAW' not in result.stdout + result.stderr
    result = cli('import',batch,'--catalog',tmp_path/'quarantine.db')
    assert result.returncode != 0 and json.loads(result.stdout)['status'] == 'quarantined'


@pytest.mark.parametrize('number', [2, True, '1'])
def test_article_number_must_match_reference_without_coercion(setup, number):
    change_catalog(setup, 'candidate_articles', article_num=number)
    with pytest.raises(ValueError): build(setup)
    assert not setup[2].exists()


def test_cli_list_omits_raw_source_credentials(setup):
    change_catalog(setup, 'candidate_documents', source_url='https://user:DO_NOT_ECHO_PASSWORD@example.test/law?token=SECRET_TOKEN', private_note='PRIVATE_RECORD')
    result = cli('list', '--catalog', setup[0])
    assert result.returncode == 0
    assert all(s not in result.stdout for s in ('DO_NOT_ECHO_PASSWORD','SECRET_TOKEN','PRIVATE_RECORD'))


def test_approved_long_article_is_not_truncated_or_arbitrarily_rejected(setup):
    content = '第一条 ' + '法律正文。' * 4000
    change_catalog(setup, 'candidate_articles', content=content)
    with closing(sqlite3.connect(setup[0])) as connection, connection:
        connection.execute('UPDATE candidate_articles SET content=?', (content,))
    alter_ledger(setup, content_sha256=hashlib.sha256(content.encode()).hexdigest())
    assert build(setup)['statute_count'] == 2
    with closing(connect_database(setup[2])) as connection:
        assert get_statute_by_ref(connection, '法律.第一条').content == content


def test_cli_error_identifies_gate_without_echoing_payload(setup):
    alter_ledger(setup, content_sha256='0'*64)
    result = cli('build', '--catalog', setup[0], '--seed', setup[1], '--output', setup[2], '--approvals', setup[3], '--as-of', '2026-10-25')
    report = json.loads(result.stdout)
    assert result.returncode != 0 and report['status'] == 'error'
    assert report['code'] == 'approval_content_source_hash_mismatch'
    assert not setup[2].exists()


def test_whitespace_inside_words_cannot_hide_conflicting_seed_content(setup):
    setup[1].write_text(setup[1].read_text(encoding='utf-8').replace('旧法','法律').replace('第一条 旧正文。','第一条 法 律正文。'),encoding='utf-8')
    with pytest.raises(ValueError): build(setup)
    assert not setup[2].exists()


@pytest.mark.parametrize('relative', ['.env', '.ssh/id_rsa', 'private_key.pem'])
def test_sensitive_evidence_is_rejected_before_any_evidence_read(setup, monkeypatch, relative):
    evidence = setup[3].parent / relative; evidence.parent.mkdir(exist_ok=True)
    evidence.write_bytes(b'synthetic sensitive fixture')
    alter_ledger(setup, evidence=dict(path=relative, sha256=hashlib.sha256(b'synthetic sensitive fixture').hexdigest()))
    reads = []
    real_read = Path.read_bytes
    def spy(path):
        if path == evidence: reads.append(path)
        return real_read(path)
    monkeypatch.setattr(Path, 'read_bytes', spy)
    with pytest.raises(ValueError): build(setup)
    assert reads == [] and not setup[2].exists()


def test_sensitive_ledger_name_rejected_before_read(setup, monkeypatch):
    sensitive = setup[3].with_name('.env'); sensitive.write_bytes(setup[3].read_bytes())
    real_read = Path.read_text; reads = []
    def spy(path, *args, **kwargs):
        if path == sensitive: reads.append(path)
        return real_read(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'read_text', spy)
    with pytest.raises(ValueError): api().build_release(setup[0], setup[1], setup[2], as_of=AS_OF, approvals_path=sensitive)
    assert reads == [] and not setup[2].exists()


def test_evidence_parent_symlink_or_junction_escape_rejected(setup):
    outside = setup[3].parent.parent / (setup[3].parent.name + '-outside')
    outside.mkdir(); (outside/'review.txt').write_bytes(b'outside')
    link = setup[3].parent / 'linked'
    junction = False
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        try:
            import _winapi
            _winapi.CreateJunction(str(outside), str(link)); junction = True
        except (ImportError, OSError): pytest.skip('symlink and junction unavailable')
    try:
        alter_ledger(setup, evidence=dict(path='linked/review.txt', sha256=hashlib.sha256(b'outside').hexdigest()))
        with pytest.raises(ValueError): build(setup)
        assert not setup[2].exists()
    finally:
        if junction: link.rmdir()
        else: link.unlink()


@pytest.mark.parametrize('article_no', ['第一2条', '第1十条'])
def test_mixed_arabic_chinese_numerals_raise_fixed_gate_error(setup, article_no):
    change_catalog(setup, 'candidate_articles', article_no=article_no)
    with closing(sqlite3.connect(setup[0])) as connection, connection:
        connection.execute('UPDATE candidate_articles SET article_no=?', (article_no,))
    with pytest.raises(api().ReleaseError) as caught:
        build(setup)
    assert caught.value.code == 'invalid_article_number'
    result = cli('build', '--catalog', setup[0], '--seed', setup[1], '--output', setup[2], '--approvals', setup[3], '--as-of', '2026-10-25')
    assert result.returncode != 0 and json.loads(result.stdout)['code'] == 'invalid_article_number'
    assert 'Traceback' not in result.stderr and not setup[2].exists()


@pytest.mark.parametrize('kind', ['leaf_symlink', 'sensitive_resolved_basename'])
def test_ledger_alias_metadata_rejected_before_read(setup, monkeypatch, kind):
    # File symlinks require unavailable Windows privileges. Model only that OS
    # metadata boundary; validation, the ledger, and release remain real.
    ledger = setup[3]
    real_link, real_resolve, real_read = Path.is_symlink, Path.resolve, Path.read_text
    reads = []
    def linked(path):
        return True if path == ledger and kind == 'leaf_symlink' else real_link(path)
    def resolved(path, *args, **kwargs):
        if path == ledger and kind == 'sensitive_resolved_basename': return ledger.with_name('.env')
        return real_resolve(path, *args, **kwargs)
    def read(path, *args, **kwargs):
        if path == ledger: reads.append(path)
        return real_read(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'is_symlink', linked)
    monkeypatch.setattr(Path, 'resolve', resolved)
    monkeypatch.setattr(Path, 'read_text', read)
    with pytest.raises(api().ReleaseError): build(setup)
    assert reads == [] and not setup[2].exists()
