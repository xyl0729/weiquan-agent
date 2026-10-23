"""v2 链路收紧：完整方案必须由模型按案情成文，降级必须对用户可见。"""

from __future__ import annotations

from pathlib import Path

from app.agent.errors import ProviderError
from app.agent.grounding import GroundedAnswerComposition, GroundingPacket
from app.agent.models import CaseContinuationResult
from app.agent.pipeline import PIPELINE_STAGES
from app.api.schemas import ConsultResponse
from app.providers.fake import FakeProvider

from tests.test_pipeline import make_pipeline, run


_PLAN_MARKER = "结合你刚才补充的情况，"


class MarkingPlanProvider(FakeProvider):
    """成文时给完整方案加上可识别的前缀，用来证明方案正文来自模型。"""

    async def compose_grounded_answer(
        self,
        packet: GroundingPacket,
        *,
        timeout_seconds: float | None = None,
    ) -> GroundedAnswerComposition:
        composition = await super().compose_grounded_answer(
            packet,
            timeout_seconds=timeout_seconds,
        )
        if not packet.formal_findings:
            return composition
        return composition.model_copy(
            update={
                "direct_reply": _PLAN_MARKER + composition.direct_reply,
            }
        )


def test_ready_plan_after_last_answer_is_composed_by_model(
    tmp_path: Path,
) -> None:
    provider = MarkingPlanProvider()
    pipeline, store = make_pipeline(tmp_path, provider=provider)

    first = run(pipeline.consult(message="房东不退押金"))
    calls_before_plan = provider.composition_calls
    second = run(
        pipeline.consult(
            session_id=first.session_id,
            message=(
                "押金2000元，房东扣2000元，没理由，"
                "而且合同没写可以扣。"
            ),
            jurisdiction="CN",
        )
    )

    assert first.turn_kind == "fact_collection"
    assert second.turn_kind == "initial_plan"
    assert second.status == "ready"
    assert provider.composition_calls == calls_before_plan + 1
    plan_packet = provider.composition_packet_calls[-1]
    assert plan_packet.formal_findings
    assert plan_packet.verified_statutes
    assert second.draft is not None
    assert second.draft.plan.summary.startswith(_PLAN_MARKER)
    assert second.rendered is not None
    assert second.degraded is False
    payload = second.public_payload()
    assert payload["degraded"] is False
    assert (
        payload["plan"]["communication_text"]
        == payload["plan"]["communication_guide"]["message"]
    )
    audits = store.list_audit_records(audit_id=second.audit_id)
    assert [record.stage for record in audits] == list(PIPELINE_STAGES)


def test_plan_update_after_fact_change_is_composed_by_model(
    tmp_path: Path,
) -> None:
    provider = MarkingPlanProvider(
        continuation_responses=[
            CaseContinuationResult(
                route="same_case",
                scenario_id="return_refused",
                facts={"purchase_amount": 1200},
                answer="金额已经补充。",
                confidence=0.99,
                provider="fake",
                model="fake-deterministic-v1",
            )
        ]
    )
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    first = run(
        pipeline.consult(
            message="网购商品有质量问题，商家拒绝退货，价款800元",
            jurisdiction="CN",
        )
    )
    calls_before_update = provider.composition_calls

    updated = run(
        pipeline.consult(
            session_id=first.session_id,
            message="更正一下，商品价款是1200元",
        )
    )

    assert updated.turn_kind == "plan_update"
    assert provider.composition_calls == calls_before_update + 1
    assert updated.draft is not None
    assert updated.draft.plan.summary.startswith(_PLAN_MARKER)
    assert updated.reply is not None
    assert "金额已经补充" in updated.reply.text
    assert updated.degraded is False


def test_failed_plan_composition_is_marked_degraded(
    tmp_path: Path,
) -> None:
    provider = FakeProvider(
        composition_error=ProviderError(
            "provider_timeout",
            retryable=True,
        )
    )
    pipeline, _ = make_pipeline(tmp_path, provider=provider)

    result = run(
        pipeline.consult(
            message="网购商品有质量问题，商家拒绝退货，价款800元",
            jurisdiction="CN",
        )
    )

    assert result.turn_kind == "initial_plan"
    assert result.draft is not None
    assert result.rendered is not None
    assert result.degraded is True
    assert result.public_payload()["degraded"] is True
    # 降级时保留规则生成的原方案：处理思路不能换成通用兜底句，
    # 证据和行动清单也不能被本地草稿截短。
    playbook = pipeline.registry.get("return_refused")
    plan = result.draft.plan
    assert plan.summary.startswith("依据当前已确认事实，规则结果为")
    assert [item.text for item in plan.evidence_now] == list(
        playbook.evidence_now
    )
    assert [step.text for step in plan.actions] == list(playbook.actions)
    assert plan.communication_text == plan.communication_guide.message


def test_provider_failure_fallback_is_marked_degraded(
    tmp_path: Path,
) -> None:
    provider = FakeProvider(
        error=ProviderError("provider_timeout", retryable=True)
    )
    pipeline, store = make_pipeline(tmp_path, provider=provider)

    result = run(pipeline.consult(message="房东不退押金"))

    assert result.degraded is True
    stored = store.list_turns(result.session_id)[-1].response
    assert stored["degraded"] is True


def test_consult_response_reads_legacy_turns_without_degraded_flag(
    tmp_path: Path,
) -> None:
    pipeline, _ = make_pipeline(tmp_path, provider=FakeProvider())
    payload = run(pipeline.consult(message="房东不退押金")).public_payload()
    payload.pop("degraded")

    assert ConsultResponse.model_validate(payload).degraded is False
