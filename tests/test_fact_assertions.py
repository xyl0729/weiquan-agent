from __future__ import annotations

import pytest

from app.agent.fact_assertions import (
    filter_asserted_cleared_slots,
    filter_asserted_facts,
)
from app.agent.models import ExtractionResult
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run


@pytest.mark.parametrize("message,facts,expected", [
    ("押金总额是2000元?", {"deposit_amount": 2000}, {}),
    ("押金是不是2000元", {"deposit_amount": 2000}, {}),
    ("如果押金2000元，房东扣500元，能退吗？", {"deposit_amount": 2000, "withheld_amount": 500}, {}),
    ("假设押金2000元；合同没有约定扣款呢？", {"deposit_amount": 2000, "contract_has_deduction_term": False}, {}),
    ("押金2000元，能退吗？", {"deposit_amount": 2000}, {"deposit_amount": 2000}),
    ("押金２０００元能退吗？", {"deposit_amount": 2000}, {"deposit_amount": 2000}),
    ("押金2000元，可不可以退500元？", {"deposit_amount": 2000, "withheld_amount": 500}, {"deposit_amount": 2000}),
    ("押金2000元，房东扣了500元", {"deposit_amount": 2000, "withheld_amount": 500}, {"deposit_amount": 2000, "withheld_amount": 500}),
    ("押金可能2000元，房东扣了500元", {"deposit_amount": 2000, "withheld_amount": 500}, {"withheld_amount": 500}),
    ("押金不是2000元，是3000元", {"deposit_amount": 2000}, {}),
    ("押金不是2000元，是3000元", {"deposit_amount": 3000}, {"deposit_amount": 3000}),
    ("押金不足2000元", {"deposit_amount": 2000}, {}),
    ("合同没有约定可以扣。", {"contract_has_deduction_term": False}, {"contract_has_deduction_term": False}),
    ("合同是否允许扣款？", {"contract_has_deduction_term": True}, {}),
    ("我已经联系房东。如果有维修发票呢？", {"landlord_has_receipt": True}, {}),
    ("工资8000元，我能要2000元加班费吗？", {"base_salary": 8000, "claimed_amount": 2000}, {"base_salary": 8000}),
    ("押金2000元，房东没有扣500元", {"deposit_amount": 2000, "withheld_amount": 500}, {"deposit_amount": 2000}),
    ("押金2000元，房东没扣除500元", {"withheld_amount": 500}, {}),
    ("押金2000元，房东不退500元", {"withheld_amount": 500}, {"withheld_amount": 500}),
    ("合同没有约定扣款能退吗？", {"contract_has_deduction_term": False}, {"contract_has_deduction_term": False}),
    ("我有退房照片能证明吗？", {"has_checkout_photos": True}, {"has_checkout_photos": True}),
    ("合同约定可以扣款能退吗？", {"contract_has_deduction_term": True}, {"contract_has_deduction_term": True}),
    ("合同是否约定可以扣款能退吗？", {"contract_has_deduction_term": True}, {}),
    ("合同明确约定不得扣款", {"contract_has_deduction_term": False}, {"contract_has_deduction_term": False}),
    ("合同明确约定不可扣款", {"contract_has_deduction_term": False}, {"contract_has_deduction_term": False}),
    ("合同签过了，如果合同约定可以扣款呢？", {"contract_has_deduction_term": True}, {}),
    ("合同没有约定扣款，如果合同约定可以扣款呢？", {"contract_has_deduction_term": True}, {}),
    ("我有退房照片，如果没有退房照片呢？", {"has_checkout_photos": False}, {}),
    ("我有退房照片，如果没有退房照片呢？", {"has_checkout_photos": True}, {"has_checkout_photos": True}),
    ("押金500元，房东扣300元，如果扣500元呢？", {"withheld_amount": 500}, {}),
    ("押金500元，房东扣300元，如果扣500元呢？", {"deposit_amount": 500, "withheld_amount": 300}, {"deposit_amount": 500, "withheld_amount": 300}),
])
def test_only_asserted_parts_can_supply_fact_values(message, facts, expected):
    assert filter_asserted_facts(message, facts) == expected


@pytest.mark.parametrize("message,slots,expected", [
    ("如果没有退房照片呢？", ["has_checkout_photos"], []),
    ("我已经联系房东，如果没有退房照片怎么办？", ["has_checkout_photos"], []),
    ("我不确定有没有退房照片了", ["has_checkout_photos"], ["has_checkout_photos"]),
    ("金额还没确认，先撤回800元这个信息", ["purchase_amount"], ["purchase_amount"]),
    ("我没有退房照片了，扣款金额会是500元吗？", ["has_checkout_photos", "withheld_amount"], ["has_checkout_photos"]),
    ("我有退房照片，如果没有退房照片呢？", ["has_checkout_photos"], []),
    ("合同签过了，如果不确定合同扣款条款呢？", ["contract_has_deduction_term"], []),
    ("刚才说错了，撤回上一条信息", ["has_checkout_photos"], ["has_checkout_photos"]),
])
def test_fact_retraction_requires_assertion_not_hypothesis(message, slots, expected):
    assert filter_asserted_cleared_slots(message, slots) == expected


@pytest.mark.parametrize("message,model_facts,expected", [
    ("押金总额是2000元?", {"deposit_amount": 2000, "contract_has_deduction_term": False}, {}),
    (
        "押金2000元，如果房东扣500元，有退房照片是不是就能要回来？",
        {"deposit_amount": 2000, "withheld_amount": 500, "has_checkout_photos": True},
        {"deposit_amount": 2000},
    ),
    (
        "押金2000元，合同签过了，合同是不是约定可以扣款？",
        {"deposit_amount": 2000, "contract_has_deduction_term": True},
        {"deposit_amount": 2000},
    ),
])
def test_shared_extraction_boundary_rejects_unasserted_model_facts(
    tmp_path, message, model_facts, expected,
):
    provider = FakeProvider(responses=[ExtractionResult(
        candidate_topic_id="deposit_deduction",
        facts=model_facts,
        turn_intent="question",
        explicit_question=message,
        bounded_answer="需要先核对真实发生的情况，不能把假设当成已确认事实。",
        confidence=0.99,
        provider="fake",
        model="fake-deterministic-v1",
    )])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    result = run(pipeline.consult(message=message))
    assert not result.degraded
    assert result.rendered is None
    assert store.require_session(result.session_id).facts == expected
