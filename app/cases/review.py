"""A typed user assertion is saved as an immutable local conversation turn."""
from __future__ import annotations

from datetime import date, timedelta
import math
from uuid import uuid4

from app.agent.errors import ConsultationConflictError, RequestInputError, SessionNotFoundError
from app.agent.fact_summary import LABELS, REASONS, summarize_case_facts
from app.api.schemas import ConsultResponse
from app.db.contracts import ConsultationCommitCommand, SessionUpdateCommand, TurnWriteCommand
from app.playbooks.schema import normalize_slot_value


EXTRA_LABELS = {
    "has_checkout_photos": "是否保留退房照片", "landlord_has_receipt": "房东是否提供维修凭证",
    "has_written_notice": "是否发出书面通知", "damage_description": "损坏情况描述",
    "consumer_confirmed_exclusion": "是否明确确认不适用无理由退货",
    "contract_text": "相关合同约定", "employer_controls_records": "单位是否掌握相关记录",
    "employment_ongoing": "是否仍在职", "excluded_category": "商品是否属于例外类别",
    "goods_intact": "商品是否完好", "has_acceptance_record": "是否有验收记录",
    "has_authentication_evidence": "是否有鉴别材料", "has_counterclaim": "是否涉及反诉",
    "has_overtime_records": "是否有加班记录", "has_payment_proof": "是否有付款凭证",
    "has_pre_charge_notice": "扣费前是否有提醒", "has_pre_service_notice": "服务前是否有提醒",
    "has_written_contract": "是否有书面合同", "overtime_kind": "加班类型",
    "personal_injury": "是否涉及人身损害", "platform_purchase": "是否通过平台购买",
    "requires_appraisal": "是否需要鉴定", "safety_risk": "是否存在安全风险",
    "seller_contact_available": "能否联系经营者", "service_started": "服务是否已经开始",
    "user_selected_option": "用户选择的处理方式",
}
OPTION_LABELS = REASONS | {
    "service_not_provided": "尚未提供服务", "closure": "经营者停业或关闭",
    "unfair_term": "合同条款争议", "service_quality": "服务质量争议",
    "delayed_service": "服务迟延", "termination_refund": "解除服务并退款",
    "workday": "工作日", "rest_day": "休息日", "statutory_holiday": "法定节假日",
    "mixed": "涉及多种加班", "unknown": "尚不确定",
}


def _label(slot):
    return LABELS.get(slot.name) or EXTRA_LABELS.get(slot.name) or slot.ask or slot.description or "待核对事项"


def _active_scenario(session, latest):
    kind = latest.response.get("turn_kind")
    coverage = latest.response.get("coverage") or {}
    if kind in {"new_case", "unverified_guidance", "emergency_guidance"} or coverage.get("mode") in {"unverified_guidance", "emergency_guidance"}:
        return None
    return session.scenario_id


def _source(records, key, value):
    source = None
    for record in reversed(records):
        turn = record.turn
        if key not in turn.facts or turn.facts[key] != value:
            if source is not None:
                break
            continue
        for marker in turn.rule_matches:
            if marker.get("kind") == "user_fact_review" and key in marker.get("values", {}) and marker["values"][key] == value:
                return record, "confirmed"
        source = record
    return source, "unconfirmed"


def _typed_value(slot, value):
    if value is None:
        return None
    if slot.type == "boolean" and type(value) is not bool:
        raise ValueError()
    if slot.type in {"number", "integer"}:
        if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1e15:
            raise ValueError()
        if slot.type == "integer" and int(value) != value:
            raise ValueError()
    if slot.type in {"string", "enum", "date"} and not isinstance(value, str):
        raise ValueError()
    normalized = normalize_slot_value(slot, value.strip() if isinstance(value, str) else value)
    return normalized.isoformat() if isinstance(normalized, date) else normalized


class CaseReviewService:
    def __init__(self, history):
        self.history = history
        self.store = history.store
        self.registry = history.registry

    def _snapshot(self, session_id, owner_id):
        # Load ownership/retention through the same repository boundary as history once.
        loader = getattr(self.history, "get_session_snapshot", None)
        if callable(loader):
            snapshot = loader(session_id, owner_id=owner_id)
        else:
            self.history.get_session(session_id, owner_id=owner_id)
            snapshot = self.store.get_session_history(session_id, owner_id=owner_id)
        if snapshot is None or not snapshot.turns:
            raise SessionNotFoundError()
        return snapshot.session, snapshot.turns

    def read(self, session_id, *, owner_id):
        session, records = self._snapshot(session_id, owner_id)
        return self.render_snapshot(session_id, session, records)

    def render_snapshot(self, session_id, session, records):
        scenario = _active_scenario(session, records[-1].turn)
        fields = []
        if scenario is not None:
            playbook = self.registry.get(scenario)
            required = {slot.name for slot in playbook.slots.required}
            for slot in playbook.slots.all:
                value = session.facts.get(slot.name)
                source, state = _source(records, slot.name, value) if value is not None else (None, "missing")
                fields.append({
                    "key": slot.name, "label": _label(slot), "type": slot.type, "value": value,
                    "options": [{"value": option, "label": OPTION_LABELS.get(option, option)} for option in slot.values or []],
                    "required": slot.name in required, "review_state": state,
                    "source_turn_id": source.turn.id if source else None,
                    "source_excerpt": (("用户逐项确认：" if state == "confirmed" else "本轮整理线索（不代表逐字出处）：") + source.turn.user_message[:260]) if source else None,
                    "attachment_ids": [record.id for record in source.attachments] if source else [],
                })
        return {"session_id": session_id, "scenario_id": scenario, "latest_turn_id": records[-1].turn.id, "fields": fields}

    def apply(self, session_id, *, owner_id, payload):
        session, records = self._snapshot(session_id, owner_id)
        latest = records[-1].turn
        if latest.id != str(payload.expected_latest_turn_id):
            raise ConsultationConflictError("案情已更新，请刷新核对后再保存")
        scenario = _active_scenario(session, latest)
        if scenario is None or scenario != payload.expected_scenario_id:
            raise RequestInputError("当前案件主题不一致，请先通过对话确认主题")
        slots = self.registry.get(scenario).slots.by_name
        values = {}
        try:
            for key, value in payload.updates.items():
                if key not in slots:
                    raise ValueError()
                values[key] = _typed_value(slots[key], value)
        except (ValueError, TypeError, OverflowError):
            raise RequestInputError("事实类型、日期、金额或选项无效，请核对后重试") from None
        facts = dict(session.facts)
        for key, value in values.items():
            if value is None:
                facts.pop(key, None)
            else:
                facts[key] = value
        readable = []
        for key, value in values.items():
            shown = "撤回，暂不确定" if value is None else ("是" if value is True else "否" if value is False else OPTION_LABELS.get(value, value) if isinstance(value, str) else str(value))
            readable.append(f"{_label(slots[key])}：{shown}")
        message = "【案情核对】我确认以下内容：" + "；".join(readable)
        turn_id = str(uuid4())
        text = "已保存你的案情确认。本次未调用模型；旧答复保持原样，尚未按新案情重新分析。请在下一条消息说明需要继续解决的问题。"
        response = ConsultResponse.model_validate({
            "session_id": session_id, "turn_id": turn_id, "audit_id": str(uuid4()),
            "followup_round": 0, "can_ask_more": True, "status": "need_more_facts", "turn_kind": "fact_collection",
            "coverage": latest.response.get("coverage"), "case_facts": list(summarize_case_facts(self.registry, scenario, facts)),
            "reply": {"text": text, "suggested_actions": [], "citation_refs": [], "new_case": None},
            "questions": ["接下来你希望解决什么问题？"], "limitations": ["用户确认仅表示当前陈述，不等同于材料真实或法律结论已获核实。"],
            "regeneration_available": False,
            "usage": {"provider": "local", "model": "case-review-v1", "request_id": None, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "estimated_cost_usd": None},
        })
        command = ConsultationCommitCommand(owner_id=owner_id, session_id=session_id,
            session=SessionUpdateCommand(scenario_id=scenario, facts=facts, followup_round=0, status="need_more_facts", jurisdiction=session.jurisdiction),
            turn=TurnWriteCommand(turn_id=turn_id, user_message=message, facts=facts,
                rule_matches=({"kind": "user_fact_review", "values": values},),
                response=response.model_dump(mode="json"), provider_name="local", provider_model="case-review-v1"),
            expected_latest_turn_id=str(payload.expected_latest_turn_id),
            occurred_at=max(self.store._utc(None), latest.created_at + timedelta(microseconds=1)))
        self.store.persist_session_turn(command)
