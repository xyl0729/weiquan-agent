"""Actual ZIP/CSV exports preserve saved records without formula execution or writes."""
import csv
from copy import deepcopy
from io import BytesIO, StringIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from tests.test_case_management import case
from tests.test_case_workbench import read, change
from tests.test_case_timeline_claims import items


def export(client, sid, state, **params):
    return client.get(f'/api/sessions/{sid}/workbench/tables.zip', params=dict(
        expected_latest_turn_id=state['latest_turn_id'], expected_revision=state['revision'], **params))


def unpack(response):
    assert response.status_code == 200, response.text
    assert response.headers['content-type'] == 'application/zip'
    assert 'no-store' in response.headers['cache-control']
    with ZipFile(BytesIO(response.content)) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == {'证据台账.csv', '事件时间线.csv', '主张证据关联.csv', '使用说明.txt'}
        files = {name: z.read(name) for name in z.namelist()}
    for name, data in files.items():
        if name.endswith('.csv'):
            assert data.startswith(b'\xef\xbb\xbf')
            assert b'\r\n' in data
    return files


def records(files, name):
    return list(csv.DictReader(StringIO(files[name].decode('utf-8-sig'), newline='')))


def test_empty_archive_has_headers_and_readme(case):
    client, _, _, sid = case
    state = read(client, sid)
    files = unpack(export(client, sid, state))
    assert all(records(files, name) == [] for name in files if name.endswith('.csv'))
    note = files['使用说明.txt'].decode('utf-8')
    assert '工作台版本：0' in note and '脱敏：开启' in note and '原件' in note


def test_tables_escape_formulas_preserve_commas_multiline_and_redact_by_default(case):
    client, _, store, sid = case
    e, event, claim = items()
    e['name'] = '=HYPERLINK("https://example.invalid","点击")'
    e['purpose'] = '证明支付,共299元\n以原件为准'
    e['notes'] = '联系13800138000，邮箱fixture@example.test，证号11010519491231002X'
    event.update(title='+1+1', notes='两行说明\n第二行含"引号"', confirmed=False)
    claim.update(title='@SUM(1,2)', gaps='-2+3')
    claim['links'][0].update(relation='opposes', locator='=2+2')
    state = read(client, sid)
    response = client.put(f'/api/sessions/{sid}/workbench', json=change(state, evidence=[e], timeline=[event], claims=[claim]))
    assert response.status_code == 200
    state = read(client, sid)
    before = deepcopy(state), deepcopy(store.require_session(sid)), deepcopy(store.list_turns(sid))
    response = export(client, sid, state)
    files = unpack(response)
    assert response.headers['content-disposition'] == f'attachment; filename="weiquan-tables-{sid}.zip"'
    evidence = records(files, '证据台账.csv')[0]
    assert evidence['证据名称'] == "'" + e['name']
    assert evidence['拟证明事项'] == e['purpose']
    assert '13800138000' not in evidence['备注'] and 'fixture@example.test' not in evidence['备注']
    assert '11010519491231002X' not in evidence['备注']
    timeline = records(files, '事件时间线.csv')[0]
    assert timeline['事件标题'] == "'+1+1" and timeline['核对状态'] == '待核对'
    assert timeline['关联证据序号'] == '1' and timeline['经过备注'] == event['notes']
    row = records(files, '主张证据关联.csv')[0]
    assert row['主张标题'] == "'@SUM(1,2)" and row['待补缺口'] == "'-2+3"
    assert row['关联关系'] == '反驳' and row['页码或段落定位'] == "'=2+2"
    original = unpack(export(client, sid, state, redact=False))
    assert e['notes'] in records(original, '证据台账.csv')[0]['备注']
    assert '脱敏：关闭' in original['使用说明.txt'].decode('utf-8')
    assert (read(client, sid), store.require_session(sid), store.list_turns(sid)) == before


def test_claim_without_links_and_undated_event_are_retained(case):
    client, _, _, sid = case
    _, event, claim = items()
    event.update(happened_on=None, evidence_ids=[], confirmed=True)
    claim['links'] = []
    state = read(client, sid)
    assert client.put(f'/api/sessions/{sid}/workbench', json=change(state, timeline=[event], claims=[claim])).status_code == 200
    files = unpack(export(client, sid, read(client, sid)))
    timeline = records(files, '事件时间线.csv')[0]
    assert timeline['日期'] == '' and timeline['核对状态'] == '本人已核对'
    assert records(files, '主张证据关联.csv')[0]['主张标题'] == claim['title']


def test_stale_revision_and_turn_are_rejected_and_missing_case_is_not_exposed(case):
    client, _, _, sid = case
    state = read(client, sid)
    assert client.put(f'/api/sessions/{sid}/workbench', json=change(state)).status_code == 200
    assert export(client, sid, state).status_code == 409
    state = read(client, sid)
    assert export(client, sid, state | {'latest_turn_id': str(uuid4())}).status_code == 409
    assert export(client, str(uuid4()), state).status_code == 404


@pytest.mark.parametrize('query', [{}, {'expected_revision': -1}, {'expected_revision': 0, 'expected_latest_turn_id': 'invalid'}])
def test_invalid_export_query_is_rejected(case, query):
    client, _, _, sid = case
    assert client.get(f'/api/sessions/{sid}/workbench/tables.zip', params=query).status_code == 422


@pytest.mark.parametrize('text', ['＝1+1', '＋1+1', '－1+1', '＠SUM(1,2)', '\ufeff ＝1+1', '\u3000=1+1', '\t普通备注', '\r\n普通备注'])
def test_spreadsheet_cells_guard_locale_variants_without_losing_original_text(text):
    from app.cases.table_export import safe_cell
    assert safe_cell(text) == "'" + text


def test_all_csv_fields_are_quoted_including_locale_separators(case):
    client, _, _, sid = case
    state = read(client, sid)
    files = unpack(export(client, sid, state))
    assert files['证据台账.csv'].decode('utf-8-sig').startswith('"序号","证据名称",')


def test_table_route_rejects_other_owner_and_expired_case(case, monkeypatch):
    from datetime import timedelta
    from app.auth.dependencies import require_read_principal
    from app.auth.principal import RegisteredPrincipal
    client, _, store, sid = case
    state = read(client, sid)
    client.app.dependency_overrides[require_read_principal] = lambda: RegisteredPrincipal(
        user_id=str(uuid4()), session_id=str(uuid4()), role='user')
    try:
        assert export(client, sid, state).status_code == 404
    finally:
        client.app.dependency_overrides.pop(require_read_principal)
    after = store.require_session(sid).expires_at + timedelta(seconds=1)
    monkeypatch.setattr(store, '_now', lambda: after)
    assert export(client, sid, state).status_code == 404
