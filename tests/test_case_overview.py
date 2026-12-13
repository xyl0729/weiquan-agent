"""Cross-case work is scoped, paginated and independent of legal deadlines."""
import asyncio
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

import pytest
from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID
from tests.test_case_management import case
from tests.test_case_workbench import read, change

PATH = '/api/sessions/workbench/overview'


def overview(client, **params):
    result = client.get(PATH, params={'today': '2026-10-26', **params})
    assert result.status_code == 200, result.text
    assert 'no-store' in result.headers['cache-control']
    return result.json()


def populate(client, sid):
    reminders = [dict(id=str(uuid4()), title=title, date=day, done=done) for title, day, done in (
        ('未来联系', '2026-10-27', False), ('今天联系', '2026-10-26', False),
        ('逾期联系', '2026-10-25', False), ('已办不要展示', '2026-10-24', True))]
    evidence = [dict(id=str(uuid4()), name=name, purpose='不返回的证明目的', notes='不返回的私密备注', status=status)
                for name, status in (('待取回单', 'missing'), ('已备合同', 'collected'))]
    result = client.put(f'/api/sessions/{sid}/workbench', json=change(read(client, sid), reminders=reminders, evidence=evidence))
    assert result.status_code == 200, result.text


def test_overview_summary_order_and_no_mutation(case):
    client, _, store, sid = case
    assert overview(client)['items'] == []
    populate(client, sid)
    before = deepcopy(store.require_session(sid)), deepcopy(read(client, sid))
    result = overview(client)
    assert result['summary'] == dict(cases=1, overdue=1, today=1, upcoming=1, missing_evidence=1)
    assert result['total'] == 1 and result['offset'] == 0 and result['limit'] == 20
    item = result['items'][0]
    assert item['session_id'] == sid and item['archived'] is False
    assert [x['title'] for x in item['reminders']] == ['逾期联系', '今天联系', '未来联系']
    assert item['missing_evidence'] == [dict(id=before[1]['evidence'][0]['id'], name='待取回单')]
    assert '不返回' not in str(result) and '不是法定期限' in result['notice']
    assert (store.require_session(sid), read(client, sid)) == before


def test_overview_filters_search_archive_and_pagination(case):
    client, pipeline, _, sid = case
    populate(client, sid)
    other = asyncio.run(pipeline.consult(message='健身房关门退费')).session_id
    info = read(client, other)
    assert client.put(f'/api/sessions/{other}/workbench', json=change(info,
        reminders=[dict(id=str(uuid4()), title='未来回访', date='2027-01-01', done=False)])).status_code == 200
    for key in ('overdue', 'today', 'missing_evidence'):
        value = overview(client, filter=key)
        assert value['total'] == 1 and value['items'][0]['session_id'] == sid
        assert value['summary']['cases'] == 2
    first = overview(client, limit=1)
    second = overview(client, limit=1, offset=1)
    assert first['total'] == 2 and first['items'][0]['session_id'] == sid
    assert second['items'][0]['session_id'] == other
    assert overview(client, offset=999)['items'] == []
    assert client.patch(f'/api/sessions/{sid}', json={'expected_revision': 0, 'title': '租房退押金', 'archived': True}).status_code == 200
    assert overview(client)['total'] == 1
    assert overview(client, scope='archived')['items'][0]['session_id'] == sid
    assert overview(client, scope='all', q='退押金')['total'] == 1
    assert overview(client, scope='all', q='不存在')['summary']['cases'] == 0


def test_overview_owner_expiry_and_deletion(case, monkeypatch):
    client, pipeline, store, sid = case
    populate(client, sid)
    from app.cases.overview import CaseOverviewService
    from app.history.service import SessionHistoryService
    from datetime import date
    service = CaseOverviewService(SessionHistoryService(store, pipeline.registry))
    other = str(uuid4())
    assert service.read(other, today=date(2026, 10, 26))['items'] == []
    assert store.list_workbench_overview(owner_id=other) == []
    after = store.require_session(sid).expires_at + timedelta(seconds=1)
    monkeypatch.setattr(store, '_now', lambda: after)
    assert store.list_workbench_overview(owner_id=LOCAL_DEVELOPMENT_OWNER_ID) == []
    assert overview(client)['total'] == 0


def test_overview_deleted_and_completed_cases_disappear(case):
    client, _, _, sid = case
    populate(client, sid)
    info = read(client, sid)
    for item in info['reminders']:
        item['done'] = True
    for item in info['evidence']:
        item['status'] = 'collected'
    assert client.put(f'/api/sessions/{sid}/workbench', json=change(info)).status_code == 200
    assert overview(client)['total'] == 0
    populate(client, sid)
    assert client.delete(f'/api/sessions/{sid}').status_code == 204
    assert overview(client)['total'] == 0


def test_overview_corrupt_projection_has_safe_integrity_error(case, monkeypatch):
    client, _, store, sid = case
    monkeypatch.setattr(store, 'list_workbench_overview', lambda **kw: [dict(session_id=sid, reminders='bad', evidence=[])])
    result = client.get(PATH, params={'today': '2026-10-26'})
    assert result.status_code == 500
    assert 'bad' not in result.text and 'case_overview_integrity' in result.text


def test_overview_requires_registered_identity_outside_local(case):
    client, _, _, sid = case
    populate(client, sid)
    client.app.state.settings = client.app.state.settings.model_copy(update={'deployment_mode': 'test'})
    response = client.get(PATH, params={'today': '2026-10-26'})
    assert response.status_code in (401, 403)
    assert sid not in response.text and '待取回单' not in response.text


@pytest.mark.parametrize('params', [{}, {'today':'2026-02-30'}, {'today':'2026-10-26T00:00:00Z'},
    {'today':'2026-10-26','filter':'invented'}, {'today':'2026-10-26','scope':'invented'},
    {'today':'2026-10-26','limit':51}, {'today':'2026-10-26','limit':0},
    {'today':'2026-10-26','offset':-1}, {'today':'2026-10-26','q':'x'*101}])
def test_overview_query_bounds(case, params):
    assert case[0].get(PATH, params=params).status_code == 422
