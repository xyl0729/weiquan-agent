"""Owner-scoped case organization and explicit local fact review."""
import asyncio
from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID
from app.main import create_app
from tests.test_pipeline import make_pipeline


MESSAGE = "押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。"


@pytest.fixture
def case(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    result = asyncio.run(pipeline.consult(message=MESSAGE))
    client = TestClient(create_app(pipeline.settings, pipeline=pipeline))
    return client, pipeline, store, result.session_id


def test_metadata_rename_pin_archive_restore_and_search(case):
    client, _, store, sid = case
    before = store.require_session(sid)
    r = client.patch(f"/api/sessions/{sid}", json={"expected_revision": 0, "title": "房东扣款案件", "pinned": True})
    assert r.status_code == 200
    assert r.json()["metadata_revision"] == 1 and r.json()["pinned"]
    assert client.get("/api/sessions", params={"q": "房东扣款案件"}).json()["sessions"][0]["title"] == "房东扣款案件"
    assert client.get("/api/sessions", params={"q": "正常损耗"}).json()["sessions"][0]["session_id"] == sid
    assert client.get("/api/sessions", params={"q": "不存在的词"}).json()["sessions"] == []
    assert client.patch(f"/api/sessions/{sid}", json={"expected_revision": 0, "title": "过时修改"}).status_code == 409
    assert client.patch(f"/api/sessions/{sid}", json={"expected_revision": 1, "archived": True}).status_code == 200
    assert client.get("/api/sessions").json()["sessions"] == []
    assert len(client.get("/api/sessions", params={"archived": "archived"}).json()["sessions"]) == 1
    r = client.patch(f"/api/sessions/{sid}", json={"expected_revision": 2, "archived": False, "title": None})
    assert r.status_code == 200 and r.json()["title"] != "房东扣款案件"
    assert store.require_session(sid).expires_at == before.expires_at
    assert store.require_session(sid).facts == before.facts


def test_fact_review_is_local_atomic_and_preserves_historical_answer(case, monkeypatch):
    client, pipeline, store, sid = case
    old = deepcopy(store.list_turns(sid))
    facts = client.get(f"/api/sessions/{sid}/facts")
    assert facts.status_code == 200
    info = facts.json()
    field = next(x for x in info["fields"] if x["key"] == "withheld_amount")
    assert field["value"] == 500 and field["source_turn_id"] == old[-1].id
    assert field["review_state"] == "unconfirmed"
    calls = []
    async def unexpected(*a, **kw):
        calls.append(True)
        raise AssertionError("Fact review must not request any model")
    monkeypatch.setattr(pipeline.provider, "extract_facts", unexpected)
    monkeypatch.setattr(pipeline.provider, "compose_grounded_answer", unexpected)
    request = {"expected_latest_turn_id": info["latest_turn_id"], "expected_scenario_id": info["scenario_id"], "updates": {"withheld_amount": 300}}
    response = client.post(f"/api/sessions/{sid}/facts", json=request)
    assert response.status_code == 200
    assert not calls
    turns = store.list_turns(sid)
    assert len(turns) == len(old) + 1 and turns[0].response == old[0].response
    assert turns[-1].response["turn_kind"] == "fact_collection"
    assert not turns[-1].response["plan"] and not turns[-1].response["citations"]
    assert turns[-1].response["usage"]["total_tokens"] == 0
    assert store.require_session(sid).facts["withheld_amount"] == 300
    current = client.get(f"/api/sessions/{sid}/facts").json()
    updated = next(x for x in current["fields"] if x["key"] == "withheld_amount")
    assert updated["review_state"] == "confirmed" and updated["source_turn_id"] == turns[-1].id
    assert client.post(f"/api/sessions/{sid}/facts", json=request).status_code == 409


@pytest.mark.parametrize("updates", [{}, {"verdict": "一定胜诉"}, {"withheld_amount": -1}, {"withheld_amount": True}, {"landlord_reason": "invented"}, {"contract_has_deduction_term": "yes"}, {"lease_end_date": "2026-02-30"}])
def test_fact_review_rejects_unknown_slots_wrong_types_and_invalid_values(case, updates):
    client, _, store, sid = case
    old = deepcopy(store.require_session(sid).facts)
    response = client.post(f"/api/sessions/{sid}/facts", json={
        "expected_latest_turn_id": store.list_turns(sid)[-1].id,
        "expected_scenario_id": "deposit_deduction", "updates": updates,
    })
    assert response.status_code in (400, 422)
    assert store.require_session(sid).facts == old and len(store.list_turns(sid)) == 1


def test_confirm_existing_value_then_retract_fact(case):
    client, _, store, sid = case
    for value in [500, None]:
        r = client.post(f"/api/sessions/{sid}/facts", json={"expected_latest_turn_id": store.list_turns(sid)[-1].id,
            "expected_scenario_id": "deposit_deduction", "updates": {"withheld_amount": value}})
        assert r.status_code == 200
    assert "withheld_amount" not in store.require_session(sid).facts
    row = next(x for x in client.get(f"/api/sessions/{sid}/facts").json()["fields"] if x["key"] == "withheld_amount")
    assert row["review_state"] == "missing" and row["value"] is None


def test_case_management_never_discloses_or_changes_other_owners_case(case):
    client, _, store, sid = case
    owner = str(uuid4())
    other = store.create_session(owner_id=owner)
    assert client.get(f"/api/sessions/{other.id}/facts").status_code == 404
    assert client.patch(f"/api/sessions/{other.id}", json={"expected_revision": 0, "title": "steal"}).status_code == 404
    assert client.post(f"/api/sessions/{other.id}/facts", json={"expected_latest_turn_id": str(uuid4()), "expected_scenario_id": "deposit_deduction", "updates": {"withheld_amount": 1}}).status_code == 404
    assert client.get("/api/sessions", params={"archived": "all"}).json()["sessions"][0]["session_id"] == sid


def test_next_consult_uses_reviewed_value_and_does_not_revert_to_old_answer(case):
    client, pipeline, store, sid = case
    r = client.post(f"/api/sessions/{sid}/facts", json={"expected_latest_turn_id": store.list_turns(sid)[-1].id,
        "expected_scenario_id": "deposit_deduction", "updates": {"withheld_amount": 300}})
    assert r.status_code == 200
    result = asyncio.run(pipeline.consult(message="接下来应该怎么和房东沟通？", session_id=sid))
    assert store.require_session(sid).facts["withheld_amount"] == 300
    assert result.public_payload()["plan"] is not None, "Reviewed facts must be re-evaluated instead of reusing the old locked answer"
    assert any(row["key"] == "withheld_amount" and "300" in row["value"] for row in result.case_facts)


def test_metadata_pins_sort_before_newer_consultation_without_changing_expiry(case):
    client, pipeline, store, sid = case
    second = asyncio.run(pipeline.consult(message=MESSAGE)).session_id
    assert client.get("/api/sessions").json()["sessions"][0]["session_id"] == second
    r = client.patch(f"/api/sessions/{sid}", json={"expected_revision": 0, "pinned": True})
    assert r.status_code == 200
    assert client.get("/api/sessions").json()["sessions"][0]["session_id"] == sid


def test_stale_consult_commit_cannot_overwrite_explicit_review(case):
    from dataclasses import replace
    from app.db.contracts import ConsultationCommitCommand, SessionUpdateCommand, TurnWriteCommand
    from app.agent.errors import ConsultationConflictError
    client, _, store, sid = case
    previous = store.require_session(sid)
    latest = store.list_turns(sid)[-1]
    command = ConsultationCommitCommand(owner_id=LOCAL_DEVELOPMENT_OWNER_ID, session_id=sid,
        session=SessionUpdateCommand(scenario_id=previous.scenario_id, facts=dict(previous.facts), followup_round=0, status="ready", jurisdiction=previous.jurisdiction),
        turn=TurnWriteCommand(turn_id=str(uuid4()), user_message="过时咨询", facts=dict(previous.facts), rule_matches=(), response=latest.response),
        expected_latest_turn_id=latest.id)
    r = client.post(f"/api/sessions/{sid}/facts", json={"expected_latest_turn_id": latest.id,
        "expected_scenario_id": "deposit_deduction", "updates": {"withheld_amount": 300}})
    assert r.status_code == 200
    with pytest.raises(ConsultationConflictError):
        store.persist_session_turn(command)
    assert store.require_session(sid).facts["withheld_amount"] == 300


@pytest.mark.parametrize("message", ["有人正在拿刀威胁我", "我想换一个问题，我的婚姻出现问题想离婚"])
def test_general_or_emergency_interlude_does_not_offer_old_formal_facts(case, message):
    client, pipeline, _, sid = case
    asyncio.run(pipeline.consult(message=message, session_id=sid))
    response = client.get(f"/api/sessions/{sid}/facts")
    assert response.status_code == 200
    assert response.json()["scenario_id"] is None and response.json()["fields"] == []


def test_registered_fact_review_requires_csrf_but_does_not_charge_consult_quota(tmp_path):
    from app.deps import get_consultation_pipeline
    from tests.test_auth_api import ORIGIN, _client, _register_and_verify
    pipeline, store = make_pipeline(tmp_path)
    client, mailer = _client()
    client.app.state.session_store = store
    client.app.state.consultation_pipeline = pipeline
    client.app.dependency_overrides[get_consultation_pipeline] = lambda: pipeline
    _register_and_verify(client, mailer)
    client.post("/api/auth/login", headers={"Origin": ORIGIN}, json={"email":"user@example.com","password":"password-12345"})
    csrf = client.get("/api/auth/csrf").json()["csrf_token"]
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
    client.post("/api/privacy/accept", headers=headers, json={"policy_version":"2026-08-10", "context":"consultation"})
    first = client.post("/api/consult", headers=headers, json={"message":MESSAGE}).json()
    sid = first["session_id"]
    payload = {"expected_latest_turn_id":first["turn_id"], "expected_scenario_id":"deposit_deduction", "updates":{"withheld_amount":300}}
    before = client.get("/api/auth/me").json()["quota"]
    assert client.post(f"/api/sessions/{sid}/facts", headers={"Origin":ORIGIN}, json=payload).status_code == 403
    assert client.patch(f"/api/sessions/{sid}", headers={"Origin":ORIGIN}, json={"expected_revision":0,"pinned":True}).status_code == 403
    assert client.post(f"/api/sessions/{sid}/facts", headers=headers, json=payload).status_code == 200
    assert client.get("/api/auth/me").json()["quota"] == before


@pytest.mark.parametrize("message", ["我想换一个问题，遇到了另一件事", "换个话题，我最近遇到点麻烦", "另外一个问题，情况比较复杂"])
@pytest.mark.parametrize("review_first", [False, True])
def test_unknown_explicit_change_clarifies_without_reusing_formal_facts(case, message, review_first):
    client, pipeline, store, sid = case
    if review_first:
        assert client.post(f"/api/sessions/{sid}/facts", json={"expected_latest_turn_id":store.list_turns(sid)[-1].id,
            "expected_scenario_id":"deposit_deduction", "updates":{"withheld_amount":300}}).status_code == 200
    old = deepcopy(store.require_session(sid).facts)
    result = asyncio.run(pipeline.consult(message=message, session_id=sid))
    assert result.turn_kind == "fact_collection" and result.scenario_id is None
    assert not result.case_facts and not result.public_payload()["citations"]
    assert result.provider_name == "local" and result.usage.total_tokens == 0
    assert store.require_session(sid).facts == old
    assert client.get(f"/api/sessions/{sid}/facts").json()["fields"] == []


@pytest.mark.parametrize("message", ["不是要换个问题，我还在问押金", "我不想换个话题", "合同里写着换一个问题，是什么意思？"])
def test_negated_or_quoted_change_is_not_treated_as_an_explicit_user_request(message):
    from app.agent.case_switch import explicit_new_question
    assert not explicit_new_question(message)


def test_existing_sqlite_v3_case_history_survives_metadata_migration(case):
    import sqlite3
    from app.db.session import SCHEMA_VERSION
    _, _, store, sid = case
    original = store.require_session(sid)
    with sqlite3.connect(store.path) as connection:
        connection.execute("ALTER TABLE sessions DROP COLUMN case_metadata_json")
        connection.execute("PRAGMA user_version = 3")
    store.initialize()
    store.initialize()
    assert store.require_session(sid).facts == original.facts
    assert len(store.list_turns(sid)) == 1
    assert store.require_session(sid).case_metadata == {}
    with sqlite3.connect(store.path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_retracted_required_fact_stays_missing_on_next_question(case):
    client, pipeline, store, sid = case
    assert client.post(f"/api/sessions/{sid}/facts", json={"expected_latest_turn_id":store.list_turns(sid)[-1].id,
        "expected_scenario_id":"deposit_deduction", "updates":{"withheld_amount":None}}).status_code == 200
    result = asyncio.run(pipeline.consult(message="请继续帮我梳理下一步", session_id=sid))
    assert "withheld_amount" not in store.require_session(sid).facts
    assert result.status == "need_more_facts" and result.public_payload()["plan"] is None


@pytest.mark.parametrize("reviewed", [300, None])
def test_older_material_cannot_silently_undo_user_review_on_reanalysis(case, monkeypatch, reviewed):
    from app.attachments.store import AttachmentStore
    from tests.test_history import _confirmed_attachment, _bind_attachments
    from app.agent.models import ExtractionResult
    client, pipeline, store, sid = case
    attachment_store = AttachmentStore(store)
    aid = _confirmed_attachment(attachment_store, name="旧聊天记录.pdf", text="押金2000元，房东扣款500元。")
    _bind_attachments(attachment_store, session_id=sid, turn_id=store.list_turns(sid)[-1].id, attachment_ids=[aid.id])
    assert client.post(f"/api/sessions/{sid}/facts", json={"expected_latest_turn_id":store.list_turns(sid)[-1].id,
        "expected_scenario_id":"deposit_deduction", "updates":{"withheld_amount":reviewed}}).status_code == 200
    async def stale_material(*args, **kwargs):
        return ExtractionResult(candidate_topic_id="deposit_deduction", facts={"deposit_amount":2000,"withheld_amount":500,"landlord_reason":"normal_wear","contract_has_deduction_term":False}, confidence=1,
            provider="fake",model=pipeline.provider.model)
    monkeypatch.setattr(pipeline.provider,"extract_facts",stale_material)
    asyncio.run(pipeline.consult(message="这份旧记录还需要补哪些材料？",session_id=sid))
    if reviewed is None:
        assert "withheld_amount" not in store.require_session(sid).facts
    else:
        assert store.require_session(sid).facts["withheld_amount"] == reviewed
