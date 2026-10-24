"""Real PostgreSQL draft isolation, row locks, CAS and deletion cascade."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from app.agent.errors import ConsultationConflictError,SessionNotFoundError
from app.cases.letters import LetterDraftService
from app.cases.letter_schemas import LetterSaveRequest
from app.cases.review import CaseReviewService
from app.cases.schemas import FactReviewRequest
from tests.integration.test_case_management_postgres import pg_case

pytestmark=pytest.mark.integration


def test_postgres_letter_compare_and_swap_owner_and_history(pg_case):
    store,history,owner,other,sid=pg_case
    service=LetterDraftService(history);info=service.read(sid,owner_id=owner)
    before=store.require_session(sid,owner_id=owner);turns=store.list_turns(sid,owner_id=owner)
    barrier=Barrier(2)
    def save(index):
        barrier.wait(timeout=5)
        try:
            service.save(sid,owner_id=owner,payload=LetterSaveRequest(
                expected_latest_turn_id=info.latest_turn_id,plan_turn_id=info.plan_turn_id,
                expected_revision=0,title='用户文书',body=f'办理正文{index}'))
            return 'ok'
        except ConsultationConflictError:return 'conflict'
    with ThreadPoolExecutor(max_workers=2) as executor:assert sorted(executor.map(save,[1,2]))==['conflict','ok']
    assert service.read(sid,owner_id=owner).draft.revision==1
    assert store.require_session(sid,owner_id=owner)==before and store.list_turns(sid,owner_id=owner)==turns
    with pytest.raises(SessionNotFoundError):service.read(sid,owner_id=other)
    CaseReviewService(history).apply(sid,owner_id=owner,payload=FactReviewRequest(
        expected_latest_turn_id=info.latest_turn_id,expected_scenario_id='deposit_deduction',updates={'withheld_amount':300}))
    historical=service.read(sid,owner_id=owner,plan_turn_id=info.plan_turn_id)
    assert not historical.is_current and historical.draft.revision==1
    with pytest.raises(ConsultationConflictError):
        store.save_letter_draft(sid,owner_id=owner,plan_turn_id=info.plan_turn_id,
            expected_latest_turn_id=info.latest_turn_id,expected_revision=1,title='过时',body='过时正文')


def test_postgres_letter_delete_cascades_saved_text(pg_case):
    from sqlalchemy import select,func
    from app.db.tables import case_letter_drafts
    store,history,owner,_,sid=pg_case
    service=LetterDraftService(history);info=service.read(sid,owner_id=owner)
    service.save(sid,owner_id=owner,payload=LetterSaveRequest(
        expected_latest_turn_id=info.latest_turn_id,plan_turn_id=info.plan_turn_id,expected_revision=0,title='用户文书',body='私人正文'))
    history.delete_session(sid,owner_id=owner)
    with store.engine.connect() as c:
        assert c.execute(select(func.count()).select_from(case_letter_drafts).where(case_letter_drafts.c.session_id==sid)).scalar_one()==0
    with pytest.raises(SessionNotFoundError):service.read(sid,owner_id=owner)
