from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from pydantic import ValidationError

from app.agent.errors import (
    DataIntegrityError,
    SessionNotFoundError,
    StorageUnavailableError,
)
from app.agent.fact_summary import summarize_case_facts
from app.cases.metadata import read_metadata
from app.agent.grounding import GENERAL_BASIS_REF_SET
from app.api.schemas import ConsultResponse
from app.attachments.projection import attachment_turn_public
from app.db.models import (
    SessionHistoryTurnRecord,
    SessionListRecord,
    SessionRecord,
    TurnRecord,
)
from app.db.contracts import HistoryRepository
from app.playbooks.registry import PlaybookRegistry


TITLE_LENGTH = 24
_TITLE_WHITESPACE = re.compile(r"\s+")
_PUBLIC_STATUSES = {"need_more_facts", "ready", "escalate"}
_TURN_KINDS = {
    "fact_collection",
    "initial_plan",
    "plan_update",
    "followup_answer",
    "new_case",
    "unverified_guidance",
    "emergency_guidance",
}
_LEGACY_REPEAT_REPLY = (
    "本轮未记录到新的方案变化，前一份方案仍然有效。"
)


@dataclass(frozen=True, slots=True)
class HistorySession:
    session_id: str
    title: str
    scenario_id: str | None
    status: str
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    pinned: bool = False
    archived: bool = False
    metadata_revision: int = 0


@dataclass(frozen=True, slots=True)
class HistoryTurn:
    turn_id: str
    user_message: str
    response: ConsultResponse
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SessionDetail:
    session: HistorySession
    turns: tuple[HistoryTurn, ...]


class RecoverableDeletionService(Protocol):
    def delete_session(
        self,
        session_id: str,
        *,
        owner_id: str,
    ) -> bool: ...


class SessionHistoryService:
    def __init__(
        self,
        store: HistoryRepository,
        registry: PlaybookRegistry,
        *,
        deletion_service: RecoverableDeletionService | None = None,
    ) -> None:
        self.store = store
        self.registry = registry
        self.deletion_service = deletion_service

    def list_sessions(
        self,
        *,
        owner_id: str,
        q: str = "",
        archived: str = "active",
    ) -> list[HistorySession]:
        try:
            records = self.store.list_sessions(owner_id=owner_id)
            result = []
            query = q.strip().casefold()
            for record in records:
                if record.status not in _PUBLIC_STATUSES:
                    continue
                item = _history_session(record)
                if archived != "all" and item.archived != (archived == "archived"):
                    continue
                if query and query not in item.title.casefold():
                    history = self.store.get_session_history(record.id, owner_id=owner_id)
                    if history is None or not any(query in turn.turn.user_message.casefold() for turn in history.turns):
                        continue
                result.append(item)
            return sorted(result, key=lambda item: not item.pinned)
        except DataIntegrityError:
            raise
        except (ValidationError, ValueError) as exc:
            raise _history_integrity_error() from exc
        except (OSError, sqlite3.Error) as exc:
            raise StorageUnavailableError() from exc

    def get_session(
        self,
        session_id: str,
        *,
        owner_id: str,
    ) -> SessionDetail:
        try:
            stored = self.store.get_session_history(
                session_id,
                owner_id=owner_id,
            )
        except (
            LookupError,
            TypeError,
            ValidationError,
            ValueError,
        ) as exc:
            raise _history_integrity_error() from exc
        except (OSError, sqlite3.Error) as exc:
            raise StorageUnavailableError() from exc
        if stored is None:
            raise SessionNotFoundError()
        if not stored.turns:
            raise SessionNotFoundError()

        try:
            allowed_citations = _allowed_citation_refs(
                self.registry,
                stored.session.scenario_id,
            )
            public_turns = _project_history_turns(
                stored.turns,
                registry=self.registry,
                scenario_id=stored.session.scenario_id,
                allowed_citations=allowed_citations,
                session_has_no_formal_scenario=(
                    stored.session.scenario_id is None
                ),
            )
        except DataIntegrityError:
            raise
        except (LookupError, TypeError, ValidationError, ValueError) as exc:
            raise _history_integrity_error() from exc
        return SessionDetail(
            session=_detail_session(
                stored.session,
                stored.turns[0].turn,
            ),
            turns=public_turns,
        )

    def update_metadata(self, session_id, *, owner_id, patch):
        self.get_session(session_id, owner_id=owner_id)
        self.store.update_case_metadata(session_id, owner_id=owner_id,
            expected_revision=patch.expected_revision,
            changes=patch.model_dump(exclude_unset=True, exclude={"expected_revision"}))
        return self.get_session(session_id, owner_id=owner_id).session

    def delete_session(
        self,
        session_id: str,
        *,
        owner_id: str,
    ) -> None:
        if self.deletion_service is not None:
            self.deletion_service.delete_session(
                session_id,
                owner_id=owner_id,
            )
            return
        try:
            self.store.delete_session(
                session_id,
                owner_id=owner_id,
            )
        except ValueError as exc:
            raise _history_integrity_error() from exc
        except (OSError, sqlite3.Error) as exc:
            raise StorageUnavailableError() from exc


def history_title(message: str) -> str:
    normalized = _TITLE_WHITESPACE.sub(" ", message).strip()
    if not normalized:
        raise ValueError("历史标题来源不能为空")
    if len(normalized) <= TITLE_LENGTH:
        return normalized
    return f"{normalized[:TITLE_LENGTH]}…"


def _history_session(record: SessionListRecord) -> HistorySession:
    _validate_public_status(record.status)
    meta = read_metadata(record.case_metadata)
    return HistorySession(
        session_id=record.id,
        title=meta.title or history_title(record.first_user_message),
        scenario_id=record.scenario_id,
        status=record.status,
        created_at=record.created_at,
        updated_at=record.updated_at,
        expires_at=record.expires_at,
        pinned=meta.pinned, archived=meta.archived, metadata_revision=meta.revision,
    )


def _detail_session(
    session: SessionRecord,
    first_turn: TurnRecord,
) -> HistorySession:
    _validate_public_status(session.status)
    meta = read_metadata(session.case_metadata)
    return HistorySession(
        session_id=session.id,
        title=meta.title or history_title(first_turn.user_message),
        scenario_id=session.scenario_id,
        status=session.status,
        created_at=session.created_at,
        updated_at=session.updated_at,
        expires_at=session.expires_at,
        pinned=meta.pinned, archived=meta.archived, metadata_revision=meta.revision,
    )


def _history_turn(
    turn: TurnRecord,
    response_payload: Mapping[str, Any],
) -> HistoryTurn:
    try:
        response = ConsultResponse.model_validate(response_payload)
    except ValidationError as exc:
        raise DataIntegrityError(
            "session_response_invalid",
            "历史咨询数据未通过完整性检查",
        ) from exc
    return HistoryTurn(
        turn_id=turn.id,
        user_message=turn.user_message,
        response=response,
        created_at=turn.created_at,
    )


def _project_history_turns(
    turns: Sequence[SessionHistoryTurnRecord],
    *,
    allowed_citations: set[str],
    registry: PlaybookRegistry | None = None,
    scenario_id: str | None = None,
    session_has_no_formal_scenario: bool,
) -> tuple[HistoryTurn, ...]:
    projected: list[HistoryTurn] = []
    previous_plan: dict[str, Any] | None = None
    guidance_lineage = False

    for stored_turn in turns:
        turn = stored_turn.turn
        payload = deepcopy(turn.response)
        signature = _plan_signature(payload)
        explicit_kind = payload.get("turn_kind")
        coverage = payload.get("coverage")
        guidance = explicit_kind in {"emergency_guidance", "unverified_guidance"} or (
            isinstance(coverage, Mapping)
            and coverage.get("mode") in {"emergency_guidance", "unverified_guidance"}
        )
        if guidance:
            guidance_lineage = True
        elif (
            explicit_kind != "followup_answer"
            or signature is not None
            or (isinstance(coverage, Mapping) and coverage.get("mode") == "formal")
        ):
            guidance_lineage = False
        # Only markerless follow-ups inherit preceding explicit guidance;
        # formal coverage or a full plan ends that lineage. Track it even when
        # this turn already has an authoritative case_facts snapshot.
        if "case_facts" not in payload and registry is not None:
            # An interlude retains formal session facts privately for resumption,
            # but they are not facts about the current emergency/general topic.
            payload["case_facts"] = [] if guidance_lineage else list(
                summarize_case_facts(registry, scenario_id, turn.facts)
            )
        payload["attachments"] = [
            attachment_turn_public(attachment).model_dump(mode="json")
            for attachment in stored_turn.attachments
        ]

        if explicit_kind is None:
            if signature is None:
                payload["turn_kind"] = "fact_collection"
                payload.setdefault("reply", None)
            elif previous_plan is None:
                payload["turn_kind"] = "initial_plan"
                payload.setdefault("reply", None)
            elif signature != previous_plan:
                payload["turn_kind"] = "plan_update"
                payload.setdefault("reply", None)
            else:
                payload.update(
                    {
                        "turn_kind": "followup_answer",
                        "verdict": None,
                        "plan": None,
                        "reply": {
                            "text": _LEGACY_REPEAT_REPLY,
                            "suggested_actions": [],
                            "citation_refs": [],
                            "new_case": None,
                        },
                        "citations": [],
                    }
                )
        elif (
            not isinstance(explicit_kind, str)
            or explicit_kind not in _TURN_KINDS
        ):
            # Keep the invalid value so public-schema validation fails closed.
            pass

        coverage = payload.get("coverage")
        guidance_coverage = (
            isinstance(coverage, Mapping)
            and coverage.get("mode")
            in {"unverified_guidance", "emergency_guidance"}
        )
        payload = _filter_citations(
            payload,
            allowed_citations=allowed_citations,
            legacy_general_basis=(
                session_has_no_formal_scenario or guidance_coverage
            ),
        )
        history_turn = _history_turn(turn, payload)
        projected.append(history_turn)

        current_signature = _plan_signature(payload)
        if current_signature is not None:
            previous_plan = current_signature

    return tuple(projected)


def _plan_signature(
    response: Mapping[str, Any],
) -> dict[str, Any] | None:
    plan = response.get("plan")
    verdict = response.get("verdict")
    if not isinstance(plan, Mapping) or not isinstance(verdict, Mapping):
        return None

    normalized_plan = {
        key: deepcopy(value)
        for key, value in plan.items()
        if key not in {"rendered_text", "evidence_request_text"}
    }
    return {
        "verdict": deepcopy(dict(verdict)),
        "plan": normalized_plan,
    }


def _filter_citations(
    response: Mapping[str, Any],
    *,
    allowed_citations: set[str],
    legacy_general_basis: bool,
) -> dict[str, Any]:
    payload = deepcopy(dict(response))
    citations = payload.get("citations")
    filtered_any = False
    if isinstance(citations, list):
        filtered: list[dict[str, Any]] = []
        for item in citations:
            if (
                not isinstance(item, Mapping)
                or item.get("ref") not in allowed_citations
            ):
                continue
            projected_item = deepcopy(dict(item))
            if (
                legacy_general_basis
                and "basis_scope" not in projected_item
                and projected_item.get("ref") in GENERAL_BASIS_REF_SET
            ):
                projected_item["basis_scope"] = "general"
            filtered.append(projected_item)
        filtered_any = len(filtered) != len(citations)
        payload["citations"] = filtered

    reply = payload.get("reply")
    if isinstance(reply, Mapping):
        projected_reply = dict(reply)
        citation_refs = projected_reply.get("citation_refs")
        if isinstance(citation_refs, list):
            projected_reply["citation_refs"] = [
                ref
                for ref in citation_refs
                if isinstance(ref, str) and ref in allowed_citations
            ]
        payload["reply"] = projected_reply

    plan = payload.get("plan")
    if filtered_any and isinstance(plan, Mapping):
        projected_plan = dict(plan)
        projected_plan["rendered_text"] = None
        payload["plan"] = projected_plan
    return payload


def _allowed_citation_refs(
    registry: PlaybookRegistry,
    scenario_id: str | None,
) -> set[str]:
    if scenario_id is None:
        return set(GENERAL_BASIS_REF_SET)
    playbook = registry.get(scenario_id)
    return {
        *GENERAL_BASIS_REF_SET,
        *(basis.ref for basis in playbook.legal_basis),
    }


def _validate_public_status(status: str) -> None:
    if status not in _PUBLIC_STATUSES:
        raise _history_integrity_error()


def _history_integrity_error() -> DataIntegrityError:
    return DataIntegrityError(
        "session_data_invalid",
        "历史咨询数据未通过完整性检查",
    )
