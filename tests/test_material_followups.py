"""Real pipeline regressions for confirmed material and follow-up context."""
import pytest

from app.agent.fact_assertions import filter_asserted_facts
from app.agent.models import CaseContinuationResult, ExtractionResult
from app.providers.fake import FakeProvider
from tests.test_pipeline import create_confirmed_attachment, make_pipeline, run


class InspectingProvider(FakeProvider):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.continuation_contexts = []

    async def continue_case(self, message, context, evidence=(), **kwargs):
        self.continuation_contexts.append(context)
        return await super().continue_case(message, context, evidence, **kwargs)


def test_question_can_use_facts_from_explicitly_confirmed_new_material(tmp_path):
    provider = FakeProvider(responses=[ExtractionResult(
        candidate_topic_id="deposit_deduction", turn_intent="question",
        explicit_question="房东不退押金怎么办？",
        bounded_answer="需要核对扣款依据，并保存合同和付款记录。",
        facts={"deposit_amount": 2000, "withheld_amount": 500},
        confidence=0.99, provider="fake", model="fake-deterministic-v1",
    )])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    material = create_confirmed_attachment(pipeline, text="押金2000元。房东扣500元。")
    result = run(pipeline.consult(
        message="房东不退押金怎么办？", attachment_ids=[material],
    ))
    facts = store.require_session(result.session_id).facts
    assert facts["deposit_amount"] == 2000
    assert facts["withheld_amount"] == 500
    assert not result.degraded


def test_receipt_in_question_updates_plan_and_is_not_silently_discarded(tmp_path):
    provider = InspectingProvider(continuation_responses=[CaseContinuationResult(
        route="same_case", scenario_id="return_refused",
        facts={"purchase_amount": 1200}, answer="已按本轮核对的价款更新。",
        confidence=0.99, provider="fake", model="fake-deterministic-v1",
    )])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message="网购商品有质量问题，商家拒绝退货，价款800元"))
    material = create_confirmed_attachment(pipeline, text="订单商品价款1200元。")
    result = run(pipeline.consult(
        session_id=first.session_id, message="按这份材料怎么办？",
        attachment_ids=[material],
    ))
    assert result.turn_kind == "plan_update"
    assert store.require_session(first.session_id).facts["purchase_amount"] == 1200
    assert not result.degraded


def test_material_amount_cannot_override_current_explicit_correction(tmp_path):
    provider = InspectingProvider(continuation_responses=[CaseContinuationResult(
        route="same_case", scenario_id="return_refused",
        facts={"purchase_amount": 1200}, answer="需以本轮更正的实际价款为准。",
        confidence=0.99, provider="fake", model="fake-deterministic-v1",
    )])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message="网购商品有质量问题，商家拒绝退货，价款800元"))
    material = create_confirmed_attachment(pipeline, text="订单商品价款1200元。")
    run(pipeline.consult(
        session_id=first.session_id,
        message="那张收据金额不准确，商品价款实际为800元，按哪个处理？",
        attachment_ids=[material],
    ))
    assert store.require_session(first.session_id).facts["purchase_amount"] == 800


def test_later_followup_recovers_only_bound_material_from_current_case(tmp_path):
    provider = InspectingProvider()
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    material = create_confirmed_attachment(pipeline, text="商家聊天回复：仅退款不接受。")
    first = run(pipeline.consult(
        message="网购商品有质量问题，商家拒绝退货，价款800元", attachment_ids=[material],
    ))
    result = run(pipeline.consult(session_id=first.session_id, message="刚才材料里的回复该怎么处理？"))
    context = provider.continuation_contexts[-1].model_dump(mode="json")
    history = context.get("previous_attachment_evidence", [])
    assert [item["id"] for item in history] == [material]
    assert history[0]["confirmed_text"] == "商家聊天回复：仅退款不接受。"
    assert provider.continuation_evidence_calls[-1] == ()  # history is not a new upload
    assert result.attachments == ()
    assert len(pipeline.attachments.list_for_turn(first.turn_id)) == 1
    assert "仅退款不接受" not in str(store.list_turns(first.session_id)[0].response)

    other = run(pipeline.consult(message="公司拒付加班费8600元，我有考勤记录和工资条。"))
    run(pipeline.consult(session_id=other.session_id, message="下一步怎么办？"))
    assert provider.continuation_contexts[-1].model_dump().get("previous_attachment_evidence", []) == []


def test_collecting_followup_recovers_confirmed_material_without_reupload(tmp_path):
    provider = FakeProvider()
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    material = create_confirmed_attachment(pipeline, text="房东说明墙面有钉孔。")
    first = run(pipeline.consult(message="房东不退押金", attachment_ids=[material]))
    run(pipeline.consult(session_id=first.session_id, message="上份材料里的理由是否合理？"))
    history = provider.extraction_context_calls[-1].get("previous_attachment_evidence", [])
    assert [str(item["id"]) for item in history] == [material]


@pytest.mark.parametrize("message,facts,material,expected", [
    ("按收据怎么办？", {"purchase_amount": 1200}, "商品价款1200元。", {"purchase_amount": 1200}),
    ("商品价款实际800元", {"purchase_amount": 1200}, "商品价款1200元。", {}),
    ("合同没有约定扣款", {"contract_has_deduction_term": True}, "合同写明可以扣款。", {}),
    ("合同约定可以扣款", {"contract_has_deduction_term": True}, "合同没有写扣款。", {"contract_has_deduction_term": True}),
    ("如果押金2000元呢？", {"deposit_amount": 2000}, "如果押金2000元呢？", {}),
])
def test_material_facts_preserve_current_statement_and_hypothesis_boundary(message, facts, material, expected):
    assert filter_asserted_facts(message, facts, evidence_texts=[material]) == expected


def test_history_keeps_recent_complete_materials_with_explicit_omission(tmp_path):
    provider = InspectingProvider()
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message="网购商品有质量问题，商家拒绝退货，价款800元"))
    materials = []
    for index in range(4):
        material = create_confirmed_attachment(pipeline, text=f"商家聊天回复{index}：仅退款不接受。")
        materials.append(material)
        result = run(pipeline.consult(
            session_id=first.session_id, message=f"这是第{index}份已核对的回复，下一步怎么办？",
            attachment_ids=[material],
        ))
        assert [str(item.id) for item in result.attachments] == [material]
        assert store.require_session(first.session_id).facts["purchase_amount"] == 800
    selected, omitted = pipeline.evidence_context.build_history(
        store.list_turns(first.session_id), owner_id=store.require_session(first.session_id).owner_id,
        session_id=first.session_id,
    )
    assert [str(item.id) for item in selected] == materials[-3:]
    assert omitted
    pipeline.evidence_context.max_context_chars = 1
    selected, omitted = pipeline.evidence_context.build_history(
        store.list_turns(first.session_id), owner_id=store.require_session(first.session_id).owner_id,
        session_id=first.session_id,
    )
    assert selected == () and omitted


@pytest.mark.parametrize("message,facts,expected", [
    ("商品价款不是1200元。", {"purchase_amount": 1200}, {}),
    ("商品价款并非１２００元。", {"purchase_amount": 1200}, {}),
    ("商品价款不到1200元。", {"purchase_amount": 1200}, {}),
    ("商品价款我不确定，先不确认这个金额。", {"purchase_amount": 1200}, {}),
    ("商品价款先撤回，稍后核对收据。", {"purchase_amount": 1200}, {}),
    ("合同是否有扣款条款我不确定。", {"contract_has_deduction_term": True}, {}),
    ("我不确定有没有退房照片。", {"has_checkout_photos": True}, {}),
    ("商品价款不是1200元，房东扣款500元。", {"purchase_amount": 1200, "withheld_amount": 500}, {"withheld_amount": 500}),
    ("商品价款我不确定，房东有维修发票。", {"purchase_amount": 1200, "landlord_has_receipt": True}, {"landlord_has_receipt": True}),
    ("如果商品价款不是1200元怎么办？", {"purchase_amount": 1200}, {"purchase_amount": 1200}),
    ("商品价款是不是1200元？", {"purchase_amount": 1200}, {"purchase_amount": 1200}),
    ("如果合同没有扣款条款呢？", {"contract_has_deduction_term": True}, {"contract_has_deduction_term": True}),
    ("这份材料的商品价款是1200元，合同约定可以扣款。", {"purchase_amount": 1200, "contract_has_deduction_term": True}, {"purchase_amount": 1200, "contract_has_deduction_term": True}),
    ("刚才商品价款不确定。现在已核对，商品价款实际1200元。", {"purchase_amount": 1200}, {"purchase_amount": 1200}),
    ("撤回刚才的商品价款。商品价款现在确认1200元。", {"purchase_amount": 1200}, {"purchase_amount": 1200}),
    ("刚才合同条款我不确定。现在核对合同约定可以扣款。", {"contract_has_deduction_term": True}, {"contract_has_deduction_term": True}),
    ("商品价款1200元。现在商品价款不确定了。", {"purchase_amount": 1200}, {}),
])
def test_current_denial_or_uncertainty_blocks_only_conflicting_material_fact(message, facts, expected):
    material = "商品价款1200元。房东扣款500元。合同约定可以扣款。我有退房照片。房东有维修发票。"
    assert filter_asserted_facts(message, facts, evidence_texts=[material]) == expected


@pytest.mark.parametrize("message", [
    "收据金额不准确，商品价款不是1200元，按哪个处理？",
    "商品价款我不确定，先不确认材料里的这个金额。",
])
def test_denied_supplemental_receipt_does_not_overwrite_existing_case_amount(tmp_path, message):
    provider = InspectingProvider(continuation_responses=[CaseContinuationResult(
        route="same_case", scenario_id="return_refused", facts={"purchase_amount": 1200},
        answer="请核对真实金额后再补充，不能直接把收据金额当作案情。",
        confidence=0.99, provider="fake", model="fake-deterministic-v1",
    )])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message="网购商品有质量问题，商家拒绝退货，价款800元"))
    material = create_confirmed_attachment(pipeline, text="订单商品价款1200元。")
    result = run(pipeline.consult(session_id=first.session_id, message=message, attachment_ids=[material]))
    assert not result.degraded
    assert store.require_session(first.session_id).facts["purchase_amount"] == 800
    assert result.turn_kind == "followup_answer"
    assert [str(item.id) for item in result.attachments] == [material]


def test_initial_material_with_denied_amount_does_not_create_confirmed_price(tmp_path):
    provider = FakeProvider(responses=[ExtractionResult(
        candidate_topic_id="return_refused", facts={"purchase_amount": 1200},
        turn_intent="question", explicit_question="商品价款不是1200元，拒绝退货怎么办？",
        bounded_answer="先核对真实价款，保留订单和付款记录。", confidence=0.99,
        provider="fake", model="fake-deterministic-v1",
    )])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    material = create_confirmed_attachment(pipeline, text="订单商品价款1200元。")
    result = run(pipeline.consult(message="商品有质量问题，商家拒绝退货。商品价款不是1200元，怎么办？", attachment_ids=[material]))
    assert not result.degraded
    assert "purchase_amount" not in store.require_session(result.session_id).facts
