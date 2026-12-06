"""Stage 1A S1-1 tests: unified per-case battle pack & 3-scenario official filing checklists."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.attachments.store import AttachmentStore
from app.cases.battle_pack import (
    AI_DISCLOSURE_LABEL,
    BATTLE_PACK_DISCLAIMER,
    redact_battle_pack_text,
)
from app.db.contracts import (
    ConsultationCommitCommand,
    LOCAL_DEVELOPMENT_OWNER_ID,
    SessionUpdateCommand,
    TurnWriteCommand,
)
from app.health.drain import begin_drain, reset_drain
from app.main import create_app
from app.retrieval.machine_release import install_machine_bundle
from app.tools.channels import _CITATION_SUMMARIES
from tests.test_auth_api import ORIGIN, _client as _auth_client, _register_and_verify
from tests.test_channels_and_objections import _load_verified_statute_refs
from tests.test_history import _bind_attachments, _confirmed_attachment
from tests.test_pipeline import make_pipeline


def _make_consult_case(tmp_path: Path, message: str, *, owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID):
    pipeline, store = make_pipeline(tmp_path)
    result = asyncio.run(pipeline.consult(message=message, owner_id=owner_id))
    app = create_app(pipeline.settings, pipeline=pipeline)
    client = TestClient(app)
    return client, app, pipeline, store, result.session_id, result.turn_id


def test_battle_pack_citation_metadata_uses_exact_verified_records(tmp_path: Path):
    client, app, _, _, sid, _ = _make_consult_case(tmp_path, "老板拖欠工资后把我辞退了。")
    path = f"/api/sessions/{sid}/battle-pack"
    params = {"scenario": "labor_wage_dismissal"}
    missing = {"source_url": None, "effective_date": None}
    ref = "劳动合同法.第八十七条"
    seed_ref = "劳动合同法.第三十条"
    seed = client.get(path, params=params)
    assert seed.status_code == 200
    assert seed.json()["citation_metadata"][ref] == missing
    seed_metadata = seed.json()["citation_metadata"][seed_ref]
    assert seed_metadata == {
        "source_url": "https://flk.npc.gov.cn/detail?id=2c909fdd678bf17901678bf74d7106b3",
        "effective_date": "2013-07-01",
    }

    library = tmp_path / "law-library.db"
    bundle = Path(__file__).resolve().parents[1] / "data/legal_library/2026-10-25"
    install_machine_bundle(bundle, library, as_of=date(2026, 10, 25))
    app.state.settings = app.state.settings.model_copy(update={"law_library_db_path": library})
    expanded = client.get(path, params=params)
    assert expanded.status_code == 200
    metadata = expanded.json()["citation_metadata"]
    assert metadata[ref]["effective_date"] == "2013-07-01"
    assert "id=2c909fdd678bf17901678bf74d7106b3" in metadata[ref]["source_url"]
    assert metadata[seed_ref] == seed_metadata

    with closing(sqlite3.connect(library)) as connection:
        connection.execute(
            "UPDATE statutes SET effective_date = '', source_url = 'https://example.org/' "
            "WHERE law_short = '劳动合同法' AND article_no = '第三十条'"
        )
        connection.commit()
    # The exact row exists. Do not silently replace its missing fields with values from another corpus.
    assert client.get(path, params=params).json()["citation_metadata"][seed_ref] == missing

    with closing(sqlite3.connect(library)) as connection:
        connection.execute("UPDATE metadata SET value = 'true' WHERE key = 'placeholder_data'")
        connection.commit()
    metadata = client.get(path, params=params).json()["citation_metadata"]
    assert metadata[ref] == missing
    assert metadata[seed_ref] == seed_metadata


def _confirm_facts(client: TestClient, sid: str, updates: dict) -> dict:
    facts = client.get(f"/api/sessions/{sid}/facts").json()
    res = client.post(
        f"/api/sessions/{sid}/facts",
        json={
            "expected_latest_turn_id": facts["latest_turn_id"],
            "expected_scenario_id": facts["scenario_id"],
            "updates": updates,
        },
    )
    assert res.status_code == 200, res.text
    return res.json()


def _save_workbench(client: TestClient, sid: str, **updates) -> dict:
    wb = client.get(f"/api/sessions/{sid}/workbench").json()
    payload = {
        "expected_latest_turn_id": wb["latest_turn_id"],
        "expected_revision": wb["revision"],
        "evidence": wb["evidence"],
        "reminders": wb["reminders"],
        "timeline": wb["timeline"],
        "claims": wb["claims"],
    } | updates
    res = client.put(f"/api/sessions/{sid}/workbench", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def _save_doc_version(
    client: TestClient,
    sid: str,
    *,
    title: str,
    body: str,
    metadata: dict | None = None,
) -> dict:
    wb = client.get(f"/api/sessions/{sid}/workbench").json()
    payload = {
        "expected_latest_turn_id": wb["latest_turn_id"],
        "expected_revision": wb["revision"],
        "title": title,
        "body": body,
    }
    if metadata is not None:
        payload["metadata"] = metadata
    res = client.post(f"/api/sessions/{sid}/workbench/versions", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


# ---------------------------------------------------------------------------
# 1. Auth, Cross-User / Cross-Case Isolation & Snapshot Fingerprint Binding
# ---------------------------------------------------------------------------


def test_battle_pack_auth_cross_owner_isolation_and_zero_quota(tmp_path: Path):
    client, mailer = _auth_client()
    pipeline, store = make_pipeline(tmp_path)
    app = client.app
    app.state.consultation_pipeline = pipeline
    app.state.session_store = store

    # Register & login User A
    _register_and_verify(client, mailer, email="user-a@example.com")
    assert (
        client.post(
            "/api/auth/login",
            headers={"Origin": ORIGIN},
            json={"email": "user-a@example.com", "password": "password-12345"},
        ).status_code
        == 200
    )
    me_a = client.get("/api/auth/me").json()
    owner_a = me_a["user"]["id"]
    quota_before = me_a["quota"]

    # Create a session owned by User A
    res_a = asyncio.run(
        pipeline.consult(
            message="押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。",
            owner_id=owner_a,
        )
    )
    sid_a = res_a.session_id

    # User A can read via GET and POST without consuming quota
    get_resp = client.get(f"/api/sessions/{sid_a}/battle-pack")
    assert get_resp.status_code == 200, get_resp.text
    post_resp = client.post(f"/api/sessions/{sid_a}/battle-pack", json={})
    assert post_resp.status_code == 200, post_resp.text
    assert get_resp.json()["snapshot_fingerprint"] == post_resp.json()["snapshot_fingerprint"]
    assert "no-store" in get_resp.headers["cache-control"]
    assert "no-store" in post_resp.headers["cache-control"]
    assert client.get("/api/auth/me").json()["quota"] == quota_before

    # Missing session -> 404 session_not_found
    missing = client.get(f"/api/sessions/{uuid4()}/battle-pack")
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "session_not_found"

    # Unauthenticated client -> 401
    anon = TestClient(app)
    assert anon.get(f"/api/sessions/{sid_a}/battle-pack").status_code == 401
    assert anon.post(f"/api/sessions/{sid_a}/battle-pack", json={}).status_code == 401

    # Register & login User B -> accessing User A's session MUST return 404 session_not_found
    client_b = TestClient(app)
    _register_and_verify(client_b, mailer, email="user-b@example.com")
    assert (
        client_b.post(
            "/api/auth/login",
            headers={"Origin": ORIGIN},
            json={"email": "user-b@example.com", "password": "password-12345"},
        ).status_code
        == 200
    )
    cross_get = client_b.get(f"/api/sessions/{sid_a}/battle-pack")
    assert cross_get.status_code == 404
    assert cross_get.json()["detail"]["code"] == "session_not_found"
    cross_post = client_b.post(f"/api/sessions/{sid_a}/battle-pack", json={"scenario": "rental_deposit"})
    assert cross_post.status_code == 404
    assert cross_post.json()["detail"]["code"] == "session_not_found"


def test_battle_pack_strict_same_case_bound_attachments_and_fingerprint(tmp_path: Path, monkeypatch):
    client, _, pipeline, store, sid1, turn1 = _make_consult_case(
        tmp_path,
        "押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。",
    )
    other = asyncio.run(pipeline.consult(message="买到假货要求退一赔三"))

    attachments = AttachmentStore(store)
    bound_sid1 = _confirmed_attachment(
        attachments,
        name="本案租赁合同.pdf",
        text="租赁合同约定押金2000元，退租无损坏全额退还。",
    )
    _bind_attachments(attachments, session_id=sid1, turn_id=turn1, attachment_ids=[bound_sid1.id])

    # Unbound confirmed draft for same owner -> MUST NOT appear in battle pack
    unbound_draft = _confirmed_attachment(
        attachments,
        name="未发送草稿.pdf",
        text="草稿材料不应计入本案快照。",
    )
    # Bound attachment on ANOTHER case of the same owner -> MUST NOT appear in sid1 battle pack
    bound_other = _confirmed_attachment(
        attachments,
        name="他案鉴定报告.pdf",
        text="他案证据不得串案。",
    )
    _bind_attachments(
        attachments,
        session_id=other.session_id,
        turn_id=other.turn_id,
        attachment_ids=[bound_other.id],
    )

    pack1 = client.get(f"/api/sessions/{sid1}/battle-pack").json()
    att_ids = [item["id"] for item in pack1["bound_attachments"]]
    assert att_ids == [bound_sid1.id]
    assert unbound_draft.id not in att_ids
    assert bound_other.id not in att_ids

    # Unlogged bound attachment is automatically numbered in chronology_index.evidence_catalog
    catalog = pack1["chronology_index"]["evidence_catalog"]
    assert len(catalog) == 1
    assert catalog[0]["index_label"] == "证据 1"
    assert catalog[0]["source"] == "bound_attachment"
    assert catalog[0]["attachment_id"] == bound_sid1.id
    assert catalog[0]["name"] == "本案租赁合同.pdf"

    # Switching scenario/redact does NOT change snapshot_fingerprint
    fp_initial = pack1["snapshot_fingerprint"]
    assert len(fp_initial) == 16
    pack_other_view = client.post(
        f"/api/sessions/{sid1}/battle-pack",
        json={"scenario": "general", "redact": False},
    ).json()
    assert pack_other_view["snapshot_fingerprint"] == fp_initial

    # Updating workbench increments revision -> fingerprint changes deterministically
    ev_id = str(uuid4())
    _save_workbench(
        client,
        sid1,
        evidence=[
            {
                "id": ev_id,
                "name": "租房合同扫描件",
                "purpose": "证明租赁关系与押金金额",
                "status": "collected",
                "attachment_id": bound_sid1.id,
                "notes": "已核对签章",
            }
        ],
    )
    pack2 = client.get(f"/api/sessions/{sid1}/battle-pack").json()
    assert pack2["workbench_revision"] == 1
    assert pack2["snapshot_fingerprint"] != fp_initial
    # Linked bound attachment is NOT duplicated in evidence_catalog
    assert len(pack2["chronology_index"]["evidence_catalog"]) == 1
    assert pack2["chronology_index"]["evidence_catalog"][0]["source"] == "workbench"

    # Expired session -> 404 session_not_found
    after = store.require_session(sid1).expires_at + timedelta(seconds=1)
    monkeypatch.setattr(store, "_now", lambda: after)
    expired = client.get(f"/api/sessions/{sid1}/battle-pack")
    assert expired.status_code == 404
    assert expired.json()["detail"]["code"] == "session_not_found"


# ---------------------------------------------------------------------------
# 2. Scenario Auto-Detection, Explicit Switching & Evidence Audit 0-100 Scoring
# ---------------------------------------------------------------------------


def test_ecommerce_communication_only_names_prepared_evidence(tmp_path: Path):
    client, _, _, _, sid, _ = _make_consult_case(tmp_path, "我在网购买到假货，商家拒绝退货。")

    def draft():
        pack = client.get(f"/api/sessions/{sid}/battle-pack?scenario=ecommerce_counterfeit").json()
        return pack["documents_and_rebuttals"]["communication_summary"]["draft_snippet"]

    assert "本人已" not in draft()
    items = [
        {"id": str(uuid4()), "name": name, "status": status, "attachment_id": None, "purpose": "", "notes": ""}
        for name, status in [("付款凭证", "collected"), ("商品详情页截图", "missing"), ("品牌鉴定材料", "missing")]
    ]
    _save_workbench(client, sid, evidence=items)
    partial = draft()
    assert "付款凭证" in partial
    assert "商品详情页截图" not in partial
    assert "品牌鉴定材料" not in partial

    _save_workbench(client, sid, evidence=[item | {"status": "collected"} for item in items])
    ready = draft()
    assert all(item["name"] in ready for item in items)
    assert "完整固定" not in ready


def test_rental_deposit_confirmed_facts_only_and_evidence_audit_progression(tmp_path: Path):
    client, _, _, _, sid, _ = _make_consult_case(
        tmp_path,
        "押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。",
    )

    # Before explicit fact confirmation: NO unconfirmed facts leak into confirmed_facts or checklists
    pack_unconfirmed = client.get(f"/api/sessions/{sid}/battle-pack").json()
    assert pack_unconfirmed["detected_scenario"] == "rental_deposit"
    assert pack_unconfirmed["effective_scenario"] == "rental_deposit"
    assert pack_unconfirmed["confirmed_facts"] == []
    assert pack_unconfirmed["evidence_audit"]["score"] == 0
    assert pack_unconfirmed["evidence_audit"]["grade"] == "insufficient"
    assert pack_unconfirmed["evidence_audit"]["missing_required_count"] == 4
    assert len(pack_unconfirmed["evidence_audit"]["top_gaps"]) == 4

    court_checklist = pack_unconfirmed["filing_checklists"][0]
    assert court_checklist["platform_id"] == "court_online"
    assert court_checklist["recommended"] is True
    claims_field = next(f for f in court_checklist["fields"] if f["field_id"] == "litigation_claims")
    facts_field = next(f for f in court_checklist["fields"] if f["field_id"] == "facts_and_reasons")
    assert "[待补充：" in claims_field["value"]
    assert "2,000" not in facts_field["value"]
    assert "500 元" not in claims_field["value"]

    # Confirm ONLY withheld_amount=300 and has_checkout_photos=True (leave deposit_amount unconfirmed!)
    _confirm_facts(
        client,
        sid,
        {
            "withheld_amount": 300,
            "landlord_reason": "normal_wear",
            "contract_has_deduction_term": False,
            "lease_end_date": "2026-05-01",
            "has_checkout_photos": True,
        },
    )

    pack_partial = client.get(f"/api/sessions/{sid}/battle-pack").json()
    confirmed_keys = {f["key"] for f in pack_partial["confirmed_facts"]}
    assert "withheld_amount" in confirmed_keys
    assert "deposit_amount" not in confirmed_keys
    # Confirmed has_checkout_photos gives partial credit (weight 20 * 0.5 = 10)
    assert pack_partial["evidence_audit"]["score"] == 10
    handover_item = next(
        item for item in pack_partial["evidence_audit"]["items"] if item["id"] == "rental_handover_media"
    )
    assert handover_item["status"] == "partial"

    court_claims = next(
        f for f in pack_partial["filing_checklists"][0]["fields"] if f["field_id"] == "litigation_claims"
    )
    court_facts = next(
        f for f in pack_partial["filing_checklists"][0]["fields"] if f["field_id"] == "facts_and_reasons"
    )
    assert "300 元" in court_claims["value"]
    assert "2026-05-01" in court_claims["value"]
    assert "正常使用损耗" in court_facts["value"]
    assert "2,000" not in court_facts["value"]  # unconfirmed deposit_amount MUST stay placeholder

    # Add complete collected evidence + timeline + claims -> score reaches 100 / ready
    ev1, ev2, ev3, ev4, ev5, ev6 = [str(uuid4()) for _ in range(6)]
    _save_workbench(
        client,
        sid,
        evidence=[
            {"id": ev1, "name": "住房租赁合同", "purpose": "证明押金约定", "status": "collected", "attachment_id": None, "notes": "原件完整"},
            {"id": ev2, "name": "押金银行转账凭证", "purpose": "证明已付押金", "status": "collected", "attachment_id": None, "notes": "带电子章"},
            {"id": ev3, "name": "退租交接清房视频与水电表照片", "purpose": "证明房屋无损坏", "status": "collected", "attachment_id": None, "notes": "带时间水印"},
            {"id": ev4, "name": "房东微信拒退押金聊天记录", "purpose": "证明对方无正当理由拒退", "status": "collected", "attachment_id": None, "notes": "录屏保全"},
            {"id": ev5, "name": "房东身份与房产证核验记录", "purpose": "明确被告身份", "status": "collected", "attachment_id": None, "notes": ""},
            {"id": ev6, "name": "水电燃气物业结清账单", "purpose": "证明无欠费", "status": "collected", "attachment_id": None, "notes": ""},
        ],
        timeline=[
            {"id": str(uuid4()), "title": "退租交接完成", "happened_on": "2026-05-01", "notes": "钥匙已交还", "evidence_ids": [ev3], "confirmed": True},
            {"id": str(uuid4()), "title": "签订租赁合同并转押金", "happened_on": "2025-05-01", "notes": "押一付三", "evidence_ids": [ev1, ev2], "confirmed": True},
            {"id": str(uuid4()), "title": "待补充物业最终回执", "happened_on": None, "notes": "下周核对", "evidence_ids": [], "confirmed": False},
        ],
        claims=[
            {
                "id": str(uuid4()),
                "title": "房东无正当理由扣押金应全额退还",
                "gaps": "",
                "links": [
                    {"evidence_id": ev1, "relation": "supports", "locator": "第5条押金条款"},
                    {"evidence_id": ev4, "relation": "opposes", "locator": "房东声称正常磨损要扣钱"},
                ],
            }
        ],
    )

    pack_ready = client.get(f"/api/sessions/{sid}/battle-pack").json()
    audit = pack_ready["evidence_audit"]
    assert audit["score"] == 100
    assert audit["grade"] == "ready"
    assert audit["missing_required_count"] == 0
    assert audit["top_gaps"] == []
    assert "不构成胜诉承诺" in audit["summary"]

    # Timeline sorted ascending with None last
    tl = pack_ready["chronology_index"]["timeline"]
    assert [row["date_label"] for row in tl] == ["2025-05-01", "2026-05-01", "日期待补"]
    assert tl[0]["linked_evidence_labels"] == ["证据 1：住房租赁合同", "证据 2：押金银行转账凭证"]

    # Reverse-linked claims on evidence catalog
    cat = pack_ready["chronology_index"]["evidence_catalog"]
    assert [c["index_label"] for c in cat] == [f"证据 {i}" for i in range(1, 7)]
    assert cat[0]["linked_claims"][0]["relation"] == "supports"
    assert cat[0]["linked_claims"][0]["relation_label"] == "支持"
    assert cat[3]["linked_claims"][0]["relation"] == "opposes"
    assert cat[3]["linked_claims"][0]["relation_label"] == "反驳"


def test_ecommerce_counterfeit_and_labor_scenarios_checklists_and_verified_citations(tmp_path: Path):
    verified_refs = _load_verified_statute_refs()

    # --- E-commerce counterfeit ---
    ecom_client, _, _, _, ecom_sid, _ = _make_consult_case(
        tmp_path / "ecom",
        "我在电商平台买到假货花了120元，商家拒绝退一赔三，有鉴定记录。",
    )
    _confirm_facts(
        ecom_client,
        ecom_sid,
        {
            "issue_type": "consumer_fraud",
            "purchase_amount": 120,
            "has_authentication_evidence": True,
        },
    )
    ecom_pack = ecom_client.get(f"/api/sessions/{ecom_sid}/battle-pack").json()
    assert ecom_pack["detected_scenario"] == "ecommerce_counterfeit"
    assert ecom_pack["effective_scenario"] == "ecommerce_counterfeit"
    platforms = ecom_pack["filing_checklists"]
    assert platforms[0]["platform_id"] == "platform_12315"
    assert platforms[0]["recommended"] is True
    assert platforms[1]["platform_id"] == "court_online"

    # Min 500 yuan treble rule for 120 yuan purchase (120 * 3 = 360 -> min 500, total 620)
    req_field = next(f for f in platforms[0]["fields"] if f["field_id"] == "complaint_requests")
    assert "120 元" in req_field["value"]
    assert "500 元" in req_field["value"]
    assert "620 元" in req_field["value"]
    ent_field = next(f for f in platforms[0]["fields"] if f["field_id"] == "respondent_enterprise")
    assert "证照亮照" in ent_field["value"]

    # --- Labor wage / dismissal ---
    labor_client, _, _, _, labor_sid, _ = _make_consult_case(
        tmp_path / "labor",
        "公司违法单方辞退我，我在公司工作了18个月，月工资10000元，还拖欠上月工资5000元。",
    )
    _confirm_facts(
        labor_client,
        labor_sid,
        {
            "issue_type": "unilateral_dismissal",
            "monthly_wage": 10000,
            "tenure_months": 18,
            "wage_arrears_amount": 5000,
            "termination_date": "2026-06-15",
        },
    )
    labor_pack = labor_client.get(f"/api/sessions/{labor_sid}/battle-pack").json()
    assert labor_pack["detected_scenario"] == "labor_wage_dismissal"
    assert labor_pack["effective_scenario"] == "labor_wage_dismissal"
    labor_platforms = labor_pack["filing_checklists"]
    assert labor_platforms[0]["platform_id"] == "labor_inspection"
    assert labor_platforms[0]["recommended"] is True
    assert labor_platforms[1]["platform_id"] == "court_online"
    labor_req = next(f for f in labor_platforms[0]["fields"] if f["field_id"] == "labor_requests")
    assert "5,000 元" in labor_req["value"]
    assert "N=2" in labor_req["value"]
    assert "20,000 元" in labor_req["value"]
    assert "40,000 元" in labor_req["value"]

    # --- Explicit switching across all 4 scenarios + general ---
    for target in ("rental_deposit", "ecommerce_counterfeit", "labor_wage_dismissal", "general"):
        switched = labor_client.post(
            f"/api/sessions/{labor_sid}/battle-pack",
            json={"scenario": target},
        )
        assert switched.status_code == 200, switched.text
        data = switched.json()
        assert data["requested_scenario"] == target
        assert data["detected_scenario"] == "labor_wage_dismissal"
        assert data["effective_scenario"] == target
        assert data["disclaimer"] == BATTLE_PACK_DISCLAIMER
        assert len(data["documents_and_rebuttals"]["rebuttals"]) in (3, 4)

        # Verify every platform field char_count / over_limit and verified citations
        for checklist in data["filing_checklists"]:
            assert checklist["citations"]
            for citation in checklist["citations"]:
                assert citation["ref"] in _CITATION_SUMMARIES
                assert citation["ref"] in verified_refs
            for field in checklist["fields"]:
                assert field["char_count"] == len(field["value"])
                assert field["over_limit"] is (field["char_count"] > field["char_limit"])
                assert field["fill_tip"]

        for rebuttal in data["documents_and_rebuttals"]["rebuttals"]:
            assert set(rebuttal["scripts"].keys()) == {"mild", "firm", "ultimatum"}
            for ref in rebuttal["citations"]:
                assert ref in verified_refs

    # Invalid scenario or extra JSON field rejected with 422
    assert labor_client.get(f"/api/sessions/{labor_sid}/battle-pack", params={"scenario": "invalid"}).status_code == 422
    assert labor_client.post(f"/api/sessions/{labor_sid}/battle-pack", json={"extra": True}).status_code == 422


def test_general_scenario_auto_detected_for_non_core_playbook(tmp_path: Path):
    client, _, _, _, sid, _ = _make_consult_case(
        tmp_path,
        "我在健身房办了5000元预付卡，门店停业跑路拒绝退还剩余余额。",
    )
    pack = client.get(f"/api/sessions/{sid}/battle-pack").json()
    assert pack["detected_scenario"] == "general"
    assert pack["effective_scenario"] == "general"
    assert pack["filing_checklists"][0]["platform_id"] == "court_online"
    assert pack["filing_checklists"][0]["recommended"] is True
    # Contextual prepaid rebuttals surfaced in general mode
    rebuttal_ids = {item["id"] for item in pack["documents_and_rebuttals"]["rebuttals"]}
    assert "prepaid_no_refund_clause" in rebuttal_ids


# ---------------------------------------------------------------------------
# 3. Redaction Boundary (PII masked, Dates/Amounts/Roles/Orders preserved)
# ---------------------------------------------------------------------------


def test_redaction_toggle_masks_pii_and_preserves_business_fields(tmp_path: Path):
    # Direct unit test of redact_battle_pack_text
    raw = (
        "原告房客于2026-05-01支付399.00元，订单号：202605011234567890，"
        "订单编号：4111111111111111，联系手机13812345678，"
        "身份证号11010519491231002X，邮箱user.test@example.com，"
        "银行卡号6222021234567890123，备用卡4111-1111-1111-1111。"
    )
    redacted, counts = redact_battle_pack_text(raw)
    assert "13812345678" not in redacted
    assert "11010519491231002X" not in redacted
    assert "user.test@example.com" not in redacted
    assert "6222021234567890123" not in redacted
    assert "4111-1111-1111-1111" not in redacted
    assert "[手机号已隐藏]" in redacted
    assert "[身份证号已隐藏]" in redacted
    assert "[邮箱已隐藏]" in redacted
    assert "[银行卡号已隐藏]" in redacted
    # Preserved business data
    assert "2026-05-01" in redacted
    assert "399.00元" in redacted
    assert "原告房客" in redacted
    assert "订单号：202605011234567890" in redacted
    assert "订单编号：4111111111111111" in redacted
    assert counts == {
        "phone_matches": 1,
        "national_id_matches": 1,
        "email_matches": 1,
        "bank_card_matches": 2,
    }

    # End-to-end API toggle test (redact=True vs redact=False)
    client, _, _, _, sid, _ = _make_consult_case(
        tmp_path,
        "押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。",
    )
    ev_id = str(uuid4())
    _save_workbench(
        client,
        sid,
        evidence=[
            {
                "id": ev_id,
                "name": "转账与沟通记录",
                "purpose": "订单号：202605011234567890，房东手机13900001111，银行卡6222021234567890123",
                "status": "collected",
                "attachment_id": None,
                "notes": "身份证110101199001011234，邮箱landlord@example.com，2026-05-01付2000元",
            }
        ],
    )
    _save_doc_version(
        client,
        sid,
        title="退押催告函",
        body="请于2026-05-10前联系13900001111或发邮件至landlord@example.com退还500元至银行卡6222021234567890123。",
        metadata={"output_format": "document", "notice": "模板草稿", "missing_fields": ["房东地址"]},
    )

    masked = client.get(f"/api/sessions/{sid}/battle-pack", params={"redact": True}).json()
    masked_dump = json.dumps(masked, ensure_ascii=False)
    assert masked["redacted"] is True
    assert "13900001111" not in masked_dump
    assert "110101199001011234" not in masked_dump
    assert "landlord@example.com" not in masked_dump
    assert "6222021234567890123" not in masked_dump
    assert "订单号：202605011234567890" in masked_dump
    assert "2026-05-10" in masked_dump
    assert "500元" in masked_dump
    assert masked["redaction_summary"]["phone_matches"] >= 1
    assert masked["redaction_summary"]["national_id_matches"] >= 1
    assert masked["redaction_summary"]["email_matches"] >= 1
    assert masked["redaction_summary"]["bank_card_matches"] >= 1

    unmasked = client.get(f"/api/sessions/{sid}/battle-pack", params={"redact": False}).json()
    unmasked_dump = json.dumps(unmasked, ensure_ascii=False)
    assert unmasked["redacted"] is False
    assert "13900001111" in unmasked_dump
    assert "110101199001011234" in unmasked_dump
    assert "landlord@example.com" in unmasked_dump
    assert "6222021234567890123" in unmasked_dump


# ---------------------------------------------------------------------------
# 4. has_ai_content Detection, Zero LLM Calls & Drain Compatibility
# ---------------------------------------------------------------------------


def test_has_ai_content_distinguishes_fake_local_degraded_vs_ai_turns_and_drafts(tmp_path: Path):
    client, _, _, store, sid, _ = _make_consult_case(
        tmp_path,
        "押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。",
    )
    # 1. FakeProvider turn -> has_ai_content is False
    pack_fake = client.get(f"/api/sessions/{sid}/battle-pack").json()
    assert pack_fake["has_ai_content"] is False
    assert pack_fake["ai_disclosure"] is None

    # 2. Local fact review turn -> still False
    _confirm_facts(client, sid, {"withheld_amount": 500})
    pack_local = client.get(f"/api/sessions/{sid}/battle-pack").json()
    assert pack_local["has_ai_content"] is False

    # 3. Degraded real-provider turn -> still False
    session = store.require_session(sid)
    latest_turn = store.list_turns(sid)[-1]
    degraded_turn_id = str(uuid4())
    degraded_resp = dict(latest_turn.response)
    degraded_resp["turn_id"] = degraded_turn_id
    degraded_resp["degraded"] = True
    degraded_resp["usage"] = {
        **latest_turn.response["usage"],
        "provider": "deepseek",
        "model": "deepseek-chat",
        "total_tokens": 0,
    }
    store.persist_session_turn(
        ConsultationCommitCommand(
            owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
            session_id=sid,
            session=SessionUpdateCommand(
                scenario_id=session.scenario_id,
                facts=session.facts,
                followup_round=session.followup_round,
                status=session.status,
                jurisdiction=session.jurisdiction,
            ),
            turn=TurnWriteCommand(
                turn_id=degraded_turn_id,
                user_message="降级测试轮次",
                facts=session.facts,
                rule_matches=(),
                response=degraded_resp,
                provider_name="deepseek",
                provider_model="deepseek-chat",
            ),
            expected_latest_turn_id=latest_turn.id,
        )
    )
    pack_degraded = client.get(f"/api/sessions/{sid}/battle-pack").json()
    assert pack_degraded["has_ai_content"] is False

    # 4. Saved workbench document with AI drafting marker -> has_ai_content becomes True
    _save_doc_version(
        client,
        sid,
        title="AI起草退押函",
        body="【起草方式】AI智能起草\n请于3日内退还押金500元。",
        metadata={"output_format": "document", "notice": "AI辅助起草提示", "missing_fields": []},
    )
    pack_ai_draft = client.get(f"/api/sessions/{sid}/battle-pack").json()
    assert pack_ai_draft["has_ai_content"] is True
    assert pack_ai_draft["ai_disclosure"] == AI_DISCLOSURE_LABEL
    assert pack_ai_draft["documents_and_rebuttals"]["latest_version"]["is_ai_draft"] is True

    # 5. Separate case with non-degraded real-provider turn (deepseek) -> has_ai_content is True
    client2, _, _, store2, sid2, turn2 = _make_consult_case(
        tmp_path / "ai_turn",
        "押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。",
    )
    session2 = store2.require_session(sid2)
    base_turn = store2.list_turns(sid2)[-1]
    ai_turn_id = str(uuid4())
    ai_resp = dict(base_turn.response)
    ai_resp["turn_id"] = ai_turn_id
    ai_resp["degraded"] = False
    ai_resp["usage"] = {
        **base_turn.response["usage"],
        "provider": "deepseek",
        "model": "deepseek-chat",
        "input_tokens": 200,
        "output_tokens": 120,
        "total_tokens": 320,
    }
    store2.persist_session_turn(
        ConsultationCommitCommand(
            owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
            session_id=sid2,
            session=SessionUpdateCommand(
                scenario_id=session2.scenario_id,
                facts=session2.facts,
                followup_round=session2.followup_round,
                status=session2.status,
                jurisdiction=session2.jurisdiction,
            ),
            turn=TurnWriteCommand(
                turn_id=ai_turn_id,
                user_message="请帮我分析",
                facts=session2.facts,
                rule_matches=(),
                response=ai_resp,
                provider_name="deepseek",
                provider_model="deepseek-chat",
            ),
            expected_latest_turn_id=turn2,
        )
    )
    pack_ai_turn = client2.get(f"/api/sessions/{sid2}/battle-pack").json()
    assert pack_ai_turn["has_ai_content"] is True
    assert pack_ai_turn["ai_disclosure"] == AI_DISCLOSURE_LABEL
    assert pack_ai_turn["documents_and_rebuttals"]["latest_version"] is None


def test_battle_pack_zero_llm_calls_and_drain_readonly_compatibility(tmp_path: Path, monkeypatch):
    client, app, pipeline, _, sid, _ = _make_consult_case(
        tmp_path,
        "押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。",
    )

    async def forbidden(*args, **kwargs):
        raise AssertionError("Battle pack must never call LLM")

    monkeypatch.setattr(pipeline.provider, "extract_facts", forbidden)
    monkeypatch.setattr(pipeline.provider, "compose_grounded_answer", forbidden)

    # Enable graceful shutdown drain mode -> read-only battle pack GET & POST must keep working
    begin_drain(app, reason="test-drain")
    try:
        res_get = client.get(f"/api/sessions/{sid}/battle-pack")
        assert res_get.status_code == 200, res_get.text
        res_post = client.post(
            f"/api/sessions/{sid}/battle-pack",
            json={"scenario": "rental_deposit", "redact": True},
        )
        assert res_post.status_code == 200, res_post.text
        assert res_get.json()["snapshot_fingerprint"] == res_post.json()["snapshot_fingerprint"]
    finally:
        reset_drain(app)


def test_reminders_versions_count_over_limit_and_keyword_fallback_scenario(tmp_path: Path):
    client, _, _, store, sid, _ = _make_consult_case(
        tmp_path,
        "押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。",
    )
    # Save reminders (out of date order, with PII) and many verbose evidence items to trigger over_limit
    long_evidence = [
        {
            "id": str(uuid4()),
            "name": f"详细证据材料第{i}份",
            "purpose": "用于证明租赁合同履行及无正当理由拒退押金的全部关键经过" * 4,
            "status": "collected",
            "attachment_id": None,
            "notes": "",
        }
        for i in range(1, 16)
    ]
    _save_workbench(
        client,
        sid,
        evidence=long_evidence,
        reminders=[
            {"id": str(uuid4()), "title": "联系房东13812345678", "date": "2026-12-10", "done": False},
            {"id": str(uuid4()), "title": "提交网上立案", "date": "2026-12-05", "done": False},
        ],
    )
    _save_doc_version(client, sid, title="第一稿", body="正文一")
    _save_doc_version(client, sid, title="第二稿", body="正文二")

    pack = client.get(f"/api/sessions/{sid}/battle-pack").json()
    assert pack["document_versions_count"] == 2
    assert pack["documents_and_rebuttals"]["latest_version"]["title"] == "第二稿"
    assert [r["date"] for r in pack["reminders"]] == ["2026-12-05", "2026-12-10"]
    assert "13812345678" not in pack["reminders"][1]["title"]
    assert "[手机号已隐藏]" in pack["reminders"][1]["title"]

    # Evidence list field exceeds char_limit -> over_limit is True
    court_ev = next(
        f for f in pack["filing_checklists"][0]["fields"] if f["field_id"] == "evidence_list"
    )
    assert court_ev["char_count"] == len(court_ev["value"])
    assert court_ev["char_count"] > court_ev["char_limit"]
    assert court_ev["over_limit"] is True

    # Keyword-based auto-detection when session.scenario_id is None
    with store._connect() as conn:
        conn.execute("UPDATE sessions SET scenario_id = NULL WHERE id = ?", (sid,))
        conn.commit()
    pack_kw = client.get(f"/api/sessions/{sid}/battle-pack").json()
    assert pack_kw["detected_scenario"] == "rental_deposit"
    assert pack_kw["effective_scenario"] == "rental_deposit"
