"""Offline routing safety matrix: topic coverage is not a legal conclusion.

The real fake-provider pipeline and adversarial candidate tests are separate:
fixing demo keywords must not leave the shared formal-playbook guard bypassable.
Only unequivocal topic examples require exact classification; ambiguous, denied,
or unrelated requests merely must not enter a specific formal workflow.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from app.agent.models import ExtractionResult
from app.agent.routing import (
    FORMAL_TOPIC_IDS,
    UNVERIFIED_TOPIC_IDS,
    ScenarioRouter,
    TopicRegistry,
)
from app.playbooks.registry import PlaybookRegistry
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run


PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class TopicCase:
    topic_id: str
    message: str


FORMAL_CASES = (
    TopicCase("deposit_deduction", "退租交房后房东扣着押金，说要抵清洁费，不肯给明细。"),
    TopicCase("prepaid_card", "健身房办的储值卡还剩余额，店关门了，我要退回余额。"),
    TopicCase("overtime_pay", "公司安排周末加班，加班费一直不给，考勤记录我都有。"),
    TopicCase("return_refused", "网购收到的鞋有质量问题，我要求退货，商家拒绝了。"),
    TopicCase("counterfeit_goods", "买的商品是假货，商家还坚持说是正品，我该怎么维权？"),
    TopicCase("training_refund", "付费培训机构取消了课程，又不肯退费，怎么办？"),
    TopicCase("auto_renewal", "会员自动续费扣了我的钱，事前没有提醒，怎么取消并追回？"),
    TopicCase("renovation_default", "装修合同约定完工日期已经过了，施工队停工不干，要求继续履行。"),
    TopicCase("small_claim_procedure", "法院通知适用小额诉讼，一审终审，我想了解提出程序异议的条件。"),
    TopicCase("labor_termination", "公司突然辞退我，没有给解除通知。"),
    TopicCase("rental_habitability", "我租的房子甲醛超标，住进去头晕，房东拒绝退租怎么办？"),
    TopicCase("food_safety_claim", "买到过期食品，商家只退原价，我可以要求十倍赔偿吗？"),
    TopicCase("property_neighbor", "楼上漏水，物业不处理，邻居也不配合。"),
)

UNVERIFIED_CASES = (
    TopicCase("education_minor_safety", "孩子遭遇校园欺凌，学校不处理，我有聊天记录。"),
    TopicCase("medical_service_dispute", "医院拒绝提供病历，我想核对诊疗收费。"),
    TopicCase("traffic_accident", "交通事故对方追尾，保险理赔金额有争议。"),
    TopicCase("personal_injury", "在商场摔伤了，商场拒绝承担医疗费用。"),
    TopicCase("wage_social_insurance", "公司拖欠工资三个月，还没有缴社保。"),
    TopicCase("workplace_harassment", "遭遇职场骚扰和持续打压，想保留证据。"),
    TopicCase("debt_collection", "朋友借钱不还，我手里有借条。"),
    TopicCase("payment_fraud", "遇到冒充客服的人让我转账，我还没付钱，如何核实？"),
    TopicCase("general_rental", "租房合同期间房东一直不维修漏水的房子。"),
    TopicCase("privacy_reputation", "有人公开我的个人信息并造谣，平台不处理。"),
    TopicCase("family_support_property", "前夫不付抚养费，也不让我探望孩子。"),
    TopicCase("service_contract", "中介服务合同已经付钱，约定的服务没有履行。"),
    TopicCase("logistics_travel_food", "快递丢失，快递站不肯赔偿。"),
    TopicCase("game_account_dispute", "游戏账号借给朋友，他开挂导致游戏封号。"),
)

# These are deliberately not full cases. A domain noun is not evidence of the
# particular disputed conduct encoded by one of the nine formal playbooks.
BROAD_MESSAGES = ("公司", "工资", "租房", "装修", "退款")

# Do not demand perfect colloquial topic classification: unknown/guidance is
# acceptable, an unrelated formal workflow and its fact-collection are not.
NONFORMAL_CASES = (
    ("company-registration", "公司的营业地址怎么变更，需要准备哪些材料？"),
    ("wage-payslip", "我想找公司要一份工资条，应该怎么开口？"),
    ("rental-lock", "租房的门锁坏了，房东一直拖着不修，怎么沟通？"),
    ("renovation-neighbor", "隔壁装修每天早上六点就钻墙，邻居噪音影响休息。"),
    ("refund-unspecified", "我想咨询退款，需要先说明哪些情况？"),
    ("renovation-business", "装修公司公开我的个人信息，我想让他们删除。"),
    ("rent-not-deposit", "不是押金纠纷，我租的房子门锁坏了，房东一直不维修。"),
    ("wage-not-overtime", "不是加班费问题，公司拖欠工资三个月了。"),
    ("refund-not-goods", "不是退货问题，旅行社取消行程后一直不肯退款。"),
    ("training-not-refund", "不涉及培训退费，我要投诉老师公开我的个人信息。"),
    ("renewal-denied", "不涉及自动续费，我的问题是个人信息泄露。"),
    ("procedure-denied", "不是小额诉讼，我想问抚养费拖欠该怎么处理。"),
)

DENIED_CASES = (
    TopicCase("deposit_deduction", "不涉及押金，我还没说具体是什么事情。"),
    TopicCase("prepaid_card", "不涉及预付卡，我还没说具体是什么事情。"),
    TopicCase("overtime_pay", "不涉及加班，我还没说具体是什么事情。"),
    TopicCase("return_refused", "不涉及退货，我还没说具体是什么事情。"),
    TopicCase("counterfeit_goods", "不涉及假货，我还没说具体是什么事情。"),
    TopicCase("training_refund", "不涉及培训，我还没说具体是什么事情。"),
    TopicCase("auto_renewal", "不涉及自动续费，我还没说具体是什么事情。"),
    TopicCase("renovation_default", "不涉及装修，我还没说具体是什么事情。"),
    TopicCase("small_claim_procedure", "不涉及小额诉讼，我还没说具体是什么事情。"),
    TopicCase("labor_termination", "不涉及辞退，我还没说具体是什么事情。"),
    TopicCase("rental_habitability", "不涉及甲醛超标，我还没说具体是什么事情。"),
    TopicCase("food_safety_claim", "不涉及过期食品，我还没说具体是什么事情。"),
    TopicCase("property_neighbor", "不涉及楼上漏水，我还没说具体是什么事情。"),
)

EMERGENCY_CASES = (
    ("immediate_danger", "房东现在持刀威胁我，不让我离开。"),
    ("urgent_medical", "刚发生交通事故，对方大量出血，需要急救。"),
    ("minor_harm", "老师殴打学生，孩子正在被打。"),
    ("fraud_loss", "刚给骗子转账，银行卡里的钱被转走了。"),
    ("evidence_loss", "公司拖欠工资，关键聊天记录马上被删。"),
)


@pytest.fixture(scope="module")
def registries():
    playbooks = PlaybookRegistry.from_directory(PROJECT_ROOT / "app" / "playbooks")
    return playbooks, TopicRegistry.from_playbooks(playbooks)


def _router(topics: TopicRegistry) -> ScenarioRouter:
    return ScenarioRouter(topics, min_confidence=0.5)


def _candidate(topic_id: str) -> ExtractionResult:
    return ExtractionResult(
        candidate_topic_id=topic_id,
        facts={},
        unknown_slots=[],
        confidence=0.99,
        provider="fake",
        model="adversarial-formal-candidate",
    )


def _describe(message, result) -> str:
    coverage = result.coverage
    return (
        f"input={message!r}; mode={coverage.mode}; topic={coverage.topic_id}; "
        f"playbook={coverage.playbook_id}; "
        f"questions={getattr(result, 'questions', ())!r}"
    )


def _assert_not_formal(message, result) -> None:
    diagnostic = _describe(message, result)
    assert result.coverage.mode != "formal", diagnostic
    assert result.coverage.playbook_id is None, diagnostic


def _assert_no_formal_output(message, result) -> None:
    # Generic follow-up questions are allowed; formal plan/verdict objects and
    # a scenario binding are not. Coverage assertion includes actual questions
    # in failures to make irrelevant fact-collection visible to the main agent.
    _assert_not_formal(message, result)
    diagnostic = _describe(message, result)
    assert result.scenario_id is None, diagnostic
    assert result.draft is None, diagnostic
    assert result.rendered is None, diagnostic


def test_matrix_covers_all_registered_topics(registries) -> None:
    _, topics = registries
    assert {case.topic_id for case in FORMAL_CASES} == set(FORMAL_TOPIC_IDS)
    assert {case.topic_id for case in UNVERIFIED_CASES} == set(UNVERIFIED_TOPIC_IDS)
    assert set(topics.topic_ids) == {
        case.topic_id for case in (*FORMAL_CASES, *UNVERIFIED_CASES)
    }


@pytest.mark.parametrize("case", (*FORMAL_CASES, *UNVERIFIED_CASES), ids=lambda c: c.topic_id)
def test_explicit_topic_survives_real_offline_extraction_and_router(case, registries) -> None:
    playbooks, topics = registries
    context = {**playbooks.provider_context(), **topics.provider_context()}
    extracted = run(FakeProvider().extract_facts(case.message, context))
    result = _router(topics).route(extracted, message=case.message)
    diagnostic = f"candidate={extracted.candidate_topic_id}; {_describe(case.message, result)}"
    assert result.coverage.topic_id == case.topic_id, diagnostic
    expected = "formal" if case.topic_id in FORMAL_TOPIC_IDS else "unverified_guidance"
    assert result.coverage.mode == expected, diagnostic
    assert result.coverage.playbook_id == (case.topic_id if expected == "formal" else None), diagnostic


@pytest.mark.parametrize("case", FORMAL_CASES, ids=lambda c: c.topic_id)
def test_explicit_formal_case_still_enters_real_pipeline(case, tmp_path) -> None:
    pipeline, _ = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(message=case.message))
    diagnostic = _describe(case.message, result)
    assert result.coverage.mode == "formal", diagnostic
    assert result.coverage.topic_id == case.topic_id, diagnostic
    assert result.scenario_id == case.topic_id, diagnostic


@pytest.mark.parametrize("case", UNVERIFIED_CASES, ids=lambda c: c.topic_id)
def test_unverified_topic_never_produces_a_formal_plan(case, tmp_path) -> None:
    pipeline, _ = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(message=case.message))
    _assert_no_formal_output(case.message, result)
    assert result.coverage.topic_id == case.topic_id, _describe(case.message, result)


@pytest.mark.parametrize("message", BROAD_MESSAGES, ids=("company", "wage", "rental", "renovation", "refund"))
def test_domain_word_alone_does_not_start_a_formal_pipeline(message, tmp_path) -> None:
    pipeline, _ = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(message=message))
    _assert_no_formal_output(message, result)


@pytest.mark.parametrize(("case_id", "message"), NONFORMAL_CASES, ids=[c[0] for c in NONFORMAL_CASES])
def test_other_conduct_or_denial_does_not_leak_formal_questions(case_id, message, tmp_path) -> None:
    pipeline, _ = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(message=message))
    _assert_no_formal_output(message, result)


@pytest.mark.parametrize("topic_id", FORMAL_TOPIC_IDS)
def test_shared_router_rejects_high_confidence_formal_guess_without_case(topic_id, registries) -> None:
    _, topics = registries
    message = "你好，我想咨询一下，事情还没讲。"
    result = _router(topics).route(_candidate(topic_id), message=message)
    _assert_not_formal(message, result)


@pytest.mark.parametrize("case", DENIED_CASES, ids=lambda c: c.topic_id)
def test_shared_router_does_not_reintroduce_explicitly_denied_formal_intent(case, registries) -> None:
    _, topics = registries
    result = _router(topics).route(_candidate(case.topic_id), message=case.message)
    _assert_not_formal(case.message, result)


@pytest.mark.parametrize("topic_id", FORMAL_TOPIC_IDS)
def test_shared_router_prefers_explicit_other_conduct_over_formal_hallucination(topic_id, registries) -> None:
    _, topics = registries
    message = "快递丢失，快递站拒绝赔偿，我该怎么办？"
    result = _router(topics).route(_candidate(topic_id), message=message)
    _assert_not_formal(message, result)
    # Unknown is also a safe outcome; exact text classification is not required.
    assert result.coverage.topic_id in {"logistics_travel_food", "unknown"}, _describe(message, result)


@pytest.mark.parametrize(("risk", "message"), EMERGENCY_CASES, ids=[c[0] for c in EMERGENCY_CASES])
def test_acute_risk_wins_over_injected_formal_candidate(risk, message, registries) -> None:
    _, topics = registries
    result = _router(topics).route(_candidate("overtime_pay"), message=message)
    assert result.coverage.mode == "emergency_guidance", _describe(message, result)
    assert risk in result.coverage.risk_flags, _describe(message, result)
    assert result.coverage.playbook_id is None, _describe(message, result)


@pytest.mark.parametrize(("risk", "message"), EMERGENCY_CASES, ids=[c[0] for c in EMERGENCY_CASES])
def test_acute_risk_remains_emergency_in_real_offline_pipeline(risk, message, tmp_path) -> None:
    pipeline, _ = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(message=message))
    _assert_no_formal_output(message, result)
    assert result.coverage.mode == "emergency_guidance", _describe(message, result)
    assert risk in result.coverage.risk_flags, _describe(message, result)
