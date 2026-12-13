from copy import deepcopy
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.db.session import SessionStore
from app.db.contracts import ConsultationCommitCommand, SessionUpdateCommand, TurnWriteCommand, LOCAL_DEVELOPMENT_OWNER_ID
from app.agent.regeneration import RegenerationConflict
from app.agent.errors import SessionNotFoundError

OWNER = LOCAL_DEVELOPMENT_OWNER_ID

@pytest.fixture
def store(tmp_path):
    value = SessionStore(tmp_path / "retry.sqlite")
    value.initialize()
    return value


def seed(store, session=None, previous=None):
    session = session or store.create_session(owner_id=OWNER)
    turn = str(uuid4())
    response = {"degraded": True, "reply": {"text": "original"}, "verdict": {"locked": True}}
    store.persist_session_turn(ConsultationCommitCommand(owner_id=OWNER, session_id=session.id,
        session=SessionUpdateCommand(None, {"fact": True}, 0, "ready", None),
        turn=TurnWriteCommand(turn, "message", {"fact": True}, (), response,
            regeneration_snapshot={"packet": {}, "draft": {}}), expected_latest_turn_id=previous))
    return session, turn, response


def test_store_claim_finish_without_new_turn(store):
    session, turn, original = seed(store)
    token = str(uuid4())
    claimed = store.claim_regeneration(session.id, turn, owner_id=OWNER, token=token)
    assert "_regeneration" in claimed
    assert store.list_turns(session.id, owner_id=OWNER)[0].response == original
    replacement = deepcopy(original)
    replacement["reply"]["text"] = "rewritten"
    replacement["degraded"] = False
    result = store.finish_regeneration(session.id, turn, owner_id=OWNER, token=token,
        expected=original, replacement=replacement, usage={"total_tokens": 7}, error=None)
    assert result == replacement
    rows = store.list_turns(session.id, owner_id=OWNER)
    assert len(rows) == 1 and rows[0].id == turn and rows[0].facts == {"fact": True}
    assert len(store.list_audit_records(session_id=session.id, owner_id=OWNER)) == 2


def test_new_turn_wins_and_failed_model_is_accounted(store):
    session, turn, original = seed(store)
    token = str(uuid4())
    store.claim_regeneration(session.id, turn, owner_id=OWNER, token=token)
    seed(store, session, turn)
    with pytest.raises(RegenerationConflict):
        store.finish_regeneration(session.id, turn, owner_id=OWNER, token=token,
            expected=original, replacement=None, usage={"total_tokens": 7}, error="failed")
    assert len(store.list_turns(session.id, owner_id=OWNER)) == 2
    assert store.list_turns(session.id, owner_id=OWNER)[0].response == original


def test_owner_and_nonlatest(store):
    session, turn, original = seed(store)
    with pytest.raises(SessionNotFoundError):
        store.claim_regeneration(session.id, turn, owner_id=str(uuid4()), token=str(uuid4()))
    seed(store, session, turn)
    with pytest.raises(RegenerationConflict):
        store.claim_regeneration(session.id, turn, owner_id=OWNER, token=str(uuid4()))


def test_delete_during_model_call(store):
    session, turn, original = seed(store)
    token = str(uuid4())
    store.claim_regeneration(session.id, turn, owner_id=OWNER, token=token)
    store.delete_session(session.id, owner_id=OWNER)
    with pytest.raises(SessionNotFoundError):
        store.finish_regeneration(session.id, turn, owner_id=OWNER, token=token,
            expected=original, replacement=None, usage={}, error="failed")
