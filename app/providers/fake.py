from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import uuid4

from app.agent.errors import ProviderError
from app.agent.fact_assertions import asserted_numbers, asserted_text, filter_asserted_facts
from app.agent.models import (
    CaseContinuationContext,
    CaseContinuationResult,
    ExtractionResult,
    PolishingDraft,
    UsageInfo,
)
from app.agent.grounding import (
    GroundedAnswerComposition,
    GroundingPacket,
    build_local_answer,
)
from app.agent.progression import classify_turn_intent, is_direct_question
from app.agent.routing import (
    FORMAL_TOPIC_IDS,
    GENERIC_FACT_NAMES,
    UNVERIFIED_TOPIC_IDS,
    SafetySignalGate,
    topic_signal_score,
)
from app.attachments.models import AttachmentEvidenceContext
from app.providers.base import scenario_definition


_DATE_PATTERN = re.compile(
    r"(?P<year>20\d{2})[-年/.](?P<month>\d{1,2})[-月/.](?P<day>\d{1,2})日?"
)
_MONEY_PATTERN = re.compile(
    r"(?:人民币|￥|¥)?\s*(\d+(?:\.\d+)?)\s*(?:元|块)"
)
_REPLACEMENT_GOAL_WORDS = ("补发", "重新发货", "重发", "换成正确")


class FakeProvider:
    name = "fake"
    model = "fake-deterministic-v1"

    def __init__(
        self,
        responses: Iterable[ExtractionResult] | None = None,
        *,
        continuation_responses: (
            Iterable[CaseContinuationResult] | None
        ) = None,
        composition_responses: (
            Iterable[GroundedAnswerComposition] | None
        ) = None,
        error: ProviderError | None = None,
        composition_error: ProviderError | None = None,
    ) -> None:
        self._responses = deque(responses or ())
        self._continuation_responses = deque(
            continuation_responses or ()
        )
        self._composition_responses = deque(
            composition_responses or ()
        )
        self._error = error
        self._composition_error = composition_error
        self.extraction_calls = 0
        self.continuation_calls = 0
        self.composition_calls = 0
        self.extraction_evidence_calls: list[
            tuple[AttachmentEvidenceContext, ...]
        ] = []
        self.extraction_context_calls: list[dict[str, object]] = []
        self.continuation_evidence_calls: list[
            tuple[AttachmentEvidenceContext, ...]
        ] = []
        self.composition_packet_calls: list[GroundingPacket] = []

    async def analyze_skill(self, packet, *, timeout_seconds=None):
        from app.agent.errors import ProviderUnavailableError
        raise ProviderUnavailableError('离线模式不支持AI实务技能，请选择在线模型')

    async def crosscheck_materials(self, packet, *, timeout_seconds=None):
        from app.agent.errors import ProviderUnavailableError
        raise ProviderUnavailableError('离线模式不支持AI交叉核对，请选择在线模型')

    async def analyze_materials(self, packet, *, timeout_seconds=None):
        from app.agent.errors import ProviderUnavailableError
        raise ProviderUnavailableError('离线模式不支持AI材料审阅，请选择在线模型或使用快速规则提取')

    async def generate_document(self, packet, *, timeout_seconds=None):
        from app.agent.errors import ProviderUnavailableError
        raise ProviderUnavailableError("离线模式不支持AI文书生成，请使用免费模板")

    async def extract_facts(
        self,
        message: str,
        context: dict[str, object],
        evidence: tuple[AttachmentEvidenceContext, ...] = (),
        *,
        timeout_seconds: float | None = None,
    ) -> ExtractionResult:
        del timeout_seconds
        self.extraction_calls += 1
        self.extraction_evidence_calls.append(tuple(evidence))
        self.extraction_context_calls.append(dict(context))
        if self._error is not None:
            raise self._error
        if self._responses:
            return self._responses.popleft()

        candidate_topic_id = self._classify(message, context)
        definition = scenario_definition(context, candidate_topic_id)
        if definition:
            facts = self._extract_known_facts(
                candidate_topic_id,
                message,
                existing=context.get("existing_facts", {}),
            )
        else:
            facts = _extract_generic_facts(asserted_text(message))
        allowed_slots = {
            str(name)
            for name in definition.get("allowed_slot_names", [])
            if isinstance(name, str)
        }
        if not definition:
            allowed_slots = {
                str(name)
                for name in context.get(
                    "generic_fact_names",
                    GENERIC_FACT_NAMES,
                )
                if isinstance(name, str)
            }
        if allowed_slots:
            facts = {
                name: value
                for name, value in facts.items()
                if name in allowed_slots
            }
        required_slots = [
            str(name)
            for name in definition.get("required_slot_names", [])
            if isinstance(name, str)
        ]
        existing = context.get("existing_facts", {})
        existing_names = set(existing) if isinstance(existing, dict) else set()
        unknown = [
            name
            for name in required_slots
            if name not in facts and name not in existing_names
        ]
        turn_intent = classify_turn_intent(message)
        explicit_question, bounded_answer, facts_to_verify = (
            _bounded_question_answer(
                message,
                candidate_topic_id=candidate_topic_id,
                turn_intent=turn_intent,
            )
        )
        return ExtractionResult(
            candidate_topic_id=candidate_topic_id,
            topic_label=_topic_label(context, candidate_topic_id),
            turn_intent=turn_intent,
            facts=facts,
            unknown_slots=unknown,
            risk_flags=list(SafetySignalGate().detect(message)),
            explicit_question=explicit_question,
            bounded_answer=bounded_answer,
            facts_to_verify=facts_to_verify,
            confidence=(
                0.99
                if candidate_topic_id not in {"unknown", "unsupported"}
                else 0.0
            ),
            provider=self.name,
            model=self.model,
            request_id=f"fake-{uuid4()}",
            usage=UsageInfo(),
        )

    async def continue_case(
        self,
        message: str,
        context: CaseContinuationContext,
        evidence: tuple[AttachmentEvidenceContext, ...] = (),
        *,
        timeout_seconds: float | None = None,
    ) -> CaseContinuationResult:
        del timeout_seconds
        self.continuation_calls += 1
        self.continuation_evidence_calls.append(tuple(evidence))
        if self._error is not None:
            raise self._error
        if self._continuation_responses:
            return self._continuation_responses.popleft()

        new_scenario_id = self._classify_new_case(message, context)
        if new_scenario_id is not None:
            return CaseContinuationResult(
                route="new_case",
                scenario_id=new_scenario_id,
                confidence=0.99,
                provider=self.name,
                model=self.model,
                request_id=f"fake-{uuid4()}",
                usage=UsageInfo(),
            )

        action_refs = [
            action.ref for action in context.locked_case.actions[:2]
        ]
        citation_refs = [
            citation.ref for citation in context.locked_case.citations[:1]
        ]
        if action_refs:
            answer = (
                "先保留对方不配合的记录，再按现有方案中的下一步操作"
                "推进；如平台或对方仍拒绝处理，保存新的书面反馈。"
            )
        else:
            answer = "先保存对方不配合的记录，并继续按现有方案推进。"
        facts = self._extract_known_facts(
            context.current_scenario.id,
            message,
            existing=context.existing_facts,
        )
        facts.pop("issue_type", None)
        if any(context.existing_facts.get(name) != value for name, value in facts.items()):
            answer = "已根据你本轮明确补充或更正的事实重新核对。"
        return CaseContinuationResult(
            route="same_case",
            scenario_id=context.current_scenario.id,
            facts=facts,
            cleared_slots=[],
            answer=answer,
            action_refs=action_refs,
            citation_refs=citation_refs,
            confidence=0.99,
            provider=self.name,
            model=self.model,
            request_id=f"fake-{uuid4()}",
            usage=UsageInfo(),
        )

    async def compose_grounded_answer(
        self,
        packet: GroundingPacket,
        *,
        timeout_seconds: float | None = None,
    ) -> GroundedAnswerComposition:
        del timeout_seconds
        self.composition_calls += 1
        self.composition_packet_calls.append(packet)
        if self._composition_error is not None:
            raise self._composition_error
        if self._error is not None:
            raise self._error
        if self._composition_responses:
            return self._composition_responses.popleft()
        draft = build_local_answer(packet)
        return GroundedAnswerComposition(
            **draft.model_dump(mode="python"),
            provider=self.name,
            model=self.model,
            request_id=f"fake-{uuid4()}",
            usage=UsageInfo(),
        )

    async def polish_text(
        self,
        draft: PolishingDraft,
        *,
        timeout_seconds: float | None = None,
    ) -> str:
        del timeout_seconds
        if self._error is not None:
            raise self._error
        return draft.text

    @staticmethod
    def _classify_new_case(
        message: str,
        context: CaseContinuationContext,
    ) -> str | None:
        current_id = context.current_scenario.id
        registered_ids = {
            scenario.id for scenario in context.registered_scenarios
        }
        best_id: str | None = None
        best_score = topic_signal_score(current_id, message)
        for scenario_id in FORMAL_TOPIC_IDS:
            if (
                scenario_id == current_id
                or scenario_id not in registered_ids
            ):
                continue
            score = topic_signal_score(scenario_id, message)
            if score > best_score:
                best_id = scenario_id
                best_score = score
        return best_id

    @staticmethod
    def _classify(message: str, context: dict[str, object]) -> str:
        current = context.get("current_scenario_id")

        candidate_contract = "allowed_topic_ids" in context
        allowed_key = (
            "allowed_topic_ids"
            if candidate_contract
            else "allowed_scenario_ids"
        )
        allowed = {
            str(item)
            for item in context.get(allowed_key, [])
            if isinstance(item, str)
        }
        best_id = "unknown" if candidate_contract else "unsupported"
        best_score = 0
        topic_ids = (
            (*FORMAL_TOPIC_IDS, *UNVERIFIED_TOPIC_IDS)
            if candidate_contract else FORMAL_TOPIC_IDS
        )
        for topic_id in topic_ids:
            if allowed and topic_id not in allowed:
                continue
            score = topic_signal_score(topic_id, message)
            if score > best_score:
                best_id = topic_id
                best_score = score
        if best_score == 0 and isinstance(current, str) and current:
            return current
        if best_score == 0 and candidate_contract:
            previous = context.get("previous_topic_id")
            if (
                isinstance(previous, str)
                and previous
                and (not allowed or previous in allowed)
            ):
                return previous
        return best_id

    @staticmethod
    def _extract_known_facts(
        scenario_id: str,
        message: str,
        *,
        existing: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        facts: dict[str, Any] = {}
        original_message = message
        message = asserted_text(message)
        amounts = [float(value) for value in _MONEY_PATTERN.findall(message)]
        parsed_date = _parse_date(message)

        if scenario_id == "deposit_deduction":
            facts.update(_deposit_amounts(message, existing or {}))
            if parsed_date is not None:
                facts["lease_end_date"] = parsed_date.isoformat()
            facts.update(_deposit_reason(message))
            for name, phrases in (
                ("has_checkout_photos", ("退房照片", "交房照片", "拍了照片")),
                ("landlord_has_receipt", ("发票", "收据", "维修单")),
                ("has_written_notice", ("书面通知", "扣款通知", "短信通知", "微信通知")),
            ):
                present = _positive(message, phrases)
                if present is not None:
                    facts[name] = present
            contract_term = _contract_deduction_term(message)
            if contract_term is not None:
                facts["contract_has_deduction_term"] = contract_term
        elif scenario_id == "overtime_pay":
            facts["issue_type"] = _overtime_issue(original_message)
            if parsed_date is not None:
                facts["dispute_date"] = parsed_date.isoformat()
            if amounts:
                facts["claimed_amount"] = amounts[0]
        elif scenario_id == "return_refused":
            facts["issue_type"] = _return_issue(original_message)
            if parsed_date is not None:
                facts["purchase_date"] = parsed_date.isoformat()
            if amounts:
                facts["purchase_amount"] = amounts[0]
        elif scenario_id == "prepaid_card":
            facts["issue_type"] = _prepaid_issue(original_message)
            if amounts:
                facts["remaining_amount"] = amounts[-1]
        elif scenario_id == "counterfeit_goods":
            facts["issue_type"] = _counterfeit_issue(original_message)
            if amounts:
                facts["purchase_amount"] = amounts[0]
        elif scenario_id == "training_refund":
            facts["issue_type"] = _training_issue(original_message)
            if amounts:
                facts["remaining_amount"] = amounts[-1]
        elif scenario_id == "auto_renewal":
            facts["issue_type"] = _renewal_issue(original_message)
            if parsed_date is not None:
                facts["charge_date"] = parsed_date.isoformat()
            if amounts:
                facts["charge_amount"] = amounts[0]
        elif scenario_id == "renovation_default":
            facts["issue_type"] = _renovation_issue(original_message)
            if amounts:
                facts["contract_amount"] = amounts[0]
        elif scenario_id == "small_claim_procedure":
            facts["issue_type"] = _procedure_issue(original_message)
            if parsed_date is not None:
                facts["filing_date"] = parsed_date.isoformat()
            if amounts:
                facts["claim_amount"] = amounts[0]
        return filter_asserted_facts(original_message, facts)


def _extract_generic_facts(message: str) -> dict[str, Any]:
    facts: dict[str, Any] = {}
    amounts = [float(value) for value in _MONEY_PATTERN.findall(message)]
    parsed_date = _parse_date(message)
    if parsed_date is not None:
        facts["event_time"] = parsed_date.isoformat()
    if amounts:
        facts["amount"] = amounts[0]
    return facts


def _bounded_question_answer(
    message: str,
    *,
    candidate_topic_id: str,
    turn_intent: str,
) -> tuple[str | None, str | None, list[str]]:
    if turn_intent == "stated_goal":
        if candidate_topic_id == "return_refused" and any(
            word in message for word in _REPLACEMENT_GOAL_WORDS
        ):
            return (
                None,
                (
                    "可以先把补发正确商品作为当前明确诉求。通过平台"
                    "聊天写明订单号、错发商品、应补发商品和答复期限，"
                    "并保存发送及已读记录。"
                ),
                ["商家是否已经收到补发要求并给出答复"],
            )
        return (
            None,
            "可以先把这项要求作为当前明确诉求，并通过可留痕渠道告知对方。",
            ["对方是否已经收到该诉求并作出书面回应"],
        )
    if not is_direct_question(message):
        return None, None, []

    question = message.strip()[:300]
    if candidate_topic_id == "game_account_dispute":
        facts_to_verify = [
            "对方真实身份及可用于送达的联系信息",
            "双方关于借用账号和使用范围的约定",
            "平台封禁原因、实际损失及其与对方行为的关系",
        ]
        if any(word in message for word in ("起诉", "法院", "立案")):
            return (
                question,
                (
                    "现有信息暂时不足以判断能否直接起诉。能否起诉以及"
                    "应向哪里提出，取决于能否确认对方身份和送达信息、"
                    "双方的借号约定，以及封禁原因、实际损失与对方行为"
                    "之间的关系。"
                ),
                facts_to_verify,
            )
        return (
            question,
            (
                "可以先修改密码、退出其他登录并保护验证码，再向游戏"
                "平台申诉封禁并索取处罚和登录记录。现有信息不足以直接"
                "判断对方责任或最终处理结果。"
            ),
            facts_to_verify,
        )

    return (
        question,
        (
            "现有信息暂时不足以直接判断结论。需要先核对完整经过、"
            "对方身份或负责处理的主体，以及现有证据和实际影响，"
            "再确定下一步。"
        ),
        [
            "事件的完整经过和当前状态",
            "对方身份或负责处理的主体",
            "现有证据和已经发生的实际影响",
        ],
    )


def _topic_label(
    context: dict[str, object],
    topic_id: str,
) -> str | None:
    definitions = context.get("topic_definitions")
    if not isinstance(definitions, Mapping):
        return None
    selected = definitions.get(topic_id)
    if not isinstance(selected, Mapping):
        return None
    label = selected.get("label")
    return label if isinstance(label, str) and label.strip() else None


def _parse_date(message: str) -> date | None:
    match = _DATE_PATTERN.search(message)
    if not match:
        return None
    try:
        return date(
            int(match.group("year")),
            int(match.group("month")),
            int(match.group("day")),
        )
    except ValueError:
        return None


def _positive(message: str, phrases: tuple[str, ...]) -> bool | None:
    found = None
    for phrase in phrases:
        for match in re.finditer(re.escape(phrase), message):
            prefix = message[max(0, match.start() - 12):match.start()]
            negative = re.search(r"(?:没有|没|未|无|不)(?:提供|出示|拿出|拍摄|拍|保留|收到|任何|有效|维修)*$", prefix)
            if not negative:
                return True
            found = False
    return found


def _deposit_amounts(message: str, existing: Mapping[str, Any]) -> dict[str, float]:
    facts = {}
    labels = re.compile(r"押金(?:总额|金额)?|保证金|总额|扣款|扣减|扣除|不退|未退|拒绝返还|扣|维修费|修理费|维修报价")
    previous_name = None
    for clause in re.split(r"[；;，,。\n]", message):
        correction_name = previous_name
        previous_name = None
        previous_end = 0
        for match in _MONEY_PATTERN.finditer(clause):
            prefix = clause[previous_end:match.start()]
            previous_end = match.end()
            candidates = list(labels.finditer(prefix))
            deposit_is_withheld = False
            if candidates:
                label = candidates[-1]
                text = label.group()
                before_label = prefix[max(0, label.start() - 8):label.start()]
                deposit_is_withheld = text.startswith("押金") and bool(re.search(
                    r"(?:扣|不退)(?:了|着|除|减|全部|所有的)?$", before_label,
                ))
                if text in {"维修费", "修理费", "维修报价"}:
                    name = "repair_cost"
                elif deposit_is_withheld or text in {"扣款", "扣减", "扣除", "不退", "未退", "拒绝返还", "扣"}:
                    name = "withheld_amount"
                else:
                    name = "deposit_amount"
            elif re.fullmatch(r"\s*(?:是|共|总共|一共|实际(?:是|为)?|更正为|应该是|正确的是)?\s*", prefix) and not clause[match.end():].strip():
                name = correction_name if prefix.strip() else None
                if name is None:
                    name = next((name for name in ("deposit_amount", "withheld_amount") if name not in existing and name not in facts), None)
            else:
                continue
            previous_name = name
            correction_name = name
            if name is None or Decimal(match.group(1)) not in asserted_numbers(prefix + match.group()):
                continue
            amount = float(match.group(1))
            facts[name] = amount
            if (
                name == "withheld_amount"
                and "deposit_amount" not in existing
                and (deposit_is_withheld or clause[match.end():].startswith("押金"))
            ):
                facts.setdefault("deposit_amount", amount)
    return facts


def _deposit_reason(message: str) -> dict[str, object]:
    if any(word in message for word in ("正常损耗", "自然损耗", "住旧")):
        return {"landlord_reason": "normal_wear"}
    if any(word in message for word in ("钉孔", "钉子眼")):
        return {"landlord_reason": "nail_holes"}
    if any(word in message for word in ("划痕", "掉漆", "磕碰")):
        return {"landlord_reason": "minor_scuff"}
    if any(word in message for word in ("损坏", "弄坏", "破损")):
        return {"landlord_reason": "real_damage"}
    if any(word in message for word in ("水电", "燃气", "物业欠费")):
        return {"landlord_reason": "unpaid_bill"}
    if any(word in message for word in ("提前退租", "违约退租")):
        return {"landlord_reason": "early_exit"}
    if any(word in message for word in ("没理由", "没有理由", "说不清")):
        return {"landlord_reason": "no_reason"}
    return {}


def _contract_deduction_term(message: str) -> bool | None:
    negative_phrases = (
        "合同没写",
        "合同没有写",
        "没有约定",
        "未约定",
        "没约定",
        "不得扣",
        "不可扣",
        "禁止扣",
    )
    if any(phrase in message for phrase in negative_phrases):
        return False
    positive_phrases = (
        "合同写了",
        "合同约定",
        "明确约定",
        "约定可以扣",
        "约定能扣",
    )
    if any(phrase in message for phrase in positive_phrases):
        return True
    return None


def _overtime_issue(message: str) -> str:
    if any(word in message for word in ("仲裁管辖", "合同履行地", "单位所在地")):
        return "arbitration_jurisdiction"
    if "时效" in message:
        return "arbitration_limit"
    if "举证" in message or "证据" in message:
        return "evidence_burden"
    if "支付令" in message:
        return "payment_order"
    if "劳动部门" in message or "行政投诉" in message:
        return "administrative_remedy"
    if any(word in message for word in ("调解", "处理路径", "怎么维权")):
        return "dispute_path"
    if "强迫" in message or "强制加班" in message:
        return "forced_overtime"
    if "工资" in message and ("拖欠" in message or "没发" in message):
        return "wage_arrears"
    if any(word in message for word in ("时长", "上限", "每月")):
        return "working_time_limit"
    return "overtime_compensation"


def _return_issue(message: str) -> str:
    if any(word in message for word in ("发错货", "错发", "发错", "补发")):
        return "wrong_delivery"
    if "拆包" in message or "开箱" in message:
        return "unpacked_inspection"
    if "默认勾选" in message or "默认同意" in message:
        return "default_no_return_option"
    if "耐用" in message or "六个月" in message or "举证" in message:
        return "durable_goods_evidence"
    if "质量" in message or "瑕疵" in message:
        return "quality_problem"
    if "订单" in message or "合同成立" in message:
        return "order_formation"
    return "seven_day_return"


def _prepaid_issue(message: str) -> str:
    if "停业" in message or "跑路" in message:
        return "closure"
    if "书面合同" in message or "没签合同" in message:
        return "missing_written_contract"
    if "经营风险" in message or "经营异常" in message:
        return "business_risk"
    if "不退款" in message or "概不退款" in message:
        return "unfair_term"
    if "投诉" in message or "部门" in message:
        return "dispute_channel"
    return "service_not_provided"


def _counterfeit_issue(message: str) -> str:
    if "行政处罚" in message or "罚款" in message:
        return "administrative_penalty"
    if any(word in message for word in ("卖家信息", "真实名称", "联系方式")):
        return "seller_identity"
    if "平台" in message:
        return "platform_responsibility"
    if "三倍" in message or "欺诈" in message:
        return "consumer_fraud"
    if any(word in message for word in ("修理", "更换", "质量不合格")):
        return "quality_remedy"
    return "counterfeit"


def _training_issue(message: str) -> str:
    if "停业" in message:
        return "closure"
    if any(word in message for word in ("质量", "宣传", "师资", "不一样")):
        return "service_quality"
    if "解除后" in message or "恢复原状" in message:
        return "termination_refund"
    if "延期" in message or "不开课" in message:
        return "delayed_service"
    if "合同" in message and "不退" in message:
        return "unfair_term"
    return "service_not_provided"


def _renewal_issue(message: str) -> str:
    if "默认勾选" in message or "搭售" in message:
        return "default_option"
    if "小字" in message or "格式条款" in message:
        return "hidden_term"
    return "no_reminder"


def _renovation_issue(message: str) -> str:
    if "承揽" in message or "交付成果" in message:
        return "contract_nature"
    if "质量" in message or "返工" in message:
        return "quality_problem"
    if "完工前" in message or "随时解除" in message:
        return "owner_termination"
    if "全面履行" in message or "按约履行" in message:
        return "full_performance"
    if "可得利益" in message or "损失赔偿" in message:
        return "damages"
    if "违约金" in message:
        return "penalty_adjustment"
    if any(word in message for word in ("延期", "催告", "不施工", "解除")):
        return "delayed_termination"
    return "other"


def _procedure_issue(message: str) -> str:
    if "鉴定" in message or "评估" in message:
        return "excluded_case"
    if "几个月" in message or "审结" in message:
        return "time_limit"
    if "异议" in message:
        return "objection"
    return "eligibility"
