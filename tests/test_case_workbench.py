"""Case workbench persists user work without changing consultation facts."""
from copy import deepcopy
from uuid import uuid4

import pytest
from tests.test_case_management import case


def read(client, sid):
    response = client.get(f'/api/sessions/{sid}/workbench')
    assert response.status_code == 200, response.text
    return response.json()


def change(info, **updates):
    return dict(expected_latest_turn_id=info['latest_turn_id'], expected_revision=info['revision'],
                evidence=info['evidence'], reminders=info['reminders']) | updates


def test_workbench_roundtrip_conflict_and_no_consultation_mutation(case):
    client, _, store, sid = case
    original = deepcopy(store.require_session(sid)), deepcopy(store.list_turns(sid))
    info = read(client, sid)
    item = dict(id=str(uuid4()), name='付款凭证', purpose='证明已支付押金', status='missing', attachment_id=None, notes='待导出银行记录')
    reminder = dict(id=str(uuid4()), title='联系房东', date='2026-12-01', done=False)
    payload = change(info, evidence=[item], reminders=[reminder])
    saved = client.put(f'/api/sessions/{sid}/workbench', json=payload)
    assert saved.status_code == 200, saved.text
    assert read(client, sid)['evidence'] == [item]
    assert read(client, sid)['revision'] == 1
    assert client.put(f'/api/sessions/{sid}/workbench', json=payload).status_code == 409
    assert (store.require_session(sid), store.list_turns(sid)) == original
    assert 'no-store' in saved.headers['cache-control']
    assert client.get(f'/api/sessions/{uuid4()}/workbench').status_code == 404


def test_versions_are_immutable_and_state_save_cannot_overwrite_them(case):
    client, _, _, sid = case
    info = read(client, sid)
    payload = dict(expected_latest_turn_id=info['latest_turn_id'], expected_revision=0, title='退款函第一稿', body='请退还押金500元。')
    result = client.post(f'/api/sessions/{sid}/workbench/versions', json=payload)
    assert result.status_code == 200, result.text
    saved = result.json()
    assert saved['versions'][0]['body'] == payload['body']
    assert saved['versions'][0]['source_turn_id'] == info['latest_turn_id']
    assert client.post(f'/api/sessions/{sid}/workbench/versions', json=payload).status_code == 409
    assert client.put(f'/api/sessions/{sid}/workbench', json=change(saved)).status_code == 200
    assert read(client, sid)['versions'] == saved['versions']
    assert client.put(f'/api/sessions/{sid}/workbench', json=change(read(client, sid)) | {'versions': []}).status_code == 422


def test_seed_only_contains_explicitly_confirmed_current_facts(case):
    client, _, _, sid = case
    assert client.get(f'/api/sessions/{sid}/document-seed').json()['facts'] == ''
    facts = client.get(f'/api/sessions/{sid}/facts').json()
    assert client.post(f'/api/sessions/{sid}/facts', json={
        'expected_latest_turn_id': facts['latest_turn_id'], 'expected_scenario_id': facts['scenario_id'],
        'updates': {'withheld_amount': 300}}).status_code == 200
    seed = client.get(f'/api/sessions/{sid}/document-seed').json()
    assert '300' in seed['facts'] and '2000' not in seed['facts']


def test_handoff_redacts_and_calendar_is_escaped(case):
    client, _, _, sid = case
    info = read(client, sid)
    payload = change(info, reminders=[dict(id=str(uuid4()), title='回访, 电话13812345678;邮箱a@example.com', date='2026-12-01', done=False)])
    assert client.put(f'/api/sessions/{sid}/workbench', json=payload).status_code == 200
    output = client.get(f'/api/sessions/{sid}/handoff').json()['content']
    assert '13812345678' not in output and 'a@example.com' not in output and '回访' in output
    check = client.get(f'/api/sessions/{sid}/handoff').json()['privacy_check']
    assert check['phone_matches'] == 1 and check['email_matches'] == 1 and check['redacted'] is True
    assert '13812345678' in client.get(f'/api/sessions/{sid}/handoff', params={'redact': False}).json()['content']
    calendar = client.get(f'/api/sessions/{sid}/reminders/calendar').json()['content']
    assert 'DTSTART;VALUE=DATE:20261201' in calendar and '\\,' in calendar and '\\;' in calendar
    assert 'BEGIN:VALARM' not in calendar  # Exported events, no hidden notification promise.


@pytest.mark.parametrize('field,value', [
    ('reminders', [dict(id=str(uuid4()), title='bad\nBEGIN:VEVENT', date='2026-12-01', done=False)]),
    ('reminders', [dict(id=str(uuid4()), title='回访', date='2026-02-30', done=False)]),
    ('evidence', [dict(id=str(uuid4()), name='sk-notarealkey123456789', purpose='', status='missing', notes='')]),
    ('evidence', [dict(id=str(uuid4()), name='银行凭证', purpose='', status='collected', attachment_id=str(uuid4()), notes='')]),
])
def test_invalid_workbench_never_saves(case, field, value):
    client, _, _, sid = case
    response = client.put(f'/api/sessions/{sid}/workbench', json=change(read(client, sid), **{field: value}))
    assert response.status_code in (404, 422), response.text
    assert read(client, sid)['revision'] == 0


def test_delete_cascades_and_fact_change_blocks_stale_write(case):
    client, _, store, sid = case
    info = read(client, sid)
    facts = client.get(f'/api/sessions/{sid}/facts').json()
    client.post(f'/api/sessions/{sid}/facts', json={'expected_latest_turn_id': facts['latest_turn_id'],
        'expected_scenario_id': facts['scenario_id'], 'updates': {'withheld_amount': 300}})
    assert client.put(f'/api/sessions/{sid}/workbench', json=change(info)).status_code == 409
    assert client.put(f'/api/sessions/{sid}/workbench', json=change(read(client, sid))).status_code == 200
    assert client.delete(f'/api/sessions/{sid}').status_code == 204
    assert client.get(f'/api/sessions/{sid}/workbench').status_code == 404
    with store._connect() as connection:
        assert connection.execute('SELECT count(*) FROM case_workbench').fetchone()[0] == 0


def test_contract_review_keeps_quotes_and_does_not_invent_findings(case):
    client, _, _, _ = case
    text = '双方应妥善保存交付记录。\n任何情况下概不退款，最终解释权归商家所有。'
    response = client.post('/api/tools/contracts/review', json={'text': text})
    assert response.status_code == 200, response.text
    output = response.json()
    assert '本地规则' in output['notice']
    for finding in output['sources'][0]['findings']:
        assert finding['quote'] in text and finding['paragraph'] == 2
        assert finding['question'] and finding['suggestion']
    assert client.post('/api/tools/contracts/review', json={'text': '双方应妥善保存交付记录。'}).json()['sources'][0]['findings'] == []


def test_version_capacity_preserves_twenty_snapshots(case):
    client, _, _, sid = case
    for index in range(20):
        info = read(client, sid)
        response = client.post(f'/api/sessions/{sid}/workbench/versions', json=dict(
            expected_latest_turn_id=info['latest_turn_id'],expected_revision=info['revision'],title=f'版本{index}',body=f'原始正文{index}'))
        assert response.status_code == 200
    before = read(client, sid)
    response = client.post(f'/api/sessions/{sid}/workbench/versions', json=dict(
        expected_latest_turn_id=before['latest_turn_id'],expected_revision=before['revision'],title='超额版本',body='不得挤掉旧版本'))
    assert response.status_code == 422
    assert read(client, sid) == before


def test_own_case_bound_attachment_only_and_expiry(case, monkeypatch):
    import asyncio
    from datetime import timedelta
    from app.attachments.store import AttachmentStore
    from tests.test_history import _confirmed_attachment, _bind_attachments
    client, pipeline, store, sid = case
    other = asyncio.run(pipeline.consult(message='房东不退押金'))
    attachments = AttachmentStore(store)
    record = _confirmed_attachment(attachments,name='他案凭证.pdf',text='不能关联到另案的材料')
    _bind_attachments(attachments,session_id=other.session_id,turn_id=other.turn_id,attachment_ids=[record.id])
    info = read(client, sid)
    evidence = [dict(id=str(uuid4()),name='凭证',purpose='',status='collected',attachment_id=record.id,notes='')]
    assert client.put(f'/api/sessions/{sid}/workbench',json=change(info,evidence=evidence)).status_code == 422
    after = store.require_session(sid).expires_at + timedelta(seconds=1)
    monkeypatch.setattr(store,'_now',lambda:after)
    for endpoint in ('workbench','handoff','document-seed','reminders/calendar'):
        assert client.get(f'/api/sessions/{sid}/{endpoint}').status_code == 404
    assert client.put(f'/api/sessions/{sid}/workbench',json=change(info)).status_code == 404


def test_calendar_folds_utf8_without_corrupting_title(case):
    client, _, _, sid = case
    title = '这是需要回访核对付款凭证的办理事项' * 5
    info = read(client, sid)
    payload = change(info,reminders=[dict(id=str(uuid4()),title=title,date='2026-12-01',done=False)])
    assert client.put(f'/api/sessions/{sid}/workbench',json=payload).status_code == 200
    content = client.get(f'/api/sessions/{sid}/reminders/calendar').json()['content']
    assert all(len(line.encode('utf-8')) <= 75 for line in content.split('\r\n'))
    assert 'SUMMARY:' + title in content.replace('\r\n ', '')


def test_contract_review_bounds(case):
    client, _, _, _ = case
    for text in ('x' * 12001, '正文\n' * 501):
        assert client.post('/api/tools/contracts/review',json={'text':text}).status_code == 422


def test_json_expansion_limit_returns_actionable_error_without_losing_versions(case):
    client, _, _, sid = case
    for _ in range(20):
        before = read(client, sid)
        response = client.post(f'/api/sessions/{sid}/workbench/versions',json=dict(
            expected_latest_turn_id=before['latest_turn_id'],expected_revision=before['revision'],title='长正文',body='\\' * 12000))
        if response.status_code == 422:
            assert read(client, sid) == before
            break
        assert response.status_code == 200, response.text[:100]


def test_evidence_notes_can_keep_multiple_lines(case):
    client, _, _, sid = case
    info = read(client, sid)
    item = dict(id=str(uuid4()),name='付款回单',purpose='证明付款',status='missing',attachment_id=None,notes='第一行存放位置\n第二行补齐步骤')
    response = client.put(f'/api/sessions/{sid}/workbench',json=change(info,evidence=[item]))
    assert response.status_code == 200, response.text
    assert read(client, sid)['evidence'][0]['notes'] == item['notes']
