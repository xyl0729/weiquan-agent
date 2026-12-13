import hashlib
import importlib
import json
import sqlite3
import zipfile
from datetime import date
from xml.etree import ElementTree as ET

import pytest

AS_OF = date(2026, 10, 25)


def api():
    return importlib.import_module('app.retrieval.machine_release')


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


def seal(batch):
    (batch / 'checksums.sha256').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.relative_to(batch).as_posix() + '\n' for p in sorted(batch.rglob('*')) if p.is_file() and p.name != 'checksums.sha256'), encoding='utf-8')


@pytest.fixture
def fixture(tmp_path):
    batch = tmp_path / 'batch'; batch.mkdir(); (batch / 'sources').mkdir()
    root = ET.Element('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}document')
    body = ET.SubElement(root, '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}body')
    for text in ['测试法', '第一编 总则', '第一条 正文。', '第二分编 分则', '第二条 本法自2021年1月1日起施行。']:
        p = ET.SubElement(body, '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p')
        ET.SubElement(p, '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t').text = text
    source = batch / 'sources/law.docx'
    with zipfile.ZipFile(source, 'w') as archive:
        archive.writestr('word/document.xml', ET.tostring(root))
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    doc = dict(document_id='doc', version_id='flkv-abc', law_name='测试法', law_short='测试法', jurisdiction='全国', publication_date='2020-01-01', effective_date='2021-01-01', expiry_date=None, validity_status='effective', source_url='https://flk.npc.gov.cn/detail?id=abc', source_file='law.docx', source_sha256=sha, review_status='pending_human_review', quality_flags=[])
    articles = [dict(doc, article_id=f'abc:{i}', article_no=no, article_num=i, content=text) for i, no, text in [(1, '第一条', '第一条 正文。\n第二分编 分则'), (2, '第二条', '第二条 本法自2021年1月1日起施行。')]]
    dump(batch / 'manifest.json', {'batch_id': 'batch'})
    dump(batch / 'documents.jsonl', doc)
    (batch / 'articles.jsonl').write_text('\n'.join(json.dumps(a, ensure_ascii=False) for a in articles), encoding='utf-8')
    dump(batch / 'sources/detail-abc.json', dict(bbbs='abc', title='测试法', sxx=3, sxrq='2021-01-01', gbrq='2020-01-01', zdjgName='全国人民代表大会常务委员会', flxz='法律'))
    seed = tmp_path / 'seed.yaml'; seed.write_text('statutes:\n  - law_name: 旧法\n    law_short: 旧法\n    article_no: 第一条\n    article_num: 1\n    content: 第一条  旧正文。\n    effective_date: 2020-01-01\n    source_url: https://example.test/old\n', encoding='utf-8')
    return batch, seed, tmp_path / 'release', doc, articles


def build(fixture):
    return api().build_machine_release([fixture[0]], fixture[1], fixture[2], as_of=AS_OF)


def test_full_machine_release_repairs_heading_and_preserves_seed(fixture):
    report = build(fixture)
    assert report['activated_documents'] == 1
    assert report['seed_articles'] == 1 and report['total_articles'] == 3
    rows = [json.loads(line) for line in (fixture[2] / 'machine-statutes.jsonl').read_text(encoding='utf-8').splitlines()]
    assert rows[0]['content'] == '第一条  旧正文。'
    assert rows[1]['content'] == '第一条 正文。'
    assert rows[1]['review_status'] == 'machine_verified'
    assert rows[1]['original_review_status'] == 'pending_human_review'
    assert report['documents'][0]['corrected_headings'] == ['第一条']
    with sqlite3.connect(fixture[2] / 'statutes.db') as con:
        assert con.execute('select count(*) from statutes').fetchone()[0] == 3
    assert api().verify_machine_release(fixture[2])['valid'] is True


@pytest.mark.parametrize('change,reason', [('source_sha256', 'source_hash_mismatch'), ('jurisdiction', 'non_national'), ('effective_date', 'effective_date_mismatch')])
def test_bad_document_is_excluded_whole(fixture, change, reason):
    fixture[3][change] = {'source_sha256': '0' * 64, 'jurisdiction': '某省', 'effective_date': '2022-01-01'}[change]
    dump(fixture[0] / 'documents.jsonl', fixture[3])
    report = build(fixture)
    assert report['total_articles'] == 1
    assert reason in report['documents'][0]['errors']


def test_duplicate_article_and_arbitrary_content_never_longest_fallback(fixture):
    fixture[4].append(dict(fixture[4][0], content='第一条 假正文更长。'))
    (fixture[0] / 'articles.jsonl').write_text('\n'.join(json.dumps(a, ensure_ascii=False) for a in fixture[4]), encoding='utf-8')
    assert 'duplicate_candidate_article' in build(fixture)['documents'][0]['errors']


def test_unsafe_and_existing_output_rejected_without_partial_publish(fixture):
    fixture[2].mkdir()
    with pytest.raises(ValueError):
        build(fixture)
    assert list(fixture[2].iterdir()) == []


def test_unknown_official_evidence_excludes(fixture):
    (fixture[0] / 'sources/detail-abc.json').unlink()
    assert 'official_evidence_missing' in build(fixture)['documents'][0]['errors']


def test_checksum_deviation_retained_and_manifest_tamper_detected(fixture):
    (fixture[0] / 'review-report.md').write_text('original report', encoding='utf-8')
    seal(fixture[0])
    (fixture[0] / 'review-report.md').write_text('changed report', encoding='utf-8')
    report = build(fixture)
    assert report['checksum_deviations'][0]['path'] == 'review-report.md'
    assert report['activated_documents'] == 1
    (fixture[2] / 'machine-statutes.jsonl').write_text('tamper', encoding='utf-8')
    with pytest.raises(ValueError):
        api().verify_machine_release(fixture[2])


def test_exact_final_article_date_can_supply_missing_official_date(fixture):
    dump(fixture[0] / 'sources/detail-abc.json', dict(bbbs='abc', title='测试法', sxx=3, sxrq=None, gbrq='2020-01-01', zdjgName='全国人民代表大会常务委员会', flxz='法律'))
    assert build(fixture)['activated_documents'] == 1


def test_future_and_wrong_official_title_excluded(fixture):
    dump(fixture[0] / 'sources/detail-abc.json', dict(bbbs='abc', title='另一部法律', sxx=3, sxrq='2027-01-01'))
    report = build(fixture)
    assert report['activated_documents'] == 0
    assert 'official_title_mismatch' in report['documents'][0]['errors']


def test_saved_bundle_installs_without_sources_or_sqlite(fixture, tmp_path):
    import shutil
    build(fixture)
    shutil.rmtree(fixture[0])
    (fixture[2] / 'statutes.db').unlink()
    output = tmp_path / 'installed.db'
    result = api().install_machine_bundle(fixture[2], output, as_of=AS_OF)
    assert result['total_articles'] == 3
    with pytest.raises(ValueError):
        api().install_machine_bundle(fixture[2], output, as_of=AS_OF)
    with sqlite3.connect(output) as con:
        assert con.execute('select content from statutes where law_short=?', ('旧法',)).fetchone()[0] == '第一条  旧正文。'
        metadata = dict(con.execute('select key,value from metadata'))
        assert metadata['verification_mode'] == 'machine_verified'
        assert metadata['verification_as_of'] == AS_OF.isoformat()


def test_arbitrary_candidate_edit_is_not_repaired(fixture):
    fixture[4][0]['content'] = '第一条 被替换的正文。'
    (fixture[0] / 'articles.jsonl').write_text('\n'.join(json.dumps(a, ensure_ascii=False) for a in fixture[4]), encoding='utf-8')
    assert 'candidate_word_content_mismatch' in build(fixture)['documents'][0]['errors']


def test_seed_reference_conflict_rejects_entire_document(fixture):
    fixture[1].write_text('statutes:\n  - law_name: 测试法\n    law_short: 测试法\n    article_no: 第一条\n    article_num: 1\n    content: 第一条 旧版本不同正文。\n    effective_date: 2021-01-01\n    source_url: https://example.test/old\n', encoding='utf-8')
    report = build(fixture)
    assert report['total_articles'] == 1
    assert report['documents'][0]['errors'] == ['seed_or_release_reference_conflict']


def test_changed_official_source_body_is_rejected_even_when_candidate_hash_updated(fixture):
    source = fixture[0] / 'sources/law.docx'
    with zipfile.ZipFile(source, 'r') as archive:
        tree = ET.fromstring(archive.read('word/document.xml'))
        for element in tree.iter():
            if element.text == '第一条 正文。':
                element.text = '第一条 不同正文。'
        xml = ET.tostring(tree)
    with zipfile.ZipFile(source, 'w') as archive:
        archive.writestr('word/document.xml', xml)
    fixture[3]['source_sha256'] = hashlib.sha256(source.read_bytes()).hexdigest()
    dump(fixture[0] / 'documents.jsonl', fixture[3])
    assert build(fixture)['activated_documents'] == 0


def test_release_is_deterministic(fixture, tmp_path):
    build(fixture)
    another = tmp_path / 'another'
    api().build_machine_release([fixture[0]], fixture[1], another, as_of=AS_OF)
    assert (fixture[2] / 'manifest.json').read_bytes() == (another / 'manifest.json').read_bytes()


def test_sensitive_input_is_rejected_before_reading(fixture):
    path = fixture[0] / 'raw'; path.mkdir()
    (path / 'credentials.json').write_text('must never parse', encoding='utf-8')
    with pytest.raises(ValueError, match='sensitive_input'):
        api()._read(path / 'credentials.json', fixture[0])


def test_bundle_source_url_provenance_checked_even_if_manifest_resigned(fixture):
    build(fixture)
    path = fixture[2] / 'machine-statutes.jsonl'
    rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
    rows[1]['source_url'] = 'https://example.test/fake'
    path.write_text('\n'.join(json.dumps(row, ensure_ascii=False) for row in rows), encoding='utf-8')
    manifest_path = fixture[2] / 'manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['files'][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    dump(manifest_path, manifest)
    with pytest.raises(ValueError, match='provenance'):
        api().verify_machine_release(fixture[2])


def test_original_inventory_prevents_consistently_rehashed_candidate_source_edits(fixture):
    seal(fixture[0])
    source = fixture[0] / 'sources/law.docx'
    with zipfile.ZipFile(source, 'r') as archive:
        tree = ET.fromstring(archive.read('word/document.xml'))
        for element in tree.iter():
            if element.text == '第一条 正文。':
                element.text = '第一条 同时篡改的正文。'
    with zipfile.ZipFile(source, 'w') as archive:
        archive.writestr('word/document.xml', ET.tostring(tree))
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    fixture[3]['source_sha256'] = digest
    dump(fixture[0] / 'documents.jsonl', fixture[3])
    for article in fixture[4]:
        article['source_sha256'] = digest
        article['content'] = article['content'].replace('正文。', '同时篡改的正文。')
    (fixture[0] / 'articles.jsonl').write_text('\n'.join(json.dumps(a, ensure_ascii=False) for a in fixture[4]), encoding='utf-8')
    with pytest.raises(ValueError, match='original_inventory_hash_mismatch'):
        build(fixture)
    assert not fixture[2].exists()


def test_incomplete_original_inventory_rejected(fixture):
    (fixture[0] / 'checksums.sha256').write_text(hashlib.sha256((fixture[0] / 'manifest.json').read_bytes()).hexdigest() + '  manifest.json\n', encoding='utf-8')
    with pytest.raises(ValueError, match='original_inventory_missing_entries'):
        build(fixture)


def test_legal_reference_continuation_is_preserved(fixture):
    source = fixture[0] / 'sources/law.docx'
    with zipfile.ZipFile(source) as archive:
        tree = ET.fromstring(archive.read('word/document.xml'))
    body = list(tree)[0]
    paragraph = ET.Element('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p')
    ET.SubElement(paragraph, '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t').text = '第一章规定的义务继续适用。'
    body.insert(3, paragraph)
    with zipfile.ZipFile(source, 'w') as archive:
        archive.writestr('word/document.xml', ET.tostring(tree))
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    fixture[3]['source_sha256'] = digest
    dump(fixture[0] / 'documents.jsonl', fixture[3])
    for article in fixture[4]:
        article['source_sha256'] = digest
    fixture[4][0]['content'] = '第一条 正文。\n第一章规定的义务继续适用。\n第二分编 分则'
    (fixture[0] / 'articles.jsonl').write_text('\n'.join(json.dumps(a, ensure_ascii=False) for a in fixture[4]), encoding='utf-8')
    assert build(fixture)['activated_documents'] == 1
    rows = [json.loads(s) for s in (fixture[2] / 'machine-statutes.jsonl').read_text(encoding='utf-8').splitlines()]
    assert rows[1]['content'] == '第一条 正文。\n第一章规定的义务继续适用。'


def test_conflicting_saved_official_status_excludes(fixture):
    path = fixture[0] / 'raw'; path.mkdir()
    dump(path / '测试法.json', {'result': {'bbbs': 'abc', 'chosen': {'bbbs': 'abc', 'title': '测试法', 'sxx': 2}}})
    assert 'official_status_conflict' in build(fixture)['documents'][0]['errors']


@pytest.mark.parametrize('field,value,reason', [('gbrq', None, 'publication_date_unconfirmed'), ('gbrq', '2019-01-01', 'publication_date_mismatch'), ('zdjgName', '北京市人民代表大会常务委员会', 'national_scope_unconfirmed'), ('flxz', '地方性法规', 'national_scope_unconfirmed')])
def test_authoritative_publication_and_national_scope_required(fixture, field, value, reason):
    path = fixture[0] / 'sources/detail-abc.json'
    data = json.loads(path.read_text(encoding='utf-8')); data[field] = value; dump(path, data)
    report = build(fixture)
    assert report['activated_documents'] == 0
    assert reason in report['documents'][0]['errors']


def test_heading_repair_must_match_actual_source_boundary(fixture):
    fixture[4][0]['content'] = '第一条 正文。\n第三分编 伪造标题'
    (fixture[0] / 'articles.jsonl').write_text('\n'.join(json.dumps(a, ensure_ascii=False) for a in fixture[4]), encoding='utf-8')
    assert 'candidate_word_content_mismatch' in build(fixture)['documents'][0]['errors']


def test_three_same_date_versions_cannot_reactivate_ambiguous_law(fixture, tmp_path):
    import shutil
    first = fixture[0]
    second = tmp_path / 'second'; third = tmp_path / 'third'
    shutil.copytree(first, second); shutil.copytree(first, third)
    source = second / 'sources/law.docx'
    with zipfile.ZipFile(source) as archive:
        tree = ET.fromstring(archive.read('word/document.xml'))
    for element in tree.iter():
        if element.text == '第一条 正文。':
            element.text = '第一条 不同正文。'
    with zipfile.ZipFile(source, 'w') as archive:
        archive.writestr('word/document.xml', ET.tostring(tree))
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    doc = dict(fixture[3], source_sha256=digest); dump(second / 'documents.jsonl', doc)
    articles = [dict(a, source_sha256=digest, content=a['content'].replace('正文。', '不同正文。')) for a in fixture[4]]
    (second / 'articles.jsonl').write_text('\n'.join(json.dumps(a, ensure_ascii=False) for a in articles), encoding='utf-8')
    result = api().build_machine_release([first, second, third], fixture[1], fixture[2], as_of=AS_OF)
    assert result['activated_documents'] == 0
    assert result['total_articles'] == 1


def test_saved_national_issuer_alone_confirms_scope_without_inventing_type(fixture):
    path = fixture[0] / 'sources/detail-abc.json'
    metadata = json.loads(path.read_text(encoding='utf-8')); metadata.pop('flxz'); dump(path, metadata)
    report = build(fixture)
    assert report['activated_documents'] == 1
    assert report['documents'][0]['national_scope_basis'] == 'official_issuer_only'
    assert report['documents'][0]['official_document_type'] is None


def test_unknown_issuer_without_type_excluded(fixture):
    path = fixture[0] / 'sources/detail-abc.json'
    metadata = json.loads(path.read_text(encoding='utf-8')); metadata.pop('flxz'); metadata['zdjgName'] = '未知机关'; dump(path, metadata)
    assert 'national_scope_unconfirmed' in build(fixture)['documents'][0]['errors']


def test_missing_type_does_not_bypass_other_saved_local_type(fixture):
    path = fixture[0] / 'sources/detail-abc.json'
    metadata = json.loads(path.read_text(encoding='utf-8')); metadata.pop('flxz'); dump(path, metadata)
    raw = fixture[0] / 'raw'; raw.mkdir()
    dump(raw / '测试法.json', {'result': {'bbbs': 'abc', 'chosen': dict(metadata, flxz='地方性法规')}})
    assert 'national_scope_unconfirmed' in build(fixture)['documents'][0]['errors']


def test_concurrent_empty_output_directory_is_preserved(fixture, monkeypatch):
    original = api().os.mkdir
    claimed = []
    def racing_mkdir(path, *args, **kwargs):
        if __import__('pathlib').Path(path) == fixture[2]:
            original(path)
            claimed.append(path)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(api().os, 'mkdir', racing_mkdir)
    with pytest.raises(FileExistsError):
        build(fixture)
    assert claimed
    assert fixture[2].is_dir() and list(fixture[2].iterdir()) == []


def test_publication_failure_removes_only_owned_files(fixture, monkeypatch):
    original = api().os.link
    published = []
    def failing_link(source, target, *args, **kwargs):
        if len(published) == 1:
            (fixture[2] / 'competitor.txt').write_text('preserve', encoding='utf-8')
            raise OSError('simulated publication failure')
        result = original(source, target, *args, **kwargs)
        published.append(__import__('pathlib').Path(target).name)
        return result
    monkeypatch.setattr(api().os, 'link', failing_link)
    with pytest.raises(OSError, match='simulated publication failure'):
        build(fixture)
    assert [p.name for p in fixture[2].iterdir()] == ['competitor.txt']
    assert not list(fixture[2].parent.glob('.machine-release-*'))


def test_manifest_is_last_exclusive_publication_commit_point(fixture, monkeypatch):
    original = api().os.link
    published = []
    def recording_link(source, target, *args, **kwargs):
        name = __import__('pathlib').Path(target).name
        if name != 'manifest.json':
            assert not (fixture[2] / 'manifest.json').exists()
            with pytest.raises(ValueError):
                api().verify_machine_release(fixture[2])
        result = original(source, target, *args, **kwargs)
        published.append(name)
        return result
    monkeypatch.setattr(api().os, 'link', recording_link)
    build(fixture)
    assert published[-1] == 'manifest.json'
    assert set(published) == {'manifest.json', 'verification-report.json', 'machine-statutes.jsonl', 'statutes.db'}


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('1', 1),
        ('577', 577),
        ('一', 1),
        ('十', 10),
        ('十一', 11),
        ('二十', 20),
        ('二〇四', 204),
        ('一千二百零九', 1209),
        ('一万零五', 10005),
    ],
)
def test_number_parses_valid_arabic_and_chinese_numerals(text, expected):
    assert api()._number(text) == expected


@pytest.mark.parametrize(
    'invalid',
    ['5零1', '2百', '1十2', '3万', '', '-5', '+1', 'abc', '第1', '５零１', '1.5'],
)
def test_number_raises_value_error_not_key_error_on_mixed_or_invalid_numerals(invalid):
    with pytest.raises(ValueError, match='invalid_article_number'):
        api()._number(invalid)


def test_word_with_mixed_numeral_article_is_excluded_cleanly_with_value_error(fixture):
    source = fixture[0] / 'sources/law.docx'
    with zipfile.ZipFile(source) as archive:
        tree = ET.fromstring(archive.read('word/document.xml'))
    for element in tree.iter():
        if element.text == '第一条 正文。':
            element.text = '第2百条 正文。'
    with zipfile.ZipFile(source, 'w') as archive:
        archive.writestr('word/document.xml', ET.tostring(tree))
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    fixture[3]['source_sha256'] = digest
    dump(fixture[0] / 'documents.jsonl', fixture[3])
    report = build(fixture)
    assert report['activated_documents'] == 0
    assert 'invalid_article_number' in report['documents'][0]['errors']


def test_seed_canonical_law_short_is_unified_across_activated_articles(fixture):
    fixture[1].write_text(
        'statutes:\n'
        '  - law_name: 测试法\n'
        '    law_short: 测试法简称\n'
        '    article_no: 第一条\n'
        '    article_num: 1\n'
        '    content: 第一条 正文。\n'
        '    effective_date: 2021-01-01\n'
        '    source_url: https://flk.npc.gov.cn/detail?id=abc\n',
        encoding='utf-8',
    )
    report = build(fixture)
    assert report['activated_documents'] == 1
    assert report['total_articles'] == 2
    rows = [json.loads(line) for line in (fixture[2] / 'machine-statutes.jsonl').read_text(encoding='utf-8').splitlines()]
    assert {row['law_short'] for row in rows} == {'测试法简称'}
    assert api().verify_machine_release(fixture[2])['valid'] is True
