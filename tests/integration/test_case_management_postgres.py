"""Real PostgreSQL checks, exclusively on TEST_POSTGRES_URL."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4
import os

import pytest

from app.agent.errors import ConsultationConflictError, SessionNotFoundError
from app.cases.review import CaseReviewService
from app.cases.schemas import FactReviewRequest
from app.history.service import SessionHistoryService
from tests.test_case_management import MESSAGE
from tests.test_pipeline import make_pipeline

pytestmark = pytest.mark.integration


@pytest.fixture
def pg_case(tmp_path):
    url = os.getenv("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("TEST_POSTGRES_URL is not configured")
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, delete
    from app.db.postgres import PostgresApplicationStore
    from app.db.tables import users
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "head")
    engine = create_engine(url)
    owner, other = str(uuid4()), str(uuid4())
    try:
        with engine.begin() as connection:
            connection.execute(users.insert(), [{"id":owner}, {"id":other}])
        store = PostgresApplicationStore(engine)
        pipeline, _ = make_pipeline(tmp_path)
        pipeline.store = store
        result = asyncio.run(pipeline.consult(message=MESSAGE, owner_id=owner))
        yield store, SessionHistoryService(store, pipeline.registry), owner, other, result.session_id
    finally:
        with engine.begin() as connection:
            connection.execute(delete(users).where(users.c.id.in_([owner, other])))
        engine.dispose()


def test_postgres_metadata_compare_and_swap_and_owner_scope(pg_case):
    store, history, owner, other, sid = pg_case
    before = store.require_session(sid, owner_id=owner)
    barrier = Barrier(2)
    def patch(index):
        barrier.wait(timeout=5)
        try:
            store.update_case_metadata(sid, owner_id=owner, expected_revision=0, changes={"title":f"案件{index}", "pinned":True})
            return "ok"
        except ConsultationConflictError:
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(patch, [1,2])) == ["conflict", "ok"]
    after = store.require_session(sid, owner_id=owner)
    assert after.expires_at == before.expires_at and after.facts == before.facts
    assert history.list_sessions(owner_id=owner)[0].pinned
    with pytest.raises(SessionNotFoundError):
        store.update_case_metadata(sid, owner_id=other, expected_revision=1, changes={"archived":True})


def test_postgres_local_review_changes_facts_without_rewriting_old_turn(pg_case):
    store, history, owner, other, sid = pg_case
    service = CaseReviewService(history)
    before = store.list_turns(sid, owner_id=owner)
    info = service.read(sid, owner_id=owner)
    payload = FactReviewRequest(expected_latest_turn_id=info["latest_turn_id"], expected_scenario_id=info["scenario_id"], updates={"withheld_amount":300})
    service.apply(sid, owner_id=owner, payload=payload)
    assert store.require_session(sid, owner_id=owner).facts["withheld_amount"] == 300
    assert store.list_turns(sid, owner_id=owner)[0].response == before[0].response
    assert history.get_session(sid, owner_id=owner).turns[-1].response.usage.provider == "local"
    with pytest.raises(ConsultationConflictError):
        service.apply(sid, owner_id=owner, payload=payload)
    with pytest.raises(SessionNotFoundError):
        service.read(sid, owner_id=other)
