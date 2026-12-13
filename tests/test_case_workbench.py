"""Case workbench persists user work without changing consultation facts."""
from copy import deepcopy
from uuid import uuid4

import pytest
from tests.test_case_management import case


def saved_packet(case, message, **updates):
    from app.agent.models import CoverageResult
    _, pipeline, store, sid = case
    turns = store.list_turns(sid)
    args = dict(message=message, turns=turns, facts=store.require_session(sid).facts,
                coverage=CoverageResult.model_validate(turns[-1].response['coverage']),
                actions=['保留完整沟通记录'], evidence=['保存原始材料'], limitations=[])
    return pipeline._build_grounding_packet(**(args | updates))


def save_version(case, title='取回物品沟通稿', body='请回复取回时间和地点。'):
    client, _, _, sid = case
    info = read(client, sid)
    result = client.post(f'/api/sessions/{sid}/workbench/versions', json=dict(
        expected_latest_turn_id=info['latest_turn_id'], expected_revision=info['revision'],
        title=title, body=body))
    assert result.status_code == 200, result.text
    return result.json()['versions'][-1]


def test_message_version_metadata_roundtrips_without_wrapping_body_or_changing_facts(case):
    client, _, store, sid = case
    before = deepcopy(store.require_session(sid).facts)
    info = read(client, sid)
    body = '请发完整报告。请告知发送时间。'
    metadata = dict(output_format='communication', notice='来源尚待核实。', missing_fields=['发送时间'])
    result = client.post(f'/api/sessions/{sid}/workbench/versions', json=dict(
        expected_latest_turn_id=info['latest_turn_id'], expected_revision=info['revision'],
        title='沟通消息', body=body, metadata=metadata))
    assert result.status_code == 200, result.text
    version = read(client, sid)['versions'][-1]
    assert version['body'] == body
    assert version['metadata'] == metadata
    assert store.require_session(sid).facts == before
    old = save_version(case, title='沟通消息', body='【起草方式】只是原文，不是类型。')
    assert old.get('metadata') is None
    assert read(client, sid)['versions'][0] == version


def test_saved_message_context_keeps_usage_conditions_separate_from_body_and_facts(case):
    client, _, store, sid = case
    before = deepcopy(store.require_session(sid).facts)
    info = read(client, sid)
    body = '请发完整报告。请告知发送时间。'
    metadata = dict(output_format='communication', notice='仅为草稿，未经过法律专业人员复核。',
                    missing_fields=['核对报告来源', '发送时间'])
    result = client.post(f'/api/sessions/{sid}/workbench/versions', json=dict(
        expected_latest_turn_id=info['latest_turn_id'], expected_revision=info['revision'],
        title='沟通消息', body=body, metadata=metadata))
    assert result.status_code == 200, result.text
    source = saved_packet(case, '根据已保存的沟通消息继续修改')
    draft = source.model_dump(mode='json')['saved_drafts'][0]
    assert draft['body'] == body
    assert draft['output_format'] == 'communication'
    assert draft['notice'] == '仅为草稿，未经过法律专业人员复核。'
    assert draft['missing_fields'] == ['核对报告来源', '发送时间']
    assert source.confirmed_facts == before == store.require_session(sid).facts


def test_handoff_keeps_message_usage_conditions_without_mutating_saved_body(case):
    client, _, _, sid = case
    info = read(client, sid)
    body = '请发完整报告。请告知发送时间。'
    result = client.post(f'/api/sessions/{sid}/workbench/versions', json=dict(
        expected_latest_turn_id=info['latest_turn_id'], expected_revision=info['revision'],
        title='沟通消息', body=body, metadata=dict(output_format='communication',
            notice='未经过法律专业人员复核。报告联系人13812345678。', missing_fields=['核对报告来源'])))
    assert result.status_code == 200, result.text
    output = client.get(f'/api/sessions/{sid}/handoff').json()['content']
    assert body in output
    assert '未经过法律专业人员复核' in output
    assert '核对报告来源' in output
    assert '仅为来源与使用条件，不是已确认事实或专业审查结论' in output
    assert '13812345678' not in output
    assert '[手机号已隐藏]' in output
    assert read(client, sid)['versions'][-1]['body'] == body


@pytest.mark.parametrize('metadata', [
    {'output_format': 'approved'}, {'notice': 123}, {'missing_fields': [123]},
    {'missing_fields': ['待补'] * 51}, {'notice': '长' * 8001}, {'professional_approved': True},
])
def test_version_metadata_rejects_invalid_or_unbounded_usage_conditions(metadata):
    from app.cases.workbench_schemas import VersionSave
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        VersionSave(expected_latest_turn_id=uuid4(), expected_revision=0,
                    title='草稿', body='正文', metadata=metadata)


def test_explicit_saved_draft_reference_reads_owned_case_without_changing_facts(case):
    _, _, store, sid = case
    version = save_version(case)
    before = deepcopy(store.require_session(sid).facts)
    source = saved_packet(case, '根据工作台已保存的沟通稿继续修改')
    assert len(source.saved_drafts) == 1
    assert str(source.saved_drafts[0].version_id) == version['id']
    assert source.saved_drafts[0].body == version['body']
    assert source.confirmed_facts == before == store.require_session(sid).facts


def test_saved_context_is_bounded_and_not_added_to_unrelated_or_emergency_answers(case):
    from app.agent.models import CoverageResult
    for index in range(4):
        save_version(case, title=f'沟通稿{index}', body='长稿内容' * 600)
    source = saved_packet(case, '把已保存的稿件改短一点')
    assert len(source.saved_drafts) == 3
    assert [x.title for x in source.saved_drafts] == ['沟通稿3', '沟通稿2', '沟通稿1']
    assert all(len(x.body) <= 1500 and x.truncated for x in source.saved_drafts)
    assert saved_packet(case, '现在需要什么材料').saved_drafts == []
    emergency = CoverageResult(mode='emergency_guidance', topic_id='personal_injury',
                               topic_label='人身安全', notice='先确保安全', risk_flags=['immediate_danger'])
    assert saved_packet(case, '工作台已保存的稿件', coverage=emergency).saved_drafts == []


def test_saved_draft_from_another_case_or_previous_topic_is_not_included(case):
    _, pipeline, store, sid = case
    save_version(case)
    other = store.create_session(owner_id=store.require_session(sid).owner_id)
    turns = store.list_turns(sid)
    # Even the same owner must be scoped by session, not just account.
    different_case = turns[-1].model_copy(update={'session_id': other.id})
    assert saved_packet(case, '根据已保存的稿件修改', turns=[different_case]).saved_drafts == []
    different_owner = turns[-1].model_copy(update={'owner_id': str(uuid4())})
    assert saved_packet(case, '根据已保存的稿件修改', turns=[different_owner]).saved_drafts == []
    different_topic = turns[-1].model_copy(update={'response': {
        **turns[-1].response, 'coverage': {'mode': 'unverified_guidance',
            'topic_id': 'service_contract', 'topic_label': '服务纠纷', 'notice': '一般指导'}}})
    assert saved_packet(case, '根据已保存的稿件修改', turns=[different_topic]).saved_drafts == []


def test_unknown_saved_case_reference_survives_library_query_history_isolation(case, tmp_path, monkeypatch):
    from app.agent.models import CoverageResult
    _, pipeline, store, sid = case
    save_version(case)
    pipeline.settings = pipeline.settings.model_copy(update={'law_library_db_path': tmp_path / 'library.db'})
    monkeypatch.setattr('app.retrieval.consultation.retrieve_expanded_statutes', lambda *a, **kw: [])
    coverage = CoverageResult(mode='unverified_guidance', topic_id='unknown',
                              topic_label='待确认纠纷', notice='一般指导')
    turn = store.list_turns(sid)[-1]
    turn = turn.model_copy(update={'response': {**turn.response, 'coverage': coverage.model_dump()}})
    source = saved_packet(case, '根据已保存的稿件改短一点', coverage=coverage, turns=[turn])
    assert len(source.saved_drafts) == 1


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
