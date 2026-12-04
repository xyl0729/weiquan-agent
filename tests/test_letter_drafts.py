"""Persistent user edits remain distinct from advice and scoped to a plan."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from tests.test_case_management import case


def letter(client,sid,plan=None):
    response=client.get(f'/api/sessions/{sid}/letter',params={'plan_turn_id':plan} if plan else {})
    assert response.status_code==200,response.text
    return response.json()


def payload(info,**changes):
    return dict(expected_latest_turn_id=info['latest_turn_id'],plan_turn_id=info['plan_turn_id'],
                expected_revision=info['draft']['revision'],title=info['draft']['title'],
                body=info['draft']['body'])|changes


def test_general_guidance_message_can_be_saved_without_changing_its_advice(case):
    client, _, store, _ = case
    data = client.post('/api/consult', json={'message':'保洁服务有划痕争议，先要求提供作业记录。'}).json()
    sid = data['session_id']
    assert data['guidance'] and not data['plan']
    before = deepcopy(store.list_turns(sid))
    info = letter(client, sid)
    assert info['draft']['body'] == data['guidance']['communication_guide']['message']
    assert client.patch(f'/api/sessions/{sid}/letter', json=payload(info)).status_code == 200
    assert letter(client, sid)['draft']['body'] == info['draft']['body']
    assert store.list_turns(sid) == before
    newer = client.post('/api/consult', json={'session_id':sid,'message':'换一个问题，我的个人信息被泄露了。'})
    assert newer.status_code == 200
    assert client.patch(f'/api/sessions/{sid}/letter', json=payload(info)).status_code == 409


def test_formal_followup_message_replaces_current_letter_and_export(case):
    client, _, _, sid = case
    old = letter(client, sid)
    response = client.post('/api/consult', json={'session_id':sid,
        'message':'我不要求退款了，只索要扣费明细和维修记录。请写两句。'})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['plan'] is not None
    current = letter(client, sid)
    assert current['plan_turn_id'] == data['turn_id'] != old['plan_turn_id']
    assert current['draft']['body'] == data['plan']['communication_guide']['message']
    assert '不要求退款' in data['plan']['communication_guide']['objective']
    exported = client.get(f'/api/sessions/{sid}/export').json()['content']
    assert current['draft']['body'] in exported
    assert client.patch(f'/api/sessions/{sid}/letter', json=payload(old)).status_code == 409


def test_seed_save_and_reload_do_not_change_advice_facts_retention_or_quota(case,monkeypatch):
    client,pipeline,store,sid=case
    original=deepcopy(store.list_turns(sid));before=deepcopy(store.require_session(sid))
    async def forbidden(*a,**kw):raise AssertionError('Letter editing cannot invoke a model')
    monkeypatch.setattr(pipeline.provider,'extract_facts',forbidden)
    monkeypatch.setattr(pipeline.provider,'compose_grounded_answer',forbidden)
    info=letter(client,sid)
    assert info['is_current'] and info['draft']['revision']==0 and not info['saved_drafts']
    assert info['draft']['body']==original[-1].response['plan']['communication_text']==info['source_text']
    request=payload(info,title=' 我的协商草稿 ',body='我确认收到方案。\r\n请核对付款凭证。')
    response=client.patch(f'/api/sessions/{sid}/letter',json=request)
    assert response.status_code==200,response.text
    saved=response.json()
    assert saved['draft']['title']=='我的协商草稿' and saved['draft']['revision']==1
    assert saved['draft']['body']=='我确认收到方案。\n请核对付款凭证。'
    assert saved['source_text']==info['source_text']
    assert saved['saved_drafts'][0]['is_current']
    assert letter(client,sid)['draft']==saved['draft']
    assert client.patch(f'/api/sessions/{sid}/letter',json=request).status_code==409
    assert store.require_session(sid)==before and store.list_turns(sid)==original
    assert 'no-store' in response.headers['cache-control']
    assert 'no-store' in client.get(f'/api/sessions/{sid}/letter').headers['cache-control']


@pytest.mark.parametrize('changes',[
    {'title':''},{'title':' '*5},{'title':'x'*81},{'title':7},{'title':None},
    {'body':''},{'body':' \n\t'},{'body':'x'*12001},{'body':False},{'body':None},
    {'body':'bad\x00text'},{'title':'a\nb'},{'expected_revision':True},
    {'body':'sk-testnotarealcredential123456789'},{'extra':'no'},
])
def test_invalid_letter_input_is_rejected_without_saving(case,changes):
    client,_,_,sid=case
    info=letter(client,sid)
    response=client.patch(f'/api/sessions/{sid}/letter',json=payload(info)|changes)
    assert response.status_code==422,response.text
    assert letter(client,sid)['draft']['revision']==0


def test_historical_letters_are_readonly_after_fact_correction(case):
    client,_,_,sid=case
    info=letter(client,sid);request=payload(info,body='旧案情个人草稿')
    assert client.patch(f'/api/sessions/{sid}/letter',json=request).status_code==200
    facts=client.get(f'/api/sessions/{sid}/facts').json()
    assert client.post(f'/api/sessions/{sid}/facts',json={
        'expected_latest_turn_id':facts['latest_turn_id'],'expected_scenario_id':facts['scenario_id'],
        'updates':{'withheld_amount':300}}).status_code==200
    current=letter(client,sid)
    assert current['active_plan_turn_id'] is None and current['draft'] is None
    assert not current['is_current'] and current['unavailable_reason']
    assert not current['saved_drafts'][0]['is_current']
    historical=letter(client,sid,info['plan_turn_id'])
    assert not historical['is_current'] and '历史' in historical['unavailable_reason']
    assert historical['draft']['body']=='旧案情个人草稿'
    request['expected_latest_turn_id']=current['latest_turn_id'];request['expected_revision']=1
    assert client.patch(f'/api/sessions/{sid}/letter',json=request).status_code==409
    assert letter(client,sid,info['plan_turn_id'])['draft']['revision']==1


def test_other_owner_case_turn_and_deleted_or_expired_cases_are_not_readable(case):
    from datetime import datetime,UTC,timedelta
    client,_,store,sid=case
    info=letter(client,sid)
    other=store.create_session(owner_id=str(uuid4()))
    assert client.get(f'/api/sessions/{other.id}/letter').status_code==404
    assert client.patch(f'/api/sessions/{other.id}/letter',json=payload(info)).status_code==404
    assert client.get(f'/api/sessions/{sid}/letter',params={'plan_turn_id':str(uuid4())}).status_code==404
    assert client.patch(f'/api/sessions/{sid}/letter',json=payload(info)).status_code==200
    with store._connect() as connection:
        connection.execute('UPDATE sessions SET expires_at=? WHERE id=?',((datetime.now(UTC)-timedelta(seconds=1)).isoformat(),sid))
    assert client.get(f'/api/sessions/{sid}/letter').status_code==404
    assert client.get(f'/api/sessions/{sid}/letter',params={'plan_turn_id':info['plan_turn_id']}).status_code==404
    assert client.patch(f'/api/sessions/{sid}/letter',json=payload(info)).status_code==404


def test_delete_cascades_letter_text(case):
    client,_,store,sid=case
    assert client.patch(f'/api/sessions/{sid}/letter',json=payload(letter(client,sid))).status_code==200
    assert client.delete(f'/api/sessions/{sid}').status_code==204
    with store._connect() as c:assert c.execute('SELECT count(*) FROM case_letter_drafts WHERE session_id=?',(sid,)).fetchone()[0]==0


def test_sqlite_letter_saves_compare_revision_atomically(case):
    from app.cases.letters import LetterDraftService
    from app.cases.letter_schemas import LetterSaveRequest
    from app.history.service import SessionHistoryService
    from app.agent.errors import ConsultationConflictError
    from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID as owner
    client,pipeline,store,sid=case
    info=letter(client,sid);service=LetterDraftService(SessionHistoryService(store,pipeline.registry))
    barrier=Barrier(2)
    def write(index):
        barrier.wait(timeout=5)
        try:
            service.save(sid,owner_id=owner,payload=LetterSaveRequest(**payload(info,body=f'草稿{index}')))
            return 'ok'
        except ConsultationConflictError:return 'conflict'
    with ThreadPoolExecutor(max_workers=2) as executor:assert sorted(executor.map(write,[1,2]))==['conflict','ok']
    assert letter(client,sid)['draft']['revision']==1


def test_stale_consultation_anchor_cannot_save_a_letter(case):
    client,_,_,sid=case
    info=letter(client,sid)
    assert client.patch(f'/api/sessions/{sid}/letter',json=payload(info,expected_latest_turn_id=str(uuid4()))).status_code==409
    assert letter(client,sid)['draft']['revision']==0


def test_letter_storage_rechecks_latest_turn_after_snapshot(case,monkeypatch):
    import asyncio
    client,pipeline,store,sid=case
    info=letter(client,sid);original=store.save_letter_draft
    def raced(*args,**kwargs):
        asyncio.run(pipeline.consult(message='我想换一个问题，另外还有一件事',session_id=sid))
        return original(*args,**kwargs)
    monkeypatch.setattr(store,'save_letter_draft',raced)
    assert client.patch(f'/api/sessions/{sid}/letter',json=payload(info)).status_code==409
    with store._connect() as c:assert c.execute('SELECT count(*) FROM case_letter_drafts').fetchone()[0]==0


def test_a_committed_letter_save_is_not_undone_by_followup_read_failure(case,monkeypatch):
    client,_,store,sid=case
    info=letter(client,sid);original=store.save_letter_draft
    def write(*args,**kwargs):
        result=original(*args,**kwargs)
        def unavailable(*args,**kwargs):raise AssertionError('No post-save read is needed')
        monkeypatch.setattr(store,'list_letter_drafts',unavailable)
        monkeypatch.setattr(store,'get_letter_draft',unavailable)
        return result
    monkeypatch.setattr(store,'save_letter_draft',write)
    response=client.patch(f'/api/sessions/{sid}/letter',json=payload(info,body='已保存正文'))
    assert response.status_code==200 and response.json()['draft']['body']=='已保存正文'


def test_schema5_upgrade_preserves_existing_advice_and_progress(case):
    import sqlite3
    from app.db.session import SCHEMA_VERSION
    client,_,store,sid=case
    from tests.test_case_progress_export import actions,save_payload
    assert client.patch(f'/api/sessions/{sid}/actions',json=save_payload(actions(client,sid),notes='原有办理记录')).status_code==200
    before=deepcopy(store.list_turns(sid))
    with sqlite3.connect(store.path) as c:
        c.execute('DROP TABLE case_letter_drafts');c.execute('PRAGMA user_version = 5')
    store.initialize();store.initialize()
    assert store.list_turns(sid)==before
    with sqlite3.connect(store.path) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0]==SCHEMA_VERSION==11
        assert c.execute('SELECT count(*) FROM case_letter_drafts').fetchone()[0]==0
        assert c.execute('SELECT notes FROM case_action_progress').fetchone()[0]=='原有办理记录'


def test_registered_letter_requires_csrf_and_uses_no_consultation_quota(tmp_path):
    from app.deps import get_consultation_pipeline
    from tests.test_auth_api import ORIGIN,_client,_register_and_verify
    from tests.test_pipeline import make_pipeline
    pipeline,store=make_pipeline(tmp_path)
    client,mailer=_client()
    client.app.state.session_store=store;client.app.state.consultation_pipeline=pipeline
    client.app.dependency_overrides[get_consultation_pipeline]=lambda:pipeline
    _register_and_verify(client,mailer)
    client.post('/api/auth/login',headers={'Origin':ORIGIN},json={'email':'user@example.com','password':'password-12345'})
    headers={'Origin':ORIGIN,'X-CSRF-Token':client.get('/api/auth/csrf').json()['csrf_token']}
    client.post('/api/privacy/accept',headers=headers,json={'policy_version':'2026-08-10','context':'consultation'})
    first=client.post('/api/consult',headers=headers,json={'message':'押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。'}).json()
    sid=first['session_id'];request=payload(letter(client,sid));quota=client.get('/api/auth/me').json()['quota']
    assert client.patch(f'/api/sessions/{sid}/letter',headers={'Origin':ORIGIN},json=request).status_code==403
    assert client.patch(f'/api/sessions/{sid}/letter',headers=headers,json=request).status_code==200
    assert client.get('/api/auth/me').json()['quota']==quota
    client.post('/api/auth/logout',headers=headers)
    assert client.get(f'/api/sessions/{sid}/letter').status_code==401


def test_new_plan_seeds_a_fresh_letter_without_losing_readonly_history(case):
    import asyncio
    client,pipeline,_,sid=case
    old=letter(client,sid)
    assert client.patch(f'/api/sessions/{sid}/letter',json=payload(old,body='旧稿只应留在历史')).status_code==200
    assert client.post(f'/api/sessions/{sid}/facts',json={'expected_latest_turn_id':old['latest_turn_id'],
        'expected_scenario_id':'deposit_deduction','updates':{'withheld_amount':300}}).status_code==200
    asyncio.run(pipeline.consult(message='接下来应该怎么和房东沟通？',session_id=sid))
    new=letter(client,sid)
    assert new['is_current'] and new['draft']['revision']==0
    assert new['plan_turn_id']!=old['plan_turn_id'] and '旧稿只应留在历史' not in new['draft']['body']
    assert not new['saved_drafts'][0]['is_current']
    assert letter(client,sid,old['plan_turn_id'])['draft']['body']=='旧稿只应留在历史'


def test_database_rejects_letter_saved_under_a_different_case_turn(case):
    import asyncio,sqlite3
    from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID
    client,pipeline,store,sid=case
    info=letter(client,sid);other=asyncio.run(pipeline.consult(message='房东不退押金'))
    with pytest.raises(sqlite3.IntegrityError):
        store.save_letter_draft(sid,owner_id=LOCAL_DEVELOPMENT_OWNER_ID,plan_turn_id=other.turn_id,
            expected_latest_turn_id=info['latest_turn_id'],expected_revision=0,title='不能串案',body='用户草稿')
    assert letter(client,sid)['draft']['revision']==0
