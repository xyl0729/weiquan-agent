from __future__ import annotations

import sqlite3
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from time import monotonic, perf_counter
from typing import Any, Literal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from app.agent.fact_assertions import (
    explicitly_asserted_fact,
    asserted_text,
    filter_asserted_cleared_slots,
    filter_asserted_facts,
    clear_uncertain_conditions,
    reviewed_turn_source,
    unsupported_completed_action,
    contradicts_current_goal,
)
from app.agent.short_answers import PendingAnswer, parse_pending_answer, bind_disposal_short_answer
from app.agent.delivery_resolution import delivery_resolution, has_delivery_context
from app.agent.errors import (
    CaseNoProgressError,
    ConsultationConflictError,
    ConsultationInProgressError,
    ConsultationSessionDeletedError,
    DataIntegrityError,
    InvalidProviderError,
    ProviderError,
    ProviderOutputError,
    RequestInputError,
    SafeApplicationError,
    SessionNotFoundError,
    StorageUnavailableError,
)
from app.agent.progression import (
    classify_turn_intent,
    comparison_units,
    derive_unverified_stage,
    find_duplicate,
    has_emergency_resolution,
    has_unverified_stage_signal,
    is_continuation_message,
    is_direct_question,
    latest_coverage,
    limitation_already_served,
    more_precise_question,
    next_emergency_question,
    next_unfinished_action,
    normalize_visible_text,
    project_response,
    project_turns,
    questions_asked,
    requires_direct_answer,
    requested_unverified_stage,
)
from app.agent.grounding import (
    MAX_GROUNDING_STATUTES,
    GroundedAnswerComposition,
    GroundedAnswerDraft,
    GroundingPacket,
    GroundingStatute,
    SavedCaseDraft,
    build_local_answer,
    build_waiting_preview,
    general_basis_refs,
    merge_grounded_answer,
    should_compose_grounded_answer,
    _requests_communication_text,
    requests_communication_draft,
)
from app.agent.continuation import (
    build_case_continuation_context,
    has_historical_plan,
    needs_fact_review_reanalysis,
)
from app.agent.guidance import GuidanceBuilder
from app.agent.models import (
    CaseContinuationContext,
    CaseContinuationResult,
    CommunicationGuide,
    CoverageResult,
    ExtractionResult,
    GuidanceResult,
    RoutedExtraction,
    TurnKind,
    UsageInfo,
)
from app.agent.routing import (
    GENERIC_FACT_NAMES,
    ScenarioRouter,
    TopicDefinition,
    TopicRegistry,
)
from app.attachments.context import EvidenceContextBuilder
from app.attachments.errors import AttachmentResourceLimitError
from app.attachments.models import (
    AttachmentEvidenceContext,
    AttachmentTurnPublic,
)
from app.attachments.projection import attachment_turn_public
from app.auth.errors import RegistrationRequiredError
from app.config import Settings
from app.db.contracts import (
    AttachmentBindingCommand,
    ConsultationCommitCommand,
    ConversationRepository,
    SessionUpdateCommand,
    TurnWriteCommand,
    LOCAL_DEVELOPMENT_OWNER_ID,
)
from app.db.models import (
    ConsultationIdempotencyClaim,
    SessionRecord,
    TurnRecord,
)
from app.db.contracts import (
    AttachmentRepository,
    ConsultationRepository,
)
from app.jurisdiction.rules import (
    JurisdictionRegistry,
    evaluate_jurisdiction,
)
from app.limits.usage import ProviderUsageControls
from app.limits.reservations import QuotaCallController
from app.playbooks.evaluator import (
    EvaluationResult,
    evaluate_playbook,
    matching_escalations,
)
from app.playbooks.registry import PlaybookRegistry
from app.playbooks.schema import Playbook
from app.agent.fact_summary import summarize_case_facts
from app.providers.base import LLMProvider
from app.providers.catalog import (
    ProviderResolver,
    is_compliant_trial_provider,
    is_disclosed_platform_provider,
)
from app.providers.failover import FailoverProvider
from app.rendering.models import (
    ActionStep,
    EvidenceItem,
    LegalCitation,
    LockedConsultationDraft,
    RenderedDocuments,
    build_consultation_draft,
)
from app.rendering.renderer import PlanRenderer
from app.retrieval.database import (
    StatuteRecord,
    connect_database,
    get_metadata,
    get_statute_by_ref,
)
from app.retrieval.expansion import infer_topic


PipelineStatus = Literal["need_more_facts", "ready", "escalate"]

_RECENT_CONVERSATION_TURNS = 6
_RECENT_USER_MESSAGE_CHARS = 1200
_RECENT_ASSISTANT_REPLY_CHARS = 1600
_PROVIDER_OUTPUT_CLARIFICATION = (
    "请说明争议对象是谁、对方具体做了什么，以及你现在最希望解决的问题。"
)


def _training_penalty_facts(
    message: str, facts: Mapping[str, Any], topic_id: str | None,
) -> dict[str, Any]:
    if topic_id != "training_refund":
        return dict(facts)
    # Read the reported demand, never infer agreement, a percentage or money.
    updated = {name: value for name, value in facts.items() if name != "penalty_disputed"}
    current = asserted_text(message)
    penalty: bool | None = None
    for clause in current.split("；"):
        if "违约金" not in clause:
            continue
        if re.search(
            r'(?:不是|并非|不涉及|不存在|无需|没有|没)\s*(?:支付|扣(?:除|减)?|收取|要求)?\s*违约金'
            r'|(?:没有|没|不)(?:要求|收取|扣(?:除|减)?)(?:任何)?违约金', clause,
        ):
            penalty = False
        elif re.search(
            r'(?:^|我)(?:已经|已|现在)?(?:同意|接受|认可|愿意|决定)[^；。]{0,20}违约金', clause,
        ) and not re.search(
            r'不同意|没有同意|没同意|不接受|不认可|不愿意|尚未决定|没有决定|没决定|反对|拒绝|异议'
            r'|(?:机构|对方|他|她)(?:说|称|声称|表示)', clause,
        ):
            penalty = False
        elif re.search(r'扣|要求|收取|支付|承担|过高|高额|过分|异议|不同意|不认可|不接受|反对|拒绝', clause):
            penalty = True
    if re.search(r'(?:无需|不用|不再)(?:提出|提)?异议|(?:争议|纠纷)(?:已|已经)解决', current):
        penalty = False
    if penalty is not None:
        updated["penalty_disputed"] = penalty
    return updated


PIPELINE_STAGES = (
    "request_validation",
    "session",
    "playbook_registry",
    "safety",
    "extraction",
    "facts_validation",
    "followup",
    "retrieval",
    "rules",
    "jurisdiction",
    "draft",
    "composition",
    "rendering",
    "persistence",
    "response",
)


@dataclass(frozen=True, slots=True)
class PipelineReply:
    text: str
    suggested_actions: tuple[str, ...] = ()
    citation_refs: tuple[str, ...] = ()
    new_case: dict[str, str | None] | None = None

    def public_payload(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "suggested_actions": list(self.suggested_actions),
            "citation_refs": list(self.citation_refs),
            "new_case": self.new_case,
        }


@dataclass(frozen=True, slots=True)
class PipelineResult:
    session_id: str
    turn_id: str
    audit_id: str
    followup_round: int
    can_ask_more: bool
    status: PipelineStatus
    turn_kind: TurnKind
    questions: tuple[str, ...]
    limitations: tuple[str, ...]
    provider_name: str
    provider_model: str
    provider_request_id: str | None
    usage: UsageInfo
    scenario_id: str | None = None
    playbook_version: str | None = None
    coverage: CoverageResult | None = None
    guidance: GuidanceResult | None = None
    draft: LockedConsultationDraft | None = None
    rendered: RenderedDocuments | None = None
    reply: PipelineReply | None = None
    reply_citations: tuple[LegalCitation, ...] = ()
    attachments: tuple[AttachmentTurnPublic, ...] = ()
    # 模型本轮未能参与成文（请求失败、超时或熔断），答复由本地规则和模板
    # 整理。前端据此提示用户并提供重新生成入口，额度按降级规则退回。
    degraded: bool = False
    provider_error_code: str | None = None
    regeneration_available: bool = False
    case_facts: tuple[dict[str, str], ...] = ()

    def public_payload(self) -> dict[str, Any]:
        verdict: dict[str, Any] | None = None
        plan: dict[str, Any] | None = None
        citations: list[dict[str, Any]] = []
        if self.draft is not None:
            structured = self.draft.plan
            verdict = structured.verdict.model_dump(mode="json")
            citations = [
                citation.model_dump(mode="json")
                for citation in structured.citations
            ]
            jurisdiction = structured.jurisdiction.model_dump(mode="json")
            jurisdiction["notices"] = jurisdiction.pop("messages")
            plan = {
                "summary": structured.summary,
                "evidence_now": [
                    item.text
                    for item in structured.evidence_now
                ],
                "actions": [item.text for item in structured.actions],
                "communication_text": structured.communication_text,
                "communication_guide": (
                    structured.communication_guide.model_dump(mode="json")
                ),
                "limitations": structured.limitations,
                "time_limit": (
                    structured.time_limit.model_dump(mode="json")
                    if structured.time_limit is not None
                    else None
                ),
                "jurisdiction": jurisdiction,
                "rendered_text": (
                    self.rendered.plan_text
                    if self.rendered is not None
                    else None
                ),
                "evidence_request_text": (
                    self.rendered.evidence_request_text
                    if self.rendered is not None
                    else None
                ),
            }
        elif self.reply_citations:
            citations = [
                citation.model_dump(mode="json")
                for citation in self.reply_citations
            ]
        return {
            "session_id": self.session_id,
            "turn_id": self.turn_id,
            "audit_id": self.audit_id,
            "followup_round": self.followup_round,
            "can_ask_more": self.can_ask_more,
            "status": self.status,
            "turn_kind": self.turn_kind,
            "coverage": (
                self.coverage.model_dump(mode="json")
                if self.coverage is not None
                else None
            ),
            "guidance": (
                self.guidance.model_dump(mode="json")
                if self.guidance is not None
                else None
            ),
            "verdict": verdict,
            "plan": plan,
            "reply": (
                self.reply.public_payload()
                if self.reply is not None
                else None
            ),
            "questions": list(self.questions),
            "limitations": list(self.limitations),
            "citations": citations,
            "attachments": [
                attachment.model_dump(mode="json")
                for attachment in self.attachments
            ],
            "case_facts": list(self.case_facts),
            "degraded": self.degraded,
            "provider_error_code": self.provider_error_code,
            "regeneration_available": self.regeneration_available,
            "usage": {
                "provider": self.provider_name,
                "model": self.provider_model,
                "request_id": self.provider_request_id,
                **self.usage.model_dump(mode="json"),
            },
        }


@dataclass(frozen=True, slots=True)
class _PlanArtifacts:
    statutes: tuple[StatuteRecord, ...]
    evaluation: EvaluationResult
    confirmed_facts: dict[str, Any]
    draft: LockedConsultationDraft
    status: PipelineStatus
    # 只有经过 _ground_plan 成文后才渲染，避免先按模板渲染一遍再丢弃。
    rendered: RenderedDocuments | None = None


@dataclass(frozen=True, slots=True)
class _AuditEvent:
    stage: str
    status: Literal["ok", "error", "degraded"]
    duration_ms: int
    citations: tuple[str, ...] = ()
    error_category: str | None = None


@dataclass(slots=True)
class _RunState:
    events: list[_AuditEvent] = field(default_factory=list)
    active_stage: str = "request_validation"
    stage_started: float = field(default_factory=perf_counter)
    session: SessionRecord | None = None
    playbook: Playbook | None = None
    attachment_ids: tuple[str, ...] = ()
    reservation_id: str | None = None
    reservation_owner: str | None = None
    idempotency_key: str | None = None
    idempotency_claim_token: str | None = None
    owns_idempotency_claim: bool = False
    persisted: bool = False
    persist: bool = True
    transient_store: ConversationRepository | None = None
    quota_call: QuotaCallController | None = None
    turns: tuple[TurnRecord, ...] = ()
    provider_deadline: float | None = None
    pending_answer: PendingAnswer | None = None
    provider_degraded: bool = False
    composition_identity: tuple[str, str] | None = None
    regeneration_snapshot: dict[str, Any] | None = None
    current_evidence: tuple[AttachmentEvidenceContext, ...] = ()
    # 进度流接口传入的回调：每进入一个阶段就通知一次，供前端展示真实进度。
    progress: Callable[[str], None] | None = None
    # 等待期确定性预览回调：仅推送已核法条与确定性规则证据准备方向，绝不包含未审 AI 草稿。
    preview: Callable[[dict[str, Any]], None] | None = None

    def begin(self, stage: str) -> None:
        self.active_stage = stage
        self.stage_started = perf_counter()
        if self.progress is not None:
            try:
                self.progress(stage)
            except Exception:
                # 进度通知只是展示用途，任何失败都不能影响咨询本身。
                self.progress = None

    def emit_preview(self, payload: dict[str, Any] | None) -> None:
        if payload is None or self.preview is None:
            return
        try:
            self.preview(payload)
        except Exception:
            # 预览通知只是展示用途，任何失败都不能影响咨询本身。
            self.preview = None

    def finish(
        self,
        *,
        status: Literal["ok", "error", "degraded"] = "ok",
        citations: tuple[str, ...] = (),
        error_category: str | None = None,
    ) -> None:
        self.events.append(
            _AuditEvent(
                stage=self.active_stage,
                status=status,
                duration_ms=max(
                    0,
                    int((perf_counter() - self.stage_started) * 1000),
                ),
                citations=citations,
                error_category=error_category,
            )
        )


class ConsultationPipeline:
    def __init__(
        self,
        *,
        settings: Settings,
        store: ConsultationRepository,
        attachments: AttachmentRepository,
        registry: PlaybookRegistry,
        provider: LLMProvider | None = None,
        provider_resolver: ProviderResolver | None = None,
        jurisdictions: JurisdictionRegistry,
        renderer: PlanRenderer,
        usage_controls: (
            ProviderUsageControls
            | Mapping[str, ProviderUsageControls]
            | None
        ) = None,
    ) -> None:
        if provider is None and provider_resolver is None:
            raise ValueError("必须配置 Provider 或 ProviderResolver")
        self.settings = settings
        self.store = store
        self.attachments = attachments
        self.evidence_context = EvidenceContextBuilder(
            attachments,
            max_attachments=settings.max_attachments_per_turn,
            max_context_chars=settings.max_attachment_context_chars,
        )
        self.registry = registry
        self.topics = TopicRegistry.from_playbooks(registry)
        self.router = ScenarioRouter(
            self.topics,
            min_confidence=settings.classification_min_confidence,
        )
        self.guidance_builder = GuidanceBuilder()
        self.provider_resolver = provider_resolver
        self.provider = (
            provider
            if provider is not None
            else provider_resolver.resolve()
        )
        self.jurisdictions = jurisdictions
        self.renderer = renderer
        if isinstance(usage_controls, Mapping):
            self.usage_controls_by_provider = dict(usage_controls)
            self.usage_controls = self.usage_controls_by_provider.get(
                settings.llm_provider
            )
        else:
            self.usage_controls = usage_controls
            self.usage_controls_by_provider = (
                {usage_controls.provider: usage_controls}
                if usage_controls is not None
                else {}
            )

    def regeneration_provider(self) -> LLMProvider:
        """Use the same configured provider/health executor, without rerunning consult."""
        return self._resolve_provider(None)

    def platform_provider(self, provider_id: str) -> LLMProvider:
        """Resolve an explicitly selected platform model without changing defaults."""
        return self._resolve_provider(provider_id)

    def trial_provider(self, provider_id: str) -> LLMProvider:
        """Resolve the single locked low-cost preset model for anonymous trials."""
        normalized = provider_id.strip()
        if self.settings.deployment_mode == "production" and (
            not self.settings.production_trial_provider_allowed(normalized)
            or normalized != self.settings.trial_preset_provider_id()
            or self.provider_resolver is None
        ):
            raise InvalidProviderError()
        if self.provider_resolver is not None:
            return self.provider_resolver.resolve_trial(normalized)
        if normalized != self.provider.name:
            raise InvalidProviderError()
        if normalized != "fake" and not is_compliant_trial_provider(self.provider):
            from app.agent.errors import ProviderUnavailableError

            raise ProviderUnavailableError("匿名试用模型未满足已披露低成本配置要求")
        return self.provider

    def regeneration_usage_controls(self, provider: LLMProvider) -> ProviderUsageControls | None:
        return self._usage_controls_for(provider)

    @staticmethod
    def _request_ids(owner_id: str, request_key: UUID, session_id: str | None) -> tuple[str, str]:
        if session_id is None:
            session_id = str(uuid5(NAMESPACE_URL, f"weiquan/session/{owner_id}/{request_key}"))
        else:
            session_id = str(UUID(session_id))
        turn_id = str(uuid5(NAMESPACE_URL, f"weiquan/turn/{owner_id}/{session_id}/{request_key}"))
        return session_id, turn_id

    def _attachment_reservation_lease_seconds(self) -> float:
        return max(60.0, float(self.settings.llm_total_timeout_seconds) + 60.0)

    def _idempotency_claim_lease_seconds(self) -> float:
        return max(60.0, float(self.settings.llm_total_timeout_seconds) + 60.0)

    def is_session_deleted(
        self,
        session_id: str,
        *,
        owner_id: str | None = None,
    ) -> bool:
        checker = getattr(self.store, "is_session_deleted", None)
        if not callable(checker):
            return False
        normalized_owner = (
            self._owner_id(owner_id) if owner_id is not None else None
        )
        return bool(checker(session_id, owner_id=normalized_owner))

    def claim_consultation(
        self,
        *,
        owner_id: str,
        request_key: UUID,
        session_id: str | None,
    ) -> ConsultationIdempotencyClaim:
        normalized_owner = self._owner_id(owner_id)
        derived_session_id, derived_turn_id = self._request_ids(
            normalized_owner,
            request_key,
            session_id,
        )
        claimer = getattr(self.store, "claim_consultation_idempotency", None)
        if callable(claimer):
            return claimer(
                owner_id=normalized_owner,
                idempotency_key=str(request_key),
                session_id=derived_session_id,
                turn_id=derived_turn_id,
                lease_seconds=self._idempotency_claim_lease_seconds(),
            )
        if session_id is None and self.is_session_deleted(
            derived_session_id,
            owner_id=normalized_owner,
        ):
            return ConsultationIdempotencyClaim(
                outcome="deleted",
                owner_id=normalized_owner,
                idempotency_key=str(request_key),
                session_id=derived_session_id,
                turn_id=derived_turn_id,
            )
        if (
            self.consultation_result(
                owner_id=normalized_owner,
                request_key=request_key,
                session_id=session_id,
            )
            is not None
        ):
            return ConsultationIdempotencyClaim(
                outcome="completed",
                owner_id=normalized_owner,
                idempotency_key=str(request_key),
                session_id=derived_session_id,
                turn_id=derived_turn_id,
            )
        return ConsultationIdempotencyClaim(
            outcome="claimed",
            owner_id=normalized_owner,
            idempotency_key=str(request_key),
            session_id=derived_session_id,
            turn_id=derived_turn_id,
            claim_token=str(uuid4()),
        )

    def release_consultation_claim(
        self,
        *,
        owner_id: str,
        request_key: UUID,
        claim_token: str,
    ) -> None:
        releaser = getattr(
            self.store,
            "release_consultation_idempotency",
            None,
        )
        if not callable(releaser):
            return
        try:
            releaser(
                owner_id=self._owner_id(owner_id),
                idempotency_key=str(request_key),
                claim_token=claim_token,
            )
        except Exception:
            pass

    def consultation_result(
        self, *, owner_id: str, request_key: UUID, session_id: str | None,
    ) -> dict[str, Any] | None:
        session_id, turn_id = self._request_ids(self._owner_id(owner_id), request_key, session_id)
        for turn in self.store.list_turns(session_id, owner_id=owner_id):
            if turn.id == turn_id:
                return {
                    **turn.response,
                    "attachments": [
                        attachment_turn_public(record).model_dump(mode="json")
                        for record in self.attachments.list_for_turn(turn_id, owner_id=owner_id)
                    ],
                }
        return None

    async def consult(
        self,
        *,
        message: str,
        session_id: str | None = None,
        jurisdiction: str | None = None,
        client_identifier: str = "local",
        attachment_ids: Sequence[str] = (),
        provider_id: str | None = None,
        provider_override: LLMProvider | None = None,
        owner_id: str | None = None,
        persist: bool = True,
        transient_store: ConversationRepository | None = None,
        quota_call: QuotaCallController | None = None,
        progress: Callable[[str], None] | None = None,
        preview: Callable[[dict[str, Any]], None] | None = None,
        request_key: UUID | None = None,
        idempotency_claim_token: str | None = None,
        provider_budget_seconds: float | None = None,
    ) -> PipelineResult:
        normalized_owner_id = self._owner_id(owner_id)
        effective_preview = (
            preview
            if preview is not None
            else getattr(progress, "emit_preview", None)
        )
        run = _RunState(
            persist=persist,
            transient_store=transient_store,
            quota_call=quota_call,
            provider_deadline=(
                monotonic() + (self.settings.llm_total_timeout_seconds if provider_budget_seconds is None
                               else provider_budget_seconds)
            ),
            progress=progress,
            preview=effective_preview if callable(effective_preview) else None,
        )
        audit_id = str(uuid4())
        turn_id = str(uuid4())
        keyed_session_id = None
        if persist and request_key is not None:
            keyed_session_id, turn_id = self._request_ids(normalized_owner_id, request_key, session_id)
            run.idempotency_key = str(request_key)
            if idempotency_claim_token is not None:
                run.idempotency_claim_token = idempotency_claim_token
                if session_id is None and self.is_session_deleted(
                    keyed_session_id,
                    owner_id=normalized_owner_id,
                ):
                    raise ConsultationSessionDeletedError()
            else:
                claim = self.claim_consultation(
                    owner_id=normalized_owner_id,
                    request_key=request_key,
                    session_id=session_id,
                )
                if claim.outcome == "deleted":
                    raise ConsultationSessionDeletedError()
                if claim.outcome == "in_flight":
                    raise ConsultationInProgressError()
                if claim.outcome == "completed":
                    raise ConsultationConflictError()
                run.idempotency_claim_token = claim.claim_token
                run.owns_idempotency_claim = True
        extraction: ExtractionResult | None = None
        evidence: tuple[AttachmentEvidenceContext, ...] = ()
        turns: list[TurnRecord] = []
        normalized_message: str | None = None
        active_jurisdiction: str | None = None
        provider: LLMProvider | None = None
        try:
            normalized_message = self._validate_message(message)
            normalized_jurisdiction = _optional_text(jurisdiction)
            provider = provider_override if provider_override is not None else self._resolve_provider(provider_id)
            usage_controls = self._usage_controls_for(provider)
            if (
                not persist
                and session_id is not None
                and transient_store is None
            ):
                raise RequestInputError("试用咨询不支持恢复会话")
            if not persist and attachment_ids:
                raise RequestInputError("试用咨询不支持附件")
            run.attachment_ids = _attachment_ids(
                attachment_ids,
                max_attachments=self.settings.max_attachments_per_turn,
            )
            if run.attachment_ids:
                run.reservation_owner = str(uuid4())
                run.reservation_id = self.attachments.reserve(
                    run.attachment_ids,
                    owner_id=normalized_owner_id,
                    reservation_owner=run.reservation_owner,
                    lease_seconds=self._attachment_reservation_lease_seconds(),
                )
                evidence = self.evidence_context.build(
                    run.attachment_ids,
                    owner_id=normalized_owner_id,
                    reservation_id=run.reservation_id,
                    reservation_owner=run.reservation_owner,
                )
                run.current_evidence = evidence
            run.finish()

            run.begin("session")
            if not persist and transient_store is None:
                current = datetime.now(UTC)
                run.session = SessionRecord(
                    id=str(uuid4()),
                    owner_id=normalized_owner_id,
                    scenario_id=None,
                    facts={},
                    followup_round=0,
                    status="collecting",
                    jurisdiction=normalized_jurisdiction,
                    created_at=current,
                    updated_at=current,
                    expires_at=current + timedelta(hours=1),
                )
            elif not persist:
                if session_id is None:
                    run.session = transient_store.create_session(
                        owner_id=normalized_owner_id,
                        jurisdiction=normalized_jurisdiction,
                    )
                else:
                    run.session = transient_store.require_session(
                        session_id,
                        owner_id=normalized_owner_id,
                    )
                    turns = transient_store.list_turns(
                        run.session.id,
                        owner_id=normalized_owner_id,
                    )
            elif keyed_session_id is not None:
                if session_id is None:
                    run.session = self.store.create_session(
                        owner_id=normalized_owner_id,
                        jurisdiction=normalized_jurisdiction,
                        session_id=keyed_session_id,
                        reuse_existing=True,
                    )
                else:
                    run.session = self.store.require_session(keyed_session_id, owner_id=normalized_owner_id)
                turns = self.store.list_turns(keyed_session_id, owner_id=normalized_owner_id)
                if any(turn.id == turn_id for turn in turns):
                    raise ConsultationConflictError()
            elif session_id is None:
                run.session = self.store.create_session(
                    owner_id=normalized_owner_id,
                    jurisdiction=normalized_jurisdiction
                )
            else:
                run.session = self.store.require_session(
                    session_id,
                    owner_id=normalized_owner_id,
                )
                turns = self.store.list_turns(
                    run.session.id,
                    owner_id=normalized_owner_id,
                )
            run.turns = tuple(turns)
            if run.session.owner_id != normalized_owner_id:
                raise DataIntegrityError(
                    "session_owner_mismatch",
                    "会话所有权完整性检查失败",
                )
            active_jurisdiction = (
                normalized_jurisdiction
                if normalized_jurisdiction is not None
                else run.session.jurisdiction
            )
            run.finish()

            run.begin("playbook_registry")
            if run.session.scenario_id is not None:
                try:
                    run.playbook = self.registry.get(
                        run.session.scenario_id
                    )
                except LookupError as exc:
                    raise DataIntegrityError(
                        "session_playbook_missing",
                        "会话对应的场景规则不存在",
                    ) from exc
            context = {
                **self.registry.provider_context(
                    scenario_id=(
                        run.playbook.id
                        if run.playbook is not None
                        else None
                    ),
                    existing_facts=run.session.facts,
                ),
                **self.topics.provider_context(),
            }
            historical_unverified = latest_coverage(
                turns,
                mode="unverified_guidance",
            )
            fallback_formal_topic = self._fallback_formal_topic(turns)
            conversation_topic = historical_unverified
            if fallback_formal_topic is not None:
                conversation_topic = {
                    "topic_id": fallback_formal_topic.id,
                    "topic_label": fallback_formal_topic.label,
                }
            previous_topic_id = (
                str(historical_unverified["topic_id"])
                if historical_unverified is not None
                else None
            )
            context.update(
                self._conversation_context(
                    turns=turns,
                    previous_topic=conversation_topic,
                    message=normalized_message,
                    existing_facts=run.session.facts,
                )
            )
            run.finish()

            run.begin("safety")
            emergency_coverage = self.router.emergency_coverage(
                normalized_message
            )
            if emergency_coverage is not None:
                run.finish()
                run.begin("followup")
                result = self._emergency_result(
                    session=run.session,
                    turn_id=turn_id,
                    audit_id=audit_id,
                    coverage=emergency_coverage,
                    facts=run.session.facts,
                    provider=provider,
                    turns=turns,
                    message=normalized_message,
                    extraction=None,
                )
                run.finish()
                return self._persist_success(
                    run,
                    result,
                    message=normalized_message,
                    facts=run.session.facts,
                    rule_matches=[],
                    jurisdiction=active_jurisdiction,
                    preserve_session_state=run.playbook is not None,
                )
            run.finish()

            if (
                turns
                and has_emergency_resolution(normalized_message)
                and self._has_emergency_interlude(turns)
            ):
                resumed = await self._resume_after_emergency(
                    run=run,
                    turns=turns,
                    message=normalized_message,
                    active_jurisdiction=active_jurisdiction,
                    provider=provider,
                    client_identifier=client_identifier,
                    usage_controls=usage_controls,
                    turn_id=turn_id,
                    audit_id=audit_id,
                    evidence=evidence,
                    extraction_context=context,
                )
                if resumed is not None:
                    return resumed

            # A question about this assistant's scope is not a new dispute.
            scope_question = re.fullmatch(
                r'(?:那|另外|顺便)?[^，,。；;！!？?\n]{0,30}(?:能|可以)(?:在)?(?:这里|这儿|这个助手)(?:问|咨询)(?:一下)?(?:吗|么)[？?]?',
                normalized_message,
            )
            if scope_question and not run.attachment_ids:
                previous_case_turn = next((t for t in reversed(turns)
                    if t.response.get('usage', {}).get('model') != 'service-scope-v1'), None)
                scope_text = '这里主要帮助整理法律咨询与维权问题。你可以描述具体事情；如果是另一件纠纷，建议新建咨询，避免和当前事情混在一起。当前咨询的事实和处理进度保持不变。'
                if (previous_case_turn is not None
                    and previous_case_turn.response.get('turn_kind') == 'fact_collection'
                    and len(previous_case_turn.response.get('questions', [])) == 1):
                    scope_text += '\n继续当前咨询，请回答此前的问题：' + previous_case_turn.response['questions'][0]
                result = PipelineResult(
                    session_id=run.session.id, turn_id=turn_id, audit_id=audit_id,
                    followup_round=run.session.followup_round, can_ask_more=False,
                    status=_session_pipeline_status(run.session), turn_kind='followup_answer',
                    questions=(), limitations=(), provider_name='local', provider_model='service-scope-v1',
                    provider_request_id=None, usage=UsageInfo(),
                    reply=PipelineReply(text=scope_text),
                )
                return self._persist_success(run, result, message=normalized_message, facts=run.session.facts,
                    rule_matches=[], jurisdiction=active_jurisdiction, preserve_session_state=True,
                    bind_attachments=False, consume_quota=False, allow_duplicate=True)

            unverified_override = None
            if run.playbook is not None or turns:
                current_topic = self.topics.get(run.playbook.id) if run.playbook else None
                current_coverage = latest_coverage(turns)
                active_unverified_id = (
                    str(current_coverage["topic_id"])
                    if current_coverage is not None
                    and current_coverage.get("mode") == "unverified_guidance"
                    and fallback_formal_topic is None
                    else None
                )
                unverified_override = self.router.unverified_coverage(
                    normalized_message,
                    previous_topic_id=(
                        active_unverified_id
                        or (
                            "unknown"
                            if current_topic and current_topic.explicitly_denied(normalized_message)
                            else None
                        )
                    ),
                )
                if unverified_override is not None:
                    guidance_turns = self._topic_turns(turns, unverified_override.topic_id, message=normalized_message)
                    guidance_facts = self._guidance_facts(
                        guidance_turns[-1].facts if guidance_turns else {}
                    )
                    context = {
                        **self.registry.provider_context(existing_facts=guidance_facts),
                        **self.topics.provider_context(),
                        **self._conversation_context(
                            turns=guidance_turns,
                            previous_topic=unverified_override.model_dump(),
                            message=normalized_message,
                            existing_facts=guidance_facts,
                        ),
                    }

            from app.agent.case_switch import explicit_new_question, explicit_separate_case
            if turns and explicit_separate_case(normalized_message):
                topic = self.topics.infer_from_text(normalized_message)
                old_topic_id = run.playbook.id if run.playbook else previous_topic_id
                # Existing different-topic routing already isolates its facts.
                # The missing boundary is another incident within the same
                # topic, or one whose topic cannot yet be identified.
                if topic is None or topic.id == old_topic_id:
                    return self._new_case_result(run=run, message=normalized_message,
                        turn_id=turn_id, audit_id=audit_id,
                        continuation=CaseContinuationResult(route='new_case',
                            scenario_id=(topic.playbook_id if topic else None) or 'unsupported', confidence=1.0,
                            provider='local', model='case-boundary-v1'))
            if (run.playbook is not None and turns and unverified_override is None
                and explicit_new_question(normalized_message)
                and self.topics.infer_from_text(normalized_message) is None):
                return self._clarify_case_switch(run=run, message=normalized_message,
                    turn_id=turn_id, audit_id=audit_id)

            if (
                run.playbook is not None
                and has_historical_plan(turns)
                and not needs_fact_review_reanalysis(turns)
                and unverified_override is None
            ):
                return await self._continue_existing_case(
                    run=run,
                    turns=turns,
                    message=normalized_message,
                    active_jurisdiction=active_jurisdiction,
                    client_identifier=client_identifier,
                    provider=provider,
                    usage_controls=usage_controls,
                    turn_id=turn_id,
                    audit_id=audit_id,
                    evidence=evidence,
                )

            if (
                historical_unverified is not None
                and fallback_formal_topic is None
                and (
                    unverified_override is None
                    or unverified_override.topic_id == previous_topic_id
                )
                and (
                    is_continuation_message(normalized_message)
                    or self._is_unverified_status_update(
                        normalized_message
                    )
                )
            ):
                coverage = CoverageResult.model_validate(
                    historical_unverified
                )
                run.begin("extraction")
                extraction = await self._call_extraction(
                    run=run,
                    message=normalized_message,
                    context=context,
                    evidence=evidence,
                    client_identifier=client_identifier,
                    provider=provider,
                    usage_controls=usage_controls,
                )
                run.finish()
                run.begin("followup")
                result = await self._unverified_progress_result(
                    run=run,
                    session=run.session,
                    turn_id=turn_id,
                    audit_id=audit_id,
                    coverage=coverage,
                    provider=provider,
                    turns=turns,
                    message=normalized_message,
                    client_identifier=client_identifier,
                    usage_controls=usage_controls,
                    extraction=extraction,
                )
                return self._persist_success(
                    run,
                    result,
                    message=normalized_message,
                    facts={
                        **self._guidance_context_facts(turns, coverage.topic_id, message=normalized_message),
                        **self._guidance_facts(extraction.facts, message=normalized_message),
                    },
                    rule_matches=[],
                    jurisdiction=active_jurisdiction,
                    preserve_session_state=run.playbook is not None,
                    allow_duplicate=(
                        extraction.turn_intent == "continue_case"
                    ),
                )

            run.begin("extraction")
            extraction = await self._call_extraction(
                run=run,
                message=normalized_message,
                context=context,
                evidence=evidence,
                client_identifier=client_identifier,
                provider=provider,
                usage_controls=usage_controls,
            )
            run.finish()

            run.begin("facts_validation")
            routed = self.router.route(
                extraction,
                message=normalized_message,
                previous_topic_id=previous_topic_id,
                contextual_formal_topic_id=(
                    fallback_formal_topic.id
                    if fallback_formal_topic is not None
                    else None
                ),
                case_context=('\n'.join(turn.user_message for turn in self._topic_turns(turns, previous_topic_id or 'unknown'))
                              if classify_turn_intent(normalized_message) != 'new_case' else ''),
            )
            if (
                run.playbook is not None
                and routed.coverage.mode != "emergency_guidance"
                and (routed.coverage.mode == "formal" or (
                    unverified_override is None
                    and extraction.candidate_topic_id in {run.playbook.id, 'unknown', 'unsupported'}
                ))
            ):
                if (
                    routed.coverage.mode == "formal"
                    and routed.coverage.playbook_id is not None
                    and routed.coverage.playbook_id != run.playbook.id
                ):
                    return self._new_case_result(
                        run=run,
                        message=normalized_message,
                        turn_id=turn_id,
                        audit_id=audit_id,
                        continuation=CaseContinuationResult(
                            route="new_case",
                            scenario_id=routed.coverage.playbook_id,
                            confidence=extraction.confidence or 0.0,
                            provider=extraction.provider,
                            model=extraction.model,
                            request_id=extraction.request_id,
                            usage=extraction.usage,
                        ),
                    )
                self._validate_current_playbook_candidate(
                    extraction,
                    run.playbook,
                )
                routed = RoutedExtraction(
                    coverage=self._formal_coverage(
                        run.playbook,
                        confidence=extraction.confidence,
                    ),
                    facts=extraction.facts,
                    unknown_slots=extraction.unknown_slots,
                )

            if routed.coverage.mode != "formal":
                current_facts = routed.facts
                if routed.coverage.mode == 'unverified_guidance':
                    current_facts = self._guidance_facts(current_facts, message=normalized_message)
                facts = {
                    **self._guidance_context_facts(turns, routed.coverage.topic_id, message=normalized_message),
                    **current_facts,
                }
                run.finish()
                run.begin("followup")
                if (
                    historical_unverified is not None
                    and routed.coverage.mode == "unverified_guidance"
                    and routed.coverage.topic_id == previous_topic_id
                ):
                    result = await self._unverified_progress_result(
                        run=run,
                        session=run.session,
                        turn_id=turn_id,
                        audit_id=audit_id,
                        coverage=routed.coverage,
                        provider=provider,
                        turns=turns,
                        message=normalized_message,
                        client_identifier=client_identifier,
                        usage_controls=usage_controls,
                        extraction=extraction,
                    )
                else:
                    result = await self._grounded_guidance_result(
                        run=run,
                        session=run.session,
                        turn_id=turn_id,
                        audit_id=audit_id,
                        coverage=routed.coverage,
                        facts=facts,
                        provider=provider,
                        turns=turns,
                        message=normalized_message,
                        client_identifier=client_identifier,
                        usage_controls=usage_controls,
                        extraction=extraction,
                    )
                return self._persist_success(
                    run,
                    result,
                    message=normalized_message,
                    facts=facts,
                    rule_matches=[],
                    jurisdiction=active_jurisdiction,
                    preserve_session_state=run.playbook is not None,
                )

            if run.playbook is None:
                playbook_id = routed.coverage.playbook_id
                if playbook_id is None:
                    raise DataIntegrityError(
                        "formal_route_missing_playbook",
                        "正式路由缺少场景规则",
                    )
                try:
                    run.playbook = self.registry.get(playbook_id)
                except LookupError as exc:
                    raise DataIntegrityError(
                        "formal_route_playbook_missing",
                        "正式路由对应的场景规则不存在",
                    ) from exc

            facts, missing_required = self._merge_facts(
                run.playbook,
                run.session.facts,
                extraction,
                message=normalized_message,
            )
            coverage = self._formal_coverage(
                run.playbook,
                confidence=extraction.confidence,
            )
            run.finish()

            run.begin("followup")
            question_specs = [] if not missing_required else [
                    (
                        str(slot.ask),
                        slot.type,
                    )
                    for name in missing_required
                    if (
                        (slot := run.playbook.slots.by_name[name]).ask
                        is not None
                    )
                ]
            asked_before = set(questions_asked(turns))
            unasked_specs = [
                spec for spec in question_specs
                if normalize_visible_text(spec[0]) not in asked_before
            ]
            clarification_specs = [
                spec for spec in question_specs
                if run.pending_answer is not None
                and spec[0] in run.pending_answer.ambiguous_questions
            ]
            # 追问轮数用完或已无新问题时，不再报错或停在“不足以判断”，
            # 直接按已知事实给出有条件的保守方案。
            if clarification_specs or (unasked_specs and run.session.followup_round < 2):
                result = await self._followup_result(
                    run=run,
                    session=run.session,
                    turn_id=turn_id,
                    audit_id=audit_id,
                    extraction=extraction,
                    scenario_id=run.playbook.id,
                    facts=facts,
                    question_specs=clarification_specs or unasked_specs,
                    turns=turns,
                    playbook_version=run.playbook.version,
                    coverage=coverage,
                    message=normalized_message,
                    playbook=run.playbook,
                    provider=provider,
                    usage_controls=usage_controls,
                    client_identifier=client_identifier,
                    clarification=bool(clarification_specs),
                )
                return self._persist_success(
                    run,
                    result,
                    message=normalized_message,
                    facts=facts,
                    rule_matches=[],
                    jurisdiction=active_jurisdiction,
                )
            run.finish()

            artifacts = self._build_plan(
                run=run,
                playbook=run.playbook,
                facts=facts,
                active_jurisdiction=active_jurisdiction,
            )
            # 完整方案是整个咨询里最重要的一次输出，必须按案情成文。原先只有
            # stated_goal / correction 才调用模型，用户答完最后一个追问（new_fact）
            # 时拿到的是纯模板。结论、法条和时效仍由本地规则锁定，模型只在
            # merge_grounded_answer 的边界内改写措辞；调用失败时保留本地草稿并
            # 标记 degraded。
            (
                artifacts,
                usage,
                provider_request_id,
            ) = await self._ground_plan(
                run=run,
                artifacts=artifacts,
                coverage=coverage,
                playbook=run.playbook,
                turns=turns,
                message=normalized_message,
                direct_answer=extraction.bounded_answer,
                turn_intent=extraction.turn_intent,
                provider=provider,
                usage_controls=usage_controls,
                client_identifier=client_identifier,
                base_usage=extraction.usage,
                base_request_id=extraction.request_id,
            )
            result = PipelineResult(
                session_id=run.session.id,
                turn_id=turn_id,
                audit_id=audit_id,
                followup_round=run.session.followup_round,
                can_ask_more=False,
                status=artifacts.status,
                turn_kind="initial_plan",
                questions=(),
                limitations=(),
                provider_name=extraction.provider,
                provider_model=extraction.model,
                provider_request_id=provider_request_id,
                usage=usage,
                scenario_id=run.playbook.id,
                playbook_version=run.playbook.version,
                coverage=coverage,
                draft=artifacts.draft,
                rendered=artifacts.rendered,
            )
            return self._persist_success(
                run,
                result,
                message=normalized_message,
                facts=artifacts.confirmed_facts,
                rule_matches=[
                    match.model_dump(mode="json")
                    for match in artifacts.evaluation.matches
                ],
                jurisdiction=active_jurisdiction,
            )
        except ProviderError as exc:
            if getattr(provider, 'content_review_enabled', False):
                failed_usage = getattr(exc, 'usage', None)
                if isinstance(failed_usage, UsageInfo) and usage_controls is not None:
                    usage_controls.after_call(client_identifier, failed_usage)
                self._persist_failure(run, audit_id, exc.code)
                raise
            if (
                normalized_message is None
                or provider is None
                or run.session is None
            ):
                self._persist_failure(run, audit_id, exc.code)
                raise
            try:
                failed_usage = getattr(exc, 'usage', None)
                if not isinstance(failed_usage, UsageInfo):
                    failed_usage = None
                elif usage_controls is not None:
                    failed_usage = usage_controls.after_call(client_identifier, failed_usage)
                return self._persist_provider_fallback(
                    run=run,
                    message=normalized_message,
                    active_jurisdiction=active_jurisdiction,
                    provider=provider,
                    turn_id=turn_id,
                    audit_id=audit_id,
                    error_category=exc.category,
                    usage=failed_usage,
                )
            except SafeApplicationError as fallback_exc:
                self._persist_failure(
                    run,
                    audit_id,
                    fallback_exc.code,
                )
                raise
            except sqlite3.IntegrityError as fallback_exc:
                safe_error = DataIntegrityError(
                    "pipeline_integrity_failed",
                    "咨询流水线完整性检查失败",
                )
                self._persist_failure(run, audit_id, safe_error.code)
                raise safe_error from fallback_exc
            except (sqlite3.Error, OSError) as fallback_exc:
                safe_error = StorageUnavailableError()
                self._persist_failure(run, audit_id, safe_error.code)
                raise safe_error from fallback_exc
            except Exception as fallback_exc:
                safe_error = DataIntegrityError(
                    "pipeline_integrity_failed",
                    "咨询流水线完整性检查失败",
                )
                self._persist_failure(run, audit_id, safe_error.code)
                raise safe_error from fallback_exc
        except SafeApplicationError as exc:
            self._persist_failure(run, audit_id, exc.code)
            raise
        except sqlite3.IntegrityError as exc:
            safe_error = DataIntegrityError(
                "pipeline_integrity_failed",
                "咨询流水线完整性检查失败",
            )
            self._persist_failure(run, audit_id, safe_error.code)
            raise safe_error from exc
        except (sqlite3.Error, OSError) as exc:
            safe_error = StorageUnavailableError()
            self._persist_failure(run, audit_id, safe_error.code)
            raise safe_error from exc
        except Exception as exc:
            safe_error = DataIntegrityError(
                "pipeline_integrity_failed",
                "咨询流水线完整性检查失败",
            )
            self._persist_failure(run, audit_id, safe_error.code)
            raise safe_error from exc
        finally:
            if run.quota_call is not None:
                try:
                    run.quota_call.refund()
                except Exception:
                    pass
            if run.reservation_id is not None:
                self.attachments.release(
                    run.reservation_id,
                    owner_id=normalized_owner_id,
                    reservation_owner=run.reservation_owner,
                )
            if (
                run.owns_idempotency_claim
                and not run.persisted
                and run.idempotency_claim_token is not None
                and request_key is not None
            ):
                self.release_consultation_claim(
                    owner_id=normalized_owner_id,
                    request_key=request_key,
                    claim_token=run.idempotency_claim_token,
                )

    def _persist_provider_fallback(
        self,
        *,
        run: _RunState,
        message: str,
        active_jurisdiction: str | None,
        provider: LLMProvider,
        turn_id: str,
        audit_id: str,
        error_category: str,
        usage: UsageInfo | None = None,
    ) -> PipelineResult:
        if run.session is None:
            raise RuntimeError("Provider 降级前缺少会话")

        run.provider_degraded = True
        run.finish(
            status="degraded",
            error_category=error_category,
        )
        emergency_coverage = self.router.emergency_coverage(message)
        run.begin("followup")
        if emergency_coverage is not None:
            result = self._emergency_result(
                session=run.session,
                turn_id=turn_id,
                audit_id=audit_id,
                coverage=emergency_coverage,
                facts=run.session.facts,
                provider=provider,
                turns=run.turns,
                message=message,
            )
            preserve_session_state = run.playbook is not None
        else:
            coverage = self._provider_fallback_coverage(
                run=run,
                message=message,
            )
            question = self._provider_fallback_question(
                run=run,
                coverage=coverage,
                message=message,
            )
            content_playbook = run.playbook
            if content_playbook is None:
                inferred = self._formal_topic_from_text(message)
                if inferred is not None and inferred.playbook_id is not None:
                    content_playbook = self.registry.get(
                        inferred.playbook_id
                    )
            if content_playbook is not None:
                actions = content_playbook.actions
                evidence_targets = content_playbook.evidence_now
                limitations = content_playbook.limitations
            else:
                guidance_message, guidance_context = self._guidance_user_context(
                    self._topic_turns(run.turns, coverage.topic_id, message=message), coverage.topic_id, message)
                fallback_guidance = self.guidance_builder.build(
                    coverage,
                    facts=self._guidance_facts(run.session.facts),
                    message=guidance_message,
                    case_context=guidance_context,
                )
                actions = fallback_guidance.actions
                evidence_targets = fallback_guidance.evidence_now
                limitations = fallback_guidance.limitations

            try:
                if coverage.mode == "formal" and run.playbook is not None:
                    statutes = self._retrieve_statutes(run.playbook)[:3]
                    basis_scope: Literal["case_specific", "general"] = (
                        "case_specific"
                    )
                else:
                    statutes = self._retrieve_general_statutes(
                        topic_id=coverage.topic_id,
                        message=message,
                        turns=run.turns,
                    )
                    basis_scope = "general"
            except DataIntegrityError:
                statutes = []
                basis_scope = (
                    "case_specific"
                    if coverage.mode == "formal"
                    else "general"
                )
            packet = self._build_grounding_packet(
                message=message,
                coverage=coverage,
                facts=run.session.facts,
                turns=run.turns,
                actions=actions,
                evidence=evidence_targets,
                limitations=limitations,
                statutes=statutes,
                basis_scope=basis_scope,
                next_question=question,
                turn_intent=classify_turn_intent(message),
            )
            draft = build_local_answer(packet)
            citations = self._grounded_citations(packet, draft)
            if coverage.mode == "formal" and run.playbook is not None:
                result = PipelineResult(
                    session_id=run.session.id,
                    turn_id=turn_id,
                    audit_id=audit_id,
                    followup_round=run.session.followup_round,
                    can_ask_more=draft.next_question is not None,
                    status=_session_pipeline_status(run.session),
                    turn_kind="followup_answer",
                    questions=(),
                    limitations=tuple(draft.limitations),
                    provider_name=provider.name,
                    provider_model=provider.model,
                    provider_request_id=None,
                    usage=UsageInfo(),
                    scenario_id=run.playbook.id,
                    playbook_version=run.playbook.version,
                    coverage=coverage,
                    reply=PipelineReply(
                        text=self._grounded_followup_text(draft),
                        suggested_actions=tuple(draft.actions[:3]),
                        citation_refs=tuple(
                            citation.ref for citation in citations
                        ),
                    ),
                    reply_citations=citations,
                )
            else:
                guidance_message, guidance_context = self._guidance_user_context(
                    self._topic_turns(run.turns, coverage.topic_id, message=message), coverage.topic_id, message)
                fallback_guidance = self.guidance_builder.build(
                    coverage,
                    facts=self._guidance_facts(run.session.facts),
                    message=guidance_message,
                    case_context=guidance_context,
                )
                fallback_guidance = fallback_guidance.model_copy(
                    update={
                        "direct_answer": self._grounded_text(draft),
                        "actions": draft.actions,
                        "evidence_now": draft.evidence,
                        "limitations": draft.limitations,
                        "next_question": draft.next_question,
                    }
                )
                result = PipelineResult(
                    session_id=run.session.id,
                    turn_id=turn_id,
                    audit_id=audit_id,
                    followup_round=run.session.followup_round,
                    can_ask_more=draft.next_question is not None,
                    status="need_more_facts",
                    turn_kind="unverified_guidance",
                    questions=(),
                    limitations=tuple(draft.limitations),
                    provider_name=provider.name,
                    provider_model=provider.model,
                    provider_request_id=None,
                    usage=UsageInfo(),
                    scenario_id=None,
                    coverage=coverage,
                    guidance=fallback_guidance,
                    reply_citations=citations,
                )
            preserve_session_state = True
        if usage is not None:
            result = replace(result, usage=usage)
        run.finish()
        return self._persist_success(
            run,
            result,
            message=message,
            facts=dict(run.session.facts),
            rule_matches=[],
            jurisdiction=active_jurisdiction,
            bind_attachments=False,
            preserve_session_state=preserve_session_state,
            consume_quota=False,
            allow_duplicate=True,
        )

    def _provider_fallback_coverage(
        self,
        *,
        run: _RunState,
        message: str,
    ) -> CoverageResult:
        if (
            run.session is not None
            and run.session.scenario_id is not None
            and run.playbook is not None
            and run.playbook.id == run.session.scenario_id
        ):
            return self._formal_coverage(run.playbook)

        local_coverage = self.router.unverified_coverage(message)
        if local_coverage is not None:
            return local_coverage
        historical = latest_coverage(
            run.turns,
            mode="unverified_guidance",
        )
        if historical is not None:
            return CoverageResult.model_validate(historical)
        return CoverageResult(
            mode="unverified_guidance",
            topic_id="unknown",
            topic_label="其他待确认问题",
            confidence=None,
            playbook_id=None,
            notice=(
                "当前信息不足以可靠确定问题类型，"
                "先补充关键事实后再继续判断。"
            ),
            risk_flags=[],
        )

    def _provider_fallback_question(
        self,
        *,
        run: _RunState,
        coverage: CoverageResult,
        message: str,
    ) -> str:
        if run.session is None:
            raise RuntimeError("Provider 降级前缺少会话")
        if coverage.mode == "formal" and run.playbook is not None:
            question = self._next_unasked_missing_question(
                run.playbook,
                run.session.facts,
                turns=run.turns,
            )
            if question is not None:
                return question
            return (
                "请说明你想继续核对已有方案中的哪一个步骤，"
                "或当前最希望先解决的具体问题。"
            )
        if (
            coverage.mode == "unverified_guidance"
            and coverage.topic_id != "unknown"
        ):
            guidance = self.guidance_builder.build(
                coverage,
                facts=self._guidance_facts(run.session.facts),
                message=message,
            )
            if guidance.next_question is not None:
                return guidance.next_question
        formal_topic = self._formal_topic_from_text(message)
        if formal_topic is None:
            formal_topic = self._fallback_formal_topic(run.turns)
        if formal_topic is not None:
            playbook = self.registry.get(str(formal_topic.playbook_id))
            question = self._next_unasked_missing_question(
                playbook,
                run.session.facts,
                turns=run.turns,
            )
            if question is not None:
                return question
        return _PROVIDER_OUTPUT_CLARIFICATION

    def _fallback_formal_topic(
        self,
        turns: Sequence[TurnRecord],
    ) -> TopicDefinition | None:
        if not turns:
            return None
        turn = turns[-1]
        response = turn.response
        coverage = response.get("coverage")
        turn_kind = response.get("turn_kind")
        expected_question: str | None = None
        if turn_kind == "fact_collection":
            questions = response.get("questions")
            if (
                isinstance(questions, list)
                and len(questions) == 1
                and isinstance(questions[0], str)
            ):
                expected_question = questions[0]
        elif turn_kind == "unverified_guidance":
            guidance = response.get("guidance")
            if isinstance(guidance, Mapping):
                question = guidance.get("next_question")
                if isinstance(question, str):
                    expected_question = question
        if (
            turn.provider_request_id is not None
            or turn.usage.total_tokens != 0
            or not isinstance(coverage, Mapping)
            or coverage.get("mode") != "unverified_guidance"
            or coverage.get("topic_id") != "unknown"
            or expected_question is None
        ):
            return None
        topic = self._formal_topic_from_text(turn.user_message)
        if topic is None:
            return None
        playbook = self.registry.get(str(topic.playbook_id))
        expected = self._first_missing_question(playbook, turn.facts)
        if expected is None or expected_question != expected:
            return None
        return topic

    def _formal_topic_from_text(
        self,
        message: str,
    ) -> TopicDefinition | None:
        topic = self.topics.infer_from_text(message)
        if (
            topic is None
            or topic.coverage_mode != "formal"
            or topic.playbook_id is None
        ):
            return None
        return topic

    def _first_missing_question(
        self,
        playbook: Playbook,
        facts: Mapping[str, Any],
    ) -> str | None:
        compatible = {
            name: value
            for name, value in facts.items()
            if name in playbook.slots.by_name
        }
        try:
            validated = self.registry.validate_facts(
                playbook.id,
                compatible,
                apply_defaults=False,
            )
        except (TypeError, ValueError):
            validated = self.registry.validate_facts(
                playbook.id,
                {},
                apply_defaults=False,
            )
        for name in validated.missing_required:
            question = playbook.slots.by_name[name].ask
            if question is not None:
                return str(question)
        return None

    def _next_unasked_missing_question(
        self,
        playbook: Playbook,
        facts: Mapping[str, Any],
        *,
        turns: Sequence[TurnRecord],
    ) -> str | None:
        compatible = {
            name: value
            for name, value in facts.items()
            if name in playbook.slots.by_name
        }
        try:
            validated = self.registry.validate_facts(
                playbook.id,
                compatible,
                apply_defaults=False,
            )
        except (TypeError, ValueError):
            validated = self.registry.validate_facts(
                playbook.id,
                {},
                apply_defaults=False,
            )
        question_specs = [
            (str(slot.ask), slot.type)
            for name in validated.missing_required
            if (
                (slot := playbook.slots.by_name[name]).ask
                is not None
            )
        ]
        asked = set(questions_asked(turns))
        for question, _slot_type in question_specs:
            if normalize_visible_text(question) not in asked:
                return question
        for question, slot_type in question_specs:
            precise = more_precise_question(
                question,
                slot_type=slot_type,
            )
            if (
                precise
                and normalize_visible_text(precise) not in asked
            ):
                return precise
        return None

    def _owner_id(self, value: str | None) -> str:
        if value is None:
            if self.settings.deployment_mode != "local":
                raise RegistrationRequiredError()
            return LOCAL_DEVELOPMENT_OWNER_ID
        try:
            return str(UUID(str(value)))
        except (ValueError, AttributeError, TypeError) as exc:
            raise RegistrationRequiredError() from exc

    def _clarify_case_switch(self, *, run, message, turn_id, audit_id):
        if run.session is None:
            raise RuntimeError("换题澄清缺少当前会话")
        # An explicit change request is not evidence about the old case.
        # Ask whether to split the case; do not guess a new legal topic or
        # let a generic model continuation recycle the previous answer.
        question = "这是同一件事的其他问题，还是希望另开一项咨询？请说明新问题涉及的事情。"
        result = PipelineResult(
            session_id=run.session.id, turn_id=turn_id, audit_id=audit_id,
            followup_round=run.session.followup_round, can_ask_more=True,
            status="need_more_facts", turn_kind="fact_collection", questions=(question,),
            limitations=("暂未确定本次问题与原案的关系，不套用此前事实和法律结论。",),
            provider_name="local", provider_model="case-clarification-v1", provider_request_id=None,
            usage=UsageInfo(), scenario_id=None,
            coverage=CoverageResult(mode="unverified_guidance", topic_id="unknown",
                topic_label="待确认的问题", confidence=None, playbook_id=None,
                notice="请先确认当前问题是否属于另一项咨询。"),
            reply=PipelineReply(text=question),
        )
        return self._persist_success(run, result, message=message, facts={}, rule_matches=[],
            jurisdiction=run.session.jurisdiction, bind_attachments=False,
            preserve_session_state=True, consume_quota=False)


    async def _continue_existing_case(
        self,
        *,
        run: _RunState,
        turns: list[TurnRecord],
        message: str,
        active_jurisdiction: str | None,
        client_identifier: str,
        provider: LLMProvider,
        usage_controls: ProviderUsageControls | None,
        turn_id: str,
        audit_id: str,
        evidence: tuple[AttachmentEvidenceContext, ...],
    ) -> PipelineResult:
        if run.session is None or run.playbook is None:
            raise RuntimeError("案件续问缺少当前会话或场景")

        run.begin("retrieval")
        statutes = self._retrieve_statutes(run.playbook)
        citation_refs = tuple(statute.ref for statute in statutes)
        run.finish(citations=citation_refs)

        context = build_case_continuation_context(
            playbook=run.playbook,
            registry=self.registry,
            existing_facts=run.session.facts,
            statutes=statutes,
            turns=turns,
        )
        coverage = self._formal_coverage(run.playbook)

        run.begin("case_continuation")
        continuation = await self._call_continuation(
            run=run,
            message=message,
            context=context,
            evidence=evidence,
            client_identifier=client_identifier,
            provider=provider,
            usage_controls=usage_controls,
        )
        run.finish()

        run.begin("facts_validation")
        self._validate_continuation_whitelists(
            run.playbook,
            context,
            continuation,
        )
        if continuation.route == "new_case":
            return self._new_case_result(
                run=run,
                message=message,
                turn_id=turn_id,
                audit_id=audit_id,
                continuation=continuation,
            )

        if continuation.scenario_id != run.playbook.id:
            raise ProviderOutputError("续问结果与当前案件场景不一致")
        facts, facts_changed = self._apply_continuation_facts(
            run.playbook,
            run.session.facts,
            continuation,
            message=message,
        )
        run.finish()

        refresh_letter = requests_communication_draft(message)
        if facts_changed or refresh_letter:
            missing = self.registry.validate_facts(run.playbook.id, facts, apply_defaults=False).missing_required
            # 只有用户明确撤回事实时才作废方案；单纯补充事实时，即使仍有缺项，
            # 也按有条件方案更新，不能误报“已撤回”。
            if missing and continuation.cleared_slots:
                # A user's explicit withdrawal invalidates the locked plan.
                # Reuse the fact-review marker so later replies cannot restore
                # the historical plan before the missing facts are confirmed.
                questions = tuple(str(run.playbook.slots.by_name[name].ask)
                    for name in missing if run.playbook.slots.by_name[name].ask)[:1]
                text = '已撤回尚未确认的事实，原方案需重新核对。' + (questions[0] if questions else '请补充核对缺失信息。')
                result = PipelineResult(session_id=run.session.id, turn_id=turn_id, audit_id=audit_id,
                    followup_round=run.session.followup_round, can_ask_more=True,
                    status='need_more_facts', turn_kind='fact_collection', questions=questions,
                    limitations=('原方案依赖的关键事实已撤回，待核对后重新分析。',),
                    provider_name=continuation.provider, provider_model=continuation.model,
                    provider_request_id=continuation.request_id, usage=continuation.usage,
                    scenario_id=run.playbook.id, playbook_version=run.playbook.version,
                    coverage=coverage, reply=PipelineReply(text=text))
                return self._persist_success(run, result, message=message, facts=facts,
                    rule_matches=[{'kind': 'user_fact_review', 'cleared_slots': list(continuation.cleared_slots)}],
                    jurisdiction=active_jurisdiction)
            artifacts = self._build_plan(
                run=run,
                playbook=run.playbook,
                facts=facts,
                active_jurisdiction=active_jurisdiction,
                statutes=statutes,
            )
            # 事实变化后重新生成的方案同样按新案情成文，而不是只重渲染模板。
            (
                artifacts,
                plan_usage,
                plan_request_id,
            ) = await self._ground_plan(
                run=run,
                artifacts=artifacts,
                coverage=coverage,
                playbook=run.playbook,
                turns=turns,
                message=message,
                direct_answer=continuation.answer,
                turn_intent=classify_turn_intent(message),
                provider=provider,
                usage_controls=usage_controls,
                client_identifier=client_identifier,
                base_usage=continuation.usage,
                base_request_id=continuation.request_id,
            )
            next_action = next_unfinished_action(
                [
                    action.text
                    for action in artifacts.draft.plan.actions
                ],
                turns,
            )
            suggested_actions = (
                (next_action[1],)
                if next_action is not None
                else ()
            )
            change_summary = (artifacts.draft.plan.summary if getattr(provider, 'content_review_enabled', False)
                              else continuation.answer.strip())
            if continuation.cleared_slots:
                change_summary = (
                    f"{change_summary} 已按撤回后的事实重新核对本案方案。"
                )
            elif facts_changed:
                change_summary = (
                    f"{change_summary} 已按本轮补充的事实重新核对本案方案。"
                )
            else:
                change_summary = f"{change_summary} 已按本轮沟通要求更新文书。"
            result = PipelineResult(
                session_id=run.session.id,
                turn_id=turn_id,
                audit_id=audit_id,
                followup_round=run.session.followup_round,
                can_ask_more=False,
                status=artifacts.status,
                turn_kind="plan_update",
                questions=(),
                limitations=(),
                provider_name=continuation.provider,
                provider_model=continuation.model,
                provider_request_id=plan_request_id,
                usage=plan_usage,
                scenario_id=run.playbook.id,
                playbook_version=run.playbook.version,
                coverage=coverage,
                draft=artifacts.draft,
                rendered=artifacts.rendered,
                reply=PipelineReply(
                    text=change_summary,
                    suggested_actions=suggested_actions,
                ),
            )
            return self._persist_success(
                run,
                result,
                message=message,
                facts=artifacts.confirmed_facts,
                rule_matches=[
                    match.model_dump(mode="json")
                    for match in artifacts.evaluation.matches
                ],
                jurisdiction=active_jurisdiction,
            )

        run.begin("followup")
        action_by_ref = {
            action.ref: action.text
            for action in context.locked_case.actions
        }
        selected_actions = [
            action_by_ref[ref]
            for ref in continuation.action_refs
            if ref in action_by_ref
        ]
        if not selected_actions:
            next_action = next_unfinished_action(
                list(action_by_ref.values()),
                turns,
            )
            if next_action is not None:
                selected_actions = [next_action[1]]
        packet = self._build_grounding_packet(
            message=message,
            coverage=coverage,
            facts=run.session.facts,
            turns=turns,
            actions=selected_actions,
            evidence=context.locked_case.evidence,
            limitations=context.locked_case.limitations,
            statutes=statutes,
            basis_scope="case_specific",
            direct_answer=continuation.answer,
            next_question=None,
            formal_findings=(
                context.locked_case.verdict_label,
                context.locked_case.key_point,
            ),
            turn_intent=classify_turn_intent(message),
        )
        run.finish()
        draft, usage, request_id = await self._compose_grounded_answer(
            run=run,
            packet=packet,
            is_followup=True,
            provider=provider,
            usage_controls=usage_controls,
            client_identifier=client_identifier,
            base_usage=continuation.usage,
            base_request_id=continuation.request_id,
        )
        reply_citations = self._grounded_citations(packet, draft)
        reply = PipelineReply(
            text=self._grounded_followup_text(draft),
            suggested_actions=tuple(draft.actions[:3]),
            citation_refs=tuple(
                citation.ref for citation in reply_citations
            ),
        )
        result = PipelineResult(
            session_id=run.session.id,
            turn_id=turn_id,
            audit_id=audit_id,
            followup_round=run.session.followup_round,
            can_ask_more=False,
            status=_session_pipeline_status(run.session),
            turn_kind="followup_answer",
            questions=(),
            limitations=(),
            provider_name=continuation.provider,
            provider_model=continuation.model,
            provider_request_id=request_id,
            usage=usage,
            scenario_id=run.playbook.id,
            playbook_version=run.playbook.version,
            coverage=coverage,
            reply=reply,
            reply_citations=reply_citations,
        )
        consume_quota = True
        if not run.attachment_ids and find_duplicate(
            project_response(result.public_payload()),
            project_turns(turns),
        ).duplicate:
            result = self._next_formal_action_result(
                run=run,
                turns=turns,
                context=context,
                coverage=coverage,
                provider=provider,
                turn_id=turn_id,
                audit_id=audit_id,
                usage=usage,
                provider_request_id=request_id,
            )
            consume_quota = bool(
                result.reply is not None
                and result.reply.suggested_actions
            )
        return self._persist_success(
            run,
            result,
            message=message,
            facts=run.session.facts,
            rule_matches=[],
            jurisdiction=active_jurisdiction,
            consume_quota=consume_quota,
            allow_duplicate=(classify_turn_intent(message) == "continue_case"),
        )

    def _next_formal_action_result(
        self,
        *,
        run: _RunState,
        turns: Sequence[TurnRecord],
        context: CaseContinuationContext,
        coverage: CoverageResult,
        provider: LLMProvider,
        turn_id: str,
        audit_id: str,
        usage: UsageInfo | None = None,
        provider_request_id: str | None = None,
    ) -> PipelineResult:
        if run.session is None or run.playbook is None:
            raise RuntimeError("案件推进缺少当前会话或场景")
        next_action = next_unfinished_action(
            [action.text for action in context.locked_case.actions],
            turns,
        )
        if next_action is None:
            action = (
                "当前方案中暂时没有可自动推进的新动作。请补充对方的新回复、"
                "平台处理结果、新材料或事实更正后，我再继续核对。"
            )
        else:
            action = next_action[1]
        return PipelineResult(
            session_id=run.session.id,
            turn_id=turn_id,
            audit_id=audit_id,
            followup_round=run.session.followup_round,
            can_ask_more=False,
            status=_session_pipeline_status(run.session),
            turn_kind="followup_answer",
            questions=(),
            limitations=(),
            provider_name=provider.name,
            provider_model=provider.model,
            provider_request_id=provider_request_id,
            usage=usage or UsageInfo(),
            scenario_id=run.playbook.id,
            playbook_version=run.playbook.version,
            coverage=coverage,
            reply=PipelineReply(
                text=(
                    "目前没有把“继续”当成你已经完成前一步；"
                    "先按当前尚未完成的动作处理并保留记录。"
                    if next_action is not None
                    else action
                ),
                suggested_actions=(action,) if next_action is not None else (),
            ),
        )

    def _build_plan(
        self,
        *,
        run: _RunState,
        playbook: Playbook,
        facts: dict[str, Any],
        active_jurisdiction: str | None,
        statutes: list[StatuteRecord] | None = None,
    ) -> _PlanArtifacts:
        if statutes is None:
            run.begin("retrieval")
            statutes = self._retrieve_statutes(playbook)
            run.finish(
                citations=tuple(statute.ref for statute in statutes)
            )
        citation_refs = tuple(statute.ref for statute in statutes)

        run.begin("rules")
        try:
            evaluation = evaluate_playbook(playbook, facts, allow_missing=True)
        except ValueError as exc:
            raise DataIntegrityError(
                "rule_evaluation_failed",
                "本地规则无法安全求值",
            ) from exc
        if playbook.id == "training_refund" and evaluation.facts.get("penalty_disputed") is True:
            primary = evaluate_playbook(
                playbook, {**facts, "penalty_disputed": False}, allow_missing=True,
            )
            evaluation = evaluation.model_copy(update={
                "verdict_label": primary.verdict_label + "；" + evaluation.verdict_label,
                "key_point": primary.key_point + evaluation.key_point,
            })
        escalation_messages = matching_escalations(
            playbook,
            evaluation.facts,
        )
        run.finish()

        run.begin("jurisdiction")
        jurisdiction_outcome = evaluate_jurisdiction(
            playbook,
            self.jurisdictions,
            jurisdiction=active_jurisdiction,
            facts=evaluation.facts,
        )
        run.finish()

        run.begin("draft")
        try:
            draft = build_consultation_draft(
                playbook,
                evaluation.model_copy(update={"facts": dict(facts)}),
                statutes,
                jurisdiction_outcome,
                additional_limitations=escalation_messages,
            )
        except (TypeError, ValueError) as exc:
            raise DataIntegrityError(
                "draft_integrity_failed",
                "结构化方案完整性检查失败",
            ) from exc
        run.finish(citations=citation_refs)

        status = _result_status(
            evaluation,
            jurisdiction_escalates=(
                jurisdiction_outcome.status == "escalate"
            ),
            playbook_escalates=bool(escalation_messages),
        )
        return _PlanArtifacts(
            statutes=tuple(statutes),
            evaluation=evaluation,
            confirmed_facts=dict(facts),
            draft=draft,
            status=status,
        )

    async def _ground_plan(
        self,
        *,
        run: _RunState,
        artifacts: _PlanArtifacts,
        coverage: CoverageResult,
        playbook: Playbook,
        turns: Sequence[TurnRecord],
        message: str,
        direct_answer: str | None,
        turn_intent: str | None,
        provider: LLMProvider,
        usage_controls: ProviderUsageControls | None,
        client_identifier: str,
        base_usage: UsageInfo,
        base_request_id: str | None,
    ) -> tuple[_PlanArtifacts, UsageInfo, str | None]:
        from app.agent.fact_assertions import information_only_request, communication_material_request
        actions = playbook.actions
        current_request = self._guidance_facts({}, message=message).get('request')
        information_only = information_only_request(message)
        letter_request = current_request if information_only else communication_material_request(message)
        if letter_request:
            # The fixed guide is part of the reviewed and published result;
            # a model cannot repair an obsolete objective in that template.
            plan = artifacts.draft.plan
            guide = plan.communication_guide.model_copy(update={
                'objective': letter_request,
                'message': f'我的当前请求是：{letter_request}。请就所需材料和记录说明提供安排。',
                'after_sending': ['保留发送原文、对方完整回复及收到的材料；没有的记录列为待取得。'],
                'escalation': ['材料未取得时，先核对负责提供材料的联系人及预计回复时间。'],
            })
            if information_only:
                actions = ['通过原联系渠道提出本轮材料请求，保留完整回复。',
                           '按收到的材料核对记录与争议事项，缺少的列为待核对；收到后再决定后续处理。']
            artifacts = replace(artifacts, draft=artifacts.draft.model_copy(update={
                'plan': plan.model_copy(update={'communication_guide': guide, 'communication_text': guide.message,
                    'actions': [ActionStep(order=i, text=text) for i, text in enumerate(actions, 1)]})}))
        packet = self._build_grounding_packet(
            message=message,
            coverage=coverage,
            facts=artifacts.confirmed_facts,
            turns=turns,
            actions=actions,
            evidence=playbook.evidence_now,
            limitations=artifacts.draft.plan.limitations,
            statutes=artifacts.statutes,
            basis_scope="case_specific",
            direct_answer=direct_answer,
            formal_findings=(
                artifacts.evaluation.verdict_label,
                artifacts.evaluation.key_point,
            ),
            turn_intent=turn_intent,
            letter=artifacts.draft.plan.communication_guide,
        )
        plan = artifacts.draft.plan
        if (not letter_request and has_delivery_context(coverage.topic_id, packet.case_summary)
                and delivery_resolution(packet.case_summary) == 'replacement'):
            guide = plan.communication_guide.model_copy(update={
                'objective': '请商家书面答复补发请求',
                'message': '您好，我要求补发正确商品。请书面说明办理方式和预计时间；若无法办理，请说明理由。',
            })
            plan = plan.model_copy(update={'communication_guide': guide, 'communication_text': guide.message})
            artifacts = replace(artifacts, draft=artifacts.draft.model_copy(update={'plan': plan}))
            packet = packet.model_copy(update={'letter_draft': guide.message, 'letter_objective': guide.objective})
        plan_refs = {citation.ref for citation in plan.citations}
        packet = packet.model_copy(update={'verified_statutes': [
            statute if statute.statute_id in plan_refs else statute.model_copy(update={'basis_scope': 'general'})
            for statute in packet.verified_statutes]})
        extra_outputs = self._review_guide_outputs(plan.communication_guide)
        if plan.time_limit is not None:
            extra_outputs.append('期限计算：' + plan.time_limit.model_dump_json())
        if plan.jurisdiction.small_claim_threshold_yuan is not None:
            extra_outputs.append('适用地区及小额诉讼标准：' + plan.jurisdiction.model_dump_json())
        packet = packet.model_copy(update={'review_plan': True, 'review_outputs': extra_outputs,
            'review_plan_citation_ids': [citation.ref for citation in plan.citations]})
        local = build_local_answer(packet)
        grounded, usage, request_id = await self._compose_grounded_answer(
            run=run,
            packet=packet,
            draft=local,
            is_followup=bool(turns),
            provider=provider,
            usage_controls=usage_controls,
            client_identifier=client_identifier,
            base_usage=base_usage,
            base_request_id=base_request_id,
        )
        if grounded is local:
            # 模型没有成文（降级）：保留规则生成的原方案。本地兜底草稿的
            # 通用开场白不适合做“处理思路”，也会截短证据和行动清单。
            locked_draft = artifacts.draft
        else:
            locked_draft = self._merge_grounded_plan(artifacts, grounded)
        citations = list(locked_draft.plan.citations)
        present = {item.ref for item in citations}
        citations.extend(item for item in self._grounded_citations(packet, grounded) if item.ref not in present)
        locked_draft = locked_draft.model_copy(update={'plan': locked_draft.plan.model_copy(update={'citations': citations})})
        run.begin("rendering")
        try:
            rendered = self.renderer.render(
                locked_draft,
                plan_template=playbook.templates.plan,
                evidence_template=playbook.templates.evidence,
            )
        except (TypeError, ValueError, OSError) as exc:
            raise DataIntegrityError(
                "template_render_failed",
                "固定模板渲染失败",
            ) from exc
        run.finish(
            citations=tuple(
                citation.ref for citation in locked_draft.plan.citations
            )
        )
        return (
            replace(
                artifacts,
                draft=locked_draft,
                rendered=rendered,
            ),
            usage,
            request_id,
        )

    def _merge_grounded_plan(
        self,
        artifacts: _PlanArtifacts,
        grounded: GroundedAnswerDraft,
    ) -> LockedConsultationDraft:
        # communication_text 必须与 guide.message 逐字一致：前端
        # api.js 把两者不等视为契约破坏并拒绝整个响应，因此这里
        # 先算出唯一的正文，再同时写入两个字段。
        letter = self._grounded_letter(
            artifacts.draft.plan.communication_guide,
            grounded,
        )
        plan = artifacts.draft.plan.model_copy(
            update={
                "communication_guide": letter,
                "communication_text": letter.message,
                "summary": self._grounded_text(grounded)[:1000],
                "evidence_now": [
                    EvidenceItem(order=index, text=text)
                    for index, text in enumerate(
                        grounded.evidence,
                        start=1,
                    )
                ],
                "actions": [
                    ActionStep(order=index, text=text)
                    for index, text in enumerate(
                        grounded.actions,
                        start=1,
                    )
                ],
                "limitations": (
                    grounded.limitations
                    or artifacts.draft.plan.limitations
                ),
            }
        )
        return artifacts.draft.model_copy(update={"plan": plan})

    def _validate_continuation_whitelists(
        self,
        playbook: Playbook,
        context: CaseContinuationContext,
        continuation: CaseContinuationResult,
    ) -> None:
        allowed_slots = set(playbook.slot_names)
        if not set(continuation.facts).issubset(allowed_slots):
            raise ProviderOutputError("续问结果包含未声明的事实槽位")
        if not set(continuation.cleared_slots).issubset(allowed_slots):
            raise ProviderOutputError("续问结果包含未声明的撤回槽位")

        allowed_actions = {
            action.ref for action in context.locked_case.actions
        }
        if not set(continuation.action_refs).issubset(allowed_actions):
            raise ProviderOutputError("续问结果引用了未批准的行动")

        allowed_citations = {
            citation.ref for citation in context.locked_case.citations
        }
        if not set(continuation.citation_refs).issubset(
            allowed_citations
        ):
            raise ProviderOutputError("续问结果引用了当前场景以外的法条")

    def _new_case_result(
        self,
        *,
        run: _RunState,
        message: str,
        turn_id: str,
        audit_id: str,
        continuation: CaseContinuationResult,
    ) -> PipelineResult:
        if run.session is None:
            raise RuntimeError("分案提示缺少当前会话")
        new_case = self._resolve_new_case(run.playbook, continuation)
        coverage = (self._formal_coverage(run.playbook) if run.playbook is not None else
            CoverageResult.model_validate(latest_coverage(run.turns) or {
                'mode': 'unverified_guidance', 'topic_id': 'unknown', 'topic_label': '待确认的问题',
                'confidence': None, 'playbook_id': None, 'notice': '请为新的纠纷单独建立咨询。'}))
        if coverage.mode == 'emergency_guidance' and not self.router.safety_gate.detect(message):
            # A redirect to a separate case does not assert that the earlier
            # emergency is active in this new message; keep history untouched.
            coverage = None
        run.finish()
        run.begin("followup")
        result = PipelineResult(
            session_id=run.session.id,
            turn_id=turn_id,
            audit_id=audit_id,
            followup_round=run.session.followup_round,
            can_ask_more=False,
            status=_session_pipeline_status(run.session),
            turn_kind="new_case",
            questions=(),
            limitations=(),
            provider_name=continuation.provider,
            provider_model=continuation.model,
            provider_request_id=continuation.request_id,
            usage=continuation.usage,
            scenario_id=run.playbook.id if run.playbook is not None else None,
            playbook_version=run.playbook.version if run.playbook is not None else None,
            coverage=coverage,
            reply=PipelineReply(
                text=(
                    "这看起来是另一项纠纷，建议单独建立咨询，"
                    "避免两件事相互混淆。"
                ),
                new_case=new_case,
            ),
        )
        run.finish()
        return self._persist_success(
            run,
            result,
            message=message,
            facts=run.session.facts,
            rule_matches=[],
            jurisdiction=run.session.jurisdiction,
            bind_attachments=False,
        )

    def _resolve_new_case(
        self,
        current: Playbook | None,
        continuation: CaseContinuationResult,
    ) -> dict[str, str | None]:
        if continuation.scenario_id == "unsupported":
            if (
                continuation.confidence
                < self.settings.classification_min_confidence
            ):
                raise ProviderOutputError("新纠纷分类置信度不足")
            return {"scenario_id": None, "label": None}
        try:
            target = self.registry.get(continuation.scenario_id)
        except LookupError as exc:
            raise ProviderOutputError("续问结果包含未注册的新场景") from exc
        return {"scenario_id": target.id, "label": target.name}

    def _apply_continuation_facts(
        self,
        playbook: Playbook,
        existing: dict[str, Any],
        continuation: CaseContinuationResult,
        *, message: str = '',
    ) -> tuple[dict[str, Any], bool]:
        try:
            normalized_existing = self.registry.validate_facts(
                playbook.id,
                existing,
                apply_defaults=False,
            ).facts
            normalized_updates = self.registry.validate_facts(
                playbook.id,
                continuation.facts,
                apply_defaults=False,
            ).facts
        except ValueError as exc:
            raise ProviderOutputError("续问结果中的事实槽位无效") from exc
        if set(normalized_updates) != set(continuation.facts):
            raise ProviderOutputError("续问事实必须提供明确的非空值")

        merged = clear_uncertain_conditions(normalized_existing, message)
        for name in continuation.cleared_slots:
            merged.pop(name, None)
        merged.update(normalized_updates)
        try:
            validated = self.registry.validate_facts(
                playbook.id,
                merged,
                apply_defaults=False,
            )
        except ValueError as exc:
            raise ProviderOutputError("续问后的案件事实无效") from exc
        return validated.facts, validated.facts != normalized_existing

    def _build_followup_reply(
        self,
        context: CaseContinuationContext,
        statutes: list[StatuteRecord],
        continuation: CaseContinuationResult,
    ) -> tuple[PipelineReply, tuple[LegalCitation, ...]]:
        answer = (continuation.answer or "").strip()
        if not answer:
            raise ProviderOutputError("同案续问缺少有效短回答")

        action_by_ref = {
            action.ref: action.text for action in context.locked_case.actions
        }
        statute_by_ref = {statute.ref: statute for statute in statutes}
        try:
            suggested_actions = tuple(
                action_by_ref[ref] for ref in continuation.action_refs
            )
            citations = tuple(
                LegalCitation.from_statute(statute_by_ref[ref])
                for ref in continuation.citation_refs
            )
        except KeyError as exc:
            raise ProviderOutputError("续问引用无法映射到已批准内容") from exc
        reply = PipelineReply(
            text=answer,
            suggested_actions=suggested_actions,
            citation_refs=tuple(
                citation.ref for citation in citations
            ),
        )
        return reply, citations

    def _resolve_provider(self, provider_id: str | None) -> LLMProvider:
        if self.settings.deployment_mode == "production":
            if not self.settings.platform_provider_allowed(provider_id or self.settings.llm_provider):
                raise InvalidProviderError()
            if self.provider_resolver is not None:
                provider = self.provider_resolver.resolve(provider_id)
            else:
                provider = self.provider
                if provider_id is not None and provider_id != provider.name:
                    raise InvalidProviderError()
            if not is_disclosed_platform_provider(provider):
                raise InvalidProviderError()
            return provider
        if self.provider_resolver is not None:
            return self.provider_resolver.resolve(provider_id)
        if provider_id is None:
            return self.provider
        if provider_id.strip() != self.provider.name:
            raise InvalidProviderError()
        return self.provider

    def _usage_controls_for(
        self,
        provider: LLMProvider,
    ) -> ProviderUsageControls | None:
        return self.usage_controls_by_provider.get(provider.name)

    def _historical_materials(
        self, run: _RunState, topic_id: object, *, message: str = '',
    ) -> tuple[tuple[AttachmentEvidenceContext, ...], bool]:
        if not run.persist or run.session is None or not isinstance(topic_id, str):
            return (), False
        return self.evidence_context.build_history(
            self._topic_turns(run.turns, topic_id, message=message),
            owner_id=run.session.owner_id, session_id=run.session.id,
        )

    async def _call_extraction(
        self,
        *,
        run: _RunState,
        message: str,
        context: dict[str, object],
        evidence: tuple[AttachmentEvidenceContext, ...],
        client_identifier: str,
        provider: LLMProvider,
        usage_controls: ProviderUsageControls | None,
    ) -> ExtractionResult:
        topic_id = context.get('previous_topic_id') or context.get('current_scenario_id')
        if isinstance(topic_id, str) and run.turns:
            message = bind_disposal_short_answer(message,
                previous_response=run.turns[-1].response, topic_id=topic_id)
        short_answer = None
        if run.playbook is not None and run.turns and not evidence:
            previous_case_turn = next((t for t in reversed(run.turns)
                if t.response.get('usage', {}).get('model') != 'service-scope-v1'), None)
            short_answer = parse_pending_answer(
                message, playbook=run.playbook,
                previous_response=previous_case_turn.response if previous_case_turn else {},
                previous_facts=run.session.facts,
            )
        # Known question labels contain words such as “是否”. Send the verified
        # answer values to extraction so they are not treated as a new question.
        run.pending_answer = short_answer
        if short_answer is not None and short_answer.facts and not short_answer.remainder:
            # These values were parsed against the one current pending slot,
            # including its type and bounds. Do not ask a model to reinterpret
            # them or spend another provider request on the same decision.
            return ExtractionResult(
                candidate_topic_id=run.playbook.id,
                facts=short_answer.facts, unknown_slots=[],
                turn_intent='new_fact', confidence=1.0,
                provider=provider.name, model=provider.model, usage=UsageInfo(),
            )
        provider_message = message
        if short_answer is not None:
            provider_message = '用户对当前待答问题的回答：' + json.dumps(short_answer.facts, ensure_ascii=False)
            if short_answer.remainder:
                provider_message += '\n用户另外补充的原话：' + short_answer.remainder
        previous, omitted = self._historical_materials(
            run, context.get("previous_topic_id") or context.get("current_scenario_id"),
            message=message,
        )
        if previous or omitted:
            context = {**context,
                "previous_attachment_evidence": [item.model_dump(mode="json") for item in previous],
                "previous_attachment_evidence_omitted": omitted,
            }
        if usage_controls is not None:
            usage_controls.before_call(client_identifier)
        if run.quota_call is not None:
            run.quota_call.reserve()
        extraction = await provider.extract_facts(
            provider_message,
            context,
            evidence,
            timeout_seconds=self._remaining_provider_timeout(run),
        )
        self._verify_provider_identity(extraction, provider)
        extraction = extraction.model_copy(update={
            "facts": filter_asserted_facts(
                message, extraction.facts,
                evidence_texts=[*[item.confirmed_text for item in (*previous, *evidence)],
                    *[reviewed_turn_source(turn) for turn in self._topic_turns(
                        run.turns, extraction.candidate_topic_id, message=message)[-8:]]],
            ),
        })
        extraction = self._keep_reviewed_facts(run.turns, message, extraction)
        extraction = extraction.model_copy(update={
            "facts": _training_penalty_facts(message, extraction.facts, extraction.candidate_topic_id),
        })
        if short_answer is not None and (not short_answer.remainder or extraction.candidate_topic_id == run.playbook.id):
            extra_facts = {name: value for name, value in extraction.facts.items()
                           if short_answer.remainder and explicitly_asserted_fact(short_answer.remainder, name, value)}
            facts = {**short_answer.facts, **extra_facts}
            if short_answer.remainder and classify_turn_intent(short_answer.remainder) == 'correction' and not extra_facts:
                facts = extra_facts
            updates = {
                "candidate_topic_id": run.playbook.id,
                "facts": facts,
                "unknown_slots": [name for name in extraction.unknown_slots if name not in facts],
            }
            if not short_answer.remainder:
                updates.update(turn_intent='new_fact', explicit_question=None,
                               bounded_answer=None, facts_to_verify=[])
            if short_answer.ambiguous_questions:
                updates.update(bounded_answer='这条回答可能对应多个问题，请在下面写明它对应哪一项；目前没有据此填写金额。')
            extraction = extraction.model_copy(update=updates)
        elif short_answer is not None:
            run.pending_answer = None
        if extraction.turn_intent in {"question", "stated_goal"} and (
            extraction.bounded_answer is None
            and not getattr(provider, 'content_review_enabled', False)
        ):
            # 模型漏给直接回答时按普通补充事实继续处理，不再整轮降级为模板。
            extraction = extraction.model_copy(update={
                "turn_intent": "new_fact", "explicit_question": None,
            })
        if usage_controls is not None:
            extraction = extraction.model_copy(
                update={
                    "usage": usage_controls.after_call(
                        client_identifier,
                        extraction.usage,
                    )
                }
            )
        return extraction

    async def _call_continuation(
        self,
        *,
        run: _RunState,
        message: str,
        context: CaseContinuationContext,
        evidence: tuple[AttachmentEvidenceContext, ...],
        client_identifier: str,
        provider: LLMProvider,
        usage_controls: ProviderUsageControls | None,
    ) -> CaseContinuationResult:
        previous, omitted = self._historical_materials(run, context.current_scenario.id, message=message)
        context = context.model_copy(update={
            "previous_attachment_evidence": list(previous),
            "previous_attachment_evidence_omitted": omitted,
        })
        if usage_controls is not None:
            usage_controls.before_call(client_identifier)
        if run.quota_call is not None:
            run.quota_call.reserve()
        continuation = await provider.continue_case(
            message,
            context,
            evidence,
            timeout_seconds=self._remaining_provider_timeout(run),
        )
        self._verify_provider_identity(continuation, provider)
        continuation = continuation.model_copy(update={
            "facts": _training_penalty_facts(
                message, filter_asserted_facts(
                    message, continuation.facts,
                    evidence_texts=[*[item.confirmed_text for item in (*previous, *evidence)],
                        *[reviewed_turn_source(turn) for turn in self._topic_turns(
                            run.turns, context.current_scenario.id, message=message)[-8:]]],
                ), continuation.scenario_id,
            ),
            "cleared_slots": filter_asserted_cleared_slots(message, continuation.cleared_slots,
                existing_facts=context.existing_facts,
                previous_message=context.recent_turns[-1].user_message if context.recent_turns else '',
                slot_definitions=context.current_scenario.slot_definitions),
        })
        if usage_controls is not None:
            continuation = continuation.model_copy(
                update={
                    "usage": usage_controls.after_call(
                        client_identifier,
                        continuation.usage,
                    )
                }
            )
        return continuation

    async def _compose_grounded_answer(
        self,
        *,
        run: _RunState,
        packet: GroundingPacket,
        draft: GroundedAnswerDraft | None = None,
        is_followup: bool,
        provider: LLMProvider,
        usage_controls: ProviderUsageControls | None,
        client_identifier: str,
        base_usage: UsageInfo,
        base_request_id: str | None,
    ) -> tuple[GroundedAnswerDraft, UsageInfo, str | None]:
        # 所有需要成文的路径都从这里进入：先按依据包生成本地草稿作为兜底，
        # 再交给模型在同一依据包边界内改写。模型失败时返回本地草稿并标记降级。
        if draft is None:
            draft = build_local_answer(packet)
        if getattr(provider, 'content_review_enabled', False):
            historical, omitted = self._historical_materials(run, packet.topic_id, message=packet.current_message)
            raw_sources = [f'材料《{item.original_name}》原文：{item.confirmed_text}'
                           for item in (*historical, *run.current_evidence)]
            # Match extraction order: retained user corrections follow materials.
            raw_sources.extend(reviewed_turn_source(turn) for turn in self._topic_turns(
                run.turns, packet.topic_id, message=packet.current_message)[-8:])
            if omitted:
                raw_sources.append('历史材料未全部纳入；不得声称已经完整审阅。')
            packet = packet.model_copy(update={'review_sources': list(dict.fromkeys(raw_sources))[:20]})
        if not should_compose_grounded_answer(
            packet,
            draft,
            is_followup=is_followup,
        ):
            return draft, base_usage, base_request_id

        run.regeneration_snapshot = {
            "packet": packet.model_dump(mode="json"),
            "draft": draft.model_dump(mode="json"),
        }
        run.begin("composition")
        composition_usage: UsageInfo | None = None
        try:
            remaining = self._remaining_provider_timeout(run)
            if remaining < 0.25:
                raise ProviderError(
                    "provider_timeout",
                    "模型成文阶段剩余时间不足",
                    retryable=True,
                )
            if usage_controls is not None:
                usage_controls.before_call(client_identifier)
            run.emit_preview(
                build_waiting_preview(packet, topic_registry=self.topics)
            )
            composition = await provider.compose_grounded_answer(
                packet,
                timeout_seconds=remaining,
            )
            self._verify_provider_identity(composition, provider)
            composition_usage = composition.usage
            if usage_controls is not None:
                composition_usage = usage_controls.after_call(
                    client_identifier,
                    composition_usage,
                )
            try:
                merged = (GroundedAnswerDraft.model_validate(composition.model_dump(include=set(GroundedAnswerDraft.model_fields)))
                          if getattr(provider, 'content_review_enabled', False)
                          else merge_grounded_answer(packet, draft, composition))
            except ValueError as exc:
                raise ProviderOutputError("成文结果超出依据包边界") from exc
            usage = _merge_usage_info(base_usage, composition_usage)
            run.composition_identity = (composition.provider, composition.model)
            run.finish(
                citations=tuple(merged.used_statute_ids),
            )
            return (
                merged,
                usage,
                composition.request_id or base_request_id,
            )
        except SafeApplicationError as exc:
            from app.limits.quota import QuotaExceededError

            if (
                isinstance(exc, QuotaExceededError)
                or exc.code in {'daily_token_quota_exceeded', 'platform_token_quota_exceeded'}
                or getattr(provider, 'content_review_enabled', False)
            ):
                # Quota limits and required review failures must reach the
                # caller without publishing an unreviewed local fallback.
                raise
            if composition_usage is None:
                measured_usage = getattr(exc, "usage", None)
                if isinstance(measured_usage, UsageInfo):
                    composition_usage = measured_usage
                    if usage_controls is not None:
                        composition_usage = usage_controls.after_call(
                            client_identifier,
                            composition_usage,
                        )
            run.provider_degraded = True
            run.finish(
                status="degraded",
                error_category=exc.code,
            )
            usage = (
                _merge_usage_info(base_usage, composition_usage)
                if composition_usage is not None else base_usage
            )
            return draft, usage, base_request_id

    @staticmethod
    def _remaining_provider_timeout(run: _RunState) -> float:
        if run.provider_deadline is None:
            raise ProviderError("provider_timeout", retryable=True)
        remaining = run.provider_deadline - monotonic()
        if remaining <= 0:
            raise ProviderError("provider_timeout", retryable=True)
        return remaining

    def _formal_coverage(
        self,
        playbook: Playbook,
        *,
        confidence: float | None = None,
    ) -> CoverageResult:
        try:
            topic = self.topics.get(playbook.id)
        except LookupError as exc:
            raise DataIntegrityError(
                "formal_topic_missing",
                "正式场景缺少 Topic 注册项",
            ) from exc
        return CoverageResult(
            mode="formal",
            topic_id=topic.id,
            topic_label=topic.label,
            confidence=confidence,
            playbook_id=playbook.id,
            notice="已进入本地核验的正式处理流程。",
            risk_flags=[],
        )

    @staticmethod
    def _validate_current_playbook_candidate(
        extraction: ExtractionResult,
        playbook: Playbook,
    ) -> None:
        if extraction.candidate_topic_id not in {
            playbook.id,
            "unknown",
            "unsupported",
        }:
            raise ProviderOutputError("模型返回了会话之外的场景")

    @staticmethod
    def _guidance_facts(existing: dict[str, Any], *, message: str = '') -> dict[str, Any]:
        facts = {
            name: value
            for name, value in existing.items()
            if name in GENERIC_FACT_NAMES
        }
        writing_object = r'(?:回复|回答|文案|消息|草稿|措辞|正文|稿件|沟通稿|文书|文稿|微信|(?:刚才|上面)(?:的)?内容|(?:这|那)段(?:话|文字|内容))'
        edit = r'(?:改写|重写|缩短|改短|精简|润色|修改)'
        drafting = re.compile(
            r'^(?:并|同时)?(?:(?:我想|我希望)(?:你)?|请|麻烦)?\s*'
            r'(?:(?:帮|替|给|为)我)?(?:'
            r'代写|写(?=一|两|二|几|个|段|份|封|句|消息|微信|投诉|文书|情况|给|成|得)|起草|生成|不要(?:再)?写|不再写|'
            r'(?:改成|(?:把)?语气(?:改成)?)(?:更)?(?:客气|强硬|委婉|正式|简洁|温和|礼貌|直接)(?:一?点|一些|些)?(?:的语气|的口吻)?$|'
            + edit + r'(?=[^；]{0,20}' + writing_object + r')|'
            + edit + r'(?:一下|一点|一点点|一些)?$|'
            r'(?:把|将)(?=[^；]{0,30}' + writing_object + r'[^；]{0,30}(?:' + edit + r'|写成|改成))|'
            r'(?:发给[^；]{1,30}的)?' + writing_object + r'[^；]{0,15}(?:写成|改成|改短|缩短))'
        )
        request = facts.get('request')
        if isinstance(request, str) and any(drafting.search(part.strip()) for part in re.split(r'[，,。；;\n]', request)):
            # Output style belongs to the current instruction, not the case
            # goal reused in facts, action steps or the next communication.
            facts.pop('request')
        current = '；'.join(part for part in asserted_text(message).split('；')
                           if not drafting.search(part.strip()) and not re.match(
                               r'\s*我不想听(?:一堆)?(?:大道理|套话|空话)|\s*(?:不要|别)(?:再)?(?:讲大道理|说套话)', part))
        from app.agent.fact_assertions import information_only_request, excluded_current_goals, communication_material_request, explicit_remedy_requests
        information_goal = None
        material_goal = communication_material_request(message)
        if material_goal and not information_only_request(message):
            # A model summary of a mixed request cannot define the whole case
            # goal. Only explicit user goals below may replace the old goal.
            facts.pop('request', None)
        if information_only_request(message) or material_goal:
            from app.agent.grounding import requests_communication_draft
            clauses = []
            for clause in re.split(r'[，,。；;！？!?\n]', message):
                if requests_communication_draft(clause):
                    material_request = communication_material_request(clause)
                    if material_request:
                        clauses.append(material_request)
                elif information_only_request(clause):
                    clauses.append(clause.strip())
            if clauses:
                # Keep explicit exclusions, but not the whole preceding case
                # history, amount and evidence inventory as the new goal.
                exclusions = [part for part in current.split('；') if excluded_current_goals(part) or re.match(
                    r'\s*(?:我|本人)?(?:现在|目前)?(?:不想|暂不|先不|不要|不再)(?:现在|目前)?(?:谈|提|要求|申请|主张)', part)]
                information_goal = '；'.join(dict.fromkeys([*exclusions, *clauses]))[:500]
        withdrew_request = any(re.match(
            r'\s*(?:但|现在|目前)?(?:我(?:们)?(?:现在|目前|这次)?)?'
            r'不(?:再)?(?:要求|请求|主张|希望|想要|想)', clause)
            for clause in current.split('；'))
        if withdrew_request or classify_turn_intent(current) == 'stated_goal':
            model_request = facts.get('request')
            first_goal = current.split('；')[0].strip()
            # Keep a precise supplied goal when the remaining clauses only add
            # facts; do not fold the fee and evidence inventory into the demand.
            if (isinstance(model_request, str) and model_request
                    and re.sub(r'^我(?:希望|要求|想要|想)', '', first_goal) == model_request
                    and all(re.match(r'\s*(?:有|没有|维修费|金额|费用|价款|付款凭证|合同)', clause)
                            for clause in current.split('；')[1:])):
                facts['request'] = model_request
            else:
                facts['request'] = current[:500]
        remedies = explicit_remedy_requests(message)
        if remedies:
            facts['request'] = '；'.join(dict.fromkeys(remedies))[:500]
        if information_goal:
            if material_goal and not information_only_request(message):
                # Writing scope is not a case-wide withdrawal of remedies or
                # a substitute for the user's concurrent legal questions.
                if remedies:
                    facts['request'] = '；'.join(dict.fromkeys(remedies))[:500]
            else:
                facts['request'] = '；'.join(dict.fromkeys([*remedies, information_goal]))[:500]
        if isinstance(facts.get('request'), str):
            facts['request'] = facts['request'].strip()[:500]
            if not facts['request']:
                facts.pop('request', None)
        return facts

    @staticmethod
    def _topic_turns(
        turns: Sequence[TurnRecord], topic_id: str, *, message: str = '',
    ) -> list[TurnRecord]:
        from app.agent.case_switch import explicit_same_case
        relevant = []
        matched_topic = False
        active_topic = topic_id
        bridge = explicit_same_case(message)
        for turn in reversed(turns):
            if turn.response.get('turn_kind') == 'new_case':
                continue
            coverage = turn.response.get("coverage")
            if isinstance(coverage, Mapping):
                if coverage.get("mode") == "emergency_guidance":
                    continue
                if coverage.get("topic_id") != active_topic:
                    if bridge:
                        active_topic = coverage.get('topic_id')
                    elif not matched_topic:
                        return []
                    else:
                        break
                matched_topic = True
            relevant.append(turn)
            bridge = explicit_same_case(getattr(turn, 'user_message', ''))
        return list(reversed(relevant))

    def _guidance_context_facts(
        self, turns: Sequence[TurnRecord], topic_id: str, *, message: str = '',
    ) -> dict[str, Any]:
        relevant = self._topic_turns(turns, topic_id, message=message)
        facts = self._guidance_facts(relevant[-1].facts if relevant else {},
            message=relevant[-1].user_message if relevant else '')
        # Old confirmed facts remain supported without being repeated. Current
        # explicit corrections must still invalidate their completion claims.
        source = '；'.join([*(value for value in facts.values() if isinstance(value, str)),
                           *(turn.user_message for turn in relevant), message])
        return {name: value for name, value in facts.items()
                if not isinstance(value, str) or not unsupported_completed_action(value, source)}

    @staticmethod
    def _guidance_user_context(
        turns: Sequence[TurnRecord], topic_id: str, message: str,
    ) -> tuple[str, str]:
        current = bind_disposal_short_answer(message,
            previous_response=turns[-1].response if turns else {}, topic_id=topic_id)
        context = [bind_disposal_short_answer(turns[index].user_message,
            previous_response=turns[index - 1].response if index else {}, topic_id=topic_id)
            for index in range(max(0, len(turns) - 4), len(turns))]
        return current, '\n'.join(context)

    @staticmethod
    def _conversation_context(
        *,
        turns: Sequence[TurnRecord],
        previous_topic: Mapping[str, Any] | None,
        message: str,
        existing_facts: Mapping[str, Any],
    ) -> dict[str, object]:
        recent_conversation = []
        previous_topic_id = (
            previous_topic.get("topic_id")
            if previous_topic is not None
            else None
        )
        # 只带入当前案件的对话：遇到主题不同的轮次或新案件起点就停止，
        # 避免把上一件事（如寄养纠纷）的事实串进当前答复。
        from app.agent.case_switch import explicit_same_case
        bridge = explicit_same_case(message)
        active_topic = previous_topic_id
        case_turns: list[TurnRecord] = []
        for turn in reversed(turns[-_RECENT_CONVERSATION_TURNS:]):
            if turn.response.get('turn_kind') == 'new_case':
                continue
            coverage = turn.response.get("coverage") or {}
            topic_id = coverage.get("topic_id") if isinstance(coverage, Mapping) else None
            if (
                isinstance(active_topic, str)
                and isinstance(topic_id, str)
                and topic_id != active_topic
            ):
                if not bridge:
                    break
                active_topic = topic_id
            case_turns.insert(0, turn)
            bridge = explicit_same_case(turn.user_message)
        for turn in case_turns:
            visible = project_response(turn.response)
            assistant_units = visible.core_units[:8]
            assistant_reply = "；".join(assistant_units)
            recent_conversation.append(
                {
                    "user_message": turn.user_message[
                        :_RECENT_USER_MESSAGE_CHARS
                    ],
                    "assistant_reply": assistant_reply[
                        :_RECENT_ASSISTANT_REPLY_CHARS
                    ],
                }
            )
        previous_topic_label = (
            previous_topic.get("topic_label")
            if previous_topic is not None
            else None
        )
        return {
            "previous_topic_id": (
                previous_topic_id
                if isinstance(previous_topic_id, str)
                else None
            ),
            "previous_topic_label": (
                previous_topic_label
                if isinstance(previous_topic_label, str)
                else None
            ),
            "confirmed_facts": dict(existing_facts),
            "is_followup": bool(turns),
            "is_direct_question": is_direct_question(message),
            "recent_conversation": recent_conversation,
        }

    def _saved_case_drafts(self, message: str, turns: Sequence[TurnRecord]) -> list[SavedCaseDraft]:
        if not turns or not re.search(r'工作台|已保存|保存的|存好的', message):
            return []
        read = getattr(self.store, 'get_case_workbench', None)
        if read is None:
            return []
        latest = turns[-1]
        try:
            state = read(latest.session_id, owner_id=latest.owner_id)
        except SessionNotFoundError:
            # Anonymous/transient sessions have no persistent workbench.
            return []
        source_ids = {turn.id for turn in turns
                      if turn.session_id == latest.session_id and turn.owner_id == latest.owner_id}
        versions = [item for item in state['versions'] if item['source_turn_id'] in source_ids]
        named = [item for item in versions if item['title'] in message or item['id'] in message]
        if named:
            longest_title = max(len(item['title']) for item in named)
            versions = [item for item in named if len(item['title']) == longest_title]
        return [SavedCaseDraft(version_id=item['id'], source_turn_id=item['source_turn_id'],
                              title=item['title'], body=item['body'][:1500],
                              output_format=(item.get('metadata') or {}).get('output_format'),
                              notice=(item.get('metadata') or {}).get('notice', ''),
                              missing_fields=(item.get('metadata') or {}).get('missing_fields', []),
                              truncated=len(item['body']) > 1500)
                for item in reversed(versions[-3:])]

    def _build_grounding_packet(
        self,
        *,
        message: str,
        coverage: CoverageResult,
        facts: Mapping[str, Any],
        turns: Sequence[TurnRecord],
        actions: Sequence[str],
        evidence: Sequence[str],
        limitations: Sequence[str],
        statutes: Sequence[StatuteRecord] = (),
        basis_scope: Literal["case_specific", "general"] = "general",
        direct_answer: str | None = None,
        next_question: str | None = None,
        formal_findings: Sequence[str] = (),
        turn_intent: str | None = None,
        letter: CommunicationGuide | None = None,
    ) -> GroundingPacket:
        if coverage.mode != "emergency_guidance":
            turns = self._topic_turns(turns, coverage.topic_id, message=message)
        saved_drafts = (self._saved_case_drafts(message, turns)
                        if coverage.mode != 'emergency_guidance' else [])
        if self.settings.law_library_db_path is not None and coverage.topic_id == 'unknown':
            from app.retrieval.consultation import needs_previous_context
            bound_message = bind_disposal_short_answer(message,
                previous_response=turns[-1].response if turns else {}, topic_id=coverage.topic_id)
            if bound_message == message and not needs_previous_context(message):
                turns = ()
        intent = turn_intent or classify_turn_intent(message)
        message, interpreted_context = self._guidance_user_context(turns, coverage.topic_id, message)
        recent_messages = [item.strip() for item in interpreted_context.split('\n') if item.strip()]
        if not recent_messages or recent_messages[-1] != message:
            recent_messages.append(message)
        case_summary = "；".join(recent_messages)[-2400:]

        current_goal: str | None = None
        current_request = self._guidance_facts({}, message=message).get('request')
        if current_request:
            current_goal = current_request
        elif intent == "stated_goal":
            current_goal = message[:500]
        elif isinstance(facts.get('request'), str) and facts['request'].strip():
            current_goal = facts['request'].strip()[:500]
        else:
            for turn in reversed(turns):
                if classify_turn_intent(turn.user_message) == "stated_goal":
                    current_goal = turn.user_message[:500]
                    break

        if has_delivery_context(coverage.topic_id, case_summary):
            resolution = delivery_resolution(case_summary)
            current_goal = ('当前诉求：退款' if resolution == 'refund' else
                            '当前诉求：补发正确商品' if resolution == 'replacement' else None)

        completed_actions = [
            turn.user_message[:500]
            for turn in turns[-8:]
            if classify_turn_intent(turn.user_message) == "completed_action"
        ]
        if intent == "completed_action":
            completed_actions.append(message[:500])
        completed_actions = list(dict.fromkeys(completed_actions))[-8:]
        completion_source = '；'.join([*completed_actions, case_summary, message])
        completed_actions = [action for action in completed_actions
                             if not unsupported_completed_action(action, completion_source)]

        approved_actions, evidence_targets = self._grounding_content(
            coverage.topic_id,
            case_summary,
            actions,
            evidence,
        )
        previous_units: list[str] = list(questions_asked(turns))
        # Completion retires only an action for the same object and operation.
        original_actions = list(approved_actions)
        if coverage.mode != 'emergency_guidance':
            current = asserted_text(message)
            transitions = (
                (r'(?:刚|已经|已|终于)?找到了', r'查找|寻找|找回|继续找'),
                (r'(?:已经|已)到账(?:了)?', r'欠付|未付|拖欠|催付|催款|追讨'),
                (r'(?:已经|已)退(?:还|回)?了', r'退还|退款|退回|催款'),
                (r'(?:已经|已)归还(?:了)?', r'要求.{0,4}(?:归还|返还)|催还'),
            )
            for completed, obsolete in transitions:
                for match in re.finditer(r'(?:^|[。；;，,\n])\s*([\u4e00-\u9fffA-Za-z]{2,12}?)' + completed, current):
                    item = re.sub(r'^(?:现在|目前|我的|那个)', '', match[1])
                    incomplete = re.match(r'[；，,]\s*(?:但|不过|只是|其实)[^；。]{0,12}(?:没全|未付清|还欠|差额|剩余)', current[match.end():])
                    if item and not incomplete and not re.search(r'没有|没|未|不是|并非|部分|剩余|尚欠|还欠', item):
                        approved_actions = [action for action in approved_actions
                            if not (item in action and re.search(obsolete, action))]
            if re.search(r'不(?:要求|用|再)(?:申请|继续|要求)?(?:退钱|退款|催款)', current):
                approved_actions = [action for action in approved_actions
                    if not re.search(r'退还|退款|退回|催款', action)]
            approved_actions = [action for action in approved_actions if not contradicts_current_goal(action, message)]
            for clause in current.split('；'):
                if (re.match(r'\s*(?:我(?:希望|要求|想要)|(?:请|希望|要求)(?:对方|商家|店家|机构|公司)?)(?:先)?(?:提供|说明|核对|保留|确认|告知|出具)', clause)
                        and not contradicts_current_goal(clause, message)):
                    approved_actions = list(dict.fromkeys([clause.strip(), *approved_actions]))[:8]
        if coverage.mode != 'emergency_guidance' and approved_actions != original_actions:
            if not approved_actions:
                approved_actions = [f'围绕本轮情况“{message[:400]}”通过原先的联系方式提出当前诉求，请对方说明办理安排和所提条件的依据，并保留完整回复。']
            evidence_targets = list(dict.fromkeys([
                '保留本轮新增争议、处理进展及对方所提条件的完整原始沟通记录；有相关材料时保存原件。',
                *evidence_targets,
            ]))[:8]
        for turn in turns[-4:]:
            previous_units.extend(
                project_response(turn.response).core_units[:4]
            )
        previous_units = list(dict.fromkeys(previous_units))[-12:]

        grounding_statutes = [
            GroundingStatute.from_statute(
                statute,
                basis_scope=basis_scope,
            )
            for statute in statutes
        ]
        from app.agent.grounding import PROCEDURE_BASIS_REFS
        from app.agent.fact_assertions import information_only_request
        if (coverage.mode != 'emergency_guidance' and not information_only_request(message)
                and re.search(r'举证|谁.{0,8}证明|自证|证明自己|(?:哪些|什么).{0,8}证据|证据.{0,8}(?:哪些|什么)|(?:证据|记录|材料).{0,12}(?:拒不|拒绝|不肯|不提供)|(?:拒不|拒绝|不肯).{0,12}(?:证据|记录|材料)', message)):
            refs = list(PROCEDURE_BASIS_REFS[:2])
            if re.search(r'(?:拒不|拒绝|不肯|不提供|不给).{0,16}(?:证据|记录|材料)|(?:证据|记录|材料).{0,20}(?:拒不|拒绝|不肯|不提供|不给)', message):
                refs.append(PROCEDURE_BASIS_REFS[2])
            existing = {item.statute_id for item in grounding_statutes}
            for item in self._retrieve_statutes_by_refs([ref for ref in refs if ref not in existing]):
                if len(grounding_statutes) >= MAX_GROUNDING_STATUTES:
                    limitations = [*limitations, '本轮法条数量限制未能纳入全部举证程序依据，相关判断仍需补充核对。']
                    break
                grounding_statutes.append(GroundingStatute.from_statute(item, basis_scope='general'))
        # 正文三字段来自已构建好的模板 guide：收件人和沟通目标作为改写红线，
        if self.settings.law_library_db_path is not None and coverage.mode != 'emergency_guidance':
            from app.retrieval.consultation import retrieve_expanded_statutes, needs_previous_context, LAW_MENTION, ARTICLE, VOCABULARY, focused_query
            search_query = message
            if needs_previous_context(message) and turns:
                search_query = turns[-1].user_message + '；' + message
            explicit_basis = LAW_MENTION.search(search_query) or ARTICLE.search(search_query)
            if statutes and not explicit_basis:
                covered_laws = {item.law_short for item in statutes}
                focused = focused_query(search_query)
                supplemental_laws = list(dict.fromkeys(law for triggers, laws, _ in VOCABULARY
                    if any(term in focused for term in triggers) for law in laws
                    if law not in covered_laws and law not in {'民法典', '消费者权益保护法'}))
                candidates = (retrieve_expanded_statutes(self.settings.law_library_database_path,
                              search_query + ' ' + ' '.join(supplemental_laws)) if supplemental_laws else [])
            else:
                candidates = retrieve_expanded_statutes(self.settings.law_library_database_path, search_query)
            if not candidates and explicit_basis:
                limitations = [*limitations, '扩充法规库未检索到所问的明确法律或条号，不能用其他法律的相同条号代替。']
            existing = {item.statute_id: item for item in grounding_statutes}
            for item in candidates:
                if item.ref in existing:
                    if ''.join(existing[item.ref].verified_text.split()) != ''.join(item.content.split()):
                        raise DataIntegrityError('consultation_library_conflict', '核心库与扩充库存在正文冲突，暂不可混用')
                    continue
                if len(grounding_statutes) >= MAX_GROUNDING_STATUTES:
                    break
                grounding_statutes.append(GroundingStatute.from_statute(item, basis_scope='general'))
        # message 作为草稿。模型只能在草稿基础上重写，不能凭空生成正文，
        # 因此 letter 缺失时三者一并为 None，_merged_letter 会拒绝任何正文。
        letter_recipient = letter.recipient.strip()[:200] if letter is not None and letter.recipient.strip() else None
        letter_objective = letter.objective.strip()[:500] if letter is not None and letter.objective.strip() else None
        letter_draft = letter.message.strip()[:1500] if letter is not None and letter.message.strip() else None
        if letter is None and requests_communication_draft(message, case_summary):
            # A formal follow-up can request a message without a new plan.
            letter_recipient = '与你就当前事项联系的争议对方'
            letter_objective = '回应用户本轮明确提出的沟通请求'
            letter_draft = '请就当前事项说明具体办理安排及所提条件的依据。'
        bounded_summary = (case_summary or message).strip()[:2400]
        bounded_goal = current_goal.strip()[:500] if isinstance(current_goal, str) and current_goal.strip() else None
        bounded_next_question = next_question.strip()[:500] if isinstance(next_question, str) and next_question.strip() else None
        bounded_direct_answer = direct_answer.strip()[:1200] if isinstance(direct_answer, str) and direct_answer.strip() else None
        return GroundingPacket(
            current_message=message[:4000],
            review_outputs=self._review_guide_outputs(letter) if letter is not None else [],
            turn_intent=intent,  # type: ignore[arg-type]
            case_summary=bounded_summary,
            confirmed_facts=dict(facts),
            saved_drafts=saved_drafts,
            current_goal=bounded_goal,
            completed_actions=completed_actions,
            coverage_mode=coverage.mode,
            topic_id=coverage.topic_id,
            topic_label=coverage.topic_label,
            formal_findings=list(dict.fromkeys(formal_findings))[:8],
            allowed_actions=approved_actions,
            evidence_targets=evidence_targets,
            verified_statutes=grounding_statutes,
            limitations=list(dict.fromkeys(limitations))[:12],
            previously_answered=previous_units,
            one_allowed_next_question=bounded_next_question,
            direct_answer_draft=bounded_direct_answer,
            letter_recipient=letter_recipient,
            letter_objective=letter_objective,
            letter_draft=letter_draft,
        )

    @staticmethod
    def _review_guide_outputs(guide: CommunicationGuide) -> list[str]:
        return [f'收件人：{guide.recipient}', f'沟通目的：{guide.objective}',
                f'发送时机：{guide.when_to_send}',
                *[f'发送渠道：{text}' for text in guide.channels],
                *[f'发送后动作：{text}' for text in guide.after_sending],
                *[f'后续处理：{text}' for text in guide.escalation]]

    @staticmethod
    def _grounding_content(
        topic_id: str,
        case_summary: str,
        actions: Sequence[str],
        evidence: Sequence[str],
    ) -> tuple[list[str], list[str]]:
        if has_delivery_context(topic_id, case_summary):
            resolution = delivery_resolution(case_summary)
            request = ('补发要求' if resolution == 'replacement' else
                       '退款要求' if resolution == 'refund' else '当前处理诉求')
            detail = ('应补发商品' if resolution == 'replacement' else
                      '退款诉求及退回商品的安排' if resolution == 'refund' else
                      '希望如何处理及需要核对的事项')
            return (
                [
                    (
                        f"通过平台聊天向商家发送{request}，写明订单号、商品交付情况、"
                        f"{detail}和答复期限，并保存发送及已读记录。"
                    ),
                    (
                        "商家逾期不回复时，通过订单售后或平台客服提交投诉，"
                        "附上订单、错发照片、面单和此前催告记录。"
                    ),
                    (
                        "平台仍不处理时，保存工单和处理结果，再向消费投诉渠道反映。"
                    ),
                ],
                [
                    "保存订单详情、实际收到商品、快递面单和外包装的照片。",
                    f"保存向商家提出{request}、答复期限、已读状态和全部回复记录。",
                    "保留平台售后申请、工单编号、上传材料和平台处理结果。",
                ],
            )
        normalized_actions = list(
            dict.fromkeys(item.strip() for item in actions if item.strip())
        )[:8]
        normalized_evidence = list(
            dict.fromkeys(item.strip() for item in evidence if item.strip())
        )[:8]
        if not normalized_actions:
            normalized_actions = [
                "通过可留痕渠道向对方说明事实、当前诉求和希望回复的时间。"
            ]
        if not normalized_evidence:
            normalized_evidence = [
                "保存原始记录、时间线、对方身份信息和每次沟通的完整内容。"
            ]
        return normalized_actions, normalized_evidence

    @staticmethod
    def _grounded_text(draft: GroundedAnswerDraft) -> str:
        if not draft.used_statute_ids:
            return draft.direct_reply.strip()[:1200]
        existing = {part.strip() for part in draft.direct_reply.split('\n\n')}
        parts = [draft.direct_reply, *(part for part in draft.legal_explanation if part.strip() not in existing)]
        return "\n\n".join(part for part in parts if part).strip()[:1200]

    @staticmethod
    def _grounded_letter(
        template: CommunicationGuide,
        draft: GroundedAnswerDraft,
        *, current_message: str = '',
    ) -> CommunicationGuide:
        """替换成文正文，并提示发送前必须补齐的内容。

        draft.letter_body 已经过 merge_grounded_answer 的正文校验（禁止代
        对方许诺义务、禁止替用户放弃权利、收件人不得被改写），到这里补充
        发送前检查。模型未给正文或校验后为空时保留模板，保证正文永远
        可用，不会因为模型缺字段而变空。
        """
        letter = (draft.letter_body or template.message).strip()
        if any(contradicts_current_goal(text, current_message) for text in (
                letter, template.objective, *template.after_sending, *template.escalation)):
            raise ProviderOutputError('沟通稿或建议与当前明确诉求冲突，需重新成稿')
        required = list(template.required_before_send)
        checks = []
        if re.search(r'【(?:请填写|待填写|待补充)[^】]*】|(?<![A-Za-z])[Xx×]{2,}|某某|_{2,}|\[[^\]\n]{1,40}\]', letter):
            checks.append('补齐正文中的待填写内容后再发送。')
        if re.search(r'(?:截图|合同|收据|凭证|材料|附件)(?:均|都)?已(?:附|上传)|已(?:随信)?附上', letter):
            checks.append('核对正文提及的附件确已添加；如未添加，请删除或改写“已附”等表述。')
        for check in checks:
            if not any(check in item for item in required):
                if len(required) < 8:
                    required.append(check)
                else:
                    required[-1] += '；' + check
        return template.model_copy(update={"message": letter, "required_before_send": list(dict.fromkeys(required))})

    @staticmethod
    def _grounded_followup_text(draft: GroundedAnswerDraft) -> str:
        # 追问轮只回应本轮内容和下一个问题；证据清单已在建议动作和方案中给出，
        # 不再每轮重复附加。
        parts = [draft.direct_reply.strip()]
        if draft.letter_body and draft.letter_body not in draft.direct_reply:
            parts.append('可发送文字：\n' + draft.letter_body)
        if draft.next_question:
            parts.append(draft.next_question)
        return "\n\n".join(part for part in parts if part).strip()[:1200]

    @staticmethod
    def _grounded_citations(
        packet: GroundingPacket,
        draft: GroundedAnswerDraft,
    ) -> tuple[LegalCitation, ...]:
        by_id = {
            statute.statute_id: statute
            for statute in packet.verified_statutes
        }
        citations: list[LegalCitation] = []
        for statute_id in draft.used_statute_ids:
            statute = by_id.get(statute_id)
            if statute is None or statute.effective_date is None:
                raise ProviderOutputError("成文引用无法映射到已核验法条")
            citations.append(
                LegalCitation(
                    ref=statute.statute_id,
                    law_name=statute.law_name,
                    article_no=statute.article_no,
                    content=statute.verified_text,
                    effective_date=statute.effective_date,
                    source_url=statute.official_url,
                    basis_scope=statute.basis_scope,
                    applicability_notice=statute.applicability_notice,
                )
            )
        return tuple(citations)

    async def _unverified_progress_result(
        self,
        *,
        run: _RunState,
        session: SessionRecord,
        turn_id: str,
        audit_id: str,
        coverage: CoverageResult,
        provider: LLMProvider,
        turns: Sequence[TurnRecord],
        message: str,
        client_identifier: str,
        usage_controls: ProviderUsageControls | None,
        extraction: ExtractionResult,
    ) -> PipelineResult:
        turns = self._topic_turns(turns, coverage.topic_id, message=message)
        facts = {
            **self._guidance_context_facts(turns, coverage.topic_id, message=message),
            **self._guidance_facts(extraction.facts, message=message),
        }
        current_stage = derive_unverified_stage(
            turns,
            topic_id=coverage.topic_id,
        )
        if current_stage >= 7 and extraction.turn_intent == "continue_case":
            raise CaseNoProgressError()
        stage = requested_unverified_stage(
            message,
            current_stage,
            turn_intent=extraction.turn_intent,
        )
        guidance_message, guidance_context = self._guidance_user_context(turns, coverage.topic_id, message)
        base_guidance = self.guidance_builder.build(
            coverage,
            facts=facts,
            message=guidance_message,
            case_context=guidance_context,
        )
        if extraction.turn_intent == "completed_action":
            progress = self.guidance_builder.build_unverified_stage(
                coverage,
                stage=stage,
                message=message,
            )
            actions = [progress.action]
            next_question = progress.next_question
            direct_answer = progress.text
        else:
            actions = base_guidance.actions
            next_question = base_guidance.next_question
            direct_answer = extraction.bounded_answer

        run.finish()
        run.begin("retrieval")
        try:
            statutes = self._retrieve_general_statutes(
                topic_id=coverage.topic_id,
                message=message,
                turns=turns,
            )
            run.finish(citations=tuple(item.ref for item in statutes))
        except DataIntegrityError as exc:
            statutes = []
            run.finish(status="degraded", error_category=exc.code)
        packet = self._build_grounding_packet(
            message=message,
            coverage=coverage,
            facts=facts,
            turns=turns,
            actions=actions,
            evidence=base_guidance.evidence_now,
            limitations=base_guidance.limitations,
            statutes=statutes,
            basis_scope="general",
            direct_answer=direct_answer,
            next_question=next_question,
            turn_intent=extraction.turn_intent,
            letter=base_guidance.communication_guide,
        )
        draft, usage, request_id = await self._compose_grounded_answer(
            run=run,
            packet=packet,
            is_followup=True,
            provider=provider,
            usage_controls=usage_controls,
            client_identifier=client_identifier,
            base_usage=extraction.usage,
            base_request_id=extraction.request_id,
        )
        citations = self._grounded_citations(packet, draft)
        return PipelineResult(
            session_id=session.id,
            turn_id=turn_id,
            audit_id=audit_id,
            followup_round=session.followup_round,
            can_ask_more=draft.next_question is not None,
            status="need_more_facts",
            turn_kind="unverified_guidance",
            questions=(),
            limitations=tuple(base_guidance.limitations),
            provider_name=provider.name,
            provider_model=provider.model,
            provider_request_id=request_id,
            usage=usage,
            scenario_id=None,
            coverage=coverage,
            guidance=base_guidance.model_copy(update={
                'direct_answer': self._grounded_text(draft),
                'actions': draft.actions,
                'evidence_now': draft.evidence,
                'next_question': draft.next_question,
                'communication_guide': self._grounded_letter(base_guidance.communication_guide, draft, current_message=message),
            }),
            reply_citations=citations,
        )

    def _emergency_result(
        self,
        *,
        session: SessionRecord,
        turn_id: str,
        audit_id: str,
        coverage: CoverageResult,
        facts: dict[str, Any],
        provider: LLMProvider,
        turns: Sequence[TurnRecord],
        message: str = "",
        extraction: ExtractionResult | None = None,
    ) -> PipelineResult:
        previous_risk = next(
            (
                response_coverage
                for turn in reversed(turns)
                if isinstance(
                    (
                        response_coverage := turn.response.get(
                            "coverage"
                        )
                    ),
                    Mapping,
                )
                and response_coverage.get("mode")
                == "emergency_guidance"
                and set(response_coverage.get("risk_flags", ())).intersection(
                    coverage.risk_flags
                )
            ),
            None,
        )
        if previous_risk is None:
            return self._guidance_result(
                session=session,
                turn_id=turn_id,
                audit_id=audit_id,
                coverage=coverage,
                facts=facts,
                provider=provider,
                message=message,
                extraction=extraction,
            )

        primary_flag = coverage.risk_flags[0]
        question = next_emergency_question(primary_flag, turns)
        if question is None:
            raise CaseNoProgressError(
                "当前紧急指导已经给出；请告知是否已到安全地点、"
                "获得救助、完成止损或风险已经解除"
            )
        return PipelineResult(
            session_id=session.id,
            turn_id=turn_id,
            audit_id=audit_id,
            followup_round=session.followup_round,
            can_ask_more=True,
            status="escalate",
            turn_kind="followup_answer",
            questions=(),
            limitations=(),
            provider_name=(
                extraction.provider
                if extraction is not None
                else provider.name
            ),
            provider_model=(
                extraction.model
                if extraction is not None
                else provider.model
            ),
            provider_request_id=(
                extraction.request_id
                if extraction is not None
                else None
            ),
            usage=(
                extraction.usage
                if extraction is not None
                else UsageInfo()
            ),
            scenario_id=None,
            coverage=None,
            guidance=None,
            reply=PipelineReply(
                text=question,
                suggested_actions=(
                    self.guidance_builder.emergency_anchor(coverage),
                ),
            ),
        )

    @staticmethod
    def _has_emergency_interlude(
        turns: Sequence[TurnRecord],
    ) -> bool:
        return any(
            isinstance((coverage := turn.response.get("coverage")), Mapping)
            and coverage.get("mode") == "emergency_guidance"
            for turn in turns
        )

    @staticmethod
    def _is_unverified_status_update(message: str) -> bool:
        return has_unverified_stage_signal(message)

    async def _resume_after_emergency(
        self,
        *,
        run: _RunState,
        turns: list[TurnRecord],
        message: str,
        active_jurisdiction: str | None,
        provider: LLMProvider,
        client_identifier: str,
        usage_controls: ProviderUsageControls | None,
        turn_id: str,
        audit_id: str,
        evidence: tuple[AttachmentEvidenceContext, ...],
        extraction_context: dict[str, object],
    ) -> PipelineResult | None:
        if run.session is None:
            raise RuntimeError("恢复紧急插曲前缺少会话")
        if (
            run.playbook is not None
            and has_historical_plan(turns)
            and not needs_fact_review_reanalysis(turns)
        ):
            run.begin("retrieval")
            statutes = self._retrieve_statutes(run.playbook)
            run.finish(
                citations=tuple(statute.ref for statute in statutes)
            )
            context = build_case_continuation_context(
                playbook=run.playbook,
                registry=self.registry,
                existing_facts=run.session.facts,
                statutes=statutes,
                turns=turns,
            )
            run.begin("case_continuation")
            continuation = await self._call_continuation(
                run=run,
                message=message,
                context=context,
                evidence=evidence,
                client_identifier=client_identifier,
                provider=provider,
                usage_controls=usage_controls,
            )
            run.finish()
            run.begin("followup")
            result = self._next_formal_action_result(
                run=run,
                turns=turns,
                context=context,
                coverage=self._formal_coverage(run.playbook),
                provider=provider,
                turn_id=turn_id,
                audit_id=audit_id,
                usage=continuation.usage,
                provider_request_id=continuation.request_id,
            )
            run.finish()
            return self._persist_success(
                run,
                result,
                message=message,
                facts=run.session.facts,
                rule_matches=[],
                jurisdiction=active_jurisdiction,
            )

        historical_unverified = latest_coverage(
            turns,
            mode="unverified_guidance",
        )
        if historical_unverified is None:
            return None
        coverage = CoverageResult.model_validate(
            historical_unverified
        )
        run.begin("extraction")
        extraction = await self._call_extraction(
            run=run,
            message=message,
            context=extraction_context,
            evidence=evidence,
            client_identifier=client_identifier,
            provider=provider,
            usage_controls=usage_controls,
        )
        run.finish()
        run.begin("followup")
        result = await self._unverified_progress_result(
            run=run,
            session=run.session,
            turn_id=turn_id,
            audit_id=audit_id,
            coverage=coverage,
            provider=provider,
            turns=turns,
            message=message,
            client_identifier=client_identifier,
            usage_controls=usage_controls,
            extraction=extraction,
        )
        return self._persist_success(
            run,
            result,
            message=message,
            facts=run.session.facts,
            rule_matches=[],
            jurisdiction=active_jurisdiction,
            preserve_session_state=True,
        )

    def _guidance_result(
        self,
        *,
        session: SessionRecord,
        turn_id: str,
        audit_id: str,
        coverage: CoverageResult,
        facts: dict[str, Any],
        provider: LLMProvider,
        message: str = "",
        extraction: ExtractionResult | None = None,
    ) -> PipelineResult:
        guidance = self.guidance_builder.build(
            coverage,
            facts=facts,
            message=message,
        )
        if (
            extraction is not None
            and extraction.explicit_question is not None
            and extraction.bounded_answer is not None
        ):
            guidance = guidance.model_copy(
                update={"direct_answer": extraction.bounded_answer}
            )
        emergency = coverage.mode == "emergency_guidance"
        return PipelineResult(
            session_id=session.id,
            turn_id=turn_id,
            audit_id=audit_id,
            followup_round=session.followup_round,
            can_ask_more=guidance.next_question is not None,
            status="escalate" if emergency else "need_more_facts",
            turn_kind=(
                "emergency_guidance"
                if emergency
                else "unverified_guidance"
            ),
            questions=(),
            limitations=tuple(guidance.limitations),
            provider_name=(
                extraction.provider
                if extraction is not None
                else provider.name
            ),
            provider_model=(
                extraction.model
                if extraction is not None
                else provider.model
            ),
            provider_request_id=(
                extraction.request_id
                if extraction is not None
                else None
            ),
            usage=(
                extraction.usage
                if extraction is not None
                else UsageInfo()
            ),
            scenario_id=None,
            coverage=coverage,
            guidance=guidance,
        )

    async def _grounded_guidance_result(
        self,
        *,
        run: _RunState,
        session: SessionRecord,
        turn_id: str,
        audit_id: str,
        coverage: CoverageResult,
        facts: dict[str, Any],
        provider: LLMProvider,
        turns: Sequence[TurnRecord],
        message: str,
        client_identifier: str,
        usage_controls: ProviderUsageControls | None,
        extraction: ExtractionResult,
    ) -> PipelineResult:
        turns = self._topic_turns(turns, coverage.topic_id, message=message)
        guidance_message, guidance_context = self._guidance_user_context(turns, coverage.topic_id, message)
        guidance = self.guidance_builder.build(
            coverage,
            facts=facts,
            message=guidance_message,
            case_context=guidance_context,
        )
        run.finish()
        run.begin("retrieval")
        try:
            statutes = self._retrieve_general_statutes(
                topic_id=coverage.topic_id,
                message=message,
                turns=turns,
            )
            run.finish(citations=tuple(item.ref for item in statutes))
        except DataIntegrityError as exc:
            statutes = []
            run.finish(status="degraded", error_category=exc.code)

        packet = self._build_grounding_packet(
            message=message,
            coverage=coverage,
            facts=facts,
            turns=turns,
            actions=guidance.actions,
            evidence=guidance.evidence_now,
            limitations=guidance.limitations,
            statutes=statutes,
            basis_scope="general",
            direct_answer=extraction.bounded_answer,
            next_question=guidance.next_question,
            turn_intent=extraction.turn_intent,
            letter=guidance.communication_guide,
        )
        draft, usage, request_id = await self._compose_grounded_answer(
            run=run,
            packet=packet,
            is_followup=bool(turns),
            provider=provider,
            usage_controls=usage_controls,
            client_identifier=client_identifier,
            base_usage=extraction.usage,
            base_request_id=extraction.request_id,
        )
        citations = self._grounded_citations(packet, draft)
        guidance = guidance.model_copy(
            update={
                "direct_answer": self._grounded_text(draft),
                "actions": draft.actions,
                "evidence_now": draft.evidence,
                "limitations": draft.limitations,
                "next_question": draft.next_question,
                "communication_guide": self._grounded_letter(
                    guidance.communication_guide,
                    draft,
                    current_message=message,
                ),
            }
        )
        return PipelineResult(
            session_id=session.id,
            turn_id=turn_id,
            audit_id=audit_id,
            followup_round=session.followup_round,
            can_ask_more=guidance.next_question is not None,
            status="need_more_facts",
            turn_kind="unverified_guidance",
            questions=(),
            limitations=tuple(guidance.limitations),
            provider_name=provider.name,
            provider_model=provider.model,
            provider_request_id=request_id,
            usage=usage,
            scenario_id=None,
            coverage=coverage,
            guidance=guidance,
            reply_citations=citations,
        )

    def _validate_message(self, message: str) -> str:
        normalized = str(message).strip()
        if not normalized:
            raise RequestInputError("message 不能为空")
        if len(normalized) > self.settings.max_message_length:
            raise RequestInputError(
                f"message 长度不能超过 {self.settings.max_message_length}"
            )
        return normalized

    def _verify_provider_identity(
        self,
        result: ExtractionResult | CaseContinuationResult | GroundedAnswerComposition,
        provider: LLMProvider,
    ) -> None:
        # FailoverProvider validates against the exact provider that returned this result.
        if not isinstance(provider, FailoverProvider) and (
            result.provider != provider.name
            or result.model != provider.model
        ):
            raise ProviderOutputError("模型身份元数据无效")

    def _resolve_playbook(
        self,
        extraction: ExtractionResult,
        *,
        current: Playbook | None,
    ) -> Playbook | None:
        if current is not None:
            if extraction.scenario_id not in {
                current.id,
                "unsupported",
            }:
                raise ProviderOutputError("模型返回了会话之外的场景")
            return current

        if (
            extraction.scenario_id == "unsupported"
            or (
                extraction.confidence is not None
                and extraction.confidence
                < self.settings.classification_min_confidence
            )
        ):
            return None
        try:
            return self.registry.get(extraction.scenario_id)
        except LookupError as exc:
            raise ProviderOutputError("模型返回了未注册场景") from exc

    @staticmethod
    def _keep_reviewed_facts(
        turns: Sequence[TurnRecord],
        message: str,
        extraction: ExtractionResult,
    ) -> ExtractionResult:
        """用户在核对中确认或撤回的事实，不能被旧材料静默改回。

        只有用户本轮原话里明确说出新值时，才允许覆盖核对结果。
        """
        if not needs_fact_review_reanalysis(turns):
            return extraction
        reviewed: set[str] = set()
        for turn in reversed(turns):
            coverage = turn.response.get('coverage') or {}
            if (turn.response.get('turn_kind') == 'new_case'
                or (isinstance(coverage, Mapping) and coverage.get('topic_id')
                    and coverage['topic_id'] != extraction.candidate_topic_id)):
                break
            for item in turn.rule_matches:
                if item.get("kind") == "user_fact_review":
                    reviewed.update(item.get("values") or {})
                    reviewed.update(item.get("cleared_slots") or ())
        stale = {
            name for name, value in extraction.facts.items()
            if name in reviewed
            and not explicitly_asserted_fact(message, name, value)
        }
        if not stale:
            return extraction
        return extraction.model_copy(update={
            "facts": {
                name: value for name, value in extraction.facts.items()
                if name not in stale
            },
        })

    def _merge_facts(
        self,
        playbook: Playbook,
        existing: dict[str, Any],
        extraction: ExtractionResult,
        *, message: str = '',
    ) -> tuple[dict[str, Any], list[str]]:
        if not set(extraction.unknown_slots).issubset(
            playbook.required_slot_names
        ):
            raise ProviderOutputError("模型返回了未声明的未知槽位")
        try:
            new_facts = self.registry.validate_facts(
                playbook.id,
                extraction.facts,
                apply_defaults=False,
            ).facts
            compatible_existing = {
                name: value
                for name, value in existing.items()
                if name in playbook.slot_names
            }
            merged = {**clear_uncertain_conditions(compatible_existing, message), **new_facts}
            validated = self.registry.validate_facts(
                playbook.id,
                merged,
                apply_defaults=False,
            )
        except ValueError as exc:
            raise ProviderOutputError("模型返回的事实槽位无效") from exc
        return validated.facts, validated.missing_required

    async def _followup_result(
        self,
        *,
        run: _RunState,
        session: SessionRecord,
        turn_id: str,
        audit_id: str,
        extraction: ExtractionResult,
        scenario_id: str | None,
        facts: dict[str, Any],
        question_specs: Sequence[tuple[str, str]],
        turns: Sequence[TurnRecord],
        playbook_version: str | None = None,
        coverage: CoverageResult | None = None,
        message: str,
        playbook: Playbook,
        provider: LLMProvider,
        usage_controls: ProviderUsageControls | None,
        client_identifier: str,
        clarification: bool = False,
    ) -> PipelineResult:
        if clarification:
            followup_round = session.followup_round
            selected_questions = tuple(question for question, _ in question_specs)[:3]
            can_ask_more = True
            limitations: tuple[str, ...] = ()
        elif session.followup_round < 2:
            followup_round = session.followup_round + 1
            asked = set(questions_asked(turns))
            # 一次列出全部缺失项（最多 3 个），避免一问一答耗尽轮数。
            selected_questions = tuple(
                question
                for question, _slot_type in question_specs
                if normalize_visible_text(question) not in asked
            )[:3]
            if not selected_questions:
                selected_questions = tuple(
                    precise
                    for question, slot_type in question_specs
                    if (
                        precise := more_precise_question(
                            question,
                            slot_type=slot_type,
                        )
                    )
                    and normalize_visible_text(precise) not in asked
                )[:3]
            if not selected_questions:
                raise CaseNoProgressError()
            can_ask_more = followup_round < 2
            limitations: tuple[str, ...] = ()
        else:
            followup_round = 2
            selected_questions = ()
            can_ask_more = False
            limitation = "已达到两轮追问上限，现有事实不足以形成确定性判断。"
            if limitation_already_served(turns, limitation):
                raise CaseNoProgressError()
            limitations = (limitation,)
        effective_coverage = coverage or self._formal_coverage(playbook)
        packet = self._build_grounding_packet(
            message=message,
            coverage=effective_coverage,
            facts=facts,
            turns=turns,
            actions=playbook.actions,
            evidence=playbook.evidence_now,
            limitations=playbook.limitations,
            statutes=self._retrieve_statutes_by_refs([item.ref for item in playbook.legal_basis]) if (
                not clarification and re.search(r'合理|合法|法律|依据|违约金|责任', message)) else (),
            basis_scope='general',
            direct_answer=extraction.bounded_answer,
            next_question=(
                selected_questions[0] if len(selected_questions) == 1
                else "；".join(
                    f"{index}. {question}"
                    for index, question in enumerate(selected_questions, 1)
                )[:500] if selected_questions else None
            ),
            turn_intent=extraction.turn_intent,
        )
        if clarification:
            draft = build_local_answer(packet).model_copy(update={
                'direct_reply': '这条回答可能对应多个问题，请在下面写明它对应哪一项；目前没有据此填写金额。',
            })
            usage, request_id = extraction.usage, extraction.request_id
            if callable(getattr(run, "finish", None)):
                run.finish()
        else:
            if callable(getattr(run, "finish", None)):
                run.finish()
            draft, usage, request_id = await self._compose_grounded_answer(
                run=run,
                packet=packet,
                is_followup=bool(turns),
                provider=provider,
                usage_controls=usage_controls,
                client_identifier=client_identifier,
                base_usage=extraction.usage,
                base_request_id=extraction.request_id,
            )
        reply_draft = draft.model_copy(update={"next_question": None})
        limitations = tuple(dict.fromkeys([*limitations, *draft.limitations,
            '结论取决于现有陈述和待核实材料；内容尚未经法律专业人员复核，不能仅凭程序或模型核对视为正确。']))
        return PipelineResult(
            session_id=session.id,
            turn_id=turn_id,
            audit_id=audit_id,
            followup_round=followup_round,
            can_ask_more=can_ask_more,
            status="need_more_facts",
            turn_kind="fact_collection",
            questions=selected_questions,
            limitations=limitations,
            provider_name=extraction.provider,
            provider_model=extraction.model,
            provider_request_id=request_id,
            usage=usage,
            scenario_id=scenario_id,
            playbook_version=playbook_version,
            coverage=effective_coverage,
            reply=PipelineReply(
                text=self._grounded_followup_text(reply_draft),
                suggested_actions=tuple(draft.actions[:3]),
                citation_refs=tuple(item.ref for item in self._grounded_citations(packet, draft)),
            ),
            reply_citations=self._grounded_citations(packet, draft),
        )

    def _retrieve_statutes(
        self,
        playbook: Playbook,
    ) -> list[StatuteRecord]:
        return self._retrieve_statutes_by_refs(
            [basis.ref for basis in playbook.legal_basis]
        )

    def _retrieve_general_statutes(
        self,
        *,
        topic_id: str,
        message: str,
        turns: Sequence[TurnRecord] = (),
    ) -> list[StatuteRecord]:
        if self.settings.law_library_db_path is not None and topic_id == 'unknown':
            from app.retrieval.consultation import needs_previous_context
            if not needs_previous_context(message):
                turns = ()
        recent_messages = [
            turn.user_message.strip()
            for turn in turns[-4:]
            if turn.user_message.strip()
        ]
        if not recent_messages or recent_messages[-1] != message:
            recent_messages.append(message)
        basis_context = "；".join(recent_messages)[-4000:]
        if topic_id == 'unknown':
            from app.retrieval.consultation import focused_query
            from app.playbooks.evaluator import evaluate_condition
            # Topic confidence controls formal advice, not access to relevant
            # source text. No rule result or missing fact is adopted here.
            source_topic = self.topics.infer_from_text(focused_query(message))
            if source_topic is not None and source_topic.playbook_id is not None:
                book = self.registry.get(source_topic.playbook_id)
                refs = [item.ref for item in book.legal_basis]
                stated_dispute = _training_penalty_facts(basis_context, {}, book.id)
                if stated_dispute:
                    selected = next((rule for rule in book.rules if rule.when is not None
                        and evaluate_condition(rule.when, stated_dispute).matched),
                        next(rule for rule in book.rules if rule.default))
                    refs = book.legal_refs_for_rule(selected.id)
                return self._retrieve_statutes_by_refs(refs)
        refs = general_basis_refs(topic_id, basis_context)
        if refs:
            return self._retrieve_statutes_by_refs(refs)
        # 精选映射没有覆盖这个主题（topic_id 落到 unknown 时必然如此）。
        # 原先这里直接返回空，用户拿不到任何法条——甲醛这类问题就是这样
        # 一条依据都没有。改为按口语触发词推断主题，再取该主题下人工
        # 确认过的条文。
        #
        # 这里特意不让 BM25 直接挑条文：实测检索分数无法区分条文立场，
        # 甲醛案中对用户不利的第七百一十一条拿到 50.19 分，而正确的
        # 第七百一十三条只有 25.46，任何阈值都会连正确条文一起挡掉。
        # 推断主题只回答「这是哪类纠纷」，条文仍由精选映射决定。
        inferred = infer_topic(basis_context)
        if inferred is None or inferred == topic_id:
            return []
        fallback_refs = general_basis_refs(inferred, basis_context)
        if not fallback_refs:
            return []
        return self._retrieve_statutes_by_refs(fallback_refs)

    def _retrieve_statutes_by_refs(
        self,
        refs: Sequence[str],
    ) -> list[StatuteRecord]:
        from app.agent.grounding import statute_context_refs
        refs = list(dict.fromkeys([*refs, *(context for ref in refs for context in statute_context_refs(ref))]))
        try:
            connection = connect_database(
                self.settings.statute_database_path
            )
            try:
                metadata = get_metadata(connection)
                if metadata.get("placeholder_data") != "false":
                    raise DataIntegrityError(
                        "statute_database_unverified",
                        "本地法条库未通过核验门禁",
                    )
                if metadata.get("schema_version") != "1":
                    raise DataIntegrityError(
                        "statute_schema_mismatch",
                        "本地法条库版本不受支持",
                    )
                statutes: list[StatuteRecord] = []
                for ref in refs:
                    statute = get_statute_by_ref(connection, ref)
                    if statute is None:
                        raise DataIntegrityError(
                            "statute_reference_missing",
                            "方案所需法条引用缺失",
                        )
                    try:
                        effective = date.fromisoformat(statute.effective_date)
                        if effective > date.today():
                            raise ValueError('future effective date')
                    except (TypeError, ValueError):
                        raise DataIntegrityError('statute_effective_date_unverified',
                            '所需法条生效日期无效或尚未生效，暂不能作为当前依据') from None
                    statutes.append(statute)
            finally:
                connection.close()
        except DataIntegrityError:
            raise
        except (FileNotFoundError, LookupError, sqlite3.Error) as exc:
            raise DataIntegrityError(
                "statute_retrieval_failed",
                "已核验法条检索失败",
            ) from exc
        return statutes

    def _persist_success(
        self,
        run: _RunState,
        result: PipelineResult,
        *,
        message: str,
        facts: dict[str, Any],
        rule_matches: list[dict[str, Any]],
        jurisdiction: str | None,
        bind_attachments: bool = True,
        preserve_session_state: bool = False,
        consume_quota: bool = True,
        allow_duplicate: bool = False,
    ) -> PipelineResult:
        if run.session is None:
            raise RuntimeError("持久化前缺少会话")
        if run.composition_identity is not None:
            name, model = run.composition_identity
            result = replace(result, provider_name=name, provider_model=model)
        if run.provider_degraded:
            from app.agent.errors import PUBLIC_PROVIDER_ERROR_CODES
            consume_quota = False
            code = next((event.error_category for event in reversed(run.events)
                         if event.status == "degraded" and event.error_category in PUBLIC_PROVIDER_ERROR_CODES), None)
            result = replace(result, degraded=True, provider_error_code=code)
        result = replace(result, regeneration_available=bool(
            run.persist and result.degraded and run.regeneration_snapshot
        ))
        result = replace(result, case_facts=summarize_case_facts(self.registry, result.scenario_id, facts))
        from app.providers.content_review import ContentReviewRequired
        def check_goal(value):
            if isinstance(value, str):
                if contradicts_current_goal(value, message):
                    raise ContentReviewRequired([{'category': 'unresolved_request', 'excerpt': '',
                        'question': '最终内容与当前明确排除的目标冲突，需要重新生成。'}])
            elif isinstance(value, list):
                for item in value:
                    check_goal(item)
            elif isinstance(value, dict):
                for key, item in value.items():
                    # rendered_text repeats the typed plan plus verbatim laws.
                    # Check the typed prose; quoted remedies are not user goals.
                    if key not in {'citations', 'rendered_text', 'case_facts', 'attachments', 'usage', 'quota'}:
                        check_goal(item)
        # Check every delivery path, including a local fallback, before history.
        check_goal(result.public_payload())
        # Apply the HTTP/history contract before accepting a conversation turn.
        from app.api.schemas import ConsultResponse
        from pydantic import ValidationError
        try:
            ConsultResponse.model_validate(result.public_payload())
        except ValidationError as exc:
            raise DataIntegrityError('response_contract_invalid', '答复格式未通过校验，本轮尚未保存，请重试') from exc
        # 重复答复照常保存返回，不再用“没有新的处理步骤”的错误回应用户的正常发言。

        attachment_binding = None
        if bind_attachments and run.attachment_ids:
            if run.reservation_id is None:
                raise RuntimeError("附件绑定前缺少有效预留")
            attachment_binding = AttachmentBindingCommand(
                reservation_id=run.reservation_id,
                attachment_ids=run.attachment_ids,
                reservation_owner=run.reservation_owner,
            )

        run.begin("persistence")
        conversation_store: ConversationRepository | None = (
            self.store if run.persist else run.transient_store
        )
        if conversation_store is None:
            run.finish()
            if run.quota_call is not None:
                if consume_quota:
                    run.quota_call.succeed()
                else:
                    run.quota_call.refund()
            run.begin("response")
            run.finish()
            return result

        stored_result = replace(result, attachments=())
        session_scenario_id = (
            run.session.scenario_id
            if preserve_session_state
            else result.scenario_id
        )
        session_facts = (
            run.session.facts
            if preserve_session_state
            else facts
        )
        session_followup_round = (
            run.session.followup_round
            if preserve_session_state
            else result.followup_round
        )
        session_status = (
            run.session.status
            if (
                preserve_session_state
                and run.session.status
                in {"need_more_facts", "ready", "escalate"}
            )
            else result.status
        )
        session_jurisdiction = (
            run.session.jurisdiction
            if preserve_session_state
            else jurisdiction
        )
        conversation_store.persist_session_turn(
            ConsultationCommitCommand(
                owner_id=run.session.owner_id,
                session_id=run.session.id,
                session=SessionUpdateCommand(
                    scenario_id=session_scenario_id,
                    facts=session_facts,
                    followup_round=session_followup_round,
                    status=session_status,
                    jurisdiction=session_jurisdiction,
                ),
                turn=TurnWriteCommand(
                    turn_id=result.turn_id,
                    user_message=message,
                    facts=facts,
                    rule_matches=tuple(rule_matches),
                    response=stored_result.public_payload(),
                    provider_name=result.provider_name,
                    provider_model=result.provider_model,
                    provider_request_id=result.provider_request_id,
                    usage=result.usage,
                    regeneration_snapshot=run.regeneration_snapshot,
                ),
                attachment_binding=attachment_binding,
                expected_latest_turn_id=(
                    run.turns[-1].id if run.turns else None
                ),
                check_latest_turn=True,
                comparison_units=(),
                idempotency_key=run.idempotency_key,
                idempotency_claim_token=run.idempotency_claim_token,
            )
        )
        run.persisted = True
        if run.quota_call is not None:
            if consume_quota:
                run.quota_call.succeed()
            else:
                run.quota_call.refund()
        run.finish()

        if not run.persist:
            run.begin("response")
            run.finish()
            return result

        public_attachments: tuple[AttachmentTurnPublic, ...] = ()
        if attachment_binding is not None:
            public_attachments = tuple(
                attachment_turn_public(record)
                for record in self.attachments.list_for_turn(
                    result.turn_id,
                    owner_id=run.session.owner_id,
                )
            )
        public_result = replace(
            result,
            attachments=public_attachments,
        )

        run.begin("response")
        run.finish()

        for event in run.events:
            self.store.add_audit_record(
                run.session.id,
                audit_id=result.audit_id,
                turn_id=result.turn_id,
                stage=event.stage,
                status=event.status,
                duration_ms=event.duration_ms,
                playbook_id=result.scenario_id,
                playbook_version=result.playbook_version,
                citations=event.citations,
                error_category=event.error_category,
                owner_id=run.session.owner_id,
            )
        return public_result

    def _persist_failure(
        self,
        run: _RunState,
        audit_id: str,
        error_category: str,
    ) -> None:
        if run.session is None or not run.persist:
            return
        if (
            not run.events
            or run.events[-1].stage != run.active_stage
            or run.events[-1].status == "ok"
        ):
            run.finish(
                status="error",
                error_category=error_category,
            )
        try:
            for event in run.events:
                self.store.add_audit_record(
                    run.session.id,
                    audit_id=audit_id,
                    stage=event.stage,
                    status=event.status,
                    duration_ms=event.duration_ms,
                    playbook_id=(
                        run.playbook.id
                        if run.playbook is not None
                        else None
                    ),
                    playbook_version=(
                        run.playbook.version
                        if run.playbook is not None
                        else None
                    ),
                    citations=event.citations,
                    error_category=event.error_category,
                    owner_id=run.session.owner_id,
                )
        except (SafeApplicationError, sqlite3.Error, ValueError):
            return


def _result_status(
    evaluation: EvaluationResult,
    *,
    jurisdiction_escalates: bool,
    playbook_escalates: bool,
) -> PipelineStatus:
    if jurisdiction_escalates or playbook_escalates:
        return "escalate"
    if evaluation.status == "ready":
        return "ready"
    if evaluation.status == "escalate":
        return "escalate"
    return "need_more_facts"


def _session_pipeline_status(session: SessionRecord) -> PipelineStatus:
    if session.status == "ready":
        return "ready"
    if session.status == "escalate":
        return "escalate"
    return "need_more_facts"


def _optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    if len(normalized) > 100:
        raise RequestInputError("jurisdiction 长度不能超过 100")
    return normalized


def _merge_usage_info(left: UsageInfo, right: UsageInfo) -> UsageInfo:
    estimated_cost: float | None = None
    if (
        left.estimated_cost_usd is not None
        or right.estimated_cost_usd is not None
    ):
        estimated_cost = (
            (left.estimated_cost_usd or 0.0)
            + (right.estimated_cost_usd or 0.0)
        )
    return UsageInfo(
        accounting_complete=left.accounting_complete and right.accounting_complete,
        input_tokens=left.input_tokens + right.input_tokens,
        output_tokens=left.output_tokens + right.output_tokens,
        total_tokens=left.total_tokens + right.total_tokens,
        estimated_cost_usd=estimated_cost,
    )


def _attachment_ids(
    values: Sequence[str],
    *,
    max_attachments: int,
) -> tuple[str, ...]:
    if isinstance(values, (str, bytes, bytearray)):
        raise RequestInputError("附件 ID 必须是列表")
    if len(values) > max_attachments:
        raise AttachmentResourceLimitError(
            "attachment_count_exceeded"
        )
    try:
        normalized = tuple(str(UUID(str(value))) for value in values)
    except (ValueError, AttributeError, TypeError) as exc:
        raise RequestInputError("附件 ID 必须是有效 UUID") from exc
    if len(normalized) != len(set(normalized)):
        raise RequestInputError("附件 ID 不得重复")
    return normalized
