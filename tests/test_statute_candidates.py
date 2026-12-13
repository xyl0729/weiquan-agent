import hashlib
import importlib
import json
import sqlite3
from pathlib import Path

import pytest


def api():
    assert importlib.util.find_spec('app.retrieval.candidates'), 'candidate audit implementation is missing'
    assert importlib.util.find_spec('app.retrieval.candidate_store'), 'candidate store implementation is missing'
    return importlib.import_module('app.retrieval.candidates'), importlib.import_module('app.retrieval.candidate_store')


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


def seal(batch):
    files = sorted(p for p in batch.rglob('*') if p.is_file() and p.name != 'checksums.sha256')
    (batch / 'checksums.sha256').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.relative_to(batch).as_posix() + '\n' for p in files), encoding='utf-8')


@pytest.fixture
def batch(tmp_path):
    b = tmp_path / 'batch'; b.mkdir(); (b / 'sources').mkdir()
    source = b / 'sources/law.docx'; source.write_bytes(b'official source')
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    doc = dict(document_id='doc', version_id='ver', law_name='法律', law_short='法律', document_type='law', issuer='全国人大', jurisdiction='全国', publication_date='2020-01-01', effective_date='2020-02-01', expiry_date=None, amendment_date=None, validity_status='effective', source_url='https://example.test/law', canonical_url='https://example.test/law', source_file='law.docx', source_sha256=sha, source_pdf=None, source_pdf_sha256=None, retrieved_at='2026-10-25T00:00:00Z', review_status='pending_human_review', quality_flags=[])
    art = dict(document_id='doc', version_id='ver', article_id='ver:第一条', law_name='法律', law_short='法律', article_no='第一条', article_num=1, content='第一条 法律正文。', chapter='', effective_date='2020-02-01', source_url=doc['source_url'], source_locator='docx://law.docx#第一条', source_sha256=sha, review_status='pending_human_review', quality_flags=[])
    dump(b/'manifest.json', dict(format_version=1,batch_id='batch',documents=1,versions=1,articles=1,source_files=1))
    dump(b/'documents.jsonl', doc); dump(b/'articles.jsonl',art)
    (b/'review-report.md').write_text('machine checked only', encoding='utf-8'); seal(b)
    return b


def mutate(batch, filename, **changes):
    obj=json.loads((batch/filename).read_text(encoding='utf-8')); obj.update(changes); dump(batch/filename,obj); seal(batch)


def test_valid_audit_preserves_pending_and_payload(batch):
    audit,_=api(); result=audit.audit_batch(batch)
    assert result['integrity_ok'] is True
    assert result['documents'][0]['review_status']=='pending_human_review'
    assert result['articles'][0]['content']=='第一条 法律正文。'
    assert len(result['input_digest'])==64


@pytest.mark.parametrize('filename',['review-report.md','sources/law.docx'])
def test_hash_mismatch_quarantines_readable_records(batch,filename):
    audit,store=api(); (batch/filename).write_bytes(b'changed')
    result=audit.audit_batch(batch)
    assert result['integrity_ok'] is False
    assert any(i['code']=='checksum_mismatch' for i in result['issues'])
    db=batch.parent/'catalog.db'; report=store.import_batches([batch],db)
    assert report['batches'][0]['status']=='quarantined'
    assert store.read_candidates(db)[0]['review_status']=='pending_human_review'


def test_missing_checksums_and_source_are_issues(batch):
    audit,_=api(); (batch/'checksums.sha256').unlink(); (batch/'sources/law.docx').unlink()
    result=audit.audit_batch(batch)
    assert not result['integrity_ok']
    assert {'checksums_missing','file_missing'} <= {i['code'] for i in result['issues']}


@pytest.mark.parametrize('path',['../outside','/absolute','C:/outside','sources/../../outside','sources\\..\\..\\outside'])
def test_unsafe_checksum_paths_rejected(batch,path):
    audit,_=api(); (batch/'checksums.sha256').write_text('0'*64+'  '+path+'\n',encoding='utf-8')
    with pytest.raises(ValueError): audit.audit_batch(batch)


def test_symlink_escape_rejected(batch):
    audit,_=api(); target=batch.parent/'outside'; target.mkdir(); (target/'secret').write_bytes(b'secret')
    link=batch/'sources/link'
    junction=False
    try:
        link.symlink_to(target,target_is_directory=True)
    except OSError:
        try:
            import _winapi
            _winapi.CreateJunction(str(target),str(link))
            junction=True
        except (ImportError,OSError):
            pytest.skip('OS does not grant symlink or junction creation')
    try:
        with pytest.raises(ValueError): audit.audit_batch(batch)
    finally:
        if junction: link.rmdir()
        else: link.unlink()


@pytest.mark.parametrize('filename,changes',[
    ('manifest.json',{'documents':True}),('manifest.json',{'articles':2}),
    ('documents.jsonl',{'effective_date':'2020-02-30'}),('documents.jsonl',{'quality_flags':'none'}),
    ('documents.jsonl',{'source_sha256':'broken'}),('documents.jsonl',{'source_file':'../secret'}),
    ('articles.jsonl',{'article_num':True}),('articles.jsonl',{'version_id':'unknown'}),
    ('articles.jsonl',{'document_id':'unknown'}),('articles.jsonl',{'source_sha256':'0'*64}),
    ('articles.jsonl',{'content':None}),('articles.jsonl',{'review_status':False}),
])
def test_structural_errors_reject(batch,filename,changes):
    audit,_=api(); mutate(batch,filename,**changes)
    with pytest.raises(ValueError): audit.audit_batch(batch)


def test_invalid_json_duplicate_ids_rejected(batch):
    audit,_=api(); p=batch/'articles.jsonl'; original=p.read_text(encoding='utf-8'); p.write_text(original+'\n'+original,encoding='utf-8'); seal(batch)
    with pytest.raises(ValueError): audit.audit_batch(batch)
    p.write_text('{bad',encoding='utf-8'); seal(batch)
    with pytest.raises(ValueError): audit.audit_batch(batch)


def test_subdivision_heading_is_detected_without_mutating_input_flags(batch):
    audit,_=api(); mutate(batch,'articles.jsonl',content='第一条 正文。\n第二分编 合同')
    result=audit.audit_batch(batch)
    assert any(i['code']=='embedded_heading' and i['article_id']=='ver:第一条' for i in result['issues'])
    assert result['articles'][0]['quality_flags']==[]


def test_import_idempotent_immutable_atomic_and_query_readonly(batch,tmp_path):
    _,store=api(); db=tmp_path/'catalog.db'
    assert store.import_batches([batch],db)['articles']==1
    assert store.import_batches([batch],db)['batches'][0]['status']=='unchanged'
    before=db.read_bytes(); rows=store.read_candidates(db,query='法律',limit=1)
    assert len(rows)==1 and rows[0]['batch_id']=='batch' and rows[0]['document']['version_id']=='ver'
    assert store.read_candidates(db,query="' OR 1=1 --")==[]
    assert db.read_bytes()==before
    mutate(batch,'articles.jsonl',content='第一条 更改。')
    with pytest.raises(ValueError): store.import_batches([batch],db)
    assert db.read_bytes()==before
    with pytest.raises(ValueError): store.read_candidates(db,limit=True)


def test_all_batches_audited_before_catalog_creation(batch,tmp_path):
    _,store=api(); bad=tmp_path/'bad'; bad.mkdir(); db=tmp_path/'new.db'
    with pytest.raises(ValueError): store.import_batches([batch,bad],db)
    assert not db.exists()


def test_pdf_hash_and_raw_response_validated(batch):
    audit,_=api(); (batch/'sources/law.pdf').write_bytes(b'pdf')
    mutate(batch,'documents.jsonl',source_pdf='law.pdf',source_pdf_sha256='0'*64)
    assert any(i['code']=='source_hash_mismatch' for i in audit.audit_batch(batch)['issues'])
    (batch/'sources/raw.json').write_text('{invalid',encoding='utf-8'); seal(batch)
    with pytest.raises(ValueError): audit.audit_batch(batch)


def test_source_inventory_count_is_quarantine_issue(batch):
    audit,_=api(); mutate(batch,'manifest.json',source_files=3)
    assert any(i['code']=='source_file_count_mismatch' for i in audit.audit_batch(batch)['issues'])


def test_strict_optional_fields_dates_and_embedded_heading(batch):
    audit,_=api(); mutate(batch,'documents.jsonl',other_versions_seen='bad')
    with pytest.raises(ValueError): audit.audit_batch(batch)
    mutate(batch,'documents.jsonl',other_versions_seen=[],retrieved_at='2026-10-25')
    with pytest.raises(ValueError): audit.audit_batch(batch)


def test_duplicate_json_keys_and_checksum_entries_rejected(batch):
    audit,_=api(); p=batch/'manifest.json'; p.write_text('{"batch_id":"a","batch_id":"b"}',encoding='utf-8'); seal(batch)
    with pytest.raises(ValueError): audit.audit_batch(batch)


def test_same_version_can_survive_in_distinct_collection_snapshots(batch,tmp_path):
    import shutil
    _,store=api(); other=tmp_path/'other'; shutil.copytree(batch,other)
    mutate(other,'manifest.json',batch_id='second')
    db=tmp_path/'catalog.db'; report=store.import_batches([batch,other],db)
    assert report['articles']==2
    assert {row['batch_id'] for row in store.read_candidates(db)}=={'batch','second'}


@pytest.mark.parametrize('proof,want_missing',[('none',True),('chosen',False),('wrong_version',True)])
def test_flk_metadata_requires_exact_detail_or_selected_search_proof(batch,proof,want_missing):
    audit,_=api()
    mutate(batch,'documents.jsonl',version_id='flkv-official')
    mutate(batch,'articles.jsonl',version_id='flkv-official',article_id='flkv-official:第一条')
    if proof!='none':
        (batch/'raw').mkdir()
        dump(batch/'raw/法律.json',{'result':{'chosen':{'bbbs':'official' if proof=='chosen' else 'other','title':'法律','sxx':3,'gbrq':'2020-01-01','sxrq':'2020-02-01'}}})
        seal(batch)
    result=audit.audit_batch(batch)
    assert any(i['code']=='metadata_evidence_missing' for i in result['issues']) is want_missing


def test_invalid_unicode_rejected_before_catalog_creation(batch,tmp_path):
    audit,store=api()
    article=json.loads((batch/'articles.jsonl').read_text(encoding='utf-8'))
    article['content']='first\ud800'
    (batch/'articles.jsonl').write_text(json.dumps(article,ensure_ascii=True),encoding='utf-8')
    seal(batch)
    db=tmp_path/'invalid.db'
    with pytest.raises(ValueError): audit.audit_batch(batch)
    with pytest.raises(ValueError): store.import_batches([batch],db)
    assert not db.exists()


@pytest.mark.parametrize('relative',['.env','sources/credentials.json','sources/private.key','.ssh/id_rsa','.git/config'])
def test_sensitive_files_rejected_before_any_bytes_read(batch,monkeypatch,relative):
    audit,_=api(); target=batch/relative; target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(b'secret')
    reads=[]; original=audit._bytes
    def tracking(path):
        reads.append(path); return original(path)
    monkeypatch.setattr(audit,'_bytes',tracking)
    with pytest.raises(ValueError): audit.audit_batch(batch)
    assert reads==[]


def test_total_size_and_count_bounds_checked_before_bytes_read(batch,monkeypatch):
    audit,_=api(); reads=[]
    monkeypatch.setattr(audit,'_bytes',lambda path: reads.append(path) or b'')
    monkeypatch.setattr(audit,'_MAX_BATCH_BYTES',1,raising=False)
    with pytest.raises(ValueError): audit.audit_batch(batch)
    assert reads==[]
    monkeypatch.setattr(audit,'_MAX_BATCH_BYTES',1024**3,raising=False)
    monkeypatch.setattr(audit,'_MAX_FILES',1,raising=False)
    with pytest.raises(ValueError): audit.audit_batch(batch)
    assert reads==[]


@pytest.mark.parametrize('existing',[False,True])
def test_store_closes_failed_writer_before_removing_new_database(batch,tmp_path,monkeypatch,existing):
    _,store=api(); actual_connect=sqlite3.connect; connections=[]
    db=tmp_path/'failure.db'
    if existing:
        store.import_batches([batch],db)
        original=db.read_bytes()
        mutate(batch,'manifest.json',batch_id='second')
    class FailureConnection(sqlite3.Connection):
        closed=False
        def executemany(self,*args,**kwargs): raise sqlite3.InterfaceError('simulated bind failure')
        def close(self):
            super().close(); self.closed=True
    def connect(*args,**kwargs):
        result=actual_connect(*args,**kwargs,factory=FailureConnection); connections.append(result); return result
    monkeypatch.setattr(store.sqlite3,'connect',connect)
    with pytest.raises(sqlite3.InterfaceError): store.import_batches([batch],db)
    assert connections and all(c.closed for c in connections)
    if existing:
        assert db.read_bytes()==original
    else:
        assert not db.exists()
