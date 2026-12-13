"""Tests for Pre-Signing Contract Risk Check 2.0 (30+ rules + missing clause checks)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from app.tools.contracts import CONTRACT_TYPES, MISSING_CLAUSE_CHECKS, RISK_RULES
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


def test_contract_v2_rule_inventory_and_all_citations_verified():
    verified_refs = _load_verified_statute_refs()
    assert len(RISK_RULES) >= 30
    assert len({r.rule_id for r in RISK_RULES}) == len(RISK_RULES)
    assert len({c.clause_id for c in MISSING_CLAUSE_CHECKS}) == len(MISSING_CLAUSE_CHECKS)

    expected_types = {"general", "rental", "labor", "renovation", "lending", "prepaid"}
    assert {t["id"] for t in CONTRACT_TYPES} == expected_types
    assert {r.category for r in RISK_RULES} == expected_types
    assert {c.category for c in MISSING_CLAUSE_CHECKS} == expected_types

    for rule in RISK_RULES:
        assert rule.citation in verified_refs, f"Unverified risk rule citation: {rule.rule_id} -> {rule.citation}"
        assert rule.suggested_replacement.strip()
        assert rule.severity in {"high", "medium"}

    for check in MISSING_CLAUSE_CHECKS:
        assert check.citation in verified_refs, f"Unverified missing clause citation: {check.clause_id} -> {check.citation}"
        assert check.suggested_clause.strip()
        assert check.importance in {"high", "medium"}


def test_contract_v2_backwards_compatibility_default_general(case):
    client, _, _, _ = case
    neutral = client.post("/api/tools/contracts/review", json={"text": "双方应妥善保存交付记录。"})
    assert neutral.status_code == 200, neutral.text
    neutral_data = neutral.json()
    assert "本地规则" in neutral_data["notice"]
    assert neutral_data["contract_type"] == "general"
    assert neutral_data["contract_type_label"] == "通用合同"
    assert neutral_data["sources"][0]["findings"] == []
    assert isinstance(neutral_data["missing_clauses"], list)

    risky_text = "第一条 双方正常履约。\n第二条 任何情况下概不退款，最终解释权归商家所有。"
    risky = client.post("/api/tools/contracts/review", json={"text": risky_text})
    assert risky.status_code == 200
    findings = risky.json()["sources"][0]["findings"]
    assert len(findings) == 2
    for item in findings:
        assert item["paragraph"] == 2
        assert item["quote"] in risky_text
        assert item["issue"] and item["question"] and item["suggestion"]
        assert item["rule_id"] and item["suggested_replacement"] and item["citation"]


@pytest.mark.parametrize(
    ("contract_type", "risky_text", "expected_rule_ids", "expected_missing_ids"),
    [
        (
            "rental",
            "第一条 租期一年。\n第二条 退租时押金概不退还，一切维修费用均由承租人承担，墙面自然损耗照价赔偿，欠租有权停水停电换锁。",
            {"rent_deposit_forfeit", "rent_tenant_bears_all_repair", "rent_wear_and_tear_charge", "rent_forced_eviction"},
            {"rent_missing_handover_inventory", "rent_missing_safety_habitability"},
        ),
        (
            "labor",
            "第一条 合同期一年，试用期三个月，试用期工资为转正的60%。\n第二条 员工自愿放弃社保，加班费已包含在月薪中，提前离职需支付违约金2万元，无条件服从调岗降薪。",
            {
                "labor_probation_over_limit",
                "labor_probation_low_wage",
                "labor_waive_social_insurance",
                "labor_unpaid_overtime",
                "labor_illegal_penalty",
                "labor_unilateral_transfer",
            },
            {"labor_missing_wage_payday", "labor_missing_job_and_hours"},
        ),
        (
            "renovation",
            "第一条 本工程按实际发生结算，增项无上限，开工前支付70%工程款。\n第二条 工期顺延，验收后概不负责，入住即视为验收合格。",
            {
                "reno_open_ended_additions",
                "reno_high_prepayment",
                "reno_no_delay_penalty",
                "reno_no_warranty",
                "reno_deemed_accepted",
            },
            {"reno_missing_timeline_penalty", "reno_missing_material_spec", "reno_missing_warranty_clause"},
        ),
        (
            "lending",
            "第一条 借款10万元，预先扣除利息1万元，月息3分，复利计息。\n第二条 逾期日违约金1%，否则有权爆通讯录并随时要求提前还清。",
            {
                "lend_deduct_interest_upfront",
                "lend_excessive_interest",
                "lend_disguised_penalty",
                "lend_collection_abuse",
                "lend_unilateral_acceleration",
            },
            {"lend_missing_id_numbers", "lend_missing_repayment_date", "lend_missing_signature_date"},
        ),
        (
            "prepaid",
            "第一条 储值卡一经售出概不退换，过期作废，不得转卡。\n第二条 退费按原价扣除赠送课时，门店搬迁后不得退费，权益以门店最新公告为准。",
            {
                "prep_no_cooling_off",
                "prep_expire_forfeit",
                "prep_no_transfer",
                "prep_original_price_deduct",
                "prep_relocation_no_refund",
                "prep_unilateral_price_change",
            },
            {"prep_missing_entity_info", "prep_missing_closure_notice"},
        ),
    ],
)
def test_contract_v2_scenario_rules_and_missing_clauses(
    case,
    contract_type,
    risky_text,
    expected_rule_ids,
    expected_missing_ids,
):
    client, _, _, _ = case
    response = client.post(
        "/api/tools/contracts/review",
        json={"text": risky_text, "contract_type": contract_type},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["contract_type"] == contract_type
    assert data["rule_count_checked"] >= 13

    hit_ids = {f["rule_id"] for f in data["sources"][0]["findings"]}
    assert expected_rule_ids.issubset(hit_ids)

    missing_ids = {m["id"] for m in data["missing_clauses"]}
    assert expected_missing_ids.issubset(missing_ids)
    for item in data["missing_clauses"]:
        assert item["title"] and item["reason"] and item["suggested_clause"] and item["citation"]


def test_contract_v2_complete_rental_clears_missing_clauses(case):
    client, _, _, _ = case
    complete_rental = (
        "房屋租赁合同：押金3000元，退租交接完毕后3个工作日内无息退还。\n"
        "自然老化产生的设施维修由出租人承担，正常使用自然损耗不扣款。\n"
        "交房当日签署物品清单并核对水表、电表、燃气表读数。\n"
        "任何一方提前解约须提前30日书面通知并承担一个月租金作为违约金。\n"
        "出租人承诺室内空气质量符合环保标准、无甲醛超标及漏水安全隐患。"
    )
    response = client.post(
        "/api/tools/contracts/review",
        json={"text": complete_rental, "contract_type": "rental"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["sources"][0]["findings"] == []
    assert data["missing_clauses"] == []


def test_contract_v2_validation_and_material_review_isolation(case):
    client, _, _, _ = case
    assert client.post(
        "/api/tools/contracts/review",
        json={"text": "合同内容", "contract_type": "invalid_kind"},
    ).status_code == 422
    assert client.post(
        "/api/tools/contracts/review",
        json={"text": "合同内容", "contract_type": "rental", "extra": 1},
    ).status_code == 422
    # /api/tools/materials/review must still reject contract_type as an unknown field
    assert client.post(
        "/api/tools/materials/review",
        json={"text": "材料内容", "contract_type": "rental"},
    ).status_code == 422
