"""Tests for official channel router, 12315/12345/labor forms, elements-style pleadings,
and opponent objection rebuttal matrix.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import get_args

import pytest
import yaml

from app.tools.channels import DisputeType
from app.tools.objections import OBJECTION_CATEGORIES, OBJECTION_ITEMS
from tests.test_case_management import case  # noqa: F401


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_verified_statute_refs() -> set[str]:
    refs: set[str] = set()
    seed_path = PROJECT_ROOT / "data" / "seed_statutes.yaml"
    for item in yaml.safe_load(seed_path.read_text(encoding="utf-8"))["statutes"]:
        refs.add(f"{item['law_short']}.{item['article_no']}")
    ml_path = PROJECT_ROOT / "data" / "legal_library" / "2026-10-25" / "machine-statutes.jsonl"
    for line in ml_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        short = rec.get("law_short") or rec.get("law_name")
        refs.add(f"{short}.{rec['article_no']}")
    return refs


ALL_DISPUTE_TYPES = list(get_args(DisputeType))


@pytest.mark.parametrize("dispute_type", ALL_DISPUTE_TYPES)
def test_channel_route_all_dispute_types_and_verified_citations(case, dispute_type):
    client, _, _, _ = case
    verified_refs = _load_verified_statute_refs()

    payload = {
        "dispute_type": dispute_type,
        "amount_yuan": 8800,
        "jurisdiction": "北京",
        "claimant_name": "张三",
        "respondent_name": "示例科技有限公司",
        "facts_summary": "2026年10月1日签订合同并付款8800元，对方违约拒不处理。",
        "claims_summary": "请求退还并支付8800元。",
    }
    response = client.post("/api/tools/channels/route", json=payload)
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["dispute_type"] == dispute_type
    assert data["dispute_label"]
    assert data["jurisdiction_label"] == "北京市"
    assert isinstance(data["small_claim_threshold_yuan"], (int, float))
    assert data["small_claim_threshold_yuan"] > 0

    ladder = data["escalation_ladder"]
    assert len(ladder) >= 3
    for idx, step in enumerate(ladder, 1):
        assert step["step"] == idx
        assert step["name"] and step["channel"] and step["hotline_or_portal"]
        assert step["when_to_use"] and step["time_limit_hint"]
        assert isinstance(step["materials_needed"], list) and step["materials_needed"]

    assert isinstance(data["entity_lookup_guide"], list) and len(data["entity_lookup_guide"]) >= 2

    forms = data["complaint_form_fields"]
    assert isinstance(forms, list) and len(forms) >= 2
    for form in forms:
        assert form["platform"]
        assert isinstance(form["fields"], list) and form["fields"]
        for field in form["fields"]:
            assert field["label"] and field["value"] and field["hint"]

    pleading = data["pleading_template"]
    expected_doc_type = (
        "labor_arbitration"
        if dispute_type in {"labor_termination", "overtime_pay"}
        else "civil_elements_complaint"
    )
    assert pleading["doc_type"] == expected_doc_type
    assert pleading["title"] and pleading["subtitle"] and pleading["disclaimer"]
    assert isinstance(pleading["sections"], list) and len(pleading["sections"]) >= 4
    rendered_values = "\n".join(
        row["value"]
        for sec in pleading["sections"]
        for row in sec["rows"]
    )
    assert "张三" in rendered_values
    assert "示例科技有限公司" in rendered_values
    assert "8,800 元" in rendered_values

    citations = data["citations"]
    assert len(citations) >= 3
    for citation in citations:
        assert citation["ref"] in verified_refs, f"Unverified citation ref: {citation['ref']}"
        assert citation["summary"]

    assert "no-store" in response.headers["cache-control"]


def test_channel_route_jurisdiction_resolution_variants(case):
    client, _, _, _ = case

    # Prefix match on district string
    res_district = client.post(
        "/api/tools/channels/route",
        json={"dispute_type": "deposit_deduction", "amount_yuan": 5000, "jurisdiction": "上海市浦东新区"},
    )
    assert res_district.status_code == 200
    data_district = res_district.json()
    assert data_district["jurisdiction_label"] == "上海市"
    assert data_district["small_claim_threshold_yuan"] and data_district["small_claim_threshold_yuan"] > 0

    # No jurisdiction supplied -> national fallback with None threshold
    res_none = client.post(
        "/api/tools/channels/route",
        json={"dispute_type": "return_refused"},
    )
    assert res_none.status_code == 200
    data_none = res_none.json()
    assert data_none["small_claim_threshold_yuan"] is None
    assert "全国" in data_none["jurisdiction_label"]


@pytest.mark.parametrize(
    "bad_body",
    [
        {"dispute_type": "unknown_type"},
        {"dispute_type": "deposit_deduction", "amount_yuan": -1},
        {"dispute_type": "deposit_deduction", "extra_field": 1},
        {"dispute_type": "deposit_deduction", "claimant_name": "a\nb"},
        {"dispute_type": "deposit_deduction", "facts_summary": "x\x00y"},
        {"dispute_type": "deposit_deduction", "facts_summary": "sk-notarealkey1234567890"},
    ],
)
def test_channel_route_rejects_invalid_and_secret_inputs(case, bad_body):
    client, _, _, _ = case
    assert client.post("/api/tools/channels/route", json=bad_body).status_code == 422


def test_objections_catalog_categories_search_and_verified_citations(case):
    client, _, _, _ = case
    verified_refs = _load_verified_statute_refs()

    res = client.get("/api/tools/objections")
    assert res.status_code == 200, res.text
    data = res.json()
    assert len(data["items"]) >= 16
    assert data["categories"][0] == {"id": "all", "label": "全部场景"}

    expected_categories = {"rental", "labor", "ecommerce", "prepaid", "food", "property", "general"}
    assert expected_categories.issubset({c["id"] for c in data["categories"]})
    assert expected_categories.issubset({item["category"] for item in data["items"]})

    seen_ids: set[str] = set()
    for item in data["items"]:
        assert item["id"] not in seen_ids
        seen_ids.add(item["id"])
        assert item["category_label"]
        assert item["objection_quote"] and item["legal_flaw"] and item["trap_warning"]
        assert set(item["scripts"].keys()) == {"mild", "firm", "ultimatum"}
        assert all(item["scripts"][tier].strip() for tier in ("mild", "firm", "ultimatum"))
        assert item["citations"]
        for ref in item["citations"]:
            assert ref in verified_refs, f"Unverified objection citation: {ref}"

    # Filter by category
    res_labor = client.get("/api/tools/objections", params={"category": "labor"})
    assert res_labor.status_code == 200
    labor_items = res_labor.json()["items"]
    assert len(labor_items) >= 3
    assert all(item["category"] == "labor" for item in labor_items)

    # Search keyword
    res_q = client.get("/api/tools/objections", params={"q": "拆封"})
    assert res_q.status_code == 200
    q_items = res_q.json()["items"]
    assert q_items and any("拆封" in item["objection_quote"] for item in q_items)

    # Reject control characters / secrets in q
    assert client.get("/api/tools/objections", params={"q": "sk-notarealkey1234567890"}).status_code == 422


def test_channel_route_requires_auth_csrf_and_uses_zero_quota_while_objections_is_public():
    from tests.test_auth_api import ORIGIN, _client, _register_and_verify

    client, mailer = _client()
    body = {"dispute_type": "overtime_pay", "amount_yuan": 12000, "jurisdiction": "广东"}

    # Public read-only objections works without login
    assert client.get("/api/tools/objections").status_code == 200
    # Channel route requires write principal
    assert client.post("/api/tools/channels/route", headers={"Origin": ORIGIN}, json=body).status_code == 401

    _register_and_verify(client, mailer)
    client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": "user@example.com", "password": "password-12345"},
    )
    csrf = client.get("/api/auth/csrf").json()["csrf_token"]
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
    before_quota = client.get("/api/auth/me").json()["quota"]

    assert client.post("/api/tools/channels/route", headers={"Origin": ORIGIN}, json=body).status_code == 403
    assert client.post("/api/tools/channels/route", headers=headers | {"Origin": "https://evil.example"}, json=body).status_code == 403
    ok = client.post("/api/tools/channels/route", headers=headers, json=body)
    assert ok.status_code == 200, ok.text
    assert ok.json()["jurisdiction_label"] == "广东省"
    assert client.get("/api/auth/me").json()["quota"] == before_quota


def test_channels_and_objections_never_call_llm(case, monkeypatch):
    client, pipeline, _, _ = case

    async def forbidden(*args, **kwargs):
        raise AssertionError("No LLM calls allowed")

    monkeypatch.setattr(pipeline.provider, "extract_facts", forbidden)
    monkeypatch.setattr(pipeline.provider, "compose_grounded_answer", forbidden)

    assert client.post("/api/tools/channels/route", json={"dispute_type": "prepaid_card"}).status_code == 200
    assert client.get("/api/tools/objections", params={"category": "prepaid"}).status_code == 200
    assert len(OBJECTION_CATEGORIES) == 8 and len(OBJECTION_ITEMS) >= 16
