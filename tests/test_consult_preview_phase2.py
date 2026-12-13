"""Phase 2-1: Deterministic waiting-period SSE `event: preview` contract & safety tests."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app.agent.grounding import (
    PREVIEW_EVIDENCE_ITEM_CHARS,
    PREVIEW_MAX_EVIDENCE,
    PREVIEW_MAX_STATUTES,
    PREVIEW_STATUTE_SUMMARY_CHARS,
    GroundingPacket,
    GroundingStatute,
    build_waiting_preview,
)
from app.api import streaming
from app.api.schemas import ConsultPreviewResponse, ConsultResponse
from app.limits.reservations import (
    InMemoryQuotaStore,
    QuotaCallController,
    QuotaService,
)
from app.main import create_app
from app.providers.content_review import ContentReviewRequired
from app.providers.fake import FakeProvider
from tests.test_consult_stream import (
    FACTS_MESSAGE,
    FIRST_MESSAGE,
    GatedProvider,
    local_client,
    parse_events,
    stage_steps,
)
from tests.test_pipeline import make_pipeline, run


def _make_statute(index: int, *, basis_scope: str = "general", text: str | None = None) -> GroundingStatute:
    return GroundingStatute(
        statute_id=f"民法典.第{index}条",
        law_name="中华人民共和国民法典",
        article_no=f"第{index}条",
        verified_text=text or f"第{index}条 依法保护当事人的合法权益，应当诚实守信并妥善履行义务。",
        official_url="https://flk.npc.gov.cn/detail.html",
        effective_date=date(2021, 1, 1),
        basis_scope=basis_scope,
        applicability_notice="需结合具体案情与证据核对。",
    )


def _sample_packet(**overrides: Any) -> GroundingPacket:
    base: dict[str, Any] = {
        "current_message": "用户原话隐私：身份证110101199001011234 手机号13800138000",
        "turn_intent": "question",
        "case_summary": "用户陈述摘要：绝不能在预览中回显的用户敏感信息",
        "confirmed_facts": {"secret_fact": "未审核事实"},
        "review_sources": ["材料原文：绝不能在预览中出现的材料正文"],
        "coverage_mode": "formal",
        "topic_id": "deposit_deduction",
        "topic_label": "租房押金扣减",
        "formal_findings": ["未经审核的正式结论草稿"],
        "allowed_actions": ["先书面要求说明扣款依据"],
        "evidence_targets": [
            "保存租赁合同、补充协议和押金支付凭证",
            "保留房东说明扣款理由的聊天记录",
        ],
        "verified_statutes": [
            _make_statute(1, basis_scope="general"),
            _make_statute(2, basis_scope="case_specific"),
        ],
        "direct_answer_draft": "AI未审核直答草稿：绝对不能出现在预览事件中",
        "letter_draft": "AI未审核函件草稿：绝对不能出现在预览事件中",
        "limitations": ["仅作一般参考。"],
    }
    base.update(overrides)
    return GroundingPacket(**base)


def test_build_waiting_preview_is_deterministic_bounded_and_sanitized() -> None:
    long_statute_text = "本条规定当事人应当遵循诚信原则履行合同义务并保留完整凭证。" * 10
    long_evidence = "保存所有交易订单、支付流水、书面通知和对方回复记录的原始截图与导出文件。" * 5
    packet = _sample_packet(
        verified_statutes=[
            _make_statute(10, basis_scope="general"),
            _make_statute(20, basis_scope="case_specific", text=long_statute_text),
            _make_statute(30, basis_scope="general"),
            _make_statute(40, basis_scope="case_specific"),
            _make_statute(50, basis_scope="general"),
            _make_statute(60, basis_scope="general"),
        ],
        evidence_targets=[
            long_evidence,
            "保存入住与退房照片   \n   及视频记录",
            "保存入住与退房照片 及视频记录",  # duplicate after whitespace normalization
            "保存维修报价和票据",
            "保存水电结清凭证",
            "保存协商通知记录",
            "超出上限的第六条证据方向",
        ],
    )

    preview = build_waiting_preview(packet)
    assert preview is not None
    validated = ConsultPreviewResponse.model_validate(preview)

    assert validated.kind == "deterministic_preview"
    assert validated.topic_label == "租房押金扣减"
    assert validated.coverage_mode == "formal"

    # Case-specific statutes come first, capped at PREVIEW_MAX_STATUTES.
    assert len(validated.statutes) == PREVIEW_MAX_STATUTES
    assert [s.ref for s in validated.statutes[:2]] == ["民法典.第20条", "民法典.第40条"]
    assert all(len(s.summary) <= PREVIEW_STATUTE_SUMMARY_CHARS for s in validated.statutes)
    assert validated.statutes[0].summary.endswith("…")

    # Evidence directions deduplicated, whitespace-collapsed, and capped.
    assert len(validated.evidence_directions) == PREVIEW_MAX_EVIDENCE
    assert all(len(item) <= PREVIEW_EVIDENCE_ITEM_CHARS for item in validated.evidence_directions)
    assert "超出上限的第六条证据方向" not in validated.evidence_directions
    assert "\n" not in validated.evidence_directions[1]

    # Strict zero-leak check: no user PII, no AI draft/direct_answer/letter/review_sources/formal_findings.
    serialized = json.dumps(preview, ensure_ascii=False)
    for forbidden in (
        "110101199001011234",
        "13800138000",
        "绝不能在预览中",
        "AI未审核",
        "未经审核的正式结论草稿",
        "未审核事实",
    ):
        assert forbidden not in serialized


def test_build_waiting_preview_skips_emergency_and_generic_topic_labels() -> None:
    emergency_packet = _sample_packet(
        coverage_mode="emergency_guidance",
        verified_statutes=[_make_statute(1, basis_scope="general")],
    )
    assert build_waiting_preview(emergency_packet) is None

    generic_packet = _sample_packet(
        coverage_mode="unverified_guidance",
        topic_id="unknown",
        topic_label="你描述的这件事",
        verified_statutes=[],
    )
    preview = build_waiting_preview(generic_packet)
    assert preview is not None
    assert preview["topic_label"] is None
    assert preview["statutes"] == []
    assert len(preview["evidence_directions"]) == 2


def test_build_waiting_preview_topic_label_uses_only_verified_local_registry() -> None:
    leaked_conclusion = "本案一定胜诉并获赔十万元"

    # 1. Unknown topic with substantive model label -> strictly None.
    unknown_packet = _sample_packet(
        coverage_mode="unverified_guidance",
        topic_id="unknown",
        topic_label=leaked_conclusion,
        verified_statutes=[],
    )
    unknown_preview = build_waiting_preview(unknown_packet)
    assert unknown_preview is not None
    assert unknown_preview["topic_label"] is None
    assert leaked_conclusion not in json.dumps(unknown_preview, ensure_ascii=False)

    # 2. Unregistered topic_id -> strictly None.
    unregistered_packet = _sample_packet(
        coverage_mode="unverified_guidance",
        topic_id="custom_unregistered_topic",
        topic_label=leaked_conclusion,
        verified_statutes=[],
    )
    unregistered_preview = build_waiting_preview(unregistered_packet)
    assert unregistered_preview is not None
    assert unregistered_preview["topic_label"] is None

    # 3. Registered formal topic -> always resolves local registry label, ignoring packet.topic_label.
    formal_packet = _sample_packet(
        coverage_mode="formal",
        topic_id="deposit_deduction",
        topic_label=leaked_conclusion,
    )
    formal_preview = build_waiting_preview(formal_packet)
    assert formal_preview is not None
    assert formal_preview["topic_label"] == "租房押金扣减"
    assert leaked_conclusion not in json.dumps(formal_preview, ensure_ascii=False)

    # 4. Registered unverified topic -> resolves local registry label, ignoring packet.topic_label.
    unverified_registered_packet = _sample_packet(
        coverage_mode="unverified_guidance",
        topic_id="service_contract",
        topic_label=leaked_conclusion,
        verified_statutes=[],
    )
    unverified_registered_preview = build_waiting_preview(unverified_registered_packet)
    assert unverified_registered_preview is not None
    assert unverified_registered_preview["topic_label"] == "平台和一般服务合同"
    assert leaked_conclusion not in json.dumps(unverified_registered_preview, ensure_ascii=False)

    # 5. Mismatched coverage_mode vs registry -> strictly None.
    mismatched_packet = _sample_packet(
        coverage_mode="unverified_guidance",
        topic_id="deposit_deduction",
        topic_label="租房押金扣减",
        verified_statutes=[],
    )
    mismatched_preview = build_waiting_preview(mismatched_packet)
    assert mismatched_preview is not None
    assert mismatched_preview["topic_label"] is None


def test_consult_preview_schema_forbids_extra_fields_and_empty_payload() -> None:
    with pytest.raises(ValidationError):
        ConsultPreviewResponse.model_validate(
            {
                "kind": "deterministic_preview",
                "coverage_mode": "formal",
                "statutes": [],
                "evidence_directions": [],
                "notice": "提示",
            }
        )

    with pytest.raises(ValidationError):
        ConsultPreviewResponse.model_validate(
            {
                "kind": "deterministic_preview",
                "coverage_mode": "formal",
                "statutes": [],
                "evidence_directions": ["保存合同与凭证"],
                "notice": "提示",
                "direct_reply": "未审核AI正文不得注入",
            }
        )


def test_formal_plan_stream_emits_verified_preview_before_result(tmp_path: Path) -> None:
    client, _ = local_client(tmp_path)
    first = client.post("/api/consult/stream", json={"message": FIRST_MESSAGE})
    first_events = parse_events(first.text)
    session_id = first_events[-1][1]["session_id"]

    second = client.post(
        "/api/consult/stream",
        json={
            "session_id": session_id,
            "message": FACTS_MESSAGE,
            "jurisdiction": "CN",
        },
    )
    events = parse_events(second.text)
    event_names = [name for name, _ in events]

    assert stage_steps(events) == ["understand", "facts", "retrieval", "rules", "compose"]
    assert event_names.count("preview") == 1
    preview_idx = event_names.index("preview")
    compose_idx = next(
        idx for idx, (name, data) in enumerate(events) if name == "stage" and data["step"] == "compose"
    )
    assert compose_idx < preview_idx < len(events) - 1
    assert event_names[-1] == "result"

    preview_payload = ConsultPreviewResponse.model_validate(events[preview_idx][1])
    result_payload = ConsultResponse.model_validate(events[-1][1])
    assert preview_payload.coverage_mode == "formal"
    assert len(preview_payload.statutes) >= 1
    assert len(preview_payload.evidence_directions) >= 1
    # Every preview statute ref must come from verified local citations in this turn.
    result_refs = {c.ref for c in result_payload.citations}
    assert all(s.ref in result_refs for s in preview_payload.statutes)


def test_preview_arrives_during_wait_with_content_review_enabled_and_zero_unreviewed_ai_leak(
    tmp_path: Path,
) -> None:
    """Under content_review_enabled=True, preview arrives while waiting on LLM,
    and if content review rejects the draft, ZERO unreviewed AI prose leaks."""
    unreviewed_ai_secret = "未审核AI幻觉草稿：立即起诉必胜诉并获赔88888元"

    class GatedReviewRejectingProvider(FakeProvider):
        content_review_enabled = True

        def __init__(self) -> None:
            super().__init__()
            self.entered_compose = asyncio.Event()
            self.release_compose = asyncio.Event()

        async def compose_grounded_answer(self, packet, **kwargs):
            del packet, kwargs
            self.entered_compose.set()
            await self.release_compose.wait()
            raise ContentReviewRequired(
                [
                    {
                        "category": "unsupported_commitment",
                        "excerpt": unreviewed_ai_secret,
                        "question": "内部复核指令不可外泄",
                    }
                ]
            )

    provider = GatedReviewRejectingProvider()
    pipeline, store = make_pipeline(tmp_path, provider=provider)

    async def runner(progress: streaming.ProgressCallback | None) -> ConsultResponse:
        result = await pipeline.consult(
            message=FACTS_MESSAGE,
            jurisdiction="CN",
            progress=progress,
        )
        return ConsultResponse.model_validate(result.public_payload())

    async def scenario() -> tuple[list[str], list[str]]:
        agen = streaming.consult_events(runner, heartbeat_seconds=60)
        before_release: list[str] = []
        # Read frames until preview arrives while compose_grounded_answer is still blocked!
        while True:
            frame = await asyncio.wait_for(anext(agen), timeout=2.0)
            before_release.append(frame)
            if frame.startswith("event: preview\n"):
                break
        await asyncio.wait_for(provider.entered_compose.wait(), timeout=2.0)
        assert not provider.release_compose.is_set()

        # Now release LLM -> content review rejects.
        provider.release_compose.set()
        after_release = [frame async for frame in agen]
        return before_release, after_release

    before_frames, after_frames = run(asyncio.wait_for(scenario(), timeout=5.0))
    all_text = "".join(before_frames + after_frames)
    assert unreviewed_ai_secret not in all_text
    assert "88888" not in all_text
    assert "内部复核指令" not in all_text

    preview_events = parse_events("".join(before_frames))
    assert preview_events[-1][0] == "preview"
    preview_obj = ConsultPreviewResponse.model_validate(preview_events[-1][1])
    assert len(preview_obj.statutes) >= 1
    assert len(preview_obj.evidence_directions) >= 1

    terminal_events = parse_events("".join(after_frames))
    assert terminal_events[-1][0] == "error"
    assert terminal_events[-1][1]["status"] == 422
    assert terminal_events[-1][1]["detail"]["code"] == "content_review_required"
    # Rejected turn is not persisted.
    assert store.list_sessions() == []


def test_disconnect_after_preview_cleans_subscription_without_blocking_commit_or_quota(
    tmp_path: Path,
) -> None:
    provider = GatedProvider(fail=False)
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    quota = QuotaService(InMemoryQuotaStore())
    quota_call = QuotaCallController(
        quota,
        kind="trial",
        subject_id="preview-disconnect-user",
        logical_call_id="preview-call-1",
    )

    async def runner(progress: streaming.ProgressCallback | None) -> ConsultResponse:
        result = await pipeline.consult(
            message=FACTS_MESSAGE,
            jurisdiction="CN",
            quota_call=quota_call,
            progress=progress,
        )
        return ConsultResponse.model_validate(result.public_payload())

    async def scenario() -> list[str]:
        agen = streaming.consult_events(runner, heartbeat_seconds=60)
        received: list[str] = []
        while True:
            frame = await asyncio.wait_for(anext(agen), timeout=2.0)
            received.append(frame)
            if frame.startswith("event: preview\n"):
                break
        # Client disconnects right after receiving deterministic preview.
        await agen.aclose()
        loop = asyncio.get_running_loop()
        background = [
            task
            for task in streaming._BACKGROUND_CONSULTS
            if task.get_loop() is loop
        ]
        assert len(background) == 1
        assert not background[0].done()
        provider.gate.set()
        await asyncio.wait_for(asyncio.gather(*background), timeout=3.0)
        return received

    received = run(asyncio.wait_for(scenario(), timeout=5.0))
    events = parse_events("".join(received))
    assert events[-1][0] == "preview"
    # Background consultation still committed initial_plan turn and settled trial quota.
    sessions = store.list_sessions()
    assert len(sessions) == 1
    turns = store.list_turns(sessions[0].id)
    assert len(turns) == 1
    assert turns[-1].response["turn_kind"] == "initial_plan"
    assert quota.trial_status("preview-disconnect-user").remaining_total == 4


def test_streaming_drops_invalid_preview_deduplicates_and_isolates_callback_errors(
    tmp_path: Path,
) -> None:
    # 1. Invalid preview payload is silently ignored; only first valid preview is emitted.
    async def runner(progress: Any) -> ConsultResponse:
        progress.emit_preview({"kind": "deterministic_preview", "illegal": "extra"})
        progress.emit_preview(
            {
                "kind": "deterministic_preview",
                "topic_label": "租房押金",
                "coverage_mode": "formal",
                "statutes": [],
                "evidence_directions": ["保存租赁合同与押金收据"],
                "notice": "确定性预览提示",
            }
        )
        progress.emit_preview(
            {
                "kind": "deterministic_preview",
                "topic_label": "第二次重复预览应被忽略",
                "coverage_mode": "formal",
                "statutes": [],
                "evidence_directions": ["重复方向"],
                "notice": "确定性预览提示",
            }
        )
        raise RuntimeError("stop-after-preview")

    async def collect() -> list[str]:
        return [frame async for frame in streaming.consult_events(runner, heartbeat_seconds=60)]

    events = parse_events("".join(run(collect())))
    previews = [data for name, data in events if name == "preview"]
    assert len(previews) == 1
    assert previews[0]["topic_label"] == "租房押金"

    # 2. Preview callback exception never breaks consultation.
    pipeline, _ = make_pipeline(tmp_path)
    calls: list[dict[str, Any]] = []

    def broken_preview(payload: dict[str, Any]) -> None:
        calls.append(payload)
        raise RuntimeError("preview sink crashed")

    result = run(pipeline.consult(message=FIRST_MESSAGE, preview=broken_preview))
    assert result.turn_kind == "fact_collection"
    assert len(calls) == 1


def test_emergency_stream_never_emits_preview(tmp_path: Path) -> None:
    client, _ = local_client(tmp_path)
    response = client.post(
        "/api/consult/stream",
        json={"message": "对方现在正在殴打我，我人身安全受到威胁"},
    )
    assert response.status_code == 200
    events = parse_events(response.text)
    assert [name for name, _ in events if name == "preview"] == []
    assert events[-1][0] == "result"
    assert events[-1][1]["turn_kind"] == "emergency_guidance"


def test_unknown_topic_model_label_never_leaks_via_preview_under_content_review(
    tmp_path: Path,
) -> None:
    """Real pipeline + SSE stream regression for P1:
    Unknown topic + model-extracted substantive conclusion label + content_review_enabled=True
    rejecting composition with 422 content_review_required MUST NOT leak the model label in
    `event: preview` (`topic_label` must be `None`), while registered known topics still show
    their verified local registry labels.
    """
    from app.agent.models import ExtractionResult, UsageInfo

    leaked_label = "本案一定胜诉并获赔十万元"
    unknown_message = (
        "我在某冷门线上拍卖站点竞拍到一枚定制徽章，"
        "出价成交后对方以内部规则变动为由拒不交付，请问该如何应对？"
    )

    class UnknownTopicReviewRejectingProvider(FakeProvider):
        content_review_enabled = True

        def __init__(self) -> None:
            super().__init__()
            self.observed_packets: list[GroundingPacket] = []

        async def extract_facts(self, message, context, evidence=(), *, timeout_seconds=None):
            del message, context, evidence, timeout_seconds
            return ExtractionResult(
                candidate_topic_id="unknown",
                topic_label=leaked_label,
                turn_intent="question",
                explicit_question="对方以内部规则变动为由拒不交付，请问该如何应对？",
                facts={},
                unknown_slots=[],
                risk_flags=[],
                confidence=0.0,
                provider=self.name,
                model=self.model,
                request_id="fake-unknown-extract",
                usage=UsageInfo(),
            )

        async def compose_grounded_answer(self, packet, **kwargs):
            del kwargs
            self.observed_packets.append(packet)
            raise ContentReviewRequired(
                [
                    {
                        "category": "unsupported_commitment",
                        "excerpt": leaked_label,
                        "question": "未审核结论不可外泄",
                    }
                ]
            )

    provider = UnknownTopicReviewRejectingProvider()
    pipeline, store = make_pipeline(tmp_path / "unknown_review", provider=provider)

    async def runner(progress: streaming.ProgressCallback | None) -> ConsultResponse:
        result = await pipeline.consult(
            message=unknown_message,
            jurisdiction="CN",
            progress=progress,
        )
        return ConsultResponse.model_validate(result.public_payload())

    async def collect() -> list[str]:
        return [
            frame
            async for frame in streaming.consult_events(runner, heartbeat_seconds=60)
        ]

    frames = run(asyncio.wait_for(collect(), timeout=5.0))
    all_sse_text = "".join(frames)
    events = parse_events(all_sse_text)

    # Confirm the real pipeline actually routed as unknown topic with the model label on packet.
    assert len(provider.observed_packets) == 1
    assert provider.observed_packets[0].topic_id == "unknown"
    assert provider.observed_packets[0].topic_label == leaked_label

    # Strict zero-leak check across the entire SSE stream.
    assert leaked_label not in all_sse_text
    assert "一定胜诉" not in all_sse_text
    assert "获赔十万元" not in all_sse_text

    # If preview is emitted, its topic_label MUST be None.
    preview_events = [data for name, data in events if name == "preview"]
    assert len(preview_events) == 1
    preview_obj = ConsultPreviewResponse.model_validate(preview_events[0])
    assert preview_obj.topic_label is None
    assert preview_obj.coverage_mode == "unverified_guidance"
    assert len(preview_obj.evidence_directions) >= 1

    # Composition review rejection arrives as 422 content_review_required without persistence.
    assert events[-1][0] == "error"
    assert events[-1][1]["status"] == 422
    assert events[-1][1]["detail"]["code"] == "content_review_required"
    assert store.list_sessions() == []

    # Registered known formal topic still displays its verified local registry label in preview.
    client, _ = local_client(tmp_path / "known_formal")
    known_resp = client.post(
        "/api/consult/stream",
        json={"message": FACTS_MESSAGE, "jurisdiction": "CN"},
    )
    assert known_resp.status_code == 200
    known_events = parse_events(known_resp.text)
    known_previews = [data for name, data in known_events if name == "preview"]
    assert len(known_previews) == 1
    known_preview_obj = ConsultPreviewResponse.model_validate(known_previews[0])
    assert known_preview_obj.topic_label == "租房押金扣减"
    assert known_preview_obj.coverage_mode == "formal"

    # Registered known unverified topic also displays its verified local registry label in preview.
    unverified_resp = client.post(
        "/api/consult/stream",
        json={"message": "我在医院就诊时医生误诊导致病情加重，想申请封存病历并维权", "jurisdiction": "CN"},
    )
    assert unverified_resp.status_code == 200
    unverified_events = parse_events(unverified_resp.text)
    unverified_previews = [data for name, data in unverified_events if name == "preview"]
    assert len(unverified_previews) == 1
    unverified_preview_obj = ConsultPreviewResponse.model_validate(unverified_previews[0])
    assert unverified_preview_obj.topic_label == "医疗服务纠纷"
    assert unverified_preview_obj.coverage_mode == "unverified_guidance"
