"""Table export reads real PostgreSQL without writing its snapshot."""
from io import BytesIO
from zipfile import ZipFile
import pytest
from app.agent.errors import ConsultationConflictError, SessionNotFoundError
from app.cases.workbench import WorkbenchService
from app.cases.workbench_schemas import WorkbenchSave
from tests.integration.test_case_management_postgres import pg_case
from tests.test_case_timeline_claims import items

pytestmark = pytest.mark.integration


def test_pg_archive_is_scoped_revision_checked_and_read_only(pg_case):
    store, history, owner, other, sid = pg_case
    service = WorkbenchService(history)
    initial = service.read(sid, owner)
    e, event, claim = items()
    e['notes'] = '电话13800138000'
    state = service.save(sid, owner, WorkbenchSave(expected_latest_turn_id=initial['latest_turn_id'],
        expected_revision=0, evidence=[e], reminders=[], timeline=[event], claims=[claim]))
    args = dict(expected_latest_turn_id=state['latest_turn_id'], expected_revision=state['revision'])
    data = service.table_archive(sid, owner, **args)
    with ZipFile(BytesIO(data)) as z:
        assert z.testzip() is None
        assert '13800138000' not in z.read('证据台账.csv').decode('utf-8-sig')
        assert '第2页第3段' in z.read('主张证据关联.csv').decode('utf-8-sig')
    assert service.read(sid, owner)['revision'] == state['revision']
    assert service.read(sid, owner)['evidence'] == [e]
    with pytest.raises(SessionNotFoundError): service.table_archive(sid, other, **args)
    with pytest.raises(ConsultationConflictError): service.table_archive(sid, owner, **(args | {'expected_revision': 0}))
