from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import yaml

from app.agent.errors import ProviderError
from app.jurisdiction.rules import JurisdictionRegistry, evaluate_jurisdiction
from app.playbooks.evaluator import evaluate_playbook
from app.playbooks.registry import PlaybookRegistry
from app.playbooks.schema import Playbook
from app.rendering.communication import build_communication_guide
from app.rendering.models import LegalCitation, build_consultation_draft
from app.rendering.renderer import PlanRenderer
from app.retrieval.database import (
    StatuteRecord,
    connect_database,
    get_statute_by_ref,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _playbook() -> Playbook:
    path = PROJECT_ROOT / "app" / "playbooks" / "deposit_deduction.yaml"
    return Playbook.model_validate(
        yaml.safe_load(path.read_text(encoding="utf-8"))
    )


def _statutes(playbook: Playbook) -> list[StatuteRecord]:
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


def _draft():
    playbook = _playbook()
    evaluation = evaluate_playbook(
        playbook,
        {
            "deposit_amount": 2000,
            "withheld_amount": 2000,
            "landlord_reason": "normal_wear",
            "contract_has_deduction_term": False,
        },
    )
    jurisdictions = JurisdictionRegistry.from_path(
        PROJECT_ROOT / "app" / "jurisdiction" / "data.yaml"
    )
    outcome = evaluate_jurisdiction(
        playbook,
        jurisdictions,
        jurisdiction="CN",
        facts=evaluation.facts,
    )
    return build_consultation_draft(
        playbook,
        evaluation,
        _statutes(playbook),
        outcome,
    )


def _required_facts(playbook: Playbook) -> dict[str, object]:
    facts: dict[str, object] = {}
    for slot in playbook.slots.required:
        if slot.type == "enum":
            facts[slot.name] = (slot.values or [])[0]
        elif slot.type == "number":
            facts[slot.name] = 1000
        elif slot.type == "integer":
            facts[slot.name] = 1
        elif slot.type == "boolean":
            facts[slot.name] = False
        elif slot.type == "date":
            facts[slot.name] = "2026-08-08"
        else:
            facts[slot.name] = "已确认事实"
    return facts


def test_citation_can_only_be_converted_from_statute_record() -> None:
    with pytest.raises(TypeError, match="StatuteRecord"):
        LegalCitation.from_statute(  # type: ignore[arg-type]
            {
                "ref": "伪造法.第一条",
                "content": "模型生成内容",
            }
        )


def test_deposit_guide_does_not_require_the_landlords_deduction_explanation_before_asking_for_it():
    playbook = _playbook()
    evaluation = evaluate_playbook(playbook, {'deposit_amount': 2000, 'withheld_amount': 2000,
        'landlord_reason': 'no_reason', 'contract_has_deduction_term': False})
    guide = build_communication_guide(playbook, evaluation)
    assert '已有' in guide.when_to_send
    assert '扣款说明后' not in guide.when_to_send
    assert '请逐项列明' in guide.message


def test_builder_requires_every_mandatory_reference() -> None:
    playbook = _playbook()
    draft = _draft()
    evaluation = evaluate_playbook(playbook, draft.facts)
    jurisdictions = JurisdictionRegistry.from_path(
        PROJECT_ROOT / "app" / "jurisdiction" / "data.yaml"
    )
    outcome = evaluate_jurisdiction(
        playbook,
        jurisdictions,
        jurisdiction="CN",
        facts=evaluation.facts,
    )

    with pytest.raises(ValueError, match="缺少强制法条引用"):
        build_consultation_draft(
            playbook,
            evaluation,
            _statutes(playbook)[:-1],
            outcome,
        )


def test_builder_ignores_statutes_outside_playbook_legal_basis() -> None:
    playbook = _playbook()
    evaluation = evaluate_playbook(playbook, _draft().facts)
    jurisdictions = JurisdictionRegistry.from_path(
        PROJECT_ROOT / "app" / "jurisdiction" / "data.yaml"
    )
    outcome = evaluate_jurisdiction(
        playbook,
        jurisdictions,
        jurisdiction="CN",
        facts=evaluation.facts,
    )
    connection = connect_database(PROJECT_ROOT / "data" / "statutes.db")
    try:
        unrelated = get_statute_by_ref(
            connection,
            "消费者权益保护法.第二十四条",
        )
    finally:
        connection.close()
    assert unrelated is not None

    draft = build_consultation_draft(
        playbook,
        evaluation,
        [*_statutes(playbook), unrelated],
        outcome,
    )

    assert [citation.ref for citation in draft.plan.citations] == [
        basis.ref for basis in playbook.legal_basis
    ]


def test_all_formal_playbooks_build_complete_communication_guides() -> None:
    registry = PlaybookRegistry.from_directory(
        PROJECT_ROOT / "app" / "playbooks"
    )

    for playbook in registry.playbooks:
        evaluation = evaluate_playbook(
            playbook,
            _required_facts(playbook),
        )

        guide = build_communication_guide(playbook, evaluation)

        assert guide == build_communication_guide(playbook, evaluation)
        assert guide.recipient != "对方"
        assert guide.channels
        assert guide.when_to_send
        assert guide.objective
        assert playbook.name in guide.message
        assert "当前基于已核验规则" not in guide.message
        assert "已确认信息：事项类型" not in guide.message
        assert "请书面确认收到" in guide.message
        assert guide.after_sending
        assert guide.escalation
        assert guide.required_before_send == []


def test_draft_keeps_legacy_communication_text_in_sync() -> None:
    draft = _draft()

    assert (
        draft.plan.communication_text
        == draft.plan.communication_guide.message
    )


def test_fixed_templates_render_evidence_first_without_html_entity_corruption() -> None:
    draft = _draft()
    plain_message = '请核对 "A & B" 押金<2000>元并确认\'原件\'。'
    injected_guide = draft.plan.communication_guide.model_copy(
        update={"message": plain_message}
    )
    injected = draft.plan.model_copy(
        update={
            "communication_text": plain_message,
            "communication_guide": injected_guide,
        }
    )
    draft = draft.model_copy(update={"plan": injected})
    renderer = PlanRenderer(
        PROJECT_ROOT / "app" / "rendering" / "templates"
    )

    documents = renderer.render(draft)

    assert documents.plan_text.startswith("【立即保全证据】")
    assert documents.plan_text.index("【立即保全证据】") < (
        documents.plan_text.index("【初步判断】")
    )
    assert plain_message in documents.plan_text
    for entity in ("&amp;", "&#34;", "&#39;", "&lt;", "&gt;"):
        assert entity not in documents.plan_text
        assert entity not in documents.evidence_request_text
    assert "住房租赁条例第十条" in documents.plan_text
    assert '城镇国有土地' in documents.plan_text
    assert '适用条件：' in documents.plan_text
    assert "【沟通指南】" in documents.plan_text
    assert "收件对象：" in documents.plan_text
    assert "建议渠道：" in documents.plan_text
    assert "发送时机：" in documents.plan_text
    assert "【发送后动作】" in documents.plan_text
    assert "【升级动作】" in documents.plan_text
    assert documents.evidence_request_text.startswith(
        "材料核对清单：租房押金扣减"
    )


@pytest.mark.parametrize(
    ("raw_status", "expected_label"),
    [
        ("active", "在期限内"),
        ("due_today", "今日到期"),
        ("expired", "已超过期限"),
        ("unknown", "待核对"),
    ],
)
def test_consultation_plan_template_localizes_time_limit_status(
    raw_status: str,
    expected_label: str,
) -> None:
    from datetime import date
    from app.jurisdiction.schema import TimeLimitResult

    draft = _draft()
    time_limit = TimeLimitResult(
        label="劳动争议仲裁申请时效",
        status=raw_status,  # type: ignore[arg-type]
        start_date=date(2026, 1, 1) if raw_status != "unknown" else None,
        deadline=date(2027, 1, 1) if raw_status != "unknown" else None,
        remaining_days=10 if raw_status == "active" else (0 if raw_status == "due_today" else (-5 if raw_status == "expired" else None)),
        legal_ref="劳动争议调解仲裁法.第二十七条",
        reminder="请尽快核对起算日并保留凭证。",
    )
    updated = draft.model_copy(
        update={"plan": draft.plan.model_copy(update={"time_limit": time_limit})}
    )
    renderer = PlanRenderer(PROJECT_ROOT / "app" / "rendering" / "templates")

    text = renderer.render(updated).plan_text

    assert f"状态：{expected_label}" in text
    assert f"状态：{raw_status}" not in text


def test_evidence_checklist_is_not_addressed_to_the_counterparty() -> None:
    from app.rendering.models import EvidenceItem
    draft = _draft()
    reminder = '整理已发送的消息；没有的向机构索取，未发出的不要补写为已发。'
    draft = draft.model_copy(update={'plan': draft.plan.model_copy(update={
        'evidence_now': [EvidenceItem(order=1, text=reminder)]})})
    text = PlanRenderer(PROJECT_ROOT / 'app/rendering/templates').render(draft).evidence_request_text
    assert reminder in text
    assert '供本人整理和核对' in text
    assert '您好' not in text
    assert '请就以下事项提供' not in text
    assert '对无争议部分先行处理' not in text


def test_renderer_rejects_non_whitelisted_template_name() -> None:
    renderer = PlanRenderer(
        PROJECT_ROOT / "app" / "rendering" / "templates"
    )

    with pytest.raises(ValueError, match="白名单"):
        renderer.render(_draft(), plan_template="../../secret.j2")


def test_polishing_failure_falls_back_to_locked_template_text() -> None:
    renderer = PlanRenderer(
        PROJECT_ROOT / "app" / "rendering" / "templates"
    )
    original = renderer.render(_draft())

    class FailingProvider:
        name = "failing"
        model = "failing"

        async def extract_facts(self, message, context):  # pragma: no cover
            raise AssertionError

        async def polish_text(self, draft):
            raise ProviderError("provider_timeout")

    rendered = asyncio.run(
        renderer.render_with_optional_polish(
            _draft(),
            provider=FailingProvider(),
        )
    )

    assert rendered.polish_applied is False
    assert rendered.plan_text == original.plan_text


def test_polishing_updates_both_communication_message_fields_only() -> None:
    class SuccessfulProvider:
        name = "successful"
        model = "successful"

        async def extract_facts(self, message, context):  # pragma: no cover
            raise AssertionError

        async def polish_text(self, draft):
            return "这是润色后且可直接发送的正文。"

    class CapturingRenderer(PlanRenderer):
        captured = None

        def render(self, draft, **kwargs):
            self.captured = draft
            return super().render(draft, **kwargs)

    draft = _draft()
    renderer = CapturingRenderer(
        PROJECT_ROOT / "app" / "rendering" / "templates"
    )

    rendered = asyncio.run(
        renderer.render_with_optional_polish(
            draft,
            provider=SuccessfulProvider(),
        )
    )

    assert rendered.polish_applied is True
    assert renderer.captured is not None
    polished_plan = renderer.captured.plan
    assert polished_plan.communication_text == "这是润色后且可直接发送的正文。"
    assert (
        polished_plan.communication_guide.message
        == polished_plan.communication_text
    )
    assert (
        polished_plan.communication_guide.model_dump(exclude={"message"})
        == draft.plan.communication_guide.model_dump(exclude={"message"})
    )
    assert polished_plan.model_dump(
        exclude={"communication_text", "communication_guide"}
    ) == draft.plan.model_dump(
        exclude={"communication_text", "communication_guide"}
    )


def test_all_playbook_limitations_use_public_language() -> None:
    registry = PlaybookRegistry.from_directory(PROJECT_ROOT / "app" / "playbooks")
    for playbook in registry.playbooks:
        assert "playbook" not in " ".join(playbook.limitations).lower()
