"""New action persistence uses real PostgreSQL session locks and scoped FKs."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app.agent.errors import ConsultationConflictError, SessionNotFoundError
from app.cases.progress import CaseProgressService
from app.cases.progress_schemas import CaseActionPatch
from app.cases.export import CaseExportService
from tests.integration.test_case_management_postgres import pg_case

pytestmark = pytest.mark.integration


def test_postgres_action_compare_and_swap_keeps_advice_and_expiry(pg_case):
    store, history, owner, other, sid = pg_case
    service = CaseProgressService(history)
    before = store.require_session(sid,owner_id=owner)
    info = service.read(sid,owner_id=owner)
    barrier = Barrier(2)
    def write(index):
        barrier.wait(timeout=5)
        try:
            service.apply(sid,owner_id=owner,payload=CaseActionPatch(
                expected_latest_turn_id=info.latest_turn_id,plan_turn_id=info.plan_turn_id,
                order=1,expected_revision=0,status='done',notes=f'处理记录 {index}'))
            return 'ok'
        except ConsultationConflictError:
            return 'conflict'
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(write,[1,2])) == ['conflict','ok']
    row = service.read(sid,owner_id=owner).actions[0]
    assert row.revision == 1 and row.status == 'done' and row.completed_at
    assert row.notes in CaseExportService(history).read(sid,owner_id=owner).content
    after = store.require_session(sid,owner_id=owner)
    assert after == before
    assert len(store.list_turns(sid,owner_id=owner)) == 1
    with pytest.raises(SessionNotFoundError):
        service.read(sid,owner_id=other)
    with pytest.raises(SessionNotFoundError):
        CaseExportService(history).read(sid,owner_id=other)


def test_postgres_case_deletion_cascades_personal_action_notes(pg_case):
    from sqlalchemy import select,func
    from app.db.tables import case_action_progress
    store, history, owner, _, sid = pg_case
    service = CaseProgressService(history)
    info = service.read(sid,owner_id=owner)
    service.apply(sid,owner_id=owner,payload=CaseActionPatch(
        expected_latest_turn_id=info.latest_turn_id,plan_turn_id=info.plan_turn_id,
        order=1,expected_revision=0,notes='删除案件时一起删除'))
    history.delete_session(sid,owner_id=owner)
    with store.engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(case_action_progress).where(
            case_action_progress.c.session_id==sid)).scalar_one() == 0
    with pytest.raises(SessionNotFoundError):
        service.read(sid,owner_id=owner)


def test_postgres_storage_rechecks_latest_turn_before_writing_an_action(pg_case):
    from app.cases.review import CaseReviewService
    from app.cases.schemas import FactReviewRequest
    store, history, owner, _, sid = pg_case
    service = CaseProgressService(history)
    info = service.read(sid,owner_id=owner)
    CaseReviewService(history).apply(sid,owner_id=owner,payload=FactReviewRequest(
        expected_latest_turn_id=info.latest_turn_id,expected_scenario_id=info.scenario_id,
        updates={'withheld_amount':300}))
    with pytest.raises(ConsultationConflictError):
        store.save_case_action_progress(sid,owner_id=owner,plan_turn_id=info.plan_turn_id,
            order=1,expected_latest_turn_id=info.latest_turn_id,expected_revision=0,status='done')
    assert service.read(sid,owner_id=owner).actions == []
