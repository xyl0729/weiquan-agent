"""Regressions from the user's real conversation, not a replacement demo phrase."""
import pytest
from app.agent.models import ExtractionResult
from app.agent.routing import ScenarioRouter, TopicRegistry
from app.playbooks.registry import PlaybookRegistry
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run

@pytest.mark.parametrize('message', [
    '租房子甲醛味道太重了', '租的房子有刺鼻异味，住不了',
    '租房的门锁坏了，房东拖着不修', '租的房子漏水发霉了',
])
def test_housing_conditions_are_not_deposit_cases(message, tmp_path):
    pipeline, _ = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(message=message))
    assert result.coverage.mode == 'unverified_guidance'
    assert result.coverage.topic_id == 'general_rental'
    assert result.scenario_id is None
    assert not any('押金' in q for q in result.questions)
    assert not result.case_facts


@pytest.mark.parametrize("message", [
    "押金总额是2000元?",
    "押金是不是2000元？",
    "如果押金2000元，房东扣了500元，能退吗？",
    "假设押金2000元、合同没有约定可以扣呢？",
    "押金可能是2000元，我还不确定。",
])
def test_question_or_hypothesis_does_not_confirm_money(message, tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    initial = run(pipeline.consult(message="房东不退押金"))
    result = run(pipeline.consult(session_id=initial.session_id, message=message))
    facts = store.list_turns(initial.session_id)[-1].facts
    assert "deposit_amount" not in facts
    assert "withheld_amount" not in facts
    assert "contract_has_deduction_term" not in facts
    assert not result.case_facts


@pytest.mark.parametrize("message", [
    "押金2000元，能退吗？",
    "押金2000元能退吗？",
    "押金2000元。如果房东扣了500元，我该怎么办？",
])
def test_mixed_question_keeps_only_asserted_amount(message, tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(message=message))
    facts = store.list_turns(result.session_id)[-1].facts
    assert facts["deposit_amount"] == 2000
    assert "withheld_amount" not in facts


@pytest.mark.parametrize("message", [
    "房东扣了500元，押金总额2000元，没有理由，合同没有约定可以扣。",
    "押金总额2000元，房东扣了500元，没有理由，合同没有约定可以扣。",
])
def test_deposit_money_follows_labels_not_appearance_order(message, tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(message=message))
    facts = store.list_turns(result.session_id)[-1].facts
    assert facts["deposit_amount"] == 2000
    assert facts["withheld_amount"] == 500
    assert result.rendered is not None


def test_bare_money_answers_pending_slot_without_overwriting_total(tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    initial = run(pipeline.consult(message="押金总额2000元，房东没有说扣多少。"))
    result = run(pipeline.consult(session_id=initial.session_id, message="500元"))
    facts = store.list_turns(result.session_id)[-1].facts
    assert facts["deposit_amount"] == 2000
    assert facts["withheld_amount"] == 500


@pytest.mark.parametrize("message", [
    "押金总额2000元，扣押金500元，没有理由，合同没有约定可以扣。",
    "押金2000元，房东扣500元，没有理由，合同没有约定可以扣，我打车花了30元。",
])
def test_deduction_labels_and_unrelated_cost_do_not_overwrite_deposit(message, tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(message=message))
    facts = store.require_session(result.session_id).facts
    assert facts["deposit_amount"] == 2000
    assert facts["withheld_amount"] == 500


def test_unrelated_cost_does_not_answer_pending_deposit_question(tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    initial = run(pipeline.consult(message="押金总额2000元，房东没说扣多少。"))
    run(pipeline.consult(session_id=initial.session_id, message="我打车花了30元"))
    assert "withheld_amount" not in store.require_session(initial.session_id).facts


def test_revised_deduction_does_not_change_known_deposit_total(tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    initial = run(pipeline.consult(message="押金2000元，房东扣500元，没有理由，合同没有约定可以扣。"))
    result = run(pipeline.consult(session_id=initial.session_id, message="实际扣了300元押金"))
    assert result.turn_kind == "plan_update"
    assert store.require_session(initial.session_id).facts["deposit_amount"] == 2000
    assert store.require_session(initial.session_id).facts["withheld_amount"] == 300


@pytest.mark.parametrize("message,topic_id", [
    ("我想咨询一下工资问题", "overtime_pay"),
    ("请问，装修的问题", "renovation_default"),
    ("我想咨询租房", "deposit_deduction"),
    ("我想要咨询一下公司的问题", "overtime_pay"),
    ("关于退款", "return_refused"),
])
def test_consultation_wrappers_do_not_make_domain_words_formal(message, topic_id):
    from pathlib import Path

    registry = PlaybookRegistry.from_directory(Path(__file__).resolve().parents[1] / "app/playbooks")
    router = ScenarioRouter(TopicRegistry.from_playbooks(registry), min_confidence=0.5)
    result = router.route(ExtractionResult(
        candidate_topic_id=topic_id, confidence=0.99,
        provider="fake", model="adversarial-classifier",
    ), message=message)
    assert result.coverage.mode != "formal"
    assert result.coverage.playbook_id is None


def test_explicit_money_correction_updates_existing_plan(tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    initial = run(pipeline.consult(message="押金2000元，房东扣500元，没有理由，合同没有约定可以扣。"))
    result = run(pipeline.consult(session_id=initial.session_id, message="刚才说错了，扣款不是500元，是300元。"))
    assert result.turn_kind == "plan_update"
    facts = store.list_turns(result.session_id)[-1].facts
    assert facts["deposit_amount"] == 2000
    assert facts["withheld_amount"] == 300


def test_negative_evidence_is_not_treated_as_present(tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(message="押金2000元，房东扣500元说有损坏，但没有维修发票，我没有退房照片，合同没有约定可以扣。"))
    facts = store.list_turns(result.session_id)[-1].facts
    assert facts["landlord_has_receipt"] is False
    assert facts["has_checkout_photos"] is False


def test_denied_deduction_is_not_confirmed_as_money(tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(message="押金2000元，房东没有扣500元"))
    facts = store.require_session(result.session_id).facts
    assert facts["deposit_amount"] == 2000
    assert "withheld_amount" not in facts


@pytest.mark.parametrize("contract_statement", [
    "合同没有约定扣款能退吗？",
    "合同明确约定不得扣款。",
    "合同明确约定不可扣款。",
    "合同明确约定禁止扣款。",
])
def test_contract_assertion_before_refund_question_can_complete_plan(tmp_path, contract_statement):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    result = run(pipeline.consult(
        message="押金2000元，房东扣500元，没有理由，" + contract_statement,
    ))
    assert store.require_session(result.session_id).facts["contract_has_deduction_term"] is False
    assert result.rendered is not None


def test_question_cannot_override_existing_plan_via_model_fact_output(tmp_path):
    from app.agent.models import CaseContinuationResult

    provider = FakeProvider(continuation_responses=[CaseContinuationResult(
        route="same_case", scenario_id="deposit_deduction",
        facts={"withheld_amount": 900}, cleared_slots=[],
        answer="先核对实际扣款金额。", action_refs=[], citation_refs=[],
        confidence=0.99, provider="fake", model="fake-deterministic-v1",
    )])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    initial = run(pipeline.consult(message="押金2000元，房东扣500元，没有理由，合同没有约定可以扣。"))
    assert initial.rendered is not None
    result = run(pipeline.consult(session_id=initial.session_id, message="如果扣900元呢？"))
    assert result.turn_kind != "plan_update"
    assert store.list_turns(result.session_id)[-1].facts["withheld_amount"] == 500

@pytest.mark.parametrize('first', ['房东不退押金', '房东扣押金2000元，没有理由，合同没有约定可以扣'])
def test_housing_topic_change_does_not_collect_old_deposit_facts(first, tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    initial = run(pipeline.consult(message=first))
    result = run(pipeline.consult(session_id=initial.session_id, message='不是押金问题，我说的是租房子甲醛味道太重了'))
    assert result.coverage.mode == 'unverified_guidance'
    assert result.coverage.topic_id == 'general_rental'
    assert result.scenario_id is None
    assert not result.case_facts
    assert not any('押金' in q for q in result.questions)
