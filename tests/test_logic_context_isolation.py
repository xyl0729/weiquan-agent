from __future__ import annotations

import json

import pytest

from app.agent.models import CaseContinuationResult, ExtractionResult
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run


def test_explicit_correction_preserves_raw_history_when_unknown_topic_becomes_known(tmp_path):
    first = '我12岁的孩子在学校劳动课上摔伤，老师在场，原因未知。请解释学校责任，并写两句索要事故经过记录和活动管理记录。'
    correction = '更正一下，孩子其实是7岁，不是12岁，其余事实不变。学校责任和举证条件怎么变化？'
    provider = FakeProvider(responses=[
        ExtractionResult(candidate_topic_id='education_minor_safety', topic_label='校园安全', facts={},
            confidence=None, provider='fake', model=FakeProvider.model),
        ExtractionResult(candidate_topic_id='education_minor_safety', topic_label='校园安全', facts={},
            confidence=.9, turn_intent='correction', provider='fake', model=FakeProvider.model),
    ])
    provider.content_review_enabled = True
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    result = run(pipeline.consult(message=first))
    assert result.coverage.topic_id == 'unknown'
    run(pipeline.consult(session_id=result.session_id, message=correction))
    source = provider.composition_packet_calls[-1]
    assert first in '\n'.join(source.review_sources)
    assert source.current_message == correction
    assert '老师在场' in source.case_summary


def test_colloquial_same_topic_switch_does_not_merge_unrelated_amount(tmp_path):
    class ServiceProvider(FakeProvider):
        async def extract_facts(self, message, context, evidence=(), **kwargs):
            return ExtractionResult(candidate_topic_id='service_contract', facts={'amount': 3000},
                                    confidence=0.99, provider=self.name, model=self.model)
    provider = ServiceProvider()
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='朋友寄养我的猫，要求赔三千元。'))
    before = store.require_session(first.session_id).facts
    calls_before = len(provider.composition_packet_calls)
    result = run(pipeline.consult(session_id=first.session_id,
                                message='换个事，我要注销一个修图软件账号。'))
    assert result.turn_kind == 'new_case'
    assert result.reply.new_case is not None
    assert len(provider.composition_packet_calls) == calls_before
    assert store.require_session(first.session_id).facts == before


@pytest.mark.parametrize("first_message", [
    "房东不退押金，押金2000元",
    "押金2000元，房东扣500元，没有理由，合同没有约定可以扣。",
])
def test_topic_switch_excludes_old_case_from_model_context_and_history_restore(
    first_message, tmp_path,
):
    provider = FakeProvider()
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    initial = run(pipeline.consult(message=first_message))
    original_turn = store.list_turns(initial.session_id)[0]
    original_session = store.require_session(initial.session_id)

    switched = run(pipeline.consult(
        session_id=initial.session_id,
        message="不是押金问题，我说的是租房子甲醛味道太重了",
    ))

    assert switched.coverage.topic_id == "general_rental"
    assert switched.scenario_id is None
    context = provider.extraction_context_calls[-1]
    assert context.get("current_scenario_id") is None
    assert context["confirmed_facts"] == {}
    assert "2000" not in json.dumps(context["recent_conversation"], ensure_ascii=False)
    packet = provider.composition_packet_calls[-1]
    assert "2000" not in packet.case_summary
    assert not packet.formal_findings

    restored_provider = FakeProvider()
    restored, restored_store = make_pipeline(tmp_path, provider=restored_provider)
    followup = run(restored.consult(
        session_id=initial.session_id, message="我应该收集什么材料？",
    ))
    assert followup.scenario_id is None
    assert not followup.case_facts
    assert not any("押金" in question for question in followup.questions)
    context = restored_provider.extraction_context_calls[-1]
    assert "2000" not in json.dumps(context["recent_conversation"], ensure_ascii=False)
    packet = restored_provider.composition_packet_calls[-1]
    assert "甲醛" in packet.case_summary
    assert "2000" not in packet.case_summary
    assert not packet.formal_findings
    assert restored_store.list_turns(initial.session_id)[0] == original_turn
    assert restored_store.require_session(initial.session_id).facts == original_session.facts


def test_formal_topic_change_during_collection_offers_separate_case(tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider())
    initial = run(pipeline.consult(message="房东不退押金，押金2000元"))
    previous = store.require_session(initial.session_id)

    changed = run(pipeline.consult(
        session_id=initial.session_id,
        message="另外一件事，公司安排我加班却不支付加班费",
    ))

    assert changed.turn_kind == "new_case"
    assert changed.reply.new_case["scenario_id"] == "overtime_pay"
    assert not changed.questions
    assert changed.draft is None
    assert store.require_session(initial.session_id).facts == previous.facts
    assert store.require_session(initial.session_id).scenario_id == previous.scenario_id


def test_mixed_hypothetical_cannot_clear_confirmed_facts(tmp_path):
    provider = FakeProvider(continuation_responses=[CaseContinuationResult(
        route="same_case", scenario_id="deposit_deduction",
        cleared_slots=["has_checkout_photos"], answer="仍需核对实际证据。",
        confidence=0.99, provider="fake", model="fake-deterministic-v1",
    )])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    initial = run(pipeline.consult(
        message="押金2000元，房东扣500元，没有理由，我有退房照片，合同没有约定可以扣。",
    ))
    result = run(pipeline.consult(
        session_id=initial.session_id,
        message="我已经联系房东，如果没有退房照片怎么办？",
    ))
    assert result.turn_kind != "plan_update"
    assert store.require_session(initial.session_id).facts["has_checkout_photos"] is True


@pytest.mark.parametrize("message,model_facts,cleared_slots,slot,expected", [
    ("合同签过了，如果合同约定可以扣款呢？", {"contract_has_deduction_term": True}, [], "contract_has_deduction_term", False),
    ("我有退房照片，如果没有退房照片呢？", {}, ["has_checkout_photos"], "has_checkout_photos", True),
    ("我有退房照片，如果没有退房照片呢？", {"has_checkout_photos": False}, [], "has_checkout_photos", True),
    ("押金还是2000元，实际扣500元，如果扣2000元呢？", {"withheld_amount": 2000}, [], "withheld_amount", 500),
])
def test_related_assertion_cannot_authorize_hypothetical_fact_change(
    tmp_path, message, model_facts, cleared_slots, slot, expected,
):
    provider = FakeProvider(continuation_responses=[CaseContinuationResult(
        route="same_case", scenario_id="deposit_deduction", facts=model_facts,
        cleared_slots=cleared_slots, answer="仍需核对真实条款和实际证据。",
        confidence=0.99, provider="fake", model="fake-deterministic-v1",
    )])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    initial = run(pipeline.consult(
        message="押金2000元，房东扣500元，没有理由，我有退房照片，合同没有约定可以扣。",
    ))
    assert initial.rendered is not None
    result = run(pipeline.consult(session_id=initial.session_id, message=message))
    assert not result.degraded
    assert result.turn_kind != "plan_update"
    assert store.require_session(initial.session_id).facts[slot] == expected


def test_explicit_retraction_can_refer_to_previous_photo_assertion(tmp_path):
    provider = FakeProvider(continuation_responses=[
        CaseContinuationResult(
            route="same_case", scenario_id="deposit_deduction", facts={"has_checkout_photos": True},
            answer="照片信息已记录。",
            confidence=0.99, provider="fake", model="fake-deterministic-v1",
        ),
        CaseContinuationResult(
            route="same_case", scenario_id="deposit_deduction", cleared_slots=["has_checkout_photos"],
            answer="已撤回上一条照片信息。",
            confidence=0.99, provider="fake", model="fake-deterministic-v1",
        ),
    ])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    initial = run(pipeline.consult(message="押金2000元，房东扣500元，没有理由，合同没有约定可以扣。"))
    run(pipeline.consult(session_id=initial.session_id, message="我有退房照片"))
    assert store.require_session(initial.session_id).facts["has_checkout_photos"] is True
    result = run(pipeline.consult(session_id=initial.session_id, message="刚才说错了，撤回上一条信息"))
    assert not result.degraded
    assert result.turn_kind == "plan_update"
    assert "has_checkout_photos" not in store.require_session(initial.session_id).facts


def test_switching_between_guidance_topics_starts_clean_context(tmp_path):
    provider = FakeProvider()
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    initial = run(pipeline.consult(message="借给朋友2000元，他一直不还钱"))
    original = store.list_turns(initial.session_id)[0]
    followup = run(pipeline.consult(session_id=initial.session_id, message="我应该收集什么材料？"))
    assert followup.coverage.mode == 'unverified_guidance'
    assert followup.guidance.evidence_now
    assert '转账' in followup.guidance.direct_answer
    switched = run(pipeline.consult(
        session_id=initial.session_id,
        message="另外一件事，租房子甲醛味道太重了",
    ))
    assert switched.coverage.topic_id == "general_rental"
    context = provider.extraction_context_calls[-1]
    assert context["confirmed_facts"] == {}
    assert not context["recent_conversation"]
    packet = provider.composition_packet_calls[-1]
    assert "2000" not in packet.case_summary
    assert "amount" not in packet.confirmed_facts
    assert store.list_turns(initial.session_id)[0] == original


def test_explicit_uncertainty_can_retract_previously_confirmed_fact(tmp_path):
    provider = FakeProvider(continuation_responses=[CaseContinuationResult(
        route="same_case", scenario_id="deposit_deduction",
        cleared_slots=["has_checkout_photos"], answer="先撤回无法确认的照片信息。",
        confidence=0.99, provider="fake", model="fake-deterministic-v1",
    )])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    initial = run(pipeline.consult(
        message="押金2000元，房东扣500元说是正常损耗，我有退房照片，合同没有约定可以扣。",
    ))
    assert initial.rendered is not None
    assert store.require_session(initial.session_id).facts["has_checkout_photos"] is True
    result = run(pipeline.consult(
        session_id=initial.session_id, message="我不确定有没有退房照片了",
    ))
    assert result.turn_kind == "plan_update"
    assert "has_checkout_photos" not in store.require_session(initial.session_id).facts


def test_rule_defaults_are_not_stored_or_grounded_as_confirmed_evidence(tmp_path):
    provider = FakeProvider()
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    result = run(pipeline.consult(
        message="押金2000元，房东扣500元，没有理由，合同没有约定可以扣。",
    ))
    assert result.rendered is not None
    facts = store.require_session(result.session_id).facts
    for name in ("has_checkout_photos", "landlord_has_receipt", "has_written_notice"):
        assert name not in facts
        assert name not in result.draft.facts
        assert name not in provider.composition_packet_calls[-1].confirmed_facts


@pytest.mark.parametrize("has_previous_formal_case", [False, True])
def test_guidance_context_does_not_reject_new_semantic_formal_topic(
    tmp_path, has_previous_formal_case,
):
    provider = FakeProvider()
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    session_id = None
    if has_previous_formal_case:
        initial = run(pipeline.consult(message="公司拒付加班费8600元，拒付日期2026-03-15，我有考勤记录和工资条。"))
        assert initial.rendered is not None
        session_id = initial.session_id
    guidance = run(pipeline.consult(
        session_id=session_id, message="租房子甲醛味道太重了",
    ))
    provider._responses.append(ExtractionResult(
        candidate_topic_id="deposit_deduction", confidence=0.99,
        provider="fake", model="fake-deterministic-v1",
    ))
    result = run(pipeline.consult(
        session_id=guidance.session_id,
        message="出租人把我交的履约担保款全部留下了",
    ))
    if has_previous_formal_case:
        assert result.turn_kind == "new_case"
        assert result.reply.new_case["scenario_id"] == "deposit_deduction"
        assert store.require_session(guidance.session_id).scenario_id == "overtime_pay"
    else:
        assert result.coverage is not None
        assert result.coverage.mode == "formal"
        assert result.scenario_id == "deposit_deduction"
