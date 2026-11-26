"""Comprehensive tests for deterministic legal calculator suite and API."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.tools.calculators import (
    _STATUTE_CATALOG,
    InterestDeadlineCalculatorRequest,
    calculate_interest_and_deadline,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_all_calculator_statute_citations_exist_in_verified_legal_library() -> None:
    library_path = (
        PROJECT_ROOT / "data" / "legal_library" / "2026-10-25" / "machine-statutes.jsonl"
    )
    existing: set[tuple[str, str]] = set()
    existing_refs: set[str] = set()
    with library_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            rec = json.loads(line)
            existing.add((rec["law_name"], rec["article_no"]))
            existing_refs.add(f"{rec['law_short']}.{rec['article_no']}")

    for ref, entry in _STATUTE_CATALOG.items():
        assert (entry["law_name"], entry["article_no"]) in existing, (
            f"Missing verified statute in legal library: {ref} -> {entry}"
        )
        assert ref in existing_refs, f"Short ref mismatch in legal library: {ref}"


def test_get_jurisdictions_returns_31_provinces_publicly(client: TestClient) -> None:
    response = client.get("/api/tools/calculators/jurisdictions")
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    data = response.json()
    assert data["count"] == 31
    assert data["default_code"] == "CN"
    assert len(data["items"]) == 31
    by_code = {item["code"]: item for item in data["items"]}
    assert by_code["CN-BJ"]["small_claim_threshold_yuan"] == 94207
    assert by_code["CN-SH"]["small_claim_threshold_yuan"] == 85942
    assert by_code["CN-GD"]["small_claim_threshold_yuan"] == 55400
    assert by_code["CN-BJ"]["agreed_small_claim_max_yuan"] == 376826.0
    assert by_code["CN-BJ"]["as_of"] == "2025"


def test_labor_calculator_n_n_plus_1_2n_overtime_and_leave(
    client: TestClient,
) -> None:
    # 2 years 4 months -> N = 2.5; 2 years 6 months -> N = 3.0
    r_half = client.post(
        "/api/tools/calculators/labor",
        json={
            "monthly_wage": 10000,
            "work_months": 28,
            "termination_type": "n",
            "unwritten_contract_months": 5,
            "weekday_overtime_hours": 10,
            "weekend_overtime_hours": 8,
            "holiday_overtime_hours": 8,
            "unused_annual_leave_days": 5,
        },
    )
    assert r_half.status_code == 200, r_half.text
    d = r_half.json()
    assert d["summary"]["statutory_n_months"] == 2.5
    assert d["summary"]["severance_yuan"] == 25000.0
    assert d["summary"]["double_wage_diff_yuan"] == 50000.0
    # Hourly = 10000 / 21.75 / 8 = 57.471264...
    # wd: 57.471264 * 1.5 * 10 = 862.07; we: *2*8 = 919.54; hd: *3*8 = 1379.31 -> 3160.92
    assert d["summary"]["overtime_yuan"] == 3160.92
    # Annual leave extra 200%: (10000 / 21.75) * 2 * 5 = 4597.70
    assert d["summary"]["annual_leave_extra_yuan"] == 4597.70
    assert d["total_yuan"] == round(25000.0 + 50000.0 + 3160.92 + 4597.70, 2)
    assert d["disclaimer"]
    assert {item["ref"] for item in d["legal_basis"]} >= {
        "劳动合同法.第四十七条",
        "劳动合同法.第八十二条",
        "劳动法.第四十四条",
        "职工带薪年休假条例.第五条",
    }

    # 2 years 6 months -> N = 3.0, 2N -> 60,000
    r_2n = client.post(
        "/api/tools/calculators/labor",
        json={
            "monthly_wage": 10000,
            "work_months": 30,
            "termination_type": "2n",
        },
    )
    assert r_2n.status_code == 200
    assert r_2n.json()["summary"]["statutory_n_months"] == 3.0
    assert r_2n.json()["summary"]["severance_yuan"] == 60000.0


def test_labor_calculator_three_times_cap_and_12_year_limit(
    client: TestClient,
) -> None:
    # Local avg wage 10,000 -> 3x cap = 30,000; 15 years -> capped at 12 years
    # N+1: notice pay (50,000) is NOT capped by 3x rule!
    resp = client.post(
        "/api/tools/calculators/labor",
        json={
            "monthly_wage": 50000,
            "work_years": 15,
            "termination_type": "n_plus_1",
            "local_avg_monthly_wage": 10000,
            "apply_three_times_cap": True,
        },
    )
    assert resp.status_code == 200, resp.text
    s = resp.json()["summary"]
    assert s["three_times_cap_applied"] is True
    assert s["effective_wage_base_yuan"] == 30000.0
    assert s["statutory_n_months"] == 15.0
    assert s["effective_n_months"] == 12.0
    assert s["notice_pay_yuan"] == 50000.0
    assert s["severance_yuan"] == 30000.0 * 12 + 50000.0

    # Turn cap switch OFF
    uncapped = client.post(
        "/api/tools/calculators/labor",
        json={
            "monthly_wage": 50000,
            "work_years": 15,
            "termination_type": "n",
            "local_avg_monthly_wage": 10000,
            "apply_three_times_cap": False,
        },
    )
    assert uncapped.status_code == 200
    assert uncapped.json()["summary"]["three_times_cap_applied"] is False
    assert uncapped.json()["summary"]["severance_yuan"] == 750000.0

    # Auto-lookup avg wage via jurisdiction="北京" (monthly ~15701.08 -> 3x ~47103.24)
    bj = client.post(
        "/api/tools/calculators/labor",
        json={
            "monthly_wage": 60000,
            "work_years": 14,
            "termination_type": "n",
            "jurisdiction": "北京",
        },
    )
    assert bj.status_code == 200
    bj_s = bj.json()["summary"]
    assert bj_s["jurisdiction_code"] == "CN-BJ"
    assert bj_s["three_times_cap_applied"] is True
    assert bj_s["effective_n_months"] == 12.0


def test_consumer_fraud_food_safety_and_prepaid_calculators(
    client: TestClient,
) -> None:
    # Consumer fraud floor 500
    fraud_small = client.post(
        "/api/tools/calculators/consumer",
        json={"mode": "consumer_fraud", "purchase_amount": 100},
    )
    assert fraud_small.status_code == 200
    fs = fraud_small.json()["summary"]
    assert fs["minimum_floor_applied"] is True
    assert fs["punitive_yuan"] == 500.0
    assert fs["total_yuan"] == 600.0

    # Consumer fraud above floor
    fraud_large = client.post(
        "/api/tools/calculators/consumer",
        json={"mode": "consumer_fraud", "purchase_amount": 1000},
    )
    assert fraud_large.status_code == 200
    assert fraud_large.json()["summary"]["punitive_yuan"] == 3000.0
    assert fraud_large.json()["summary"]["total_yuan"] == 4000.0

    # Food safety floor 1000
    food_small = client.post(
        "/api/tools/calculators/consumer",
        json={"mode": "food_safety", "purchase_amount": 45},
    )
    assert food_small.status_code == 200
    fds = food_small.json()["summary"]
    assert fds["minimum_floor_applied"] is True
    assert fds["punitive_yuan"] == 1000.0
    assert fds["total_yuan"] == 1045.0

    # Food safety 3x actual_loss beats 10x price
    food_loss = client.post(
        "/api/tools/calculators/consumer",
        json={"mode": "food_safety", "purchase_amount": 80, "actual_loss": 2000},
    )
    assert food_loss.status_code == 200
    fdl = food_loss.json()["summary"]
    assert fdl["punitive_basis"] == "loss_3x"
    assert fdl["punitive_yuan"] == 6000.0
    assert fdl["total_yuan"] == 80.0 + 2000.0 + 6000.0

    # Prepaid card dual methodology: 20 sessions paid 2000 (100/session discounted),
    # original unit price 200/session, used 5 sessions:
    # Merchant fault (Art 18): 2000 - 5*100 = 1500
    # Consumer fault (Art 19): 2000 - 5*200 = 1000
    prepaid = client.post(
        "/api/tools/calculators/consumer",
        json={
            "mode": "prepaid_refund",
            "paid_amount": 2000,
            "total_sessions": 20,
            "used_sessions": 5,
            "original_unit_price": 200,
            "fault_party": "both",
        },
    )
    assert prepaid.status_code == 200, prepaid.text
    ps = prepaid.json()["summary"]
    assert ps["merchant_fault_refund_yuan"] == 1500.0
    assert ps["consumer_fault_refund_yuan"] == 1000.0

    # Prepaid gift ratio: pay 1000 + gift 250 (ratio 0.8), used_original_value 500
    # Merchant fault: 1000 - 500*0.8 = 600; Consumer fault: 1000 - 500 = 500
    prepaid_gift = client.post(
        "/api/tools/calculators/consumer",
        json={
            "mode": "prepaid_refund",
            "paid_amount": 1000,
            "gift_amount": 250,
            "used_original_value": 500,
            "fault_party": "consumer",
        },
    )
    assert prepaid_gift.status_code == 200
    pgs = prepaid_gift.json()["summary"]
    assert pgs["merchant_fault_refund_yuan"] == 600.0
    assert pgs["consumer_fault_refund_yuan"] == 500.0
    assert prepaid_gift.json()["total_yuan"] == 500.0


@pytest.mark.parametrize(
    ("claim_amount", "expected_full"),
    [
        (5000, 50.0),
        (10000, 50.0),
        (50000, 1050.0),
        (100000, 2300.0),
        (200000, 4300.0),
        (500000, 8800.0),
        (1000000, 13800.0),
        (2000000, 22800.0),
    ],
)
def test_litigation_fee_property_progressive_brackets(
    client: TestClient,
    claim_amount: float,
    expected_full: float,
) -> None:
    resp = client.post(
        "/api/tools/calculators/litigation-fee",
        json={
            "case_type": "property",
            "claim_amount": claim_amount,
            "procedure": "ordinary",
        },
    )
    assert resp.status_code == 200, resp.text
    s = resp.json()["summary"]
    assert s["full_fee_yuan"] == expected_full
    assert s["half_fee_yuan"] == round(expected_full / 2, 2)
    assert s["payable_fee_yuan"] == expected_full


def test_litigation_fee_half_reduction_labor_and_small_claim_linkage(
    client: TestClient,
) -> None:
    # Labor dispute: 10 yuan full, 5 yuan half
    labor_fee = client.post(
        "/api/tools/calculators/litigation-fee",
        json={"case_type": "labor", "claim_amount": 120000, "procedure": "summary"},
    )
    assert labor_fee.status_code == 200
    assert labor_fee.json()["summary"]["full_fee_yuan"] == 10.0
    assert labor_fee.json()["summary"]["payable_fee_yuan"] == 5.0

    # Beijing small-claim thresholds: 50% = 94,207; 200% = 376,826
    r_mandatory = client.post(
        "/api/tools/calculators/litigation-fee",
        json={
            "case_type": "property",
            "claim_amount": 80000,
            "procedure": "small_claim",
            "jurisdiction": "北京",
        },
    )
    assert r_mandatory.status_code == 200
    sm = r_mandatory.json()["summary"]
    assert sm["payable_fee_yuan"] == 900.0  # (50 + 70000*0.025)/2 = 1800/2
    assert sm["small_claim"]["eligibility"] == "mandatory_eligible"
    assert sm["small_claim"]["mandatory_threshold_yuan"] == 94207.0

    # Agreed interval (50% - 200%)
    r_agreed = client.post(
        "/api/tools/calculators/litigation-fee",
        json={
            "case_type": "property",
            "claim_amount": 150000,
            "procedure": "mediation_or_withdrawal",
            "jurisdiction": "北京",
        },
    )
    assert r_agreed.status_code == 200
    assert r_agreed.json()["summary"]["small_claim"]["eligibility"] == "agreed_eligible"

    # Exceeds 200%
    r_exceeds = client.post(
        "/api/tools/calculators/litigation-fee",
        json={
            "case_type": "property",
            "claim_amount": 500000,
            "procedure": "ordinary",
            "jurisdiction": "深圳",
        },
    )
    assert r_exceeds.status_code == 200
    assert r_exceeds.json()["summary"]["small_claim"]["jurisdiction_code"] == "CN-GD"
    assert r_exceeds.json()["summary"]["small_claim"]["eligibility"] == "exceeds_small_claim"


def test_interest_penalty_and_statutory_deadlines(client: TestClient) -> None:
    resp = client.post(
        "/api/tools/calculators/interest-deadline",
        json={
            "principal_yuan": 100000,
            "annual_rate_pct": 3.65,
            "start_date": "2026-01-01",
            "end_date": "2026-04-11",  # 100 days -> 1000.00 yuan
            "agreed_penalty_yuan": 2000,
            "actual_loss_yuan": 1000,
            "deadline_type": "civil_general_3y",
            "event_date": "2024-02-29",
            "as_of_date": "2026-02-28",
        },
    )
    assert resp.status_code == 200, resp.text
    s = resp.json()["summary"]
    assert s["overdue_days"] == 100
    assert s["interest_yuan"] == 1000.0
    assert s["principal_plus_interest_yuan"] == 101000.0
    assert s["penalty_30pct_threshold_yuan"] == 1300.0
    assert s["penalty_excessive_risk"] is True
    assert s["deadline"]["deadline_date"] == "2027-02-28"
    assert s["deadline"]["status"] == "active"
    assert s["deadline"]["remaining_days"] == 365

    # Test urgent / due_today / expired statuses directly
    urgent = calculate_interest_and_deadline(
        InterestDeadlineCalculatorRequest(
            deadline_type="online_return_7d",
            event_date=date(2026, 8, 1),
            as_of_date=date(2026, 8, 5),
        )
    )
    assert urgent["summary"]["deadline"]["status"] == "urgent"
    assert urgent["summary"]["deadline"]["remaining_days"] == 3

    expired = calculate_interest_and_deadline(
        InterestDeadlineCalculatorRequest(
            deadline_type="durable_goods_defect_6m",
            event_date=date(2025, 1, 15),
            as_of_date=date(2025, 7, 16),
        )
    )
    assert expired["summary"]["deadline"]["status"] == "expired"
    assert expired["summary"]["deadline"]["remaining_days"] == -1


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/tools/calculators/labor", {"monthly_wage": -100}),
        ("/api/tools/calculators/labor", {"monthly_wage": 5000, "unwritten_contract_months": 12}),
        ("/api/tools/calculators/labor", {"monthly_wage": 5000, "extra_field": 1}),
        ("/api/tools/calculators/consumer", {"mode": "consumer_fraud"}),
        ("/api/tools/calculators/consumer", {"mode": "prepaid_refund", "paid_amount": 1000}),
        (
            "/api/tools/calculators/consumer",
            {
                "mode": "prepaid_refund",
                "paid_amount": 1000,
                "total_sessions": 10,
                "used_sessions": 12,
            },
        ),
        ("/api/tools/calculators/litigation-fee", {"claim_amount": -1}),
        ("/api/tools/calculators/interest-deadline", {}),
        (
            "/api/tools/calculators/interest-deadline",
            {"principal_yuan": 10000, "start_date": "2026-05-10", "end_date": "2026-05-01"},
        ),
        (
            "/api/tools/calculators/interest-deadline",
            {"deadline_type": "labor_arbitration_1y"},
        ),
    ],
)
def test_calculator_invalid_inputs_return_422(
    client: TestClient,
    path: str,
    body: dict,
) -> None:
    assert client.post(path, json=body).status_code == 422


def test_calculators_require_csrf_in_production_and_consume_zero_quota() -> None:
    from tests.test_auth_api import ORIGIN, _client, _register_and_verify

    prod_client, mailer = _client()
    # GET jurisdictions is public
    assert prod_client.get("/api/tools/calculators/jurisdictions").status_code == 200

    # POST endpoints require auth + CSRF in production mode
    post_cases = [
        ("/api/tools/calculators/labor", {"monthly_wage": 8000, "work_years": 2}),
        ("/api/tools/calculators/consumer", {"mode": "consumer_fraud", "purchase_amount": 500}),
        ("/api/tools/calculators/litigation-fee", {"case_type": "property", "claim_amount": 30000, "jurisdiction": "上海"}),
        ("/api/tools/calculators/interest-deadline", {"principal_yuan": 10000, "overdue_days": 30}),
    ]
    for path, body in post_cases:
        assert prod_client.post(path, headers={"Origin": ORIGIN}, json=body).status_code == 401

    _register_and_verify(prod_client, mailer)
    prod_client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": "user@example.com", "password": "password-12345"},
    )
    headers = {
        "Origin": ORIGIN,
        "X-CSRF-Token": prod_client.get("/api/auth/csrf").json()["csrf_token"],
    }
    before_quota = prod_client.get("/api/auth/me").json()["quota"]
    for path, body in post_cases:
        assert prod_client.post(path, headers={"Origin": ORIGIN}, json=body).status_code == 403
        assert prod_client.post(path, headers=headers, json=body).status_code == 200
    assert prod_client.get("/api/auth/me").json()["quota"] == before_quota
