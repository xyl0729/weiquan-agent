"""Timeline and claims are scoped user notes, never model-confirmed facts."""
from copy import deepcopy
from uuid import uuid4
import pytest
from tests.test_case_management import case
from tests.test_case_workbench import read, change


def items():
    evidence = dict(id=str(uuid4()), name='付款凭证', purpose='证明付款', status='collected', attachment_id=None, notes='')
    event = dict(id=str(uuid4()), title='支付服务费', happened_on='2026-03-09', notes='本人核对原件', evidence_ids=[evidence['id']], confirmed=False)
    claim = dict(id=str(uuid4()), title='请求退还未消费费用', gaps='还缺消费记录', links=[dict(evidence_id=evidence['id'], relation='supports', locator='第2页第3段')])
    return evidence, event, claim


def test_timeline_claims_roundtrip_legacy_write_preserves_and_explicit_clear(case):
    client, _, store, sid = case
    before = deepcopy(store.require_session(sid)), deepcopy(store.list_turns(sid))
    initial = read(client, sid)
    assert initial['timeline'] == initial['claims'] == []
    evidence, event, claim = items()
    payload = change(initial, evidence=[evidence], timeline=[event], claims=[claim])
    saved = client.put(f'/api/sessions/{sid}/workbench', json=payload)
    assert saved.status_code == 200, saved.text
    state = read(client, sid)
    assert state['timeline'] == [event] and state['claims'] == [claim]
    assert client.put(f'/api/sessions/{sid}/workbench', json=payload).status_code == 409
    assert client.put(f'/api/sessions/{sid}/workbench', json=change(state)).status_code == 200
    state = read(client, sid)
    assert state['timeline'] == [event] and state['claims'] == [claim]
    # Old clients cannot delete evidence still referenced by the new fields.
    assert client.put(f'/api/sessions/{sid}/workbench', json=change(state, evidence=[])).status_code == 422
    assert read(client, sid) == state
    handoff = client.get(f'/api/sessions/{sid}/handoff').json()['content']
    for text in ('支付服务费', '待核对', '请求退还未消费费用', '第2页第3段', '还缺消费记录', '付款凭证'):
        assert text in handoff
    assert client.put(f'/api/sessions/{sid}/workbench', json=change(state, evidence=[], timeline=[], claims=[])).status_code == 200
    assert read(client, sid)['timeline'] == read(client, sid)['claims'] == []
    assert (store.require_session(sid), store.list_turns(sid)) == before


@pytest.mark.parametrize('bad', ['date', 'duplicate_event', 'dangling_event', 'dangling_claim', 'duplicate_link', 'relation', 'oversize', 'blank', 'secret'])
def test_invalid_timeline_claims_leave_original_unchanged(case, bad):
    client, _, _, sid = case
    original = read(client, sid)
    evidence, event, claim = items()
    events, claims = [event], [claim]
    if bad == 'date': event['happened_on'] = '2026-02-30'
    if bad == 'duplicate_event': events.append(deepcopy(event))
    if bad == 'dangling_event': event['evidence_ids'] = [str(uuid4())]
    if bad == 'dangling_claim': claim['links'][0]['evidence_id'] = str(uuid4())
    if bad == 'duplicate_link': claim['links'].append(deepcopy(claim['links'][0]))
    if bad == 'relation': claim['links'][0]['relation'] = 'proven'
    if bad == 'oversize': event['notes'] = '字' * 1001
    if bad == 'blank': event['title'] = '   '
    if bad == 'secret': event['notes'] = 'sk-' + 'a' * 40
    response = client.put(f'/api/sessions/{sid}/workbench', json=change(original, evidence=[evidence], timeline=events, claims=claims))
    assert response.status_code == 422, response.text
    assert read(client, sid) == original


def test_undated_event_and_confirmed_note_do_not_seed_consultation(case):
    client, _, _, sid = case
    e, event, c = items(); event.update(happened_on=None, confirmed=True, notes='手动记录 13800138000')
    state = read(client, sid)
    result = client.put(f'/api/sessions/{sid}/workbench', json=change(state, evidence=[e], timeline=[event], claims=[c]))
    assert result.status_code == 200
    assert client.get(f'/api/sessions/{sid}/document-seed').json()['facts'] == ''
    handoff = client.get(f'/api/sessions/{sid}/handoff').json()['content']
    assert '13800138000' not in handoff and '已核对' in handoff
