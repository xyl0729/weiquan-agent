"""Model-free action records and owner-scoped, current-case summary exports."""
from copy import deepcopy
from uuid import uuid4

import pytest

from tests.test_case_management import case


def actions(client, sid):
    response = client.get(f'/api/sessions/{sid}/actions')
    assert response.status_code == 200, response.text
    return response.json()


def test_source_application_conditions_survive_public_saved_and_exported_answer(case):
    from app.cases.export import literal
    from app.providers.content_review import build_review_packet
    from app.agent.grounding import build_local_answer
    client, pipeline, store, _ = case
    response = client.post('/api/consult', json={'message':'押金2000元，房东扣300元，说是正常损耗，合同没有约定可以扣款。请分析。'})
    assert response.status_code == 200, response.text
    result = response.json()
    citation = next(c for c in result['citations'] if c['ref']=='住房租赁条例.第十条')
    assert citation['basis_scope'] == 'general'
    assert '城镇国有土地' in citation['applicability_notice']
    assert citation['applicability_notice'] in result['plan']['rendered_text']
    saved = store.list_turns(result['session_id'])[-1].response
    assert saved['citations'] == result['citations']
    exported = client.get(f"/api/sessions/{result['session_id']}/export").json()['content']
    assert literal(citation['applicability_notice']) in exported
    packet = pipeline.provider.composition_packet_calls[-1]
    source = next(c for c in packet.verified_statutes if c.statute_id==citation['ref'])
    assert source.applicability_notice == citation['applicability_notice']
    review = build_review_packet('consultation', packet, build_local_answer(packet))
    assert any(s.role=='limitation' and s.text==source.applicability_notice for s in review.sources)


def test_general_guidance_export_keeps_actual_body_message_and_conditions(case):
    client, _, store, _ = case
    response = client.post('/api/consult', json={'message':'保洁服务有划痕争议，先要求提供作业记录。'})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['guidance'] and not data['plan']
    before = deepcopy(store.list_turns(data['session_id']))
    exported = client.get(f"/api/sessions/{data['session_id']}/export").json()['content']
    from app.cases.export import literal
    assert literal(data['guidance']['direct_answer']) in exported
    assert literal(data['guidance']['communication_guide']['message']) in exported
    for condition in data['limitations']:
        assert literal(condition) in exported
    assert '法律专业人员复核' in exported
    assert store.list_turns(data['session_id']) == before


def save_payload(info, **updates):
    row = info['actions'][0]
    return dict(expected_latest_turn_id=info['latest_turn_id'],
                plan_turn_id=info['plan_turn_id'], order=row['order'],
                expected_revision=row['revision'], **updates)


def test_action_records_are_local_and_do_not_rewrite_or_extend_case(case, monkeypatch):
    client, pipeline, store, sid = case
    before = deepcopy(store.require_session(sid))
    old_turns = deepcopy(store.list_turns(sid))
    info = actions(client, sid)
    assert info['plan_turn_id'] == old_turns[-1].id
    assert info['actions'][0]['status'] == 'pending'
    assert info['actions'][0]['revision'] == 0
    assert info['actions'][0]['text'] == old_turns[-1].response['plan']['actions'][0]
    async def forbidden(*args, **kwargs):
        raise AssertionError('Action tracking/export must not call a model')
    monkeypatch.setattr(pipeline.provider, 'extract_facts', forbidden)
    monkeypatch.setattr(pipeline.provider, 'compose_grounded_answer', forbidden)
    payload = save_payload(info, status='done', notes='已保存合同原件，并备份聊天记录。')
    response = client.patch(f'/api/sessions/{sid}/actions', json=payload)
    assert response.status_code == 200, response.text
    row = response.json()['actions'][0]
    assert row['status'] == 'done' and row['revision'] == 1
    assert row['notes'] == payload['notes'] and row['completed_at']
    current = store.require_session(sid)
    assert current.facts == before.facts and current.case_metadata == before.case_metadata
    assert current.updated_at == before.updated_at and current.expires_at == before.expires_at
    assert store.list_turns(sid) == old_turns
    exported = client.get(f'/api/sessions/{sid}/export')
    assert exported.status_code == 200
    assert row['notes'] in exported.json()['content']
    assert 'Cache-Control' in exported.headers and 'no-store' in exported.headers['Cache-Control']


def test_revision_conflict_and_note_update_preserve_completion(case):
    client, _, _, sid = case
    info = actions(client, sid)
    first = save_payload(info, status='done', notes='第一份记录')
    saved = client.patch(f'/api/sessions/{sid}/actions', json=first).json()
    assert client.patch(f'/api/sessions/{sid}/actions', json=first).status_code == 409
    updated = client.patch(f'/api/sessions/{sid}/actions', json=save_payload(saved, notes='补充办理结果')).json()
    assert updated['actions'][0]['completed_at'] == saved['actions'][0]['completed_at']
    assert updated['actions'][0]['revision'] == 2
    reopened = client.patch(f'/api/sessions/{sid}/actions', json=save_payload(updated, status='pending')).json()
    assert reopened['actions'][0]['completed_at'] is None
    assert reopened['actions'][0]['notes'] == '补充办理结果'
    # History organization has a separate revision and never erases action records.
    assert client.patch(f'/api/sessions/{sid}', json={'expected_revision':0,'title':'重新命名'}).status_code == 200
    assert actions(client,sid)['actions'][0]['notes'] == '补充办理结果'


@pytest.mark.parametrize('change', [
    {'status':'invented'}, {'status':True}, {'notes':17}, {'notes':None},
    {'notes':'x'*1001}, {'notes':'bad\x00text'}, {'order':0}, {'order':True},
    {'order':99}, {'expected_revision':True}, {'unknown':'value'},
    {'notes':'sk-testnotarealsecretcredential123456789'},
])
def test_action_write_rejects_invalid_or_unlisted_values(case, change):
    client, _, _, sid = case
    info = actions(client,sid)
    payload = save_payload(info,status='done') | change
    response = client.patch(f'/api/sessions/{sid}/actions', json=payload)
    assert response.status_code in (400,422), response.text
    assert actions(client,sid)['actions'][0]['revision'] == 0


def test_action_write_requires_a_change_and_current_anchor(case):
    client, _, _, sid = case
    info = actions(client,sid)
    assert client.patch(f'/api/sessions/{sid}/actions',json=save_payload(info)).status_code == 422
    payload = save_payload(info,status='done') | {'expected_latest_turn_id':str(uuid4())}
    assert client.patch(f'/api/sessions/{sid}/actions',json=payload).status_code == 409
    payload = save_payload(info,status='done') | {'plan_turn_id':str(uuid4())}
    assert client.patch(f'/api/sessions/{sid}/actions',json=payload).status_code == 409


def test_progress_and_export_never_reveal_other_owners_or_deleted_case(case):
    client, _, store, sid = case
    other = store.create_session(owner_id=str(uuid4()))
    for suffix in ['actions','export']:
        assert client.get(f'/api/sessions/{other.id}/{suffix}').status_code == 404
    payload = save_payload(actions(client,sid),status='done')
    assert client.patch(f'/api/sessions/{other.id}/actions',json=payload).status_code == 404
    assert client.patch(f'/api/sessions/{sid}/actions',json=payload).status_code == 200
    assert client.delete(f'/api/sessions/{sid}').status_code == 204
    for suffix in ['actions','export']:
        assert client.get(f'/api/sessions/{sid}/{suffix}').status_code == 404
    with store._connect() as connection:
        assert connection.execute('SELECT count(*) FROM case_action_progress WHERE session_id=?',(sid,)).fetchone()[0] == 0


def test_fact_review_blocks_old_actions_and_export_until_plan_is_rebuilt(case):
    client, _, store, sid = case
    info = actions(client,sid)
    assert client.patch(f'/api/sessions/{sid}/actions',json=save_payload(info,status='done',notes='旧方案的办理记录')).status_code == 200
    old_verdict = store.list_turns(sid)[-1].response['verdict']['label']
    facts = client.get(f'/api/sessions/{sid}/facts').json()
    response = client.post(f'/api/sessions/{sid}/facts',json={
        'expected_latest_turn_id':facts['latest_turn_id'], 'expected_scenario_id':facts['scenario_id'],
        'updates':{'withheld_amount':300},
    })
    assert response.status_code == 200
    pending = actions(client,sid)
    assert pending['plan_turn_id'] is None and pending['actions'] == [] and pending['unavailable_reason']
    text = client.get(f'/api/sessions/{sid}/export').json()['content']
    assert '300' in text and '已确认' in text and '尚未' in text
    assert old_verdict not in text and '旧方案的办理记录' not in text
    assert client.patch(f'/api/sessions/{sid}/actions',json=save_payload(info,status='done')).status_code == 409


def test_summary_export_is_read_only_scoped_and_escapes_user_text(case):
    client, _, store, sid = case
    before = deepcopy(store.require_session(sid))
    response = client.get(f'/api/sessions/{sid}/export')
    assert response.status_code == 200
    data = response.json()
    assert data['session_id'] == sid and data['filename'] == f'weiquan-case-{sid}.md'
    assert data['media_type'] == 'text/markdown' and data['plan_turn_id']
    assert '法律依据' in data['content'] and 'flk.npc.gov.cn' in data['content']
    assert '未发送' in data['content'] and '原件' in data['content']
    assert store.require_session(sid) == before
    info = actions(client,sid)
    note = '<script>alert(1)</script> ![跟踪图片](https://example.invalid/pixel)'
    saved = client.patch(f'/api/sessions/{sid}/actions',json=save_payload(info,notes=note))
    assert saved.status_code == 200
    text = client.get(f'/api/sessions/{sid}/export').json()['content']
    assert '<script>' not in text and '![跟踪图片](' not in text
    assert 'csrf' not in text.lower() and 'api_key' not in text.lower()


def test_sqlite_competing_action_edits_have_exactly_one_winner(case):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app.cases.progress import CaseProgressService
    from app.cases.progress_schemas import CaseActionPatch
    from app.history.service import SessionHistoryService
    from app.agent.errors import ConsultationConflictError
    from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID
    client, pipeline, store, sid = case
    info = actions(client,sid)
    service = CaseProgressService(SessionHistoryService(store,pipeline.registry))
    barrier = Barrier(2)
    def update(index):
        barrier.wait(timeout=5)
        try:
            service.apply(sid,owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
                payload=CaseActionPatch(**save_payload(info,status='done',notes=f'writer {index}')))
            return 'ok'
        except ConsultationConflictError:
            return 'conflict'
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(update,[1,2])) == ['conflict','ok']
    assert actions(client,sid)['actions'][0]['revision'] == 1


def test_consultation_committed_during_action_save_is_rechecked_atomically(case,monkeypatch):
    import asyncio
    client, pipeline, store, sid = case
    info = actions(client,sid)
    original = store.save_case_action_progress
    def raced(*args,**kwargs):
        asyncio.run(pipeline.consult(message='我想换一个问题，另外还有一件事',session_id=sid))
        return original(*args,**kwargs)
    monkeypatch.setattr(store,'save_case_action_progress',raced)
    response = client.patch(f'/api/sessions/{sid}/actions',json=save_payload(info,status='done'))
    assert response.status_code == 409
    assert actions(client,sid)['plan_turn_id'] is None
    with store._connect() as connection:
        assert connection.execute('SELECT count(*) FROM case_action_progress').fetchone()[0] == 0


def test_schema4_upgrade_retains_history_and_adds_progress_storage(case):
    import sqlite3
    from app.db.session import SCHEMA_VERSION
    _, _, store, sid = case
    before = deepcopy(store.list_turns(sid))
    with sqlite3.connect(store.path) as connection:
        connection.execute('DROP TABLE case_action_progress')
        connection.execute('DROP INDEX idx_turns_owner_session_id')
        connection.execute('PRAGMA user_version = 4')
    store.initialize()
    store.initialize()
    assert store.list_turns(sid) == before
    with sqlite3.connect(store.path) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == SCHEMA_VERSION == 11
        assert connection.execute('SELECT count(*) FROM case_action_progress').fetchone()[0] == 0


def test_expired_case_cannot_read_export_or_change_progress(case,monkeypatch):
    from datetime import timedelta
    client, _, store, sid = case
    payload = save_payload(actions(client,sid),status='done')
    after = store.require_session(sid).expires_at + timedelta(seconds=1)
    monkeypatch.setattr(store,'_now',lambda:after)
    for suffix in ['actions','export']:
        assert client.get(f'/api/sessions/{sid}/{suffix}').status_code == 404
    assert client.patch(f'/api/sessions/{sid}/actions',json=payload).status_code == 404


def test_registered_progress_requires_csrf_and_does_not_charge_model_quota(tmp_path):
    from app.deps import get_consultation_pipeline
    from tests.test_auth_api import ORIGIN, _client, _register_and_verify
    from tests.test_pipeline import make_pipeline
    pipeline, store = make_pipeline(tmp_path)
    client, mailer = _client()
    client.app.state.session_store = store
    client.app.state.consultation_pipeline = pipeline
    client.app.dependency_overrides[get_consultation_pipeline] = lambda:pipeline
    _register_and_verify(client,mailer)
    client.post('/api/auth/login',headers={'Origin':ORIGIN},json={'email':'user@example.com','password':'password-12345'})
    headers = {'Origin':ORIGIN,'X-CSRF-Token':client.get('/api/auth/csrf').json()['csrf_token']}
    client.post('/api/privacy/accept',headers=headers,json={'policy_version':'2026-08-10','context':'consultation'})
    first = client.post('/api/consult',headers=headers,json={'message':'押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。'}).json()
    sid = first['session_id']
    info = actions(client,sid)
    quota = client.get('/api/auth/me').json()['quota']
    payload = save_payload(info,status='in_progress',notes='本人正在整理材料')
    assert client.patch(f'/api/sessions/{sid}/actions',headers={'Origin':ORIGIN},json=payload).status_code == 403
    assert client.patch(f'/api/sessions/{sid}/actions',headers=headers,json=payload).status_code == 200
    assert client.get(f'/api/sessions/{sid}/export').status_code == 200
    assert client.get('/api/auth/me').json()['quota'] == quota
    client.post('/api/auth/logout',headers=headers)
    assert client.get(f'/api/sessions/{sid}/actions').status_code == 401
    assert client.get(f'/api/sessions/{sid}/export').status_code == 401


def test_a_new_plan_does_not_inherit_old_completed_steps(case):
    import asyncio
    client, pipeline, store, sid = case
    info = actions(client,sid)
    assert client.patch(f'/api/sessions/{sid}/actions',json=save_payload(info,status='done',notes='旧版办理结果')).status_code == 200
    assert client.post(f'/api/sessions/{sid}/facts',json={
        'expected_latest_turn_id':info['latest_turn_id'],'expected_scenario_id':'deposit_deduction',
        'updates':{'withheld_amount':300},
    }).status_code == 200
    result = asyncio.run(pipeline.consult(message='接下来应该怎么和房东沟通？',session_id=sid))
    assert result.public_payload()['plan']
    current = actions(client,sid)
    assert current['plan_turn_id'] != info['plan_turn_id']
    assert all(row['status']=='pending' and row['revision']==0 and row['notes']=='' for row in current['actions'])
    assert '旧版办理结果' not in client.get(f'/api/sessions/{sid}/export').json()['content']


def test_export_excludes_unsent_material_and_raw_ocr(case):
    from app.attachments.store import AttachmentStore
    from tests.test_history import _confirmed_attachment, _bind_attachments
    client, _, store, sid = case
    attachments = AttachmentStore(store)
    bound = _confirmed_attachment(attachments,name='已绑定的证据.pdf',text='OCR_ONLY_BOUND_MARKER')
    _bind_attachments(attachments,session_id=sid,turn_id=store.list_turns(sid)[-1].id,attachment_ids=[bound.id])
    _confirmed_attachment(attachments,name='尚未发送的私人文件.pdf',text='OCR_ONLY_PENDING_MARKER')
    response = client.get(f'/api/sessions/{sid}/export')
    assert response.status_code == 200,response.text
    text = response.json()['content']
    assert '已绑定的证据.pdf' in text
    assert '尚未发送的私人文件.pdf' not in text
    assert 'OCR_ONLY_BOUND_MARKER' not in text and 'OCR_ONLY_PENDING_MARKER' not in text


def test_database_cannot_attach_an_action_record_to_a_different_case_turn(case):
    import asyncio
    import sqlite3
    from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID
    client, pipeline, store, sid = case
    other = asyncio.run(pipeline.consult(message='房东不退押金'))
    with pytest.raises(sqlite3.IntegrityError):
        store.save_case_action_progress(sid,owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
            plan_turn_id=other.turn_id,order=1,expected_latest_turn_id=store.list_turns(sid)[-1].id,
            expected_revision=0,status='done',notes='不可串案')
    assert actions(client,sid)['actions'][0]['revision'] == 0
