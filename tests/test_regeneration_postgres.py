"""Real SQLite/optional PostgreSQL matrix plus SQLAlchemy PostgreSQL contracts.

The scripted engine records real compiled statements; it does NOT simulate MVCC,
JSONB equality, row locks or driver behaviour. Only the integration cases do that.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4
import json
import os

import pytest
from sqlalchemy import create_engine, delete, insert, select, update
from sqlalchemy.dialects import postgresql

from app.agent.errors import SessionNotFoundError
from app.agent.models import UsageInfo
from app.agent.regeneration import RegenerationConflict, claim_state, stored_response
from app.db.contracts import ConsultationCommitCommand, SessionUpdateCommand, TurnWriteCommand
from app.db.postgres import PostgresApplicationStore
from app.db.session import SessionStore
from app.db.tables import consultation_sessions, consultation_turns, users

NOW = datetime(2026, 9, 29, 8, tzinfo=UTC)
BASE_USAGE = UsageInfo(input_tokens=10, output_tokens=20, total_tokens=30, estimated_cost_usd=0.20)
RETRY_USAGE = dict(input_tokens=3, output_tokens=4, total_tokens=7, estimated_cost_usd=0.05,
                   provider="fake", model="review", request_id="review-request")
SNAPSHOT = {"packet": {"private_evidence": "PRIVATE-SNAPSHOT-MARKER"}, "draft": {}}


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.integration)])
def database(request, tmp_path):
    clock = [NOW]
    owner, other = str(uuid4()), str(uuid4())
    if request.param == "sqlite":
        store = SessionStore(tmp_path / "regeneration.sqlite", now=lambda: clock[0])
        store.initialize()
        yield SimpleNamespace(store=store, clock=clock, owner=owner, other=other, backend="sqlite")
        return
    database_url = os.getenv("TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("TEST_POSTGRES_URL not configured; SQL contracts do not replace integration")
    from alembic import command
    from alembic.config import Config
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    engine = create_engine(database_url)
    store = PostgresApplicationStore(engine, now=lambda: clock[0])
    try:
        with engine.begin() as connection:
            connection.execute(insert(users), [{"id": owner, "created_at": NOW},
                                                {"id": other, "created_at": NOW}])
        yield SimpleNamespace(store=store, clock=clock, owner=owner, other=other, backend="postgres")
    finally:
        with engine.begin() as connection:
            connection.execute(delete(users).where(users.c.id.in_([owner, other])))
        engine.dispose()


def seed(db, *, session=None, previous=None, usage=BASE_USAGE):
    session = session or db.store.create_session(owner_id=db.owner)
    turn = str(uuid4())
    response = {"degraded": True, "reply": {"text": "original"}, "verdict": {"locked": True},
                "usage": usage.model_dump(mode="json")}
    db.store.persist_session_turn(ConsultationCommitCommand(
        owner_id=db.owner, session_id=session.id,
        session=SessionUpdateCommand(None, {"fact": True}, 0, "ready", None),
        turn=TurnWriteCommand(turn, "message", {"fact": True}, (), response,
                              usage=usage, regeneration_snapshot=SNAPSHOT),
        expected_latest_turn_id=previous))
    return session, turn, response


def raw_turn(db, turn):
    if db.backend == "sqlite":
        with db.store._connect() as connection:
            row = dict(connection.execute("SELECT * FROM turns WHERE id=?", (turn,)).fetchone())
        row["response"] = json.loads(row.pop("response_json"))
        return row
    with db.store.engine.connect() as connection:
        return dict(connection.execute(select(consultation_turns).where(
            consultation_turns.c.id == turn)).mappings().one())


def replace_raw_response(db, turn, value):
    if db.backend == "sqlite":
        with db.store.transaction(immediate=True) as connection:
            connection.execute("UPDATE turns SET response_json=? WHERE id=?", (json.dumps(value), turn))
    else:
        with db.store.engine.begin() as connection:
            connection.execute(update(consultation_turns).where(consultation_turns.c.id == turn).values(response=value))


def finish(db, session, turn, token, original, *, replacement=None, usage=None):
    return db.store.finish_regeneration(session.id, turn, owner_id=db.owner, token=token,
        expected=original, replacement=replacement, usage=RETRY_USAGE if usage is None else usage,
        error="provider_timeout" if replacement is None else None)


def rewritten(original):
    result = deepcopy(original)
    result["reply"]["text"] = "rewritten"
    result["degraded"] = False
    result["usage"] = deepcopy(RETRY_USAGE)
    return result


@pytest.mark.parametrize("outcome", ["success", "failure", "stale"])
@pytest.mark.parametrize(("initial_cost", "retry_cost", "expected_cost"), [
    (0.20, 0.05, 0.25), (None, 0.05, 0.05), (0.20, None, 0.20),
    (None, None, None), (None, 0.0, 0.0),
])
def test_usage_and_cost_follow_existing_history_merge_semantics(database, outcome, initial_cost, retry_cost, expected_cost):
    db = database
    session, turn, original = seed(db, usage=BASE_USAGE.model_copy(update={"estimated_cost_usd": initial_cost}))
    before_session = db.store.require_session(session.id, owner_id=db.owner)
    token = str(uuid4())
    db.store.claim_regeneration(session.id, turn, owner_id=db.owner, token=token)
    if outcome == "stale":
        db.clock[0] += timedelta(seconds=1)
        seed(db, session=session, previous=turn)
    replacement = rewritten(original) if outcome != "failure" else None
    usage = RETRY_USAGE | {"estimated_cost_usd": retry_cost}
    if outcome == "stale":
        with pytest.raises(RegenerationConflict):
            finish(db, session, turn, token, original, replacement=replacement, usage=usage)
    else:
        result = finish(db, session, turn, token, original, replacement=replacement, usage=usage)
        assert result == (replacement or original)
        assert db.store.require_session(session.id, owner_id=db.owner) == before_session
    history = db.store.get_session_history(session.id, owner_id=db.owner)
    current = next(item.turn for item in history.turns if item.turn.id == turn)
    assert (current.usage.input_tokens, current.usage.output_tokens, current.usage.total_tokens) == (13, 24, 37)
    if expected_cost is None:
        assert current.usage.estimated_cost_usd is None
    else:
        assert current.usage.estimated_cost_usd == pytest.approx(expected_cost)
    assert current.response == (replacement if outcome == "success" else original)
    assert current.facts == {"fact": True}
    assert current.rule_matches == [] or current.rule_matches == ()
    raw = raw_turn(db, turn)
    attempt = raw["response"]["_regeneration"]["attempts"][-1]
    assert attempt["usage"] == usage
    assert attempt["status"] == ("ok" if outcome == "success" else "degraded")
    assert attempt["error"] == ("regeneration_stale" if outcome == "stale" else (None if outcome == "success" else "provider_timeout"))
    audits = db.store.list_audit_records(session_id=session.id, owner_id=db.owner)
    assert len(audits) == 2
    assert {item.status for item in audits} == {"started", attempt["status"]}
    saved = raw_turn(db, turn)
    with pytest.raises(RegenerationConflict):
        finish(db, session, turn, token, original, replacement=replacement, usage=usage)
    assert raw_turn(db, turn) == saved  # replay cannot double-charge


def test_two_real_connections_claim_once(database):
    db = database
    session, turn, original = seed(db)
    barrier = Barrier(2)
    tokens = [str(uuid4()), str(uuid4())]
    def attempt(token):
        # Independent SessionStore instances/SQLite connections; PostgreSQL pool
        # supplies separate connections to simultaneously executing transactions.
        store = (SessionStore(db.store.path, now=lambda: db.clock[0])
                 if db.backend == "sqlite" else PostgresApplicationStore(db.store.engine, now=lambda: db.clock[0]))
        barrier.wait(timeout=10)
        try:
            store.claim_regeneration(session.id, turn, owner_id=db.owner, token=token)
            return token
        except RegenerationConflict:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = list(pool.map(attempt, tokens))
    assert sum(item is not None for item in winners) == 1
    attempts = raw_turn(db, turn)["response"]["_regeneration"]["attempts"]
    assert len(attempts) == 1 and attempts[0]["claim_id"] in winners
    assert len(db.store.list_audit_records(session_id=session.id, owner_id=db.owner)) == 1
    assert db.store.list_turns(session.id, owner_id=db.owner)[0].response == original


@pytest.mark.parametrize("operation", ["claim", "finish"])
def test_expiration_at_boundary_rejects_without_mutation(database, operation):
    db = database
    session, turn, original = seed(db)
    token = str(uuid4())
    if operation == "finish":
        db.store.claim_regeneration(session.id, turn, owner_id=db.owner, token=token)
    before = raw_turn(db, turn)
    db.clock[0] = session.expires_at
    with pytest.raises(SessionNotFoundError):
        if operation == "claim":
            db.store.claim_regeneration(session.id, turn, owner_id=db.owner, token=token)
        else:
            finish(db, session, turn, token, original)
    assert raw_turn(db, turn) == before


def test_owner_and_token_isolation(database):
    db = database
    session, turn, original = seed(db)
    token = str(uuid4())
    with pytest.raises(SessionNotFoundError):
        db.store.claim_regeneration(session.id, turn, owner_id=db.other, token=token)
    db.store.claim_regeneration(session.id, turn, owner_id=db.owner, token=token)
    before = raw_turn(db, turn)
    with pytest.raises(SessionNotFoundError):
        db.store.finish_regeneration(session.id, turn, owner_id=db.other, token=token,
            expected=original, replacement=rewritten(original), usage=RETRY_USAGE, error=None)
    with pytest.raises(RegenerationConflict):
        finish(db, session, turn, str(uuid4()), original, replacement=rewritten(original))
    assert raw_turn(db, turn) == before
    assert db.store.list_turns(session.id, owner_id=db.other) == []
    assert db.store.get_session_history(session.id, owner_id=db.other) is None
    assert db.store.list_audit_records(session_id=session.id, owner_id=db.other) == []
    assert db.store.delete_session(session.id, owner_id=db.other) is False
    finish(db, session, turn, token, original, replacement=rewritten(original))


def test_other_session_turn_and_nonlatest_cannot_be_claimed(database):
    db = database
    session, turn, original = seed(db)
    other_session, other_turn, _ = seed(db)
    with pytest.raises(SessionNotFoundError):
        db.store.claim_regeneration(other_session.id, turn, owner_id=db.owner, token=str(uuid4()))
    db.clock[0] += timedelta(seconds=1)
    seed(db, session=session, previous=turn)
    with pytest.raises(RegenerationConflict):
        db.store.claim_regeneration(session.id, turn, owner_id=db.owner, token=str(uuid4()))
    assert raw_turn(db, turn)["response"]["_regeneration"]["attempts"] == []


def test_delete_during_generation_rejects_claim_and_finish(database):
    db = database
    session, turn, original = seed(db)
    token = str(uuid4())
    db.store.claim_regeneration(session.id, turn, owner_id=db.owner, token=token)
    assert db.store.delete_session(session.id, owner_id=db.owner)
    with pytest.raises(SessionNotFoundError):
        finish(db, session, turn, token, original, replacement=rewritten(original))
    with pytest.raises(SessionNotFoundError):
        db.store.claim_regeneration(session.id, turn, owner_id=db.owner, token=str(uuid4()))
    assert db.store.get_session_history(session.id, owner_id=db.owner) is None


def test_changed_public_document_is_not_overwritten(database):
    db = database
    session, turn, original = seed(db)
    token = str(uuid4())
    claimed = db.store.claim_regeneration(session.id, turn, owner_id=db.owner, token=token)
    claimed["reply"]["text"] = "concurrent edit"
    replace_raw_response(db, turn, claimed)
    with pytest.raises(RegenerationConflict):
        finish(db, session, turn, token, original, replacement=rewritten(original))
    row = raw_turn(db, turn)
    assert row["response"]["reply"]["text"] == "concurrent edit"
    assert row["response"]["_regeneration"]["attempts"][-1]["error"] == "regeneration_stale"
    assert row["total_tokens"] == 37


def test_private_snapshot_is_detached_from_public_history(database):
    db = database
    session, turn, original = seed(db)
    claimed = db.store.claim_regeneration(session.id, turn, owner_id=db.owner, token=str(uuid4()))
    claimed["_regeneration"]["packet"]["private_evidence"] = "caller mutation"
    assert raw_turn(db, turn)["response"]["_regeneration"]["packet"] == SNAPSHOT["packet"]
    turn_record = db.store.list_turns(session.id, owner_id=db.owner)[0]
    history_record = db.store.get_session_history(session.id, owner_id=db.owner).turns[0].turn
    for record in (turn_record, history_record):
        assert record.response == original
        assert "PRIVATE-SNAPSHOT-MARKER" not in json.dumps(record.response)
        assert "_regeneration" not in record.response


class ScriptedResult:
    def __init__(self, value=None, rowcount=1):
        self.value, self.rowcount = value, rowcount
    def scalar_one_or_none(self):
        return self.value
    def scalar_one(self):
        return self.value
    def mappings(self):
        return self
    def one_or_none(self):
        return self.value


class ScriptedEngine:
    """Validate transaction boundaries; deliberately not a fake SQL database."""
    def __init__(self, results):
        self.results = list(results)
        self.statements = []
        self.events = []
        self.active = False
    @contextmanager
    def begin(self):
        assert not self.active
        self.active = True
        self.events.append("begin")
        try:
            yield self
        except BaseException:
            self.events.append("rollback")
            raise
        else:
            assert not self.results, "expected statements were not executed"
            self.events.append("commit")
        finally:
            self.active = False
    def execute(self, statement):
        assert self.active, "SQL must be inside the transaction"
        self.statements.append(statement.compile(dialect=postgresql.dialect()))
        result = self.results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


def scripted(*, finish_claim=True, latest=None, rowcount=1, audit_error=None):
    session, turn, owner, token = (str(uuid4()) for _ in range(4))
    original = {"degraded": True, "reply": {"text": "original"}, "verdict": {"locked": True}}
    value = stored_response(original, SNAPSHOT)
    if finish_claim:
        value = claim_state(value, token=token, now=NOW.timestamp())
    engine = ScriptedEngine([ScriptedResult(session), ScriptedResult({"response": value}),
        ScriptedResult(latest or turn), ScriptedResult(rowcount=rowcount)])
    if rowcount == 1:
        engine.results.append(audit_error or ScriptedResult())
    db = SimpleNamespace(store=PostgresApplicationStore(engine, now=lambda: NOW), owner=owner)
    return db, SimpleNamespace(id=session), turn, token, original, value, engine


@pytest.mark.parametrize("mode", ["claim", "success", "failure", "stale"])
def test_postgres_sql_locks_scopes_jsonb_cas_and_usage(mode):
    db, session, turn, token, original, value, engine = scripted(
        finish_claim=mode != "claim", latest=str(uuid4()) if mode == "stale" else None)
    if mode == "claim":
        db.store.claim_regeneration(session.id, turn, owner_id=db.owner, token=token)
    elif mode == "stale":
        with pytest.raises(RegenerationConflict):
            finish(db, session, turn, token, original, replacement=rewritten(original))
    else:
        finish(db, session, turn, token, original, replacement=rewritten(original) if mode == "success" else None)
    assert engine.events == ["begin", "commit"]
    lock, read_turn, latest, write, audit = engine.statements
    lock_sql = str(lock)
    for fragment in ("FOR UPDATE", "owner_id =", "expires_at >", "deleted_at IS NULL", "id ="):
        assert fragment in lock_sql
    assert {session.id, db.owner, NOW} <= set(lock.params.values())
    for fragment in ("session_id =", "owner_id =", "id ="):
        assert fragment in str(read_turn)
    assert {session.id, turn, db.owner} <= set(read_turn.params.values())
    assert "created_at DESC, consultation_turns.id DESC" in str(latest)
    assert "LIMIT" in str(latest) and 1 in latest.params.values()
    assert {session.id, db.owner} <= set(latest.params.values())
    where = str(write).split(" WHERE ", 1)[1]
    for fragment in ("id =", "owner_id =", "response =", "::JSONB"):
        assert fragment in where
    assert value in write.params.values()  # exact private + public old document
    assert turn in write.params.values() and db.owner in write.params.values()
    delta = {} if mode == "claim" else RETRY_USAGE
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        assert f"{key}=(consultation_turns.{key} +" in str(write)
        assert write.params[key + "_1"] == delta.get(key, 0)
    if delta.get("estimated_cost_usd") is not None:
        assert "estimated_cost_usd=" in str(write)
        assert "coalesce(consultation_turns.estimated_cost_usd" in str(write).lower()
        assert delta["estimated_cost_usd"] in write.params.values()
    assert str(audit).startswith("INSERT INTO content_audit_records")
    assert audit.params["owner_id"] == db.owner and audit.params["audit_id"] == token
    assert audit.params["turn_id"] == turn and audit.params["session_id"] == session.id
    assert audit.params["status"] == ("started" if mode == "claim" else "ok" if mode == "success" else "degraded")
    if mode == "stale":
        assert audit.params["error_category"] == "regeneration_stale"


@pytest.mark.parametrize("failure", ["cas", "audit"])
def test_postgres_write_or_audit_failure_rolls_back_entire_transaction(failure):
    db, session, turn, token, original, value, engine = scripted(
        rowcount=0 if failure == "cas" else 1,
        audit_error=RuntimeError("audit write failed") if failure == "audit" else None)
    with pytest.raises(RegenerationConflict if failure == "cas" else RuntimeError):
        finish(db, session, turn, token, original)
    assert engine.events == ["begin", "rollback"]
    assert len(engine.statements) == (4 if failure == "cas" else 5)


def test_postgres_inactive_session_stops_before_turn_read():
    engine = ScriptedEngine([ScriptedResult(None)])
    store = PostgresApplicationStore(engine, now=lambda: NOW)
    with pytest.raises(SessionNotFoundError):
        store.claim_regeneration(str(uuid4()), str(uuid4()), owner_id=str(uuid4()), token=str(uuid4()))
    assert engine.events == ["begin", "rollback"]
    assert len(engine.statements) == 1


@pytest.mark.parametrize("operation", ["claim", "finish"])
def test_sqlite_audit_failure_rolls_back_json_usage_and_cost(tmp_path, operation):
    store = SessionStore(tmp_path / "atomic.sqlite", now=lambda: NOW)
    store.initialize()
    db = SimpleNamespace(store=store, owner=str(uuid4()), backend="sqlite")
    session, turn, original = seed(db)
    token = str(uuid4())
    if operation == "finish":
        store.claim_regeneration(session.id, turn, owner_id=db.owner, token=token)
    before = raw_turn(db, turn)
    with store.transaction(immediate=True) as connection:
        connection.execute("""CREATE TRIGGER reject_regeneration_audit
            BEFORE INSERT ON audit_records WHEN NEW.stage = 'regeneration'
            BEGIN SELECT RAISE(ABORT, 'audit rejected'); END""")
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError, match="audit rejected"):
        if operation == "claim":
            store.claim_regeneration(session.id, turn, owner_id=db.owner, token=token)
        else:
            finish(db, session, turn, token, original, replacement=rewritten(original))
    assert raw_turn(db, turn) == before
    assert len(store.list_audit_records(session_id=session.id, owner_id=db.owner)) == (operation == "finish")


@pytest.mark.parametrize("cost", [None, 0.0, 0.05])
def test_postgres_cost_unknown_zero_and_priced_sql_contract(cost):
    db, session, turn, token, original, value, engine = scripted()
    finish(db, session, turn, token, original, usage=RETRY_USAGE | {"estimated_cost_usd": cost})
    write = engine.statements[3]
    if cost is None:
        assert "estimated_cost_usd=consultation_turns.estimated_cost_usd" in str(write)
    else:
        assert "coalesce(consultation_turns.estimated_cost_usd" in str(write).lower()
        assert write.params["coalesce_2"] == cost
    assert engine.events == ["begin", "commit"]


def test_postgres_wrong_token_never_issues_update_or_audit():
    db, session, turn, token, original, value, engine = scripted()
    with pytest.raises(RegenerationConflict):
        finish(db, session, turn, str(uuid4()), original)
    assert engine.events == ["begin", "rollback"]
    assert len(engine.statements) == 3


@pytest.mark.integration
@pytest.mark.parametrize("database", ["postgres"], indirect=True)
def test_postgres_real_jsonb_key_order_and_audit_rollback(database):
    db = database
    from sqlalchemy import event
    session, turn, original = seed(db)
    token = str(uuid4())
    claimed = db.store.claim_regeneration(session.id, turn, owner_id=db.owner, token=token)
    # JSON object order must not create false CAS conflicts.
    replace_raw_response(db, turn, dict(reversed(list(claimed.items()))))
    before = raw_turn(db, turn)
    def reject_audit(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("INSERT INTO content_audit_records"):
            raise RuntimeError("injected audit failure")
    event.listen(db.store.engine, "before_cursor_execute", reject_audit)
    try:
        with pytest.raises(RuntimeError, match="injected audit failure"):
            finish(db, session, turn, token, dict(reversed(list(original.items()))), replacement=rewritten(original))
    finally:
        event.remove(db.store.engine, "before_cursor_execute", reject_audit)
    assert raw_turn(db, turn) == before
    finish(db, session, turn, token, original, replacement=rewritten(original))
    assert raw_turn(db, turn)["total_tokens"] == 37


def test_audit_order_does_not_depend_on_uuid_on_both_backends(database):
    from uuid import UUID
    db = database
    session, turn, original = seed(db)
    audit_id = str(uuid4())
    expected = ['request_validation', 'session', 'response']
    for stage, identifier in zip(expected, [3, 2, 1]):
        db.store.add_audit_record(session.id, owner_id=db.owner, stage=stage, status='ok',
                                 audit_id=audit_id, record_id=str(UUID(int=identifier)), now=NOW)
    assert [row.stage for row in db.store.list_audit_records(audit_id=audit_id, owner_id=db.owner)] == expected
    assert db.store.list_audit_records(audit_id=audit_id, owner_id=db.other) == []
