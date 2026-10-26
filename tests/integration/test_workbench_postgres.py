"""Workbench is persistent, isolated and atomic in actual PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from sqlalchemy import select, func
from app.agent.errors import ConsultationConflictError, SessionNotFoundError
from app.cases.workbench import WorkbenchService
from app.cases.workbench_schemas import VersionSave, WorkbenchSave
from app.db.tables import case_workbench
from tests.integration.test_case_management_postgres import pg_case

pytestmark = pytest.mark.integration


def test_postgres_concurrent_workbench_save_and_version_append(pg_case):
    store, history, owner, other, sid = pg_case
    service = WorkbenchService(history)
    info = service.read(sid, owner)
    barrier = Barrier(2)
    def save(_):
        barrier.wait(timeout=5)
        try:
            service.save(sid, owner, WorkbenchSave(expected_latest_turn_id=info['latest_turn_id'],
                expected_revision=0,evidence=[],reminders=[]))
            return 'ok'
        except ConsultationConflictError:
            return 'conflict'
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, [1,2])) == ['conflict', 'ok']
    saved = service.save(sid, owner, VersionSave(expected_latest_turn_id=info['latest_turn_id'],
        expected_revision=1,title='保留的版本',body='当事人填写的文书'), version=True)
    assert saved['revision'] == 2 and saved['versions'][0]['body'] == '当事人填写的文书'
    with pytest.raises(SessionNotFoundError):
        service.read(sid, other)
    with pytest.raises(SessionNotFoundError):
        service.handoff(sid, other)
    history.delete_session(sid, owner_id=owner)
    with store.engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(case_workbench).where(case_workbench.c.session_id==sid)).scalar_one() == 0


def test_postgres_workbench_rechecks_case_revision_under_lock(pg_case):
    from app.cases.review import CaseReviewService
    from app.cases.schemas import FactReviewRequest
    store, history, owner, _, sid = pg_case
    service = WorkbenchService(history)
    info = service.read(sid, owner)
    CaseReviewService(history).apply(sid, owner_id=owner, payload=FactReviewRequest(
        expected_latest_turn_id=info['latest_turn_id'], expected_scenario_id='deposit_deduction', updates={'withheld_amount':300}))
    with pytest.raises(ConsultationConflictError):
        store.save_case_workbench(sid, owner_id=owner, payload=WorkbenchSave(expected_latest_turn_id=info['latest_turn_id'],
            expected_revision=0,evidence=[],reminders=[]))
    assert service.read(sid, owner)['revision'] == 0


def test_postgres_overview_projection_owner_archive_and_expiry(pg_case):
    from datetime import date, timedelta
    from uuid import uuid4
    from sqlalchemy import update
    from app.cases.overview import CaseOverviewService
    from app.db.tables import consultation_sessions
    store, history, owner, other, sid = pg_case
    service = WorkbenchService(history)
    info = service.read(sid, owner)
    service.save(sid, owner, WorkbenchSave(expected_latest_turn_id=info['latest_turn_id'], expected_revision=0,
        reminders=[dict(id=str(uuid4()), title='回访', date='2026-10-25', done=False)], evidence=[]))
    overview = CaseOverviewService(history)
    assert overview.read(owner, today=date(2026, 10, 26))['summary']['overdue'] == 1
    assert overview.read(other, today=date(2026, 10, 26))['items'] == []
    assert store.list_workbench_overview(owner_id=other) == []
    projected = store.list_workbench_overview(owner_id=owner)
    assert len(projected) == 1 and set(projected[0]) == {'session_id', 'evidence', 'reminders'}
    store.update_case_metadata(sid, owner_id=owner, expected_revision=0, changes={'archived':True})
    assert overview.read(owner, today=date(2026, 10, 26))['total'] == 0
    assert overview.read(owner, today=date(2026, 10, 26), scope='archived')['total'] == 1
    with store.engine.begin() as c:
        c.execute(update(consultation_sessions).where(consultation_sessions.c.id==sid).values(deleted_at=store._utc(None)))
    assert store.list_workbench_overview(owner_id=owner) == []
    with store.engine.begin() as c:
        c.execute(update(consultation_sessions).where(consultation_sessions.c.id==sid).values(deleted_at=None))
        c.execute(update(consultation_sessions).where(consultation_sessions.c.id==sid).values(expires_at=store._utc(None)-timedelta(seconds=1)))
    assert store.list_workbench_overview(owner_id=owner) == []
    assert overview.read(owner, today=date(2026, 10, 26), scope='all')['total'] == 0
