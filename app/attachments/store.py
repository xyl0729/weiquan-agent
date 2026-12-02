from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.attachments.errors import (
    AttachmentErrorCode,
    AttachmentInputError,
    AttachmentNotFoundError,
    AttachmentResourceLimitError,
    AttachmentStateConflictError,
)
from app.attachments.models import (
    AttachmentMediaType,
    ExtractionBlock,
    ExtractionResult,
    normalize_confirmed_text,
)
from app.db.contracts import (
    LOCAL_DEVELOPMENT_OWNER_ID,
    AttachmentBindingCommand,
)
from app.db.models import AttachmentRecord, attachment_record_from_row
from app.db.session import (
    DEFAULT_ATTACHMENT_RESERVATION_LEASE_SECONDS,
    SessionStore,
)


_PROCESSING_FAILURE_CODES = frozenset(
    {
        "attachment_type_unsupported",
        "attachment_type_mismatch",
        "attachment_name_invalid",
        "attachment_pdf_encrypted",
        "attachment_corrupt",
        "attachment_text_empty",
        "attachment_too_large",
        "attachment_page_limit_exceeded",
        "attachment_pixel_limit_exceeded",
        "attachment_extracted_text_too_long",
        "attachment_extraction_timeout",
        "attachment_service_busy",
        "attachment_service_unavailable",
    }
)


class AttachmentStore:
    def __init__(
        self,
        sessions: SessionStore,
        *,
        draft_ttl_seconds: int = 3600,
        reservation_lease_seconds: float = DEFAULT_ATTACHMENT_RESERVATION_LEASE_SECONDS,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if draft_ttl_seconds <= 0:
            raise ValueError("draft_ttl_seconds 必须大于 0")
        if reservation_lease_seconds <= 0:
            raise ValueError("reservation_lease_seconds 必须大于 0")
        self.sessions = sessions
        self.draft_ttl = timedelta(seconds=draft_ttl_seconds)
        self.reservation_lease_seconds = float(reservation_lease_seconds)
        self._now = now or (lambda: datetime.now(UTC))

    def create_processing(
        self,
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
        original_name: str,
        media_type: AttachmentMediaType,
        size_bytes: int,
        sha256: str,
        now: datetime | None = None,
        attachment_id: str | None = None,
    ) -> AttachmentRecord:
        current = self._utc(now)
        normalized_owner_id = _uuid(owner_id)
        record = AttachmentRecord(
            id=_uuid(attachment_id),
            owner_id=normalized_owner_id,
            session_id=None,
            turn_id=None,
            turn_position=None,
            status="processing",
            original_name=original_name,
            media_type=media_type,
            size_bytes=size_bytes,
            sha256=sha256.lower(),
            page_count=None,
            extraction_method=None,
            extracted_blocks=(),
            confirmed_text=None,
            warnings=(),
            error_code=None,
            reservation_id=None,
            reserved_at=None,
            created_at=current,
            updated_at=current,
            expires_at=current + self.draft_ttl,
        )
        with self.sessions.transaction(immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO attachments (
                    id, owner_id, session_id, turn_id, turn_position,
                    status, original_name, media_type, size_bytes,
                    sha256, page_count, extraction_method,
                    extracted_blocks_json, confirmed_text, warnings_json,
                    error_code, reservation_id, reserved_at, created_at,
                    updated_at, expires_at
                ) VALUES (
                    ?, ?, NULL, NULL, NULL, ?, ?, ?, ?, ?, NULL, NULL,
                    '[]', NULL, '[]', NULL, NULL, NULL, ?, ?, ?
                )
                """,
                (
                    record.id,
                    record.owner_id,
                    record.status,
                    record.original_name,
                    record.media_type,
                    record.size_bytes,
                    record.sha256,
                    _iso(record.created_at),
                    _iso(record.updated_at),
                    _iso(_required_datetime(record.expires_at)),
                ),
            )
        return record

    def save_extraction(
        self,
        attachment_id: str,
        result: ExtractionResult,
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
        now: datetime | None = None,
    ) -> AttachmentRecord:
        normalized_id = _uuid(attachment_id)
        normalized_owner_id = _uuid(owner_id)
        current = self._utc(now)
        with self.sessions.transaction(immediate=True) as connection:
            record = self._require_record(
                connection,
                normalized_id,
                normalized_owner_id,
            )
            self._require_unexpired(record, current)
            if record.status == "bound":
                raise AttachmentStateConflictError(
                    "attachment_already_bound"
                )
            if record.status != "processing":
                raise AttachmentStateConflictError(
                    "attachment_not_reviewable"
                )
            if result.media_type != record.media_type:
                raise AttachmentInputError("attachment_type_mismatch")

            candidate = _transition(
                record,
                status="review_required",
                page_count=result.page_count,
                extraction_method=result.extraction_method,
                extracted_blocks=result.blocks,
                confirmed_text=None,
                warnings=result.warnings,
                error_code=None,
                updated_at=current,
            )
            connection.execute(
                """
                UPDATE attachments
                SET status = ?, page_count = ?, extraction_method = ?,
                    extracted_blocks_json = ?, warnings_json = ?,
                    error_code = NULL, updated_at = ?
                WHERE id = ? AND owner_id = ?
                """,
                (
                    candidate.status,
                    candidate.page_count,
                    candidate.extraction_method,
                    _blocks_json(candidate.extracted_blocks),
                    _json_array(candidate.warnings),
                    _iso(candidate.updated_at),
                    normalized_id,
                    normalized_owner_id,
                ),
            )
            return self._require_record(
                connection,
                normalized_id,
                normalized_owner_id,
            )

    def save_failure(
        self,
        attachment_id: str,
        code: AttachmentErrorCode,
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
        now: datetime | None = None,
    ) -> AttachmentRecord:
        if code not in _PROCESSING_FAILURE_CODES:
            raise ValueError("错误代码不能作为附件处理失败结果")
        normalized_id = _uuid(attachment_id)
        normalized_owner_id = _uuid(owner_id)
        current = self._utc(now)
        with self.sessions.transaction(immediate=True) as connection:
            record = self._require_record(
                connection,
                normalized_id,
                normalized_owner_id,
            )
            self._require_unexpired(record, current)
            if record.status == "bound":
                raise AttachmentStateConflictError(
                    "attachment_already_bound"
                )
            if record.status != "processing":
                raise AttachmentStateConflictError(
                    "attachment_not_reviewable"
                )

            candidate = _transition(
                record,
                status="failed",
                page_count=None,
                extraction_method=None,
                extracted_blocks=(),
                confirmed_text=None,
                warnings=(),
                error_code=code,
                updated_at=current,
            )
            connection.execute(
                """
                UPDATE attachments
                SET status = ?, page_count = NULL,
                    extraction_method = NULL,
                    extracted_blocks_json = '[]',
                    confirmed_text = NULL, warnings_json = '[]',
                    error_code = ?, updated_at = ?
                WHERE id = ? AND owner_id = ?
                """,
                (
                    candidate.status,
                    candidate.error_code,
                    _iso(candidate.updated_at),
                    normalized_id,
                    normalized_owner_id,
                ),
            )
            return self._require_record(
                connection,
                normalized_id,
                normalized_owner_id,
            )

    def confirm(
        self,
        attachment_id: str,
        confirmed_text: str,
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
        now: datetime | None = None,
    ) -> AttachmentRecord:
        normalized_id = _uuid(attachment_id)
        normalized_owner_id = _uuid(owner_id)
        current = self._utc(now)
        normalized_text = normalize_confirmed_text(confirmed_text)
        assert normalized_text is not None

        with self.sessions.transaction(immediate=True) as connection:
            record = self._require_record(
                connection,
                normalized_id,
                normalized_owner_id,
            )
            self._require_unexpired(record, current)
            if record.status == "bound" or self._reservation_is_active(record, current):
                raise AttachmentStateConflictError(
                    "attachment_already_bound"
                )
            if record.status not in {"review_required", "confirmed"}:
                raise AttachmentStateConflictError(
                    "attachment_not_reviewable"
                )

            candidate = _transition(
                record,
                status="confirmed",
                confirmed_text=normalized_text,
                reservation_id=None,
                reservation_owner=None,
                reserved_at=None,
                reserved_until=None,
                turn_position=None,
                updated_at=current,
            )
            connection.execute(
                """
                UPDATE attachments
                SET status = 'confirmed', confirmed_text = ?,
                    reservation_id = NULL, reservation_owner = NULL,
                    reserved_at = NULL, reserved_until = NULL,
                    turn_position = NULL, updated_at = ?
                WHERE id = ? AND owner_id = ?
                """,
                (
                    candidate.confirmed_text,
                    _iso(candidate.updated_at),
                    normalized_id,
                    normalized_owner_id,
                ),
            )
            return self._require_record(
                connection,
                normalized_id,
                normalized_owner_id,
            )

    def get(
        self,
        attachment_id: str,
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
        now: datetime | None = None,
    ) -> AttachmentRecord:
        record = self.get_optional(
            attachment_id,
            owner_id=owner_id,
            now=now,
        )
        if record is None:
            raise AttachmentNotFoundError()
        return record

    def get_optional(
        self,
        attachment_id: str,
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
        now: datetime | None = None,
    ) -> AttachmentRecord | None:
        normalized_id = _uuid(attachment_id)
        normalized_owner_id = _uuid(owner_id)
        current = self._utc(now)
        with self.sessions.transaction() as connection:
            row = connection.execute(
                """
                SELECT attachments.*
                FROM attachments
                LEFT JOIN sessions
                  ON sessions.id = attachments.session_id
                 AND sessions.owner_id = attachments.owner_id
                WHERE attachments.id = ?
                  AND attachments.owner_id = ?
                  AND (
                    attachments.session_id IS NULL
                    OR (
                      sessions.id IS NOT NULL
                      AND (? OR sessions.expires_at > ?)
                    )
                  )
                """,
                (
                    normalized_id,
                    normalized_owner_id,
                    self.sessions.retain_expired,
                    _iso(current),
                ),
            ).fetchone()
        if row is None:
            return None
        record = attachment_record_from_row(row)
        if record.expires_at is not None and record.expires_at <= current:
            return None
        return record

    def reserve(
        self,
        attachment_ids: Sequence[str],
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
        reservation_id: str | None = None,
        reservation_owner: str | None = None,
        lease_seconds: float | None = None,
        reserved_until: datetime | None = None,
        now: datetime | None = None,
    ) -> str:
        normalized_ids = _attachment_ids(attachment_ids)
        normalized_owner_id = _uuid(owner_id)
        normalized_reservation = _uuid(reservation_id)
        current = self._utc(now)
        lease_owner = (
            _required_text(reservation_owner, 100)
            if reservation_owner is not None
            else normalized_reservation
        )
        if reserved_until is not None:
            lease_expires_at = self._utc(reserved_until)
            if lease_expires_at <= current:
                raise ValueError("reserved_until 必须晚于当前时间")
        else:
            effective_lease = (
                self.reservation_lease_seconds
                if lease_seconds is None
                else float(lease_seconds)
            )
            if effective_lease <= 0:
                raise ValueError("lease_seconds 必须大于 0")
            lease_expires_at = current + timedelta(seconds=effective_lease)
        legacy_cutoff = self._legacy_lease_cutoff(current)

        with self.sessions.transaction(immediate=True) as connection:
            existing_reservation = connection.execute(
                """
                SELECT 1
                FROM attachments
                WHERE owner_id = ? AND reservation_id = ?
                LIMIT 1
                """,
                (normalized_owner_id, normalized_reservation),
            ).fetchone()
            if existing_reservation is not None:
                raise AttachmentStateConflictError(
                    "attachment_already_bound"
                )

            records = self._records_by_ids(
                connection,
                normalized_ids,
                normalized_owner_id,
            )
            for record in records:
                self._require_unexpired(record, current)
                if (
                    record.status == "bound"
                    or self._reservation_is_active(record, current)
                ):
                    raise AttachmentStateConflictError(
                        "attachment_already_bound"
                    )
                if record.status != "confirmed":
                    raise AttachmentStateConflictError(
                        "attachment_not_confirmed"
                    )

            for position, attachment_id in enumerate(normalized_ids):
                cursor = connection.execute(
                    """
                    UPDATE attachments
                    SET reservation_id = ?, reservation_owner = ?,
                        reserved_at = ?, reserved_until = ?,
                        turn_position = ?, updated_at = ?
                    WHERE id = ?
                      AND owner_id = ?
                      AND status = 'confirmed'
                      AND session_id IS NULL
                      AND turn_id IS NULL
                      AND (
                        reservation_id IS NULL
                        OR (reserved_until IS NOT NULL AND reserved_until <= ?)
                        OR (
                            reserved_until IS NULL
                            AND reserved_at IS NOT NULL
                            AND reserved_at <= ?
                        )
                      )
                    """,
                    (
                        normalized_reservation,
                        lease_owner,
                        _iso(current),
                        _iso(lease_expires_at),
                        position,
                        _iso(current),
                        attachment_id,
                        normalized_owner_id,
                        _iso(current),
                        _iso(legacy_cutoff),
                    ),
                )
                if cursor.rowcount != 1:
                    raise AttachmentStateConflictError(
                        "attachment_already_bound"
                    )
        return normalized_reservation

    def release(
        self,
        reservation_id: str,
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
        reservation_owner: str | None = None,
        now: datetime | None = None,
    ) -> int:
        normalized_reservation = _uuid(reservation_id)
        normalized_owner_id = _uuid(owner_id)
        expected_owner = (
            _required_text(reservation_owner, 100)
            if reservation_owner is not None
            else None
        )
        current = self._utc(now)
        owner_clause = (
            "AND reservation_owner = ?"
            if expected_owner is not None
            else ""
        )
        params: list[object] = [
            _iso(current),
            normalized_reservation,
            normalized_owner_id,
        ]
        if expected_owner is not None:
            params.append(expected_owner)
        with self.sessions.transaction(immediate=True) as connection:
            cursor = connection.execute(
                f"""
                UPDATE attachments
                SET reservation_id = NULL, reservation_owner = NULL,
                    reserved_at = NULL, reserved_until = NULL,
                    turn_position = NULL, updated_at = ?
                WHERE reservation_id = ?
                  AND owner_id = ?
                  AND status = 'confirmed'
                  AND session_id IS NULL
                  AND turn_id IS NULL
                  {owner_clause}
                """,
                tuple(params),
            )
        return max(cursor.rowcount, 0)

    def release_expired_reservations(
        self,
        *,
        owner_id: str | None = None,
        now: datetime | None = None,
        limit: int = 100,
    ) -> int:
        if limit <= 0:
            raise ValueError("limit 必须大于 0")
        current = self._utc(now)
        legacy_cutoff = self._legacy_lease_cutoff(current)
        owner_clause = ""
        params: list[object] = [_iso(current)]
        if owner_id is not None:
            owner_clause = "AND owner_id = ?"
            params.append(_uuid(owner_id))
        params.extend([_iso(current), _iso(legacy_cutoff), int(limit)])
        with self.sessions.transaction(immediate=True) as connection:
            cursor = connection.execute(
                f"""
                UPDATE attachments
                SET reservation_id = NULL,
                    reservation_owner = NULL,
                    reserved_at = NULL,
                    reserved_until = NULL,
                    turn_position = NULL,
                    updated_at = ?
                WHERE id IN (
                    SELECT id
                    FROM attachments
                    WHERE status = 'confirmed'
                      AND session_id IS NULL
                      AND turn_id IS NULL
                      AND reservation_id IS NOT NULL
                      {owner_clause}
                      AND (
                        (reserved_until IS NOT NULL AND reserved_until <= ?)
                        OR (
                            reserved_until IS NULL
                            AND reserved_at IS NOT NULL
                            AND reserved_at <= ?
                        )
                      )
                    ORDER BY COALESCE(reserved_until, reserved_at), id
                    LIMIT ?
                )
                """,
                tuple(params),
            )
        return max(cursor.rowcount, 0)

    def bind_reserved(
        self,
        reservation_id: str,
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
        session_id: str,
        turn_id: str,
        expected_ids: Sequence[str],
        reservation_owner: str | None = None,
        now: datetime | None = None,
    ) -> list[AttachmentRecord]:
        normalized_ids = _attachment_ids(expected_ids)
        return self.sessions.bind_reserved_attachments(
            AttachmentBindingCommand(
                reservation_id=_uuid(reservation_id),
                attachment_ids=normalized_ids,
                reservation_owner=reservation_owner,
            ),
            owner_id=owner_id,
            session_id=session_id,
            turn_id=turn_id,
            now=now,
        )

    def list_for_turn(
        self,
        turn_id: str,
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
    ) -> list[AttachmentRecord]:
        normalized_turn_id = _uuid(turn_id)
        normalized_owner_id = _uuid(owner_id)
        current = self._utc(None)
        with self.sessions.transaction() as connection:
            rows = connection.execute(
                """
                SELECT attachments.*
                FROM attachments
                JOIN sessions
                  ON sessions.id = attachments.session_id
                 AND sessions.owner_id = attachments.owner_id
                WHERE attachments.turn_id = ?
                  AND attachments.owner_id = ?
                  AND attachments.status = 'bound'
                  AND (? OR sessions.expires_at > ?)
                ORDER BY attachments.turn_position, attachments.id
                """,
                (
                    normalized_turn_id,
                    normalized_owner_id,
                    self.sessions.retain_expired,
                    _iso(current),
                ),
            ).fetchall()
        return [attachment_record_from_row(row) for row in rows]

    def delete(
        self,
        attachment_id: str,
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
        now: datetime | None = None,
    ) -> None:
        normalized_id = _uuid(attachment_id)
        normalized_owner_id = _uuid(owner_id)
        current = self._utc(now)
        legacy_cutoff = self._legacy_lease_cutoff(current)
        with self.sessions.transaction(immediate=True) as connection:
            record = self._require_record(
                connection,
                normalized_id,
                normalized_owner_id,
            )
            if record.status == "bound" or self._reservation_is_active(record, current):
                raise AttachmentStateConflictError(
                    "attachment_already_bound"
                )
            cursor = connection.execute(
                """
                DELETE FROM attachments
                WHERE id = ?
                  AND owner_id = ?
                  AND status <> 'bound'
                  AND (
                    reservation_id IS NULL
                    OR (reserved_until IS NOT NULL AND reserved_until <= ?)
                    OR (
                        reserved_until IS NULL
                        AND reserved_at IS NOT NULL
                        AND reserved_at <= ?
                    )
                  )
                """,
                (
                    normalized_id,
                    normalized_owner_id,
                    _iso(current),
                    _iso(legacy_cutoff),
                ),
            )
            if cursor.rowcount != 1:
                raise AttachmentStateConflictError(
                    "attachment_already_bound"
                )

    def purge_expired(
        self,
        *,
        owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
        now: datetime | None = None,
        limit: int = 100,
    ) -> int:
        if limit <= 0:
            raise ValueError("limit 必须大于 0")
        normalized_owner_id = _uuid(owner_id)
        current = self._utc(now)
        legacy_cutoff = self._legacy_lease_cutoff(current)
        with self.sessions.transaction(immediate=True) as connection:
            connection.execute(
                """
                UPDATE attachments
                SET reservation_id = NULL,
                    reservation_owner = NULL,
                    reserved_at = NULL,
                    reserved_until = NULL,
                    turn_position = NULL,
                    updated_at = ?
                WHERE id IN (
                    SELECT id
                    FROM attachments
                    WHERE owner_id = ?
                      AND status = 'confirmed'
                      AND session_id IS NULL
                      AND turn_id IS NULL
                      AND reservation_id IS NOT NULL
                      AND expires_at > ?
                      AND (
                        (reserved_until IS NOT NULL AND reserved_until <= ?)
                        OR (
                            reserved_until IS NULL
                            AND reserved_at IS NOT NULL
                            AND reserved_at <= ?
                        )
                      )
                    ORDER BY COALESCE(reserved_until, reserved_at), id
                    LIMIT ?
                )
                """,
                (
                    _iso(current),
                    normalized_owner_id,
                    _iso(current),
                    _iso(current),
                    _iso(legacy_cutoff),
                    int(limit),
                ),
            )
            cursor = connection.execute(
                """
                DELETE FROM attachments
                WHERE id IN (
                    SELECT id
                    FROM attachments
                    WHERE owner_id = ?
                      AND session_id IS NULL
                      AND expires_at <= ?
                      AND (
                        reservation_id IS NULL
                        OR (reserved_until IS NOT NULL AND reserved_until <= ?)
                        OR (
                            reserved_until IS NULL
                            AND reserved_at IS NOT NULL
                            AND reserved_at <= ?
                        )
                      )
                    ORDER BY expires_at, id
                    LIMIT ?
                )
                """,
                (
                    normalized_owner_id,
                    _iso(current),
                    _iso(current),
                    _iso(legacy_cutoff),
                    int(limit),
                ),
            )
        return max(cursor.rowcount, 0)

    def fail_stale_processing(
        self,
        *,
        owner_id: str | None = None,
        now: datetime | None = None,
        limit: int = 100,
    ) -> int:
        if limit <= 0:
            raise ValueError("limit 必须大于 0")
        current = self._utc(now)
        owner_clause = ""
        params: list[object] = [_iso(current)]
        if owner_id is not None:
            owner_clause = "AND owner_id = ?"
            params.append(_uuid(owner_id))
        params.append(int(limit))
        with self.sessions.transaction(immediate=True) as connection:
            cursor = connection.execute(
                f"""
                UPDATE attachments
                SET status = 'failed',
                    page_count = NULL,
                    extraction_method = NULL,
                    extracted_blocks_json = '[]',
                    confirmed_text = NULL,
                    warnings_json = '[]',
                    error_code = 'attachment_service_unavailable',
                    updated_at = ?
                WHERE id IN (
                    SELECT id
                    FROM attachments
                    WHERE status IN ('processing', 'review_required')
                      {owner_clause}
                    ORDER BY created_at, id
                    LIMIT ?
                )
                """,
                tuple(params),
            )
        return max(cursor.rowcount, 0)

    @staticmethod
    def _require_record(
        connection: Any,
        attachment_id: str,
        owner_id: str,
    ) -> AttachmentRecord:
        row = connection.execute(
            """
            SELECT * FROM attachments
            WHERE id = ? AND owner_id = ?
            """,
            (attachment_id, owner_id),
        ).fetchone()
        if row is None:
            raise AttachmentNotFoundError()
        return attachment_record_from_row(row)

    def _records_by_ids(
        self,
        connection: Any,
        attachment_ids: tuple[str, ...],
        owner_id: str,
    ) -> list[AttachmentRecord]:
        placeholders = ", ".join("?" for _ in attachment_ids)
        rows = connection.execute(
            f"""
            SELECT *
            FROM attachments
            WHERE owner_id = ?
              AND id IN ({placeholders})
            """,
            (owner_id, *attachment_ids),
        ).fetchall()
        by_id = {
            record.id: record
            for record in (
                attachment_record_from_row(row)
                for row in rows
            )
        }
        if any(attachment_id not in by_id for attachment_id in attachment_ids):
            raise AttachmentNotFoundError()
        return [by_id[attachment_id] for attachment_id in attachment_ids]

    @staticmethod
    def _require_unexpired(
        record: AttachmentRecord,
        now: datetime,
    ) -> None:
        if record.expires_at is not None and record.expires_at <= now:
            raise AttachmentNotFoundError()

    def _legacy_lease_cutoff(self, now: datetime) -> datetime:
        return now - timedelta(seconds=self.reservation_lease_seconds)

    def _reservation_is_active(
        self,
        record: AttachmentRecord,
        now: datetime,
    ) -> bool:
        if record.reservation_id is None:
            return False
        if record.reserved_until is not None:
            return record.reserved_until > now
        if record.reserved_at is not None:
            return record.reserved_at > self._legacy_lease_cutoff(now)
        return False

    def _utc(self, value: datetime | None) -> datetime:
        current = value or self._now()
        if current.tzinfo is None:
            raise ValueError("时间必须包含时区")
        return current.astimezone(UTC)


def _required_text(value: object, max_length: int) -> str:
    normalized = str(value).strip()
    if not normalized:
        raise ValueError("文本不能为空")
    if len(normalized) > max_length:
        raise ValueError(f"文本长度不能超过 {max_length}")
    return normalized


def _transition(
    record: AttachmentRecord,
    **changes: Any,
) -> AttachmentRecord:
    values = record.model_dump()
    values.update(changes)
    return AttachmentRecord.model_validate(values)


def _attachment_ids(values: Sequence[str]) -> tuple[str, ...]:
    if isinstance(values, (str, bytes, bytearray)):
        raise TypeError("附件 ID 必须是序列")
    normalized = tuple(_uuid(value) for value in values)
    if not normalized:
        raise ValueError("至少需要一个附件 ID")
    if len(normalized) > 3:
        raise AttachmentResourceLimitError("attachment_count_exceeded")
    if len(normalized) != len(set(normalized)):
        raise ValueError("附件 ID 不得重复")
    return normalized


def _uuid(value: object | None) -> str:
    if value is None:
        return str(uuid4())
    try:
        return str(UUID(str(value)))
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError("ID 必须是有效 UUID") from exc


def _blocks_json(blocks: Sequence[ExtractionBlock]) -> str:
    return _json_array(
        [block.model_dump(mode="json") for block in blocks]
    )


def _json_array(values: Sequence[Any]) -> str:
    return json.dumps(
        list(values),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _required_datetime(value: datetime | None) -> datetime:
    if value is None:
        raise RuntimeError("附件草稿缺少有效期")
    return value


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()
