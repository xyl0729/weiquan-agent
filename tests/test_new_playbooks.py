from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.agent.models import ExtractionResult, UsageInfo
from app.agent.routing import FORMAL_TOPIC_IDS, ScenarioRouter, TopicRegistry
from app.jurisdiction.rules import JurisdictionRegistry, evaluate_jurisdiction
from app.playbooks.evaluator import evaluate_playbook, matching_escalations
from app.playbooks.registry import PlaybookRegistry
from app.providers.fake import FakeProvider
from app.rendering.communication import build_communication_guide
from app.rendering.models import build_consultation_draft
from app.rendering.renderer import PlanRenderer
from app.retrieval.database import connect_database, get_statute_by_ref
from tests.test_pipeline import make_pipeline, run


PROJECT_ROOT = Path(__file__).resolve().parent.parent
NEW_PLAYBOOK_IDS = (
    "labor_termination",
    "rental_habitability",
    "food_safety_claim",
    "property_neighbor",
)


@pytest.fixture(scope="module")
def registry() -> PlaybookRegistry:
    return PlaybookRegistry.from_directory(PROJECT_ROOT / "app" / "playbooks")


@pytest.fixture(scope="module")
def topic_registry(registry: PlaybookRegistry) -> TopicRegistry:
    return TopicRegistry.from_playbooks(registry)


def _statutes_for(registry: PlaybookRegistry, scenario_id: str):
    playbook = registry.get(scenario_id)
    connection = connect_database(PROJECT_ROOT / "data" / "statutes.db")
    try:
        records = [
            get_statute_by_ref(connection, basis.ref)
            for basis in playbook.legal_basis
        ]
    finally:
        connection.close()
    assert all(record is not None for record in records)
    return [record for record in records if record is not None]


def _make_extraction(topic_id: str, facts: dict[str, object]) -> ExtractionResult:
    return ExtractionResult(
        candidate_topic_id=topic_id,
        topic_label=None,
        facts=facts,
        unknown_slots=[],
        risk_flags=[],
        confidence=0.98,
        provider="fake",
        model="fake-deterministic-v1",
        usage=UsageInfo(),
    )


def test_four_new_playbooks_register_and_verify_against_seed_database(
    registry: PlaybookRegistry,
) -> None:
    for scenario_id in NEW_PLAYBOOK_IDS:
        assert scenario_id in FORMAL_TOPIC_IDS
        playbook = registry.get(scenario_id)
        assert playbook.id == scenario_id
        assert playbook.development_only is False
        assert playbook.legal_basis
        assert playbook.evidence_now
        assert playbook.actions
        assert playbook.limitations
    registry.verify_references(PROJECT_ROOT / "data" / "statutes.db")


@pytest.mark.parametrize(
    ("alias", "expected_id"),
    [
        ("违法辞退", "labor_termination"),
        ("变相逼迫离职", "labor_termination"),
        ("未签书面劳动合同", "labor_termination"),
        ("租房甲醛超标", "rental_habitability"),
        ("二房东跑路", "rental_habitability"),
        ("外卖异物赔偿", "food_safety_claim"),
        ("过期食品十倍赔偿", "food_safety_claim"),
        ("楼上漏水维权", "property_neighbor"),
        ("物业服务缩水", "property_neighbor"),
    ],
)
def test_new_playbook_aliases_resolve_cleanly(
    registry: PlaybookRegistry,
    alias: str,
    expected_id: str,
) -> None:
    resolved = registry.resolve(alias)
    assert resolved is not None
    assert resolved.id == expected_id


# ---------------------------------------------------------------------------
# 1. labor_termination
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("facts", "expected_verdict", "expected_fragment"),
    [
        (
            {
                "issue_type": "unilateral_dismissal",
                "signed_voluntary_resignation": False,
                "tenure_months": 30,
                "monthly_wage": 12000,
            },
            "unilateral_dismissal_requires_review",
            "2N",
        ),
        (
            {
                "issue_type": "forced_resignation",
                "signed_voluntary_resignation": False,
            },
            "forced_resignation_do_not_sign",
            "自愿离职",
        ),
        (
            {
                "issue_type": "no_written_contract",
                "signed_voluntary_resignation": False,
                "has_written_contract": False,
            },
            "unwritten_contract_double_wage_review",
            "二倍工资差额",
        ),
        (
            {
                "issue_type": "unpaid_wage_forced_exit",
                "signed_voluntary_resignation": False,
                "wage_arrears_amount": 18000,
            },
            "employer_breach_constructive_exit",
            "第三十八条",
        ),
        (
            {
                "issue_type": "negotiated_or_layoff",
                "signed_voluntary_resignation": False,
            },
            "negotiated_or_layoff_compensation_review",
            "N+1",
        ),
        (
            {
                "issue_type": "probation_dismissal",
                "signed_voluntary_resignation": False,
            },
            "probation_dismissal_proof_required",
            "录用条件",
        ),
        (
            {
                "issue_type": "unilateral_dismissal",
                "signed_voluntary_resignation": True,
            },
            "voluntary_resignation_risk_review",
            "举证难度",
        ),
        (
            {
                "issue_type": "other",
                "signed_voluntary_resignation": False,
            },
            "need_more_facts",
            "核对",
        ),
    ],
)
def test_labor_termination_rules_and_verdicts(
    registry: PlaybookRegistry,
    facts: dict[str, object],
    expected_verdict: str,
    expected_fragment: str,
) -> None:
    playbook = registry.get("labor_termination")
    result = evaluate_playbook(playbook, facts)
    assert result.verdict == expected_verdict
    assert expected_fragment in result.key_point


def test_labor_termination_time_limit_escalation_and_communication(
    registry: PlaybookRegistry,
) -> None:
    playbook = registry.get("labor_termination")
    assert playbook.time_limit is not None
    assert playbook.time_limit.legal_ref == "劳动争议调解仲裁法.第二十七条"
    assert playbook.time_limit.amount == 1
    assert playbook.time_limit.unit == "years"

    evaluation = evaluate_playbook(
        playbook,
        {
            "issue_type": "unilateral_dismissal",
            "signed_voluntary_resignation": False,
            "monthly_wage": 15000,
            "wage_arrears_amount": 120000,
            "tenure_months": 36,
            "termination_date": "2026-06-01",
            "termination_reason": "部门架构调整口头辞退",
        },
    )
    escalations = matching_escalations(playbook, evaluation.facts)
    assert any("劳动法律专业人员" in item for item in escalations)

    signed_eval = evaluate_playbook(
        playbook,
        {
            "issue_type": "forced_resignation",
            "signed_voluntary_resignation": True,
        },
    )
    assert any("自愿离职" in item for item in matching_escalations(playbook, signed_eval.facts))

    guide = build_communication_guide(playbook, evaluation)
    assert "不表示本人同意自愿离职" in guide.message
    assert "15,000 元" in guide.message
    assert "120,000 元" in guide.message

    jurisdictions = JurisdictionRegistry.from_path(
        PROJECT_ROOT / "app" / "jurisdiction" / "data.yaml"
    )
    outcome = evaluate_jurisdiction(
        playbook,
        jurisdictions,
        jurisdiction="CN",
        facts=evaluation.facts,
        today=date(2026, 8, 1),
    )
    assert outcome.time_limit is not None
    assert outcome.time_limit.status == "active"
    assert outcome.time_limit.deadline == date(2027, 6, 1)

    draft = build_consultation_draft(
        playbook,
        evaluation,
        _statutes_for(registry, "labor_termination"),
        outcome,
    )
    rendered = PlanRenderer(PROJECT_ROOT / "app" / "rendering" / "templates").render(draft)
    assert "劳动争议仲裁申请时效" in rendered.plan_text
    assert "2027-06-01" in rendered.plan_text


# ---------------------------------------------------------------------------
# 2. rental_habitability
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("facts", "expected_verdict", "expected_fragment"),
    [
        (
            {
                "defect_type": "formaldehyde_health_hazard",
                "landlord_notified_and_refused": False,
                "has_inspection_report": True,
            },
            "health_hazard_unconditional_termination",
            "第七百三十一条",
        ),
        (
            {
                "defect_type": "structural_safety_hazard",
                "landlord_notified_and_refused": True,
            },
            "health_hazard_unconditional_termination",
            "随时解除合同",
        ),
        (
            {
                "defect_type": "severe_leak_mold",
                "landlord_notified_and_refused": True,
            },
            "repair_duty_breach_self_repair_or_reduction",
            "第七百一十三条",
        ),
        (
            {
                "defect_type": "utility_outage",
                "landlord_notified_and_refused": False,
            },
            "notify_landlord_in_writing_first",
            "合理期限内修复",
        ),
        (
            {
                "defect_type": "sublessor_absconded",
                "landlord_notified_and_refused": True,
                "lease_status": "eviction_threat",
            },
            "sublessor_absconded_rights_protection",
            "大房东",
        ),
        (
            {
                "defect_type": "other",
                "landlord_notified_and_refused": True,
                "habitability_severely_impaired": True,
            },
            "severe_habitability_loss_reduction_or_exit",
            "减免租金",
        ),
        (
            {
                "defect_type": "other",
                "landlord_notified_and_refused": False,
            },
            "need_more_facts",
            "核对",
        ),
    ],
)
def test_rental_habitability_rules_and_verdicts(
    registry: PlaybookRegistry,
    facts: dict[str, object],
    expected_verdict: str,
    expected_fragment: str,
) -> None:
    playbook = registry.get("rental_habitability")
    result = evaluate_playbook(playbook, facts)
    assert result.verdict == expected_verdict
    assert expected_fragment in result.key_point


def test_rental_habitability_escalation_communication_and_routing_coexistence(
    registry: PlaybookRegistry,
    topic_registry: TopicRegistry,
) -> None:
    playbook = registry.get("rental_habitability")
    evaluation = evaluate_playbook(
        playbook,
        {
            "defect_type": "formaldehyde_health_hazard",
            "landlord_notified_and_refused": True,
            "rent_paid_amount": 36000,
            "deposit_paid_amount": 6000,
            "dispute_date": "2026-07-10",
        },
    )
    assert matching_escalations(playbook, evaluation.facts)
    guide = build_communication_guide(playbook, evaluation)
    assert "危及居住安全或健康" in guide.message
    assert "36,000 元" in guide.message
    assert "6,000 元" in guide.message

    router = ScenarioRouter(topic_registry, min_confidence=0.45)
    # Severe habitability routes formally to rental_habitability
    formal_route = router.route(
        _make_extraction("rental_habitability", {}),
        message="我租的房子甲醛超标，房东拒绝退租",
    )
    assert formal_route.coverage.mode == "formal"
    assert formal_route.coverage.playbook_id == "rental_habitability"

    # Existing colloquial general_rental phrases keep routing to general_rental
    for general_msg in (
        "租房子甲醛味道太重了",
        "我租的房子甲醛超标，住进去以后一直头痛咳嗽",
    ):
        general_route = router.route(
            _make_extraction("general_rental", {}),
            message=general_msg,
        )
        assert general_route.coverage.mode == "unverified_guidance"
        assert general_route.coverage.topic_id == "general_rental"


# ---------------------------------------------------------------------------
# 3. food_safety_claim
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("facts", "expected_verdict", "expected_fragment"),
    [
        (
            {
                "food_defect": "expired",
                "has_defect_evidence": True,
                "order_amount": 68,
            },
            "ten_fold_or_1000_claim_supported",
            "一千元",
        ),
        (
            {
                "food_defect": "foreign_object",
                "has_defect_evidence": True,
                "order_amount": 45,
            },
            "ten_fold_or_1000_claim_supported",
            "第一百四十八条",
        ),
        (
            {
                "food_defect": "spoiled_moldy",
                "has_defect_evidence": False,
            },
            "preserve_food_evidence_urgently",
            "切勿丢弃",
        ),
        (
            {
                "food_defect": "harmless_label_flaw",
                "has_defect_evidence": True,
            },
            "harmless_label_flaw_excluded",
            "标签",
        ),
        (
            {
                "food_defect": "spoiled_moldy",
                "has_defect_evidence": True,
                "health_harm_occurred": True,
                "medical_cost": 1200,
            },
            "health_harm_medical_and_punitive_claim",
            "就诊",
        ),
        (
            {
                "food_defect": "suspected_poisoning",
                "has_defect_evidence": False,
            },
            "health_harm_medical_and_punitive_claim",
            "食物中毒",
        ),
        (
            {
                "food_defect": "other",
                "has_defect_evidence": False,
            },
            "need_more_facts",
            "核对",
        ),
    ],
)
def test_food_safety_claim_rules_and_verdicts(
    registry: PlaybookRegistry,
    facts: dict[str, object],
    expected_verdict: str,
    expected_fragment: str,
) -> None:
    playbook = registry.get("food_safety_claim")
    result = evaluate_playbook(playbook, facts)
    assert result.verdict == expected_verdict
    assert expected_fragment in result.key_point


def test_food_safety_claim_escalation_communication_and_routing_coexistence(
    registry: PlaybookRegistry,
    topic_registry: TopicRegistry,
) -> None:
    playbook = registry.get("food_safety_claim")
    evaluation = evaluate_playbook(
        playbook,
        {
            "food_defect": "spoiled_moldy",
            "has_defect_evidence": True,
            "order_amount": 88,
            "health_harm_occurred": True,
            "medical_cost": 1500,
            "purchase_date": "2026-08-01",
        },
    )
    assert matching_escalations(playbook, evaluation.facts)
    guide = build_communication_guide(playbook, evaluation)
    assert "医疗等合理损失" in guide.message
    assert "88 元" in guide.message
    assert "1,500 元" in guide.message

    router = ScenarioRouter(topic_registry, min_confidence=0.45)
    formal_route = router.route(
        _make_extraction("food_safety_claim", {}),
        message="买到过期食品，商家只退原价，我可以要求十倍赔偿吗？",
    )
    assert formal_route.coverage.mode == "formal"
    assert formal_route.coverage.playbook_id == "food_safety_claim"

    # Existing logistics_travel_food regression phrase remains unverified
    legacy_route = router.route(
        _make_extraction("unknown", {}),
        message="30元外卖里有虫子",
    )
    assert legacy_route.coverage.mode == "unverified_guidance"
    assert legacy_route.coverage.topic_id == "logistics_travel_food"


# ---------------------------------------------------------------------------
# 4. property_neighbor
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("facts", "expected_verdict", "expected_fragment"),
    [
        (
            {
                "issue_subtype": "upstairs_leak",
                "has_damage_or_breach_evidence": True,
                "estimated_loss_amount": 8500,
            },
            "upstairs_leak_tort_remedy",
            "漏水点归属",
        ),
        (
            {
                "issue_subtype": "upstairs_leak",
                "has_damage_or_breach_evidence": False,
            },
            "upstairs_leak_inspect_source_first",
            "上门查勘",
        ),
        (
            {
                "issue_subtype": "property_service_defect",
                "has_damage_or_breach_evidence": True,
                "withholding_property_fee": True,
            },
            "property_fee_withholding_warning",
            "盲目停交物业费",
        ),
        (
            {
                "issue_subtype": "property_fee_dispute",
                "has_damage_or_breach_evidence": True,
                "withholding_property_fee": False,
            },
            "property_service_breach_remedy",
            "业主委员会",
        ),
        (
            {
                "issue_subtype": "public_area_encroachment",
                "has_damage_or_breach_evidence": True,
            },
            "public_area_rights_protection",
            "第九百四十二条",
        ),
        (
            {
                "issue_subtype": "other",
                "has_damage_or_breach_evidence": False,
            },
            "need_more_facts",
            "核对",
        ),
    ],
)
def test_property_neighbor_rules_and_verdicts(
    registry: PlaybookRegistry,
    facts: dict[str, object],
    expected_verdict: str,
    expected_fragment: str,
) -> None:
    playbook = registry.get("property_neighbor")
    result = evaluate_playbook(playbook, facts)
    assert result.verdict == expected_verdict
    assert expected_fragment in result.key_point


def test_property_neighbor_escalation_and_communication(
    registry: PlaybookRegistry,
) -> None:
    playbook = registry.get("property_neighbor")
    evaluation = evaluate_playbook(
        playbook,
        {
            "issue_subtype": "upstairs_leak",
            "has_damage_or_breach_evidence": True,
            "estimated_loss_amount": 35000,
            "dispute_date": "2026-08-05",
        },
    )
    assert matching_escalations(playbook, evaluation.facts)
    guide = build_communication_guide(playbook, evaluation)
    assert "楼上涉事房屋业主" in guide.recipient
    assert "35,000 元" in guide.message
    assert "漏水点归属" in guide.message


# ---------------------------------------------------------------------------
# End-to-end pipeline verification for all 4 new formal playbooks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("scenario_id", "message", "facts", "expected_ref"),
    [
        (
            "labor_termination",
            "公司无故辞退我，要求我签自愿离职，我没有签。",
            {
                "issue_type": "unilateral_dismissal",
                "signed_voluntary_resignation": False,
                "termination_date": "2026-06-01",
                "monthly_wage": 10000,
            },
            "劳动争议调解仲裁法.第二十七条",
        ),
        (
            "rental_habitability",
            "我租的房子甲醛超标，检测不合格，房东拒绝退租。",
            {
                "defect_type": "formaldehyde_health_hazard",
                "landlord_notified_and_refused": True,
                "has_inspection_report": True,
                "deposit_paid_amount": 3000,
            },
            "民法典.第七百三十一条",
        ),
        (
            "food_safety_claim",
            "买到过期食品，已经拍照保留包装，我可以要求十倍赔偿吗？",
            {
                "food_defect": "expired",
                "has_defect_evidence": True,
                "order_amount": 50,
            },
            "食品安全法.第一百四十八条",
        ),
        (
            "property_neighbor",
            "楼上漏水把天花板泡了，我已经拍了视频并报物业查勘。",
            {
                "issue_subtype": "upstairs_leak",
                "has_damage_or_breach_evidence": True,
                "estimated_loss_amount": 6000,
            },
            "民法典.第二百八十八条",
        ),
    ],
)
def test_new_playbooks_complete_formal_pipeline_end_to_end(
    scenario_id: str,
    message: str,
    facts: dict[str, object],
    expected_ref: str,
    tmp_path: Path,
) -> None:
    provider = FakeProvider(responses=[_make_extraction(scenario_id, facts)])
    pipeline, _ = make_pipeline(tmp_path, provider=provider)

    result = run(pipeline.consult(message=message))

    assert result.coverage is not None
    assert result.coverage.mode == "formal"
    assert result.coverage.playbook_id == scenario_id
    assert result.scenario_id == scenario_id
    assert result.turn_kind == "initial_plan"
    assert result.draft is not None
    assert result.rendered is not None
    assert result.draft.plan.communication_guide.message
    citation_refs = [citation.ref for citation in result.draft.plan.citations]
    assert expected_ref in citation_refs
