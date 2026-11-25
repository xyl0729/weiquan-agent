from __future__ import annotations

from uuid import uuid4

import pytest

from app.deps import initialize_trial_dependencies
from tests.integration.test_cross_user_isolation import (
    _application,
    _authenticated_client,
    _upload,
)


OWNER_SENTINELS = (
    "OWNER-SECRET-CASE-TITLE",
    "OWNER-SECRET-LETTER-TITLE",
    "OWNER-SECRET-LETTER-BODY",
    "OWNER-SECRET-ACTION-NOTE",
    "OWNER-SECRET-EVIDENCE-ITEM",
    "OWNER-SECRET-EVIDENCE-NOTE",
    "OWNER-SECRET-REMINDER",
    "OWNER-SECRET-TIMELINE-EVENT",
    "OWNER-SECRET-CLAIM-TITLE",
    "OWNER-SECRET-VERSION-TITLE",
    "OWNER-SECRET-VERSION-BODY",
    "OWNER-SECRET-ATTACHMENT-TEXT",
)


def _assert_no_sentinel_leaked(response_bytes: bytes) -> None:
    text = response_bytes.decode("utf-8", errors="ignore")
    for sentinel in OWNER_SENTINELS:
        assert sentinel not in text, f"Leaked owner sentinel: {sentinel}"


def _create_ready_owner_case(owner, owner_headers: dict[str, str]) -> dict[str, object]:
    # Turn 1: create consultation session
    turn1 = owner.post(
        "/api/consult",
        headers=owner_headers,
        json={"message": "房东不退押金"},
    )
    assert turn1.status_code == 200, turn1.text
    session_id = turn1.json()["session_id"]

    # Upload and confirm an attachment owned by User A, then bind it in Turn 2
    uploaded = _upload(owner, owner_headers)
    assert uploaded.status_code == 200, uploaded.text
    attachment_id = uploaded.json()["id"]
    confirmed = owner.patch(
        f"/api/attachments/{attachment_id}",
        headers=owner_headers,
        json={"confirmed_text": "OWNER-SECRET-ATTACHMENT-TEXT"},
    )
    assert confirmed.status_code == 200, confirmed.text

    # Turn 2: supply facts + bound attachment to reach a ready plan
    turn2 = owner.post(
        "/api/consult",
        headers=owner_headers,
        json={
            "session_id": session_id,
            "message": "押金3000元，被扣3000元，房东无理由拒退，合同未约定可扣，退租日期2026-07-31。",
            "attachment_ids": [attachment_id],
        },
    )
    assert turn2.status_code == 200, turn2.text
    turn2_data = turn2.json()
    latest_turn_id = turn2_data["turn_id"]
    scenario_id = turn2_data.get("scenario_id") or "deposit_deduction"

    # Rename & pin the case metadata
    patched_meta = owner.patch(
        f"/api/sessions/{session_id}",
        headers=owner_headers,
        json={
            "expected_revision": 0,
            "title": "OWNER-SECRET-CASE-TITLE",
            "pinned": True,
        },
    )
    assert patched_meta.status_code == 200, patched_meta.text
    meta_revision = patched_meta.json()["metadata_revision"]

    # Read & save negotiation letter draft
    letter_resp = owner.get(f"/api/sessions/{session_id}/letter")
    assert letter_resp.status_code == 200, letter_resp.text
    letter_data = letter_resp.json()
    plan_turn_id = letter_data["active_plan_turn_id"] or latest_turn_id
    saved_letter = owner.patch(
        f"/api/sessions/{session_id}/letter",
        headers=owner_headers,
        json={
            "expected_latest_turn_id": letter_data["latest_turn_id"],
            "plan_turn_id": plan_turn_id,
            "expected_revision": letter_data["draft"]["revision"] if letter_data["draft"] else 0,
            "title": "OWNER-SECRET-LETTER-TITLE",
            "body": "OWNER-SECRET-LETTER-BODY",
        },
    )
    assert saved_letter.status_code == 200, saved_letter.text
    letter_revision = saved_letter.json()["draft"]["revision"]

    # Read & update action progress
    actions_resp = owner.get(f"/api/sessions/{session_id}/actions")
    assert actions_resp.status_code == 200, actions_resp.text
    actions_data = actions_resp.json()
    assert actions_data["actions"], "Expected at least one action item on ready plan"
    first_action = actions_data["actions"][0]
    saved_action = owner.patch(
        f"/api/sessions/{session_id}/actions",
        headers=owner_headers,
        json={
            "expected_latest_turn_id": actions_data["latest_turn_id"],
            "plan_turn_id": actions_data["plan_turn_id"],
            "order": first_action["order"],
            "expected_revision": first_action["revision"],
            "status": "in_progress",
            "notes": "OWNER-SECRET-ACTION-NOTE",
        },
    )
    assert saved_action.status_code == 200, saved_action.text
    action_revision = saved_action.json()["actions"][0]["revision"]

    # Read & save workbench (evidence + attachment link + reminder + timeline + claim)
    wb_resp = owner.get(f"/api/sessions/{session_id}/workbench")
    assert wb_resp.status_code == 200, wb_resp.text
    wb_data = wb_resp.json()
    evidence_id = str(uuid4())
    saved_wb = owner.put(
        f"/api/sessions/{session_id}/workbench",
        headers=owner_headers,
        json={
            "expected_latest_turn_id": wb_data["latest_turn_id"],
            "expected_revision": wb_data["revision"],
            "evidence": [
                {
                    "id": evidence_id,
                    "name": "OWNER-SECRET-EVIDENCE-ITEM",
                    "purpose": "证明押金支付",
                    "status": "collected",
                    "attachment_id": attachment_id,
                    "notes": "OWNER-SECRET-EVIDENCE-NOTE",
                }
            ],
            "reminders": [
                {
                    "id": str(uuid4()),
                    "title": "OWNER-SECRET-REMINDER",
                    "date": "2026-08-20",
                    "done": False,
                }
            ],
            "timeline": [
                {
                    "id": str(uuid4()),
                    "title": "OWNER-SECRET-TIMELINE-EVENT",
                    "happened_on": "2026-07-31",
                    "notes": "退租交接",
                    "evidence_ids": [evidence_id],
                    "confirmed": True,
                }
            ],
            "claims": [
                {
                    "id": str(uuid4()),
                    "title": "OWNER-SECRET-CLAIM-TITLE",
                    "gaps": "",
                    "links": [
                        {
                            "evidence_id": evidence_id,
                            "relation": "supports",
                            "locator": "第1页",
                        }
                    ],
                }
            ],
        },
    )
    assert saved_wb.status_code == 200, saved_wb.text
    wb_revision = saved_wb.json()["revision"]

    # Save a workbench document version
    saved_version = owner.post(
        f"/api/sessions/{session_id}/workbench/versions",
        headers=owner_headers,
        json={
            "expected_latest_turn_id": wb_data["latest_turn_id"],
            "expected_revision": wb_revision,
            "title": "OWNER-SECRET-VERSION-TITLE",
            "body": "OWNER-SECRET-VERSION-BODY",
        },
    )
    assert saved_version.status_code == 200, saved_version.text
    wb_revision = saved_version.json()["revision"]

    # Sanity check: owner can read all export/workbench/calendar/handoff endpoints
    assert owner.get(f"/api/sessions/{session_id}/export").status_code == 200
    assert owner.get(f"/api/sessions/{session_id}/facts").status_code == 200
    assert owner.get(f"/api/sessions/{session_id}/document-seed").status_code == 200
    assert (
        owner.get(
            f"/api/sessions/{session_id}/workbench/tables.zip",
            params={
                "expected_latest_turn_id": wb_data["latest_turn_id"],
                "expected_revision": wb_revision,
                "redact": "false",
            },
        ).status_code
        == 200
    )
    assert owner.get(f"/api/sessions/{session_id}/handoff", params={"redact": "false"}).status_code == 200
    assert owner.get(f"/api/sessions/{session_id}/reminders/calendar").status_code == 200

    return {
        "session_id": session_id,
        "latest_turn_id": latest_turn_id,
        "plan_turn_id": plan_turn_id,
        "scenario_id": scenario_id,
        "attachment_id": attachment_id,
        "meta_revision": meta_revision,
        "letter_revision": letter_revision,
        "action_order": first_action["order"],
        "action_revision": action_revision,
        "wb_revision": wb_revision,
    }


@pytest.mark.parametrize("actor_role", ["user", "admin"])
def test_v2_session_and_workbench_routes_enforce_strict_idor_isolation(
    tmp_path,
    actor_role: str,
) -> None:
    application, service, auth_store, passwords = _application(tmp_path)
    initialize_trial_dependencies(application)

    owner, owner_headers, _ = _authenticated_client(
        application,
        service,
        auth_store,
        passwords,
        email="owner-v2@example.com",
        role="user",
    )
    actor, actor_headers, _ = _authenticated_client(
        application,
        service,
        auth_store,
        passwords,
        email=f"actor-{actor_role}@example.com",
        role=actor_role,
    )

    state = _create_ready_owner_case(owner, owner_headers)
    sid = str(state["session_id"])
    latest_turn_id = str(state["latest_turn_id"])
    plan_turn_id = str(state["plan_turn_id"])
    scenario_id = str(state["scenario_id"])
    attachment_id = str(state["attachment_id"])
    missing_sid = str(uuid4())
    missing_turn_id = str(uuid4())

    # 1. GET /api/sessions/{id} (safe_error_status maps SessionNotFoundError to 422)
    r_foreign = actor.get(f"/api/sessions/{sid}")
    r_missing = actor.get(f"/api/sessions/{missing_sid}")
    assert r_foreign.status_code in {403, 404, 422}
    assert r_foreign.json()["detail"]["code"] == "session_not_found"
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 2. PATCH /api/sessions/{id}
    meta_payload = {
        "expected_revision": state["meta_revision"],
        "title": "HIJACKED-TITLE",
        "archived": True,
    }
    r_foreign = actor.patch(f"/api/sessions/{sid}", headers=actor_headers, json=meta_payload)
    r_missing = actor.patch(f"/api/sessions/{missing_sid}", headers=actor_headers, json=meta_payload)
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 3. GET /api/sessions/{id}/letter & PATCH /api/sessions/{id}/letter
    r_foreign = actor.get(f"/api/sessions/{sid}/letter")
    r_missing = actor.get(f"/api/sessions/{missing_sid}/letter")
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    letter_payload = {
        "expected_latest_turn_id": latest_turn_id,
        "plan_turn_id": plan_turn_id,
        "expected_revision": state["letter_revision"],
        "title": "HIJACKED-LETTER",
        "body": "HIJACKED-LETTER-BODY",
    }
    r_foreign = actor.patch(f"/api/sessions/{sid}/letter", headers=actor_headers, json=letter_payload)
    r_missing = actor.patch(f"/api/sessions/{missing_sid}/letter", headers=actor_headers, json=letter_payload)
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 4. GET /api/sessions/{id}/actions & PATCH /api/sessions/{id}/actions
    r_foreign = actor.get(f"/api/sessions/{sid}/actions")
    r_missing = actor.get(f"/api/sessions/{missing_sid}/actions")
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    action_payload = {
        "expected_latest_turn_id": latest_turn_id,
        "plan_turn_id": plan_turn_id,
        "order": state["action_order"],
        "expected_revision": state["action_revision"],
        "status": "done",
        "notes": "HIJACKED-ACTION-NOTE",
    }
    r_foreign = actor.patch(f"/api/sessions/{sid}/actions", headers=actor_headers, json=action_payload)
    r_missing = actor.patch(f"/api/sessions/{missing_sid}/actions", headers=actor_headers, json=action_payload)
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 5. GET /api/sessions/{id}/export
    r_foreign = actor.get(f"/api/sessions/{sid}/export")
    r_missing = actor.get(f"/api/sessions/{missing_sid}/export")
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 6. GET /api/sessions/{id}/facts & POST /api/sessions/{id}/facts
    r_foreign = actor.get(f"/api/sessions/{sid}/facts")
    r_missing = actor.get(f"/api/sessions/{missing_sid}/facts")
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    facts_payload = {
        "expected_latest_turn_id": latest_turn_id,
        "expected_scenario_id": scenario_id,
        "updates": {"deposit_amount": 99999},
    }
    r_foreign = actor.post(f"/api/sessions/{sid}/facts", headers=actor_headers, json=facts_payload)
    r_missing = actor.post(f"/api/sessions/{missing_sid}/facts", headers=actor_headers, json=facts_payload)
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 7. GET /api/sessions/{id}/workbench & PUT /api/sessions/{id}/workbench
    r_foreign = actor.get(f"/api/sessions/{sid}/workbench")
    r_missing = actor.get(f"/api/sessions/{missing_sid}/workbench")
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    wb_payload = {
        "expected_latest_turn_id": latest_turn_id,
        "expected_revision": state["wb_revision"],
        "evidence": [],
        "reminders": [],
        "timeline": [],
        "claims": [],
    }
    r_foreign = actor.put(f"/api/sessions/{sid}/workbench", headers=actor_headers, json=wb_payload)
    r_missing = actor.put(f"/api/sessions/{missing_sid}/workbench", headers=actor_headers, json=wb_payload)
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 8. POST /api/sessions/{id}/workbench/versions
    version_payload = {
        "expected_latest_turn_id": latest_turn_id,
        "expected_revision": state["wb_revision"],
        "title": "HIJACKED-VERSION",
        "body": "HIJACKED-VERSION-BODY",
    }
    r_foreign = actor.post(f"/api/sessions/{sid}/workbench/versions", headers=actor_headers, json=version_payload)
    r_missing = actor.post(f"/api/sessions/{missing_sid}/workbench/versions", headers=actor_headers, json=version_payload)
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 9. GET /api/sessions/{id}/document-seed
    r_foreign = actor.get(f"/api/sessions/{sid}/document-seed")
    r_missing = actor.get(f"/api/sessions/{missing_sid}/document-seed")
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 10. GET /api/sessions/{id}/workbench/tables.zip
    zip_params = {
        "expected_latest_turn_id": latest_turn_id,
        "expected_revision": state["wb_revision"],
        "redact": "false",
    }
    r_foreign = actor.get(f"/api/sessions/{sid}/workbench/tables.zip", params=zip_params)
    r_missing = actor.get(f"/api/sessions/{missing_sid}/workbench/tables.zip", params=zip_params)
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 11. GET /api/sessions/{id}/handoff
    r_foreign = actor.get(f"/api/sessions/{sid}/handoff", params={"redact": "false"})
    r_missing = actor.get(f"/api/sessions/{missing_sid}/handoff", params={"redact": "false"})
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 12. GET /api/sessions/{id}/reminders/calendar
    r_foreign = actor.get(f"/api/sessions/{sid}/reminders/calendar")
    r_missing = actor.get(f"/api/sessions/{missing_sid}/reminders/calendar")
    assert r_foreign.status_code in {403, 404}
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 13. POST /api/sessions/{id}/turns/{turn_id}/regenerate
    r_foreign = actor.post(
        f"/api/sessions/{sid}/turns/{latest_turn_id}/regenerate",
        headers=actor_headers,
        json={},
    )
    r_missing = actor.post(
        f"/api/sessions/{missing_sid}/turns/{missing_turn_id}/regenerate",
        headers=actor_headers,
        json={},
    )
    assert r_foreign.status_code in {403, 404, 422}
    assert r_foreign.json()["detail"]["code"] == "session_not_found"
    assert (r_foreign.status_code, r_foreign.json()) == (r_missing.status_code, r_missing.json())
    _assert_no_sentinel_leaked(r_foreign.content)

    # 14. DELETE /api/sessions/{id} (idempotent 204, must NOT affect owner)
    r_foreign_del = actor.delete(f"/api/sessions/{sid}", headers=actor_headers)
    r_missing_del = actor.delete(f"/api/sessions/{missing_sid}", headers=actor_headers)
    assert r_foreign_del.status_code == r_missing_del.status_code == 204

    # 15. Overview & attachment cross-linking isolation
    overview = actor.get(
        "/api/sessions/workbench/overview",
        params={"today": "2026-08-10", "scope": "all"},
    )
    assert overview.status_code == 200
    _assert_no_sentinel_leaked(overview.content)
    assert overview.json()["items"] == []

    # User B cannot link User A's attachment into User B's own workbench
    actor_turn = actor.post(
        "/api/consult",
        headers=actor_headers,
        json={"message": "网购退货被拒"},
    )
    assert actor_turn.status_code == 200
    actor_sid = actor_turn.json()["session_id"]
    actor_wb = actor.get(f"/api/sessions/{actor_sid}/workbench").json()
    cross_link = actor.put(
        f"/api/sessions/{actor_sid}/workbench",
        headers=actor_headers,
        json={
            "expected_latest_turn_id": actor_wb["latest_turn_id"],
            "expected_revision": actor_wb["revision"],
            "evidence": [
                {
                    "id": str(uuid4()),
                    "name": "尝试挂载他人附件",
                    "status": "collected",
                    "attachment_id": attachment_id,
                }
            ],
            "reminders": [],
        },
    )
    assert cross_link.status_code in {400, 403, 404, 409, 422}
    _assert_no_sentinel_leaked(cross_link.content)

    # 16. Verify Owner's data is completely intact and unmodified
    owner_session = owner.get(f"/api/sessions/{sid}")
    assert owner_session.status_code == 200
    assert owner_session.json()["session"]["title"] == "OWNER-SECRET-CASE-TITLE"
    assert owner_session.json()["session"]["archived"] is False

    owner_letter = owner.get(f"/api/sessions/{sid}/letter")
    assert owner_letter.status_code == 200
    assert owner_letter.json()["draft"]["title"] == "OWNER-SECRET-LETTER-TITLE"
    assert owner_letter.json()["draft"]["body"] == "OWNER-SECRET-LETTER-BODY"

    owner_actions = owner.get(f"/api/sessions/{sid}/actions")
    assert owner_actions.status_code == 200
    assert owner_actions.json()["actions"][0]["notes"] == "OWNER-SECRET-ACTION-NOTE"
    assert owner_actions.json()["actions"][0]["status"] == "in_progress"

    owner_wb = owner.get(f"/api/sessions/{sid}/workbench")
    assert owner_wb.status_code == 200
    owner_wb_json = owner_wb.json()
    assert owner_wb_json["evidence"][0]["name"] == "OWNER-SECRET-EVIDENCE-ITEM"
    assert owner_wb_json["reminders"][0]["title"] == "OWNER-SECRET-REMINDER"
    assert owner_wb_json["versions"][0]["title"] == "OWNER-SECRET-VERSION-TITLE"
    assert "HIJACKED" not in owner_wb.text

    owner_attachment = owner.get(f"/api/attachments/{attachment_id}")
    assert owner_attachment.status_code == 200
    assert owner_attachment.json()["confirmed_text"] == "OWNER-SECRET-ATTACHMENT-TEXT"
