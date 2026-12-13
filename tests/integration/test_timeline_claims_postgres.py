"""New JSON fields retain CAS and ownership on actual PostgreSQL."""
from uuid import uuid4
import pytest
from fastapi import HTTPException
from app.agent.errors import ConsultationConflictError, SessionNotFoundError
from app.cases.workbench import WorkbenchService
from app.cases.workbench_schemas import WorkbenchSave, VersionSave
from tests.integration.test_case_management_postgres import pg_case
from tests.test_case_timeline_claims import items

pytestmark = pytest.mark.integration


def test_postgres_notes_survive_legacy_and_version_writes_and_delete_is_atomic(pg_case):
    store, history, owner, other, sid = pg_case
    service = WorkbenchService(history)
    initial = service.read(sid, owner)
    e, event, claim = items()
    args = dict(expected_latest_turn_id=initial['latest_turn_id'], expected_revision=0,
                evidence=[e], reminders=[], timeline=[event], claims=[claim])
    state = service.save(sid, owner, WorkbenchSave(**args))
    assert state['timeline'] == [event] and state['claims'] == [claim]
    with pytest.raises(SessionNotFoundError): service.read(sid, other)
    with pytest.raises(ConsultationConflictError): service.save(sid, owner, WorkbenchSave(**args))
    state = service.save(sid, owner, WorkbenchSave(expected_latest_turn_id=initial['latest_turn_id'],
        expected_revision=1, evidence=[e], reminders=[]))
    state = service.save(sid, owner, VersionSave(expected_latest_turn_id=initial['latest_turn_id'],
        expected_revision=2, title='用户稿', body='保持个人笔记'), version=True)
    assert state['timeline'] == [event] and state['claims'] == [claim]
    with pytest.raises(HTTPException) as error:
        service.save(sid, owner, WorkbenchSave(expected_latest_turn_id=initial['latest_turn_id'],
            expected_revision=3, evidence=[], reminders=[]))
    assert error.value.status_code == 422
    assert service.read(sid, owner)['revision'] == 3
