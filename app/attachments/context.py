from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from app.agent.errors import DataIntegrityError
from app.attachments.errors import (
    AttachmentResourceLimitError,
    AttachmentStateConflictError,
)
from app.attachments.models import AttachmentEvidenceContext
from app.db.contracts import AttachmentRepository
from app.db.models import TurnRecord


class EvidenceContextBuilder:
    def __init__(
        self,
        store: AttachmentRepository,
        *,
        max_attachments: int = 3,
        max_context_chars: int = 12_000,
    ) -> None:
        if not 1 <= max_attachments <= 3:
            raise ValueError("每轮附件上限必须介于 1 和 3 之间")
        if max_context_chars <= 0:
            raise ValueError("附件上下文字符上限必须大于 0")
        self.store = store
        self.max_attachments = max_attachments
        self.max_context_chars = max_context_chars

    def build(
        self,
        attachment_ids: Sequence[str],
        *,
        owner_id: str,
        reservation_id: str,
        reservation_owner: str | None = None,
        now: datetime | None = None,
    ) -> tuple[AttachmentEvidenceContext, ...]:
        normalized_ids = _attachment_ids(attachment_ids)
        if not normalized_ids:
            return ()
        if len(normalized_ids) > self.max_attachments:
            raise AttachmentResourceLimitError(
                "attachment_count_exceeded"
            )
        if len(normalized_ids) != len(set(normalized_ids)):
            raise ValueError("附件 ID 不得重复")

        normalized_reservation = _uuid(
            reservation_id,
            label="预留 ID",
        )
        if now is not None and now.tzinfo is not None:
            current = now.astimezone(UTC)
        else:
            store_clock = getattr(self.store, "_now", None)
            raw_now = store_clock() if callable(store_clock) else datetime.now(UTC)
            current = raw_now.astimezone(UTC) if raw_now.tzinfo is not None else datetime.now(UTC)
        evidence: list[AttachmentEvidenceContext] = []
        total_chars = 0
        for attachment_id in normalized_ids:
            record = self.store.get(
                attachment_id,
                owner_id=owner_id,
            )
            if record.status == "bound":
                raise AttachmentStateConflictError(
                    "attachment_already_bound"
                )
            if (
                record.status != "confirmed"
                or record.confirmed_text is None
                or record.page_count is None
            ):
                raise AttachmentStateConflictError(
                    "attachment_not_confirmed"
                )
            if record.reservation_id != normalized_reservation:
                raise AttachmentStateConflictError(
                    "attachment_already_bound"
                )
            if (
                reservation_owner is not None
                and record.reservation_owner != reservation_owner
            ):
                raise AttachmentStateConflictError(
                    "attachment_already_bound"
                )
            if (
                record.reserved_until is not None
                and record.reserved_until <= current
            ):
                raise AttachmentStateConflictError(
                    "attachment_already_bound"
                )

            total_chars += len(record.confirmed_text)
            if total_chars > self.max_context_chars:
                raise AttachmentResourceLimitError(
                    "attachment_context_too_long"
                )
            evidence.append(
                AttachmentEvidenceContext(
                    id=record.id,
                    original_name=record.original_name,
                    media_type=record.media_type,
                    page_count=record.page_count,
                    confirmed_text=record.confirmed_text,
                )
            )
        return tuple(evidence)

    def build_history(
        self, turns: Sequence[TurnRecord], *, owner_id: str, session_id: str,
    ) -> tuple[tuple[AttachmentEvidenceContext, ...], bool]:
        """Read recent bound evidence without reserving, rebinding or copying it to turns."""
        selected: list[AttachmentEvidenceContext] = []
        total_chars = 0
        omitted = len(turns) > 8
        for turn in reversed(turns[-8:]):
            records = self.store.list_for_turn(turn.id, owner_id=owner_id)
            for record in reversed(records):
                if record.session_id != session_id or record.owner_id != owner_id:
                    raise DataIntegrityError("attachment_history_mismatch", "历史材料与当前会话不一致")
                if record.confirmed_text is None or record.page_count is None:
                    raise DataIntegrityError("attachment_history_invalid", "历史材料无法恢复")
                if (len(selected) >= self.max_attachments
                    or total_chars + len(record.confirmed_text) > min(self.max_context_chars, 12000)):
                    omitted = True
                    continue
                selected.append(AttachmentEvidenceContext(
                    id=record.id, original_name=record.original_name,
                    media_type=record.media_type, page_count=record.page_count,
                    confirmed_text=record.confirmed_text,
                ))
                total_chars += len(record.confirmed_text)
        selected.reverse()
        return tuple(selected), omitted


def _attachment_ids(values: Sequence[str]) -> tuple[str, ...]:
    if isinstance(values, (str, bytes, bytearray)):
        raise TypeError("附件 ID 必须是序列")
    return tuple(_uuid(value, label="附件 ID") for value in values)


def _uuid(value: object, *, label: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError(f"{label} 必须是有效 UUID") from exc
