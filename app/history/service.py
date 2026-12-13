from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Protocol

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.agent.errors import (
    DataIntegrityError,
    SessionNotFoundError,
    StorageUnavailableError,
)
from app.agent.fact_summary import summarize_case_facts
from app.agent.grounding import (
    GENERAL_BASIS_REF_SET,
    PROCEDURE_BASIS_REFS,
    statute_context_refs,
)
from app.api.schemas import ConsultResponse
from app.attachments.projection import attachment_turn_public
from app.cases.metadata import read_metadata
from app.config import PROJECT_ROOT, get_settings
from app.db.contracts import HistoryRepository
from app.db.models import (
    SessionHistoryRecord,
    SessionHistoryTurnRecord,
    SessionListRecord,
    SessionRecord,
    TurnRecord,
)
from app.playbooks.registry import PlaybookRegistry
from app.retrieval.database import get_metadata, get_statute_by_ref, parse_ref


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
_EXTRA_GENERAL_BASIS_REFS = frozenset(
    {
        *PROCEDURE_BASIS_REFS,
        "民法典.第一千二百零九条",
        "民法典.第五百六十三条",
    }
)
_BASE_GENERAL_BASIS_REFS = frozenset(
    {
        *GENERAL_BASIS_REF_SET,
        *_EXTRA_GENERAL_BASIS_REFS,
        *(
            ctx
            for ref in (*GENERAL_BASIS_REF_SET, *_EXTRA_GENERAL_BASIS_REFS)
            for ctx in statute_context_refs(ref)
        ),
    }
)
_TRACKED_LEGAL_LIBRARY_DIR = PROJECT_ROOT / "data" / "legal_library" / "2026-10-25"
_BUNDLE_INDEX_LOCK = threading.Lock()
_BUNDLE_INDEX_CACHE: tuple[tuple[str, int, int], dict[str, tuple[str, str, str, str, str]]] | None = None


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
        statute_db_paths: Sequence[Path] | None = None,
    ) -> None:
        self.store = store
        self.registry = registry
        self.deletion_service = deletion_service
        self._statute_db_paths = (
            tuple(Path(path) for path in statute_db_paths)
            if statute_db_paths is not None
            else None
        )

    def list_sessions(
        self,
        *,
        owner_id: str,
        q: str = "",
        archived: str = "active",
    ) -> list[HistorySession]:
        try:
            records = self.store.list_sessions(owner_id=owner_id)
            query = q.strip().casefold()
            candidates: list[tuple[SessionListRecord, HistorySession]] = []
            for record in records:
                if record.status not in _PUBLIC_STATUSES:
                    continue
                item = _history_session(record)
                if archived != "all" and item.archived != (archived == "archived"):
                    continue
                candidates.append((record, item))

            if not query:
                result = [item for _, item in candidates]
                return sorted(result, key=lambda item: not item.pinned)

            matched_ids: set[str] = set()
            pending_ids: list[str] = []
            for record, item in candidates:
                if (
                    query in item.title.casefold()
                    or query in record.first_user_message.casefold()
                ):
                    matched_ids.add(record.id)
                else:
                    pending_ids.append(record.id)

            if pending_ids:
                batch_finder = getattr(
                    self.store,
                    "find_session_ids_matching_turn_text",
                    None,
                )
                if callable(batch_finder):
                    matched_ids.update(
                        batch_finder(
                            owner_id=owner_id,
                            session_ids=pending_ids,
                            query=query,
                        )
                    )
                else:
                    for session_id in pending_ids:
                        history = self.store.get_session_history(
                            session_id,
                            owner_id=owner_id,
                        )
                        if history is not None and any(
                            query in turn.turn.user_message.casefold()
                            for turn in history.turns
                        ):
                            matched_ids.add(session_id)

            result = [
                item
                for record, item in candidates
                if record.id in matched_ids
            ]
            return sorted(result, key=lambda item: not item.pinned)
        except DataIntegrityError:
            raise
        except (ValidationError, ValueError) as exc:
            raise _history_integrity_error() from exc
        except (OSError, sqlite3.Error, SQLAlchemyError) as exc:
            raise StorageUnavailableError() from exc

    def _load_validated_history(
        self,
        session_id: str,
        *,
        owner_id: str,
    ) -> tuple[SessionHistoryRecord, SessionDetail]:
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
        except (OSError, sqlite3.Error, SQLAlchemyError) as exc:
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
            citation_verifier = _build_verified_citation_checker(
                self._statute_db_paths,
            )
            public_turns = _project_history_turns(
                stored.turns,
                registry=self.registry,
                scenario_id=stored.session.scenario_id,
                allowed_citations=allowed_citations,
                session_has_no_formal_scenario=(
                    stored.session.scenario_id is None
                ),
                citation_verifier=citation_verifier,
            )
        except DataIntegrityError:
            raise
        except (LookupError, TypeError, ValidationError, ValueError) as exc:
            raise _history_integrity_error() from exc
        detail = SessionDetail(
            session=_detail_session(
                stored.session,
                stored.turns[0].turn,
            ),
            turns=public_turns,
        )
        return stored, detail

    def get_session(
        self,
        session_id: str,
        *,
        owner_id: str,
    ) -> SessionDetail:
        _, detail = self._load_validated_history(
            session_id,
            owner_id=owner_id,
        )
        return detail

    def get_session_snapshot(
        self,
        session_id: str,
        *,
        owner_id: str,
    ) -> SessionHistoryRecord:
        stored, _ = self._load_validated_history(
            session_id,
            owner_id=owner_id,
        )
        return stored

    def update_metadata(self, session_id, *, owner_id, patch):
        self.get_session(session_id, owner_id=owner_id)
        try:
            self.store.update_case_metadata(
                session_id,
                owner_id=owner_id,
                expected_revision=patch.expected_revision,
                changes=patch.model_dump(
                    exclude_unset=True,
                    exclude={"expected_revision"},
                ),
            )
        except (OSError, sqlite3.Error, SQLAlchemyError) as exc:
            raise StorageUnavailableError() from exc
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
        except (OSError, sqlite3.Error, SQLAlchemyError) as exc:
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
    citation_verifier: Callable[[Mapping[str, Any]], bool] | None = None,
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
            citation_verifier=citation_verifier,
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
    citation_verifier: Callable[[Mapping[str, Any]], bool] | None = None,
) -> dict[str, Any]:
    payload = deepcopy(dict(response))
    citations = payload.get("citations")
    filtered_any = False
    kept_refs: set[str] = set()
    if isinstance(citations, list):
        filtered: list[dict[str, Any]] = []
        for item in citations:
            if not isinstance(item, Mapping):
                continue
            ref = item.get("ref")
            if not isinstance(ref, str):
                continue
            in_static_allowlist = ref in allowed_citations
            if not in_static_allowlist and not (
                citation_verifier is not None and citation_verifier(item)
            ):
                continue
            projected_item = deepcopy(dict(item))
            if (
                legacy_general_basis
                and "basis_scope" not in projected_item
                and ref in _BASE_GENERAL_BASIS_REFS
            ):
                projected_item["basis_scope"] = "general"
            filtered.append(projected_item)
            kept_refs.add(ref)
        filtered_any = len(filtered) != len(citations)
        payload["citations"] = filtered

    allowed_reply_refs = allowed_citations | kept_refs
    reply = payload.get("reply")
    if isinstance(reply, Mapping):
        projected_reply = dict(reply)
        citation_refs = projected_reply.get("citation_refs")
        if isinstance(citation_refs, list):
            projected_reply["citation_refs"] = [
                ref
                for ref in citation_refs
                if isinstance(ref, str) and ref in allowed_reply_refs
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
    refs = set(_BASE_GENERAL_BASIS_REFS)
    if scenario_id is not None:
        playbook = registry.get(scenario_id)
        refs.update(basis.ref for basis in playbook.legal_basis)
    refs.update(
        ctx
        for ref in tuple(refs)
        for ctx in statute_context_refs(ref)
    )
    return refs


def _compact_whitespace(value: str) -> str:
    return "".join(value.split())


def _normalize_url(value: Any) -> str:
    return str(value).strip().rstrip("/")


def _normalize_date(value: Any) -> str | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _default_statute_db_paths() -> tuple[Path, ...]:
    candidates: list[Path] = []
    for env_key in ("LAW_LIBRARY_DB_PATH", "STATUTES_DB_PATH"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            candidate = Path(raw)
            if not candidate.is_absolute():
                candidate = PROJECT_ROOT / candidate
            candidates.append(candidate.resolve())
    try:
        settings = get_settings()
    except Exception:
        settings = None
    if settings is not None:
        if settings.law_library_db_path is not None:
            candidates.append(settings.law_library_database_path)
        candidates.append(settings.statute_database_path)
    candidates.append((PROJECT_ROOT / "data" / "law-library.db").resolve())
    candidates.append((PROJECT_ROOT / "data" / "statutes.db").resolve())
    unique: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        if path not in seen and path.is_file():
            seen.add(path)
            unique.append(path)
    return tuple(unique)


def _lookup_statute_in_sqlite(
    db_path: Path,
    ref: str,
) -> tuple[str, str, str, str, str] | None:
    try:
        connection = sqlite3.connect(
            db_path.resolve().as_uri() + "?mode=ro",
            uri=True,
        )
        connection.row_factory = sqlite3.Row
    except (OSError, sqlite3.Error, ValueError):
        return None
    try:
        metadata = get_metadata(connection)
        if (
            metadata.get("placeholder_data") != "false"
            or metadata.get("schema_version") != "1"
        ):
            return None
        record = get_statute_by_ref(connection, ref)
        if record is None:
            return None
        return (
            record.law_name,
            record.article_no,
            _compact_whitespace(record.content),
            record.effective_date,
            _normalize_url(record.source_url),
        )
    except (OSError, sqlite3.Error, ValueError):
        return None
    finally:
        connection.close()


def _tracked_bundle_index() -> dict[str, tuple[str, str, str, str, str]]:
    global _BUNDLE_INDEX_CACHE
    manifest_path = _TRACKED_LEGAL_LIBRARY_DIR / "manifest.json"
    jsonl_path = _TRACKED_LEGAL_LIBRARY_DIR / "machine-statutes.jsonl"
    try:
        manifest_stat = manifest_path.stat()
        jsonl_stat = jsonl_path.stat()
    except OSError:
        return {}
    cache_key = (
        str(manifest_path),
        manifest_stat.st_mtime_ns ^ jsonl_stat.st_mtime_ns,
        manifest_stat.st_size + jsonl_stat.st_size,
    )
    with _BUNDLE_INDEX_LOCK:
        if _BUNDLE_INDEX_CACHE is not None and _BUNDLE_INDEX_CACHE[0] == cache_key:
            return _BUNDLE_INDEX_CACHE[1]
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest.get("schema_version") != 1:
                return {}
            raw = jsonl_path.read_bytes()
            expected = (manifest.get("files") or {}).get("machine-statutes.jsonl")
            if not expected or hashlib.sha256(raw).hexdigest() != expected:
                return {}
            index: dict[str, tuple[str, str, str, str, str]] = {}
            for line in raw.decode("utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                law_short = row.get("law_short")
                law_name = row.get("law_name")
                article_no = row.get("article_no")
                content = row.get("content")
                effective_date = row.get("effective_date")
                source_url = row.get("source_url")
                if not all(
                    isinstance(val, str) and val
                    for val in (
                        law_short,
                        law_name,
                        article_no,
                        content,
                        effective_date,
                        source_url,
                    )
                ):
                    continue
                index[f"{law_short}.{article_no}"] = (
                    law_name,
                    article_no,
                    _compact_whitespace(content),
                    effective_date,
                    _normalize_url(source_url),
                )
        except (OSError, ValueError, TypeError):
            return {}
        _BUNDLE_INDEX_CACHE = (cache_key, index)
        return index


def _build_verified_citation_checker(
    explicit_db_paths: Sequence[Path] | None,
) -> Callable[[Mapping[str, Any]], bool]:
    use_default_sources = explicit_db_paths is None
    db_paths: tuple[Path, ...] | None = (
        tuple(Path(path) for path in explicit_db_paths)
        if explicit_db_paths is not None
        else None
    )
    resolved_cache: dict[str, tuple[str, str, str, str, str] | None] = {}

    def lookup(ref: str) -> tuple[str, str, str, str, str] | None:
        nonlocal db_paths
        if ref in resolved_cache:
            return resolved_cache[ref]
        if db_paths is None:
            db_paths = _default_statute_db_paths()
        for path in db_paths:
            found = _lookup_statute_in_sqlite(path, ref)
            if found is not None:
                resolved_cache[ref] = found
                return found
        if use_default_sources:
            found = _tracked_bundle_index().get(ref)
            if found is not None:
                resolved_cache[ref] = found
                return found
        resolved_cache[ref] = None
        return None

    def is_verified(item: Mapping[str, Any]) -> bool:
        if item.get("basis_scope") != "general":
            return False
        notice = item.get("applicability_notice")
        if not isinstance(notice, str) or not notice.strip():
            return False
        ref = item.get("ref")
        law_name = item.get("law_name")
        article_no = item.get("article_no")
        content = item.get("content")
        effective_date = _normalize_date(item.get("effective_date"))
        source_url = item.get("source_url")
        if (
            not isinstance(ref, str)
            or not isinstance(law_name, str)
            or not isinstance(article_no, str)
            or not isinstance(content, str)
            or effective_date is None
            or source_url is None
        ):
            return False
        try:
            parse_ref(ref)
        except ValueError:
            return False
        verified = lookup(ref)
        if verified is None:
            return False
        return verified == (
            law_name,
            article_no,
            _compact_whitespace(content),
            effective_date,
            _normalize_url(source_url),
        )

    return is_verified


def _validate_public_status(status: str) -> None:
    if status not in _PUBLIC_STATUSES:
        raise _history_integrity_error()


def _history_integrity_error() -> DataIntegrityError:
    return DataIntegrityError(
        "session_data_invalid",
        "历史咨询数据未通过完整性检查",
    )
