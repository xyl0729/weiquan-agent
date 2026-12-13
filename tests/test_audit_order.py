"""Audit ordering must not depend on randomly generated UUIDs."""
from datetime import timedelta
from uuid import UUID, uuid4

from tests.test_db import NOW, make_store


def test_equal_timestamp_audits_preserve_insertion_order_after_reopen(tmp_path):
    path = tmp_path / 'app.db'
    store = make_store(path)
    session = store.create_session()
    audit_id = str(uuid4())
    stages = ['request_validation', 'session', 'response']
    for stage, identifier in zip(stages, [3, 2, 1]):
        store.add_audit_record(session.id, stage=stage, status='ok',
                               audit_id=audit_id, record_id=str(UUID(int=identifier)), now=NOW)
    store = make_store(path)
    assert [row.stage for row in store.list_audit_records(audit_id=audit_id)] == stages
    assert [row.stage for row in store.list_audit_records(session_id=session.id)] == stages
    assert store.list_audit_records(audit_id=audit_id, owner_id=str(uuid4())) == []


def test_audit_timestamp_remains_primary_and_groups_stay_isolated(tmp_path):
    store = make_store(tmp_path / 'app.db')
    session = store.create_session()
    audit_id = str(uuid4())
    other_id = str(uuid4())
    for stage, group, when in [('response', audit_id, NOW + timedelta(seconds=1)),
                               ('unrelated', other_id, NOW), ('session', audit_id, NOW)]:
        store.add_audit_record(session.id, stage=stage, status='ok', audit_id=group, now=when)
    assert [row.stage for row in store.list_audit_records(audit_id=audit_id)] == ['session', 'response']
