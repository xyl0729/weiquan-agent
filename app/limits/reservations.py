from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable, Sequence
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import and_, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Engine

from app.agent.errors import SafeApplicationError
from app.limits.quota import (
    QuotaBucketSpec,
    QuotaExceededError,
    QuotaKind,
    QuotaReservation,
    RegisteredQuotaStatus,
    TrialQuotaStatus,
)


BEIJING = ZoneInfo("Asia/Shanghai")
STALE_AFTER = timedelta(minutes=5)
active_token_quota: ContextVar[tuple['QuotaService', str] | None] = ContextVar('token_quota', default=None)


@contextmanager
def token_quota_scope(service: 'QuotaService', user_id: str | None):
    token = active_token_quota.set((service, user_id) if user_id is not None else None)
    try:
        yield
    finally:
        active_token_quota.reset(token)


# Collect only calls made by this operation. asyncio.to_thread copies the context.
_attempt_ids: ContextVar[list[str] | None] = ContextVar('quota_attempt_ids', default=None)
FAILED_REQUEST_CREDIT_LIMIT = 50_000


@asynccontextmanager
async def account_billing(service: 'QuotaService', user_id: str | None):
    attempts: list[str] = []
    token = _attempt_ids.set(attempts if user_id else None)
    try:
        with token_quota_scope(service, user_id):
            yield
    except SafeApplicationError as exc:
        if user_id and attempts and exc.code in {
            'content_review_required', 'content_review_unavailable',
            'daily_token_quota_exceeded', 'platform_token_quota_exceeded',
        }:
            try:
                await asyncio.shield(asyncio.to_thread(service.credit_failed_attempts, user_id, attempts))
            except Exception:
                logging.getLogger("weiquan.provider").error("provider.quota_credit_failed")
        raise
    finally:
        _attempt_ids.reset(token)


class QuotaStore(Protocol):
    def credit_failed(self, account: QuotaBucketSpec, reservation_ids: list[str], *, now: datetime) -> int: ...

    def reserve(
        self,
        *,
        kind: QuotaKind,
        subject_id: str,
        logical_call_id: str,
        buckets: Sequence[QuotaBucketSpec],
        now: datetime,
        amount: int = 1,
        unit: Literal['calls', 'tokens'] = 'calls',
    ) -> QuotaReservation: ...

    def mark_request_sent(
        self,
        reservation_id: str,
        *,
        now: datetime,
    ) -> QuotaReservation: ...

    def transition(
        self,
        reservation_id: str,
        *,
        target: str,
        now: datetime,
        amount: int | None = None,
    ) -> QuotaReservation: ...

    def reconcile(
        self,
        reservation_id: str,
        *,
        actual_tokens: int,
        now: datetime,
    ) -> QuotaReservation: ...

    def list_reconcile_pending(
        self,
        *,
        limit: int = 100,
    ) -> list[QuotaReservation]: ...

    def get_reservation(
        self,
        reservation_id: str,
    ) -> QuotaReservation: ...

    def bucket_count(self, spec: QuotaBucketSpec) -> int: ...

    def bucket_usage(self, spec: QuotaBucketSpec) -> tuple[int, int]: ...

    def bucket_reconcile_pending(self, spec: QuotaBucketSpec) -> int: ...

    def recover_stale(
        self,
        *,
        cutoff: datetime,
        now: datetime,
        limit: int = 100,
    ) -> int: ...


def _is_platform_bucket_key(key: tuple[str, str, str]) -> bool:
    return key[0] == "registered_token_day" and key[1] == "platform"


class InMemoryQuotaStore:
    def __init__(self) -> None:
        self._counts: dict[tuple[str, str, str], int] = {}
        self._reservations: dict[str, QuotaReservation] = {}
        self._logical: dict[tuple[str, str, str], str] = {}
        self._lock = threading.RLock()

    def reserve(
        self,
        *,
        kind: QuotaKind,
        subject_id: str,
        logical_call_id: str,
        buckets: Sequence[QuotaBucketSpec],
        now: datetime,
        amount: int = 1,
        unit: Literal['calls', 'tokens'] = 'calls',
    ) -> QuotaReservation:
        current = _utc(now)
        logical_key = (kind, subject_id, logical_call_id)
        ordered = tuple(sorted(buckets, key=lambda item: item.key))
        with self._lock:
            existing_id = self._logical.get(logical_key)
            if existing_id is not None:
                return self._reservations[existing_id]
            for spec in ordered:
                if self._counts.get(spec.key, 0) + (spec.admission_tokens or amount) > spec.limit:
                    raise QuotaExceededError(spec.exceeded_code)
            reservation = QuotaReservation(
                id=str(uuid4()),
                kind=kind,
                subject_id=subject_id,
                logical_call_id=logical_call_id,
                status="reserved",
                amount=amount, unit=unit,
                request_sent=False,
                bucket_keys=tuple(spec.key for spec in ordered),
                created_at=current,
                updated_at=current,
            )
            self._reservations[reservation.id] = reservation
            self._logical[logical_key] = reservation.id
            for spec in ordered:
                self._counts[spec.key] = self._counts.get(spec.key, 0) + amount
            return reservation

    def mark_request_sent(
        self,
        reservation_id: str,
        *,
        now: datetime,
    ) -> QuotaReservation:
        current = _utc(now)
        with self._lock:
            existing = self._reservations[reservation_id]
            if existing.status != "reserved" or existing.request_sent:
                return existing
            changed = existing.model_copy(
                update={"request_sent": True, "updated_at": current}
            )
            self._reservations[reservation_id] = changed
            return changed

    def transition(
        self,
        reservation_id: str,
        *,
        target: str,
        now: datetime,
        amount: int | None = None,
    ) -> QuotaReservation:
        if target not in {"succeeded", "refunded", "reconcile_pending"}:
            raise ValueError("配额预留目标状态无效")
        if amount is not None and (isinstance(amount, bool) or amount < 0):
            raise ValueError("配额结算数量不能为负数")
        current = _utc(now)
        with self._lock:
            existing = self._reservations[reservation_id]
            if existing.status != "reserved":
                return existing
            if target == "reconcile_pending":
                for key in existing.bucket_keys:
                    if not _is_platform_bucket_key(key):
                        self._counts[key] -= existing.amount
                changed = existing.model_copy(
                    update={
                        "status": "reconcile_pending",
                        "request_sent": True,
                        "updated_at": current,
                    }
                )
                self._reservations[reservation_id] = changed
                return changed
            settled = 0 if target == 'refunded' else existing.amount if amount is None else amount
            for key in existing.bucket_keys:
                self._counts[key] += settled - existing.amount
            changed = existing.model_copy(
                update={"status": target, "updated_at": current, "amount": settled}
            )
            self._reservations[reservation_id] = changed
            return changed

    def reconcile(
        self,
        reservation_id: str,
        *,
        actual_tokens: int,
        now: datetime,
    ) -> QuotaReservation:
        if isinstance(actual_tokens, bool) or actual_tokens < 0:
            raise ValueError("核账 token 数不能为负数")
        current = _utc(now)
        with self._lock:
            existing = self._reservations[reservation_id]
            if existing.status != "reconcile_pending":
                return existing
            target_status = "succeeded" if actual_tokens > 0 else "refunded"
            for key in existing.bucket_keys:
                if _is_platform_bucket_key(key):
                    self._counts[key] = max(
                        0,
                        self._counts.get(key, 0) + actual_tokens - existing.amount,
                    )
            changed = existing.model_copy(
                update={
                    "status": target_status,
                    "amount": actual_tokens,
                    "updated_at": current,
                }
            )
            self._reservations[reservation_id] = changed
            return changed

    def list_reconcile_pending(
        self,
        *,
        limit: int = 100,
    ) -> list[QuotaReservation]:
        if limit <= 0:
            raise ValueError("limit 必须大于 0")
        with self._lock:
            pending = [
                reservation
                for reservation in self._reservations.values()
                if reservation.status == "reconcile_pending"
            ]
            pending.sort(key=lambda item: (item.created_at, item.id))
            return pending[:limit]

    def get_reservation(
        self,
        reservation_id: str,
    ) -> QuotaReservation:
        with self._lock:
            return self._reservations[reservation_id]

    def credit_failed(self, account, reservation_ids, *, now):
        credit_key = ('failed_request_credit_day', account.subject_key, account.period_key)
        with self._lock:
            eligible = [
                r for rid in set(reservation_ids)
                if (r := self._reservations.get(rid)) is not None
                and r.status == 'succeeded' and r.unit == 'tokens'
                and account.key in r.bucket_keys and credit_key not in r.bucket_keys
            ]
            credited = self._counts.get(credit_key, 0)
            amount = min(sum(r.amount for r in eligible), FAILED_REQUEST_CREDIT_LIMIT - credited)
            if amount <= 0:
                return 0
            self._counts[account.key] -= amount
            self._counts[credit_key] = credited + amount
            for r in eligible:
                self._reservations[r.id] = r.model_copy(update={'bucket_keys': (*r.bucket_keys, credit_key)})
            return amount

    def bucket_count(self, spec: QuotaBucketSpec) -> int:
        with self._lock:
            return self._counts.get(spec.key, 0)

    def bucket_usage(self, spec: QuotaBucketSpec) -> tuple[int, int]:
        with self._lock:
            reserved = sum(r.amount for r in self._reservations.values()
                if r.status == 'reserved' and spec.key in r.bucket_keys)
            return self._counts.get(spec.key, 0), reserved

    def bucket_reconcile_pending(self, spec: QuotaBucketSpec) -> int:
        with self._lock:
            return sum(
                r.amount
                for r in self._reservations.values()
                if r.status == "reconcile_pending" and spec.key in r.bucket_keys
            )

    def recover_stale(
        self,
        *,
        cutoff: datetime,
        now: datetime,
        limit: int = 100,
    ) -> int:
        stale_cutoff = _utc(cutoff)
        with self._lock:
            stale = [
                reservation
                for reservation in self._reservations.values()
                if (
                    reservation.status == "reserved"
                    and reservation.unit in {"calls", "tokens"}
                    and reservation.created_at < stale_cutoff
                )
            ][:limit]
            for reservation in stale:
                target = (
                    "reconcile_pending"
                    if reservation.unit == "tokens" and reservation.request_sent
                    else "refunded"
                )
                self.transition(
                    reservation.id,
                    target=target,
                    now=now,
                )
            return len(stale)


class PostgresQuotaStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def reserve(
        self,
        *,
        kind: QuotaKind,
        subject_id: str,
        logical_call_id: str,
        buckets: Sequence[QuotaBucketSpec],
        now: datetime,
        amount: int = 1,
        unit: Literal['calls', 'tokens'] = 'calls',
    ) -> QuotaReservation:
        from app.db.tables import (
            quota_buckets,
            quota_reservation_buckets,
            quota_reservations,
        )

        current = _utc(now)
        ordered = tuple(sorted(buckets, key=lambda item: item.key))
        reservation_id = str(uuid4())
        with self._engine.begin() as connection:
            existing = connection.execute(
                select(quota_reservations)
                .where(
                    quota_reservations.c.kind == kind,
                    quota_reservations.c.subject_id == subject_id,
                    quota_reservations.c.logical_call_id
                    == logical_call_id,
                )
                .with_for_update()
            ).mappings().first()
            if existing is not None:
                return self._reservation_from_row(
                    connection,
                    existing,
                )

            for spec in ordered:
                connection.execute(
                    pg_insert(quota_buckets)
                    .values(
                        id=str(uuid4()),
                        bucket_type=spec.bucket_type,
                        subject_key=spec.subject_key,
                        period_key=spec.period_key,
                        used_count=0,
                        limit_count=spec.limit,
                        resets_at=spec.resets_at,
                        updated_at=current,
                    )
                    .on_conflict_do_nothing(
                        index_elements=[
                            quota_buckets.c.bucket_type,
                            quota_buckets.c.subject_key,
                            quota_buckets.c.period_key,
                        ]
                    )
                )

            predicates = [
                and_(
                    quota_buckets.c.bucket_type == spec.bucket_type,
                    quota_buckets.c.subject_key == spec.subject_key,
                    quota_buckets.c.period_key == spec.period_key,
                )
                for spec in ordered
            ]
            locked_rows = connection.execute(
                select(quota_buckets)
                .where(_or_all(predicates))
                .order_by(
                    quota_buckets.c.bucket_type,
                    quota_buckets.c.subject_key,
                    quota_buckets.c.period_key,
                )
                .with_for_update()
            ).mappings().all()
            by_key = {
                (
                    str(row["bucket_type"]),
                    str(row["subject_key"]),
                    str(row["period_key"]),
                ): row
                for row in locked_rows
            }
            for spec in ordered:
                row = by_key[spec.key]
                if int(row["used_count"]) + (spec.admission_tokens or amount) > spec.limit:
                    raise QuotaExceededError(spec.exceeded_code)

            inserted = connection.execute(
                pg_insert(quota_reservations)
                .values(
                    id=reservation_id,
                    kind=kind,
                    subject_id=subject_id,
                    logical_call_id=logical_call_id,
                    status="reserved",
                    amount=amount, unit=unit,
                    request_sent=False,
                    created_at=current,
                    updated_at=current,
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        quota_reservations.c.kind,
                        quota_reservations.c.subject_id,
                        quota_reservations.c.logical_call_id,
                    ]
                )
                .returning(quota_reservations.c.id)
            ).scalar_one_or_none()
            if inserted is None:
                duplicate = connection.execute(
                    select(quota_reservations).where(
                        quota_reservations.c.kind == kind,
                        quota_reservations.c.subject_id == subject_id,
                        quota_reservations.c.logical_call_id
                        == logical_call_id,
                    )
                ).mappings().one()
                return self._reservation_from_row(
                    connection,
                    duplicate,
                )

            for spec in ordered:
                row = by_key[spec.key]
                connection.execute(
                    update(quota_buckets)
                    .where(quota_buckets.c.id == row["id"])
                    .values(
                        used_count=quota_buckets.c.used_count + amount,
                        limit_count=spec.limit,
                        resets_at=spec.resets_at,
                        updated_at=current,
                    )
                )
                connection.execute(
                    insert(quota_reservation_buckets).values(
                        reservation_id=reservation_id,
                        bucket_id=row["id"],
                    )
                )
            return QuotaReservation(
                id=reservation_id,
                kind=kind,
                subject_id=subject_id,
                logical_call_id=logical_call_id,
                status="reserved",
                amount=amount, unit=unit,
                request_sent=False,
                bucket_keys=tuple(spec.key for spec in ordered),
                created_at=current,
                updated_at=current,
            )

    def mark_request_sent(
        self,
        reservation_id: str,
        *,
        now: datetime,
    ) -> QuotaReservation:
        from app.db.tables import quota_reservations

        current = _utc(now)
        with self._engine.begin() as connection:
            row = connection.execute(
                select(quota_reservations)
                .where(quota_reservations.c.id == reservation_id)
                .with_for_update()
            ).mappings().one()
            if row["status"] != "reserved" or bool(row.get("request_sent")):
                return self._reservation_from_row(connection, row)
            connection.execute(
                update(quota_reservations)
                .where(
                    quota_reservations.c.id == reservation_id,
                    quota_reservations.c.status == "reserved",
                )
                .values(request_sent=True, updated_at=current)
            )
            values = dict(row)
            values["request_sent"] = True
            values["updated_at"] = current
            return self._reservation_from_row(connection, values)

    def transition(
        self,
        reservation_id: str,
        *,
        target: str,
        now: datetime,
        amount: int | None = None,
    ) -> QuotaReservation:
        if target not in {"succeeded", "refunded", "reconcile_pending"}:
            raise ValueError("配额预留目标状态无效")
        if amount is not None and (isinstance(amount, bool) or amount < 0):
            raise ValueError("配额结算数量不能为负数")
        from app.db.tables import (
            quota_buckets,
            quota_reservation_buckets,
            quota_reservations,
        )

        current = _utc(now)
        with self._engine.begin() as connection:
            row = connection.execute(
                select(quota_reservations)
                .where(quota_reservations.c.id == reservation_id)
                .with_for_update()
            ).mappings().one()
            if row["status"] != "reserved":
                return self._reservation_from_row(connection, row)
            linked = connection.execute(
                select(quota_buckets)
                .join(
                    quota_reservation_buckets,
                    quota_reservation_buckets.c.bucket_id
                    == quota_buckets.c.id,
                )
                .where(
                    quota_reservation_buckets.c.reservation_id
                    == reservation_id
                )
                .order_by(
                    quota_buckets.c.bucket_type,
                    quota_buckets.c.subject_key,
                    quota_buckets.c.period_key,
                )
                .with_for_update()
            ).mappings().all()
            if target == "reconcile_pending":
                for bucket in linked:
                    key = (
                        str(bucket["bucket_type"]),
                        str(bucket["subject_key"]),
                        str(bucket["period_key"]),
                    )
                    if not _is_platform_bucket_key(key):
                        connection.execute(
                            update(quota_buckets)
                            .where(quota_buckets.c.id == bucket["id"])
                            .values(
                                used_count=quota_buckets.c.used_count
                                - row["amount"],
                                updated_at=current,
                            )
                        )
                connection.execute(
                    update(quota_reservations)
                    .where(quota_reservations.c.id == reservation_id)
                    .values(
                        status="reconcile_pending",
                        request_sent=True,
                        updated_at=current,
                    )
                )
                values = dict(row)
                values["status"] = "reconcile_pending"
                values["request_sent"] = True
                values["updated_at"] = current
                return self._reservation_from_values(values, linked)
            settled = 0 if target == 'refunded' else row['amount'] if amount is None else amount
            for bucket in linked:
                connection.execute(update(quota_buckets).where(quota_buckets.c.id == bucket['id']).values(
                    used_count=quota_buckets.c.used_count + settled - row['amount'], updated_at=current))
            connection.execute(
                update(quota_reservations)
                .where(quota_reservations.c.id == reservation_id)
                .values(status=target, updated_at=current, amount=settled)
            )
            values = dict(row)
            values["status"] = target
            values["updated_at"] = current
            values['amount'] = settled
            return self._reservation_from_values(values, linked)

    def reconcile(
        self,
        reservation_id: str,
        *,
        actual_tokens: int,
        now: datetime,
    ) -> QuotaReservation:
        if isinstance(actual_tokens, bool) or actual_tokens < 0:
            raise ValueError("核账 token 数不能为负数")
        from app.db.tables import (
            quota_buckets,
            quota_reservation_buckets,
            quota_reservations,
        )

        current = _utc(now)
        with self._engine.begin() as connection:
            row = connection.execute(
                select(quota_reservations)
                .where(quota_reservations.c.id == reservation_id)
                .with_for_update()
            ).mappings().one()
            if row["status"] != "reconcile_pending":
                return self._reservation_from_row(connection, row)
            linked = connection.execute(
                select(quota_buckets)
                .join(
                    quota_reservation_buckets,
                    quota_reservation_buckets.c.bucket_id
                    == quota_buckets.c.id,
                )
                .where(
                    quota_reservation_buckets.c.reservation_id
                    == reservation_id
                )
                .order_by(
                    quota_buckets.c.bucket_type,
                    quota_buckets.c.subject_key,
                    quota_buckets.c.period_key,
                )
                .with_for_update()
            ).mappings().all()
            target_status = "succeeded" if actual_tokens > 0 else "refunded"
            for bucket in linked:
                key = (
                    str(bucket["bucket_type"]),
                    str(bucket["subject_key"]),
                    str(bucket["period_key"]),
                )
                if _is_platform_bucket_key(key):
                    connection.execute(
                        update(quota_buckets)
                        .where(quota_buckets.c.id == bucket["id"])
                        .values(
                            used_count=quota_buckets.c.used_count
                            + actual_tokens
                            - row["amount"],
                            updated_at=current,
                        )
                    )
            connection.execute(
                update(quota_reservations)
                .where(quota_reservations.c.id == reservation_id)
                .values(
                    status=target_status,
                    amount=actual_tokens,
                    updated_at=current,
                )
            )
            values = dict(row)
            values["status"] = target_status
            values["amount"] = actual_tokens
            values["updated_at"] = current
            return self._reservation_from_values(values, linked)

    def list_reconcile_pending(
        self,
        *,
        limit: int = 100,
    ) -> list[QuotaReservation]:
        if limit <= 0:
            raise ValueError("limit 必须大于 0")
        from app.db.tables import quota_reservations

        with self._engine.connect() as connection:
            rows = connection.execute(
                select(quota_reservations)
                .where(quota_reservations.c.status == "reconcile_pending")
                .order_by(
                    quota_reservations.c.created_at,
                    quota_reservations.c.id,
                )
                .limit(int(limit))
            ).mappings().all()
            return [
                self._reservation_from_row(connection, row)
                for row in rows
            ]

    def get_reservation(
        self,
        reservation_id: str,
    ) -> QuotaReservation:
        from app.db.tables import quota_reservations

        with self._engine.connect() as connection:
            row = connection.execute(
                select(quota_reservations).where(
                    quota_reservations.c.id == reservation_id
                )
            ).mappings().one()
            return self._reservation_from_row(connection, row)

    def credit_failed(self, account, reservation_ids, *, now):
        from app.db.tables import quota_buckets as buckets, quota_reservations as calls
        from app.db.tables import quota_reservation_buckets as links

        # Serialize with reservations and other credits for the same user and day.
        with self._engine.begin() as connection:
            day = select(buckets).where(
                buckets.c.subject_key == account.subject_key,
                buckets.c.period_key == account.period_key,
            ).with_for_update()
            personal = connection.execute(day.where(
                buckets.c.bucket_type == account.bucket_type
            )).mappings().first()
            if personal is None:
                return 0
            credit_type = 'failed_request_credit_day'
            credit = connection.execute(day.where(
                buckets.c.bucket_type == credit_type
            )).mappings().first()
            credit_id = credit['id'] if credit else str(uuid4())
            credited = credit['used_count'] if credit else 0
            # A second link marks each settled attempt once. Original usage and
            # platform charges stay auditable, including partially capped credits.
            marked = select(links.c.reservation_id).where(links.c.bucket_id == credit_id)
            eligible = connection.execute(
                select(calls.c.id, calls.c.amount).join(links, links.c.reservation_id == calls.c.id)
                .where(links.c.bucket_id == personal['id'], calls.c.id.in_(reservation_ids),
                       calls.c.status == 'succeeded', calls.c.unit == 'tokens',
                       calls.c.id.not_in(marked))
            ).all()
            amount = min(sum(row.amount for row in eligible), FAILED_REQUEST_CREDIT_LIMIT - credited)
            if amount <= 0:
                return 0
            if credit:
                connection.execute(update(buckets).where(buckets.c.id == credit_id)
                                   .values(used_count=credited + amount, updated_at=now))
            else:
                connection.execute(insert(buckets).values(
                    id=credit_id, bucket_type=credit_type, subject_key=account.subject_key,
                    period_key=account.period_key, resets_at=account.resets_at,
                    used_count=amount, limit_count=FAILED_REQUEST_CREDIT_LIMIT, updated_at=now,
                ))
            connection.execute(insert(links), [
                dict(reservation_id=row.id, bucket_id=credit_id) for row in eligible
            ])
            connection.execute(update(buckets).where(buckets.c.id == personal['id'])
                               .values(used_count=personal['used_count'] - amount, updated_at=now))
            return amount

    def bucket_count(self, spec: QuotaBucketSpec) -> int:
        from app.db.tables import quota_buckets

        with self._engine.connect() as connection:
            value = connection.execute(
                select(quota_buckets.c.used_count).where(
                    quota_buckets.c.bucket_type == spec.bucket_type,
                    quota_buckets.c.subject_key == spec.subject_key,
                    quota_buckets.c.period_key == spec.period_key,
                )
            ).scalar_one_or_none()
        return int(value or 0)

    def bucket_usage(self, spec: QuotaBucketSpec) -> tuple[int, int]:
        from sqlalchemy import case, func
        from app.db.tables import quota_buckets, quota_reservations, quota_reservation_buckets
        with self._engine.connect() as connection:
            row = connection.execute(select(quota_buckets.c.used_count,
                func.sum(case((quota_reservations.c.status == 'reserved', quota_reservations.c.amount), else_=0)))
                .select_from(quota_buckets)
                .outerjoin(quota_reservation_buckets, quota_buckets.c.id == quota_reservation_buckets.c.bucket_id)
                .outerjoin(quota_reservations, quota_reservation_buckets.c.reservation_id == quota_reservations.c.id)
                .where(
                    quota_buckets.c.bucket_type == spec.bucket_type,
                    quota_buckets.c.subject_key == spec.subject_key,
                    quota_buckets.c.period_key == spec.period_key)
                .group_by(quota_buckets.c.id)).first()
            return (int(row[0]), int(row[1] or 0)) if row else (0, 0)

    def bucket_reconcile_pending(self, spec: QuotaBucketSpec) -> int:
        from sqlalchemy import func
        from app.db.tables import (
            quota_buckets,
            quota_reservation_buckets,
            quota_reservations,
        )

        with self._engine.connect() as connection:
            value = connection.execute(
                select(
                    func.coalesce(func.sum(quota_reservations.c.amount), 0)
                )
                .select_from(quota_buckets)
                .join(
                    quota_reservation_buckets,
                    quota_buckets.c.id
                    == quota_reservation_buckets.c.bucket_id,
                )
                .join(
                    quota_reservations,
                    quota_reservation_buckets.c.reservation_id
                    == quota_reservations.c.id,
                )
                .where(
                    quota_buckets.c.bucket_type == spec.bucket_type,
                    quota_buckets.c.subject_key == spec.subject_key,
                    quota_buckets.c.period_key == spec.period_key,
                    quota_reservations.c.status == "reconcile_pending",
                )
            ).scalar_one()
        return int(value or 0)

    def recover_stale(
        self,
        *,
        cutoff: datetime,
        now: datetime,
        limit: int = 100,
    ) -> int:
        from app.db.tables import quota_reservations

        with self._engine.connect() as connection:
            rows = connection.execute(
                select(
                    quota_reservations.c.id,
                    quota_reservations.c.unit,
                    quota_reservations.c.request_sent,
                )
                .where(
                    quota_reservations.c.status == "reserved",
                    quota_reservations.c.unit.in_(("calls", "tokens")),
                    quota_reservations.c.created_at < _utc(cutoff),
                )
                .order_by(quota_reservations.c.created_at)
                .limit(limit)
            ).mappings().all()
        recovered = 0
        for row in rows:
            target = (
                "reconcile_pending"
                if row["unit"] == "tokens" and bool(row["request_sent"])
                else "refunded"
            )
            changed = self.transition(
                str(row["id"]),
                target=target,
                now=now,
            )
            if changed.status == target:
                recovered += 1
        return recovered

    @staticmethod
    def _reservation_from_row(
        connection: object,
        row: object,
    ) -> QuotaReservation:
        from app.db.tables import (
            quota_buckets,
            quota_reservation_buckets,
        )

        values = dict(row)  # type: ignore[arg-type]
        linked = connection.execute(  # type: ignore[union-attr]
            select(quota_buckets)
            .join(
                quota_reservation_buckets,
                quota_reservation_buckets.c.bucket_id
                == quota_buckets.c.id,
            )
            .where(
                quota_reservation_buckets.c.reservation_id
                == values["id"]
            )
            .order_by(
                quota_buckets.c.bucket_type,
                quota_buckets.c.subject_key,
                quota_buckets.c.period_key,
            )
        ).mappings().all()
        return PostgresQuotaStore._reservation_from_values(
            values,
            linked,
        )

    @staticmethod
    def _reservation_from_values(
        values: dict[str, object],
        linked: Sequence[object],
    ) -> QuotaReservation:
        return QuotaReservation(
            id=str(values["id"]),
            kind=str(values["kind"]),
            subject_id=str(values["subject_id"]),
            logical_call_id=str(values["logical_call_id"]),
            status=str(values["status"]),
            amount=int(values['amount']), unit=values['unit'],
            request_sent=bool(values.get("request_sent", False)),
            bucket_keys=tuple(
                (
                    str(dict(row)["bucket_type"]),
                    str(dict(row)["subject_key"]),
                    str(dict(row)["period_key"]),
                )
                for row in linked
            ),
            created_at=values["created_at"],
            updated_at=values["updated_at"],
        )


class QuotaService:
    def __init__(
        self,
        store: QuotaStore,
        *,
        trial_total_limit: int = 5,
        trial_global_daily_limit: int = 50,
        registered_daily_token_limit: int = 10000000,
        platform_daily_token_limit: int | None = None,
        stale_after: timedelta = STALE_AFTER,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        limits = (
            trial_total_limit,
            trial_global_daily_limit,
            registered_daily_token_limit,
        )
        if any(limit < 1 for limit in limits):
            raise ValueError("配额上限必须大于零")
        if platform_daily_token_limit is not None and (
            isinstance(platform_daily_token_limit, bool)
            or platform_daily_token_limit < 0
        ):
            raise ValueError("平台配额上限不能为负数")
        if stale_after <= timedelta(0):
            raise ValueError("孤立预留恢复时间必须大于零")
        self.store = store
        self.trial_total_limit = trial_total_limit
        self.trial_global_daily_limit = trial_global_daily_limit
        self.registered_daily_token_limit = registered_daily_token_limit
        self.platform_daily_token_limit = platform_daily_token_limit
        self.stale_after = stale_after
        self._now = now or (lambda: datetime.now(UTC))

    def reserve_trial(
        self,
        *,
        identity_id: str,
        logical_call_id: str,
    ) -> QuotaReservation:
        current = _utc(self._now())
        return self.store.reserve(
            kind="trial",
            subject_id=identity_id,
            logical_call_id=logical_call_id,
            buckets=self._trial_specs(identity_id, current),
            now=current,
        )

    def reserve_tokens(
        self,
        *,
        user_id: str | None,
        tokens: int,
        account_estimate: int | None = None,
    ) -> QuotaReservation:
        current = _utc(self._now())
        buckets = []
        if user_id is not None:
            buckets.append(self._registered_spec(user_id, current, account_estimate))
        if self.platform_daily_token_limit is not None:
            if self.platform_daily_token_limit == 0:
                raise QuotaExceededError("platform_token_quota_exceeded")
            buckets.append(self._platform_spec(current))
        if not buckets:
            raise ValueError("模型调用缺少配额范围")
        reservation = self.store.reserve(
            kind="registered",
            subject_id=user_id if user_id is not None else "platform",
            logical_call_id=str(uuid4()),
            buckets=buckets,
            now=current,
            amount=tokens, unit='tokens',
        )

        attempts = _attempt_ids.get()
        if attempts is not None and user_id is not None:
            attempts.append(reservation.id)
        return reservation

    def credit_failed_attempts(self, user_id: str, reservation_ids: list[str]) -> int:
        current = _utc(self._now())
        return self.store.credit_failed(self._registered_spec(user_id, current), reservation_ids, now=current)

    def platform_remaining_tokens(self) -> int | None:
        limit = self.platform_daily_token_limit
        if limit is None or limit == 0:
            return limit
        spec = self._platform_spec(_utc(self._now()))
        return max(0, limit - self.store.bucket_count(spec))

    def platform_reconcile_pending_tokens(self) -> int:
        limit = self.platform_daily_token_limit
        if limit is None or limit == 0:
            return 0
        spec = self._platform_spec(_utc(self._now()))
        return self.store.bucket_reconcile_pending(spec)

    def _platform_spec(self, now: datetime) -> QuotaBucketSpec:
        day_key, day_reset = _beijing_day(now)
        return QuotaBucketSpec(
            # Account and shared budgets use the same token settlement semantics.
            bucket_type="registered_token_day",
            subject_key="platform",
            period_key=day_key,
            limit=self.platform_daily_token_limit,
            exceeded_code="platform_token_quota_exceeded",
            resets_at=day_reset,
        )

    def mark_request_sent(self, reservation_id: str) -> QuotaReservation:
        return self.store.mark_request_sent(
            reservation_id,
            now=_utc(self._now()),
        )

    def settle_tokens(self, reservation_id: str, tokens: int) -> QuotaReservation:
        if isinstance(tokens, bool) or tokens < 0:
            raise ValueError("结算 token 数不能为负数")
        return self.store.transition(reservation_id, target='succeeded', amount=tokens, now=_utc(self._now()))

    def hold_unknown_cost(self, reservation_id: str) -> QuotaReservation:
        return self.store.transition(
            reservation_id,
            target="reconcile_pending",
            now=_utc(self._now()),
        )

    def reconcile_unknown_cost(
        self,
        reservation_id: str,
        *,
        actual_tokens: int = 0,
    ) -> QuotaReservation:
        if isinstance(actual_tokens, bool) or actual_tokens < 0:
            raise ValueError("核账 token 数不能为负数")
        return self.store.reconcile(
            reservation_id,
            actual_tokens=actual_tokens,
            now=_utc(self._now()),
        )

    def list_reconcile_pending(
        self,
        *,
        limit: int = 100,
    ) -> list[QuotaReservation]:
        return self.store.list_reconcile_pending(limit=limit)

    def succeed(self, reservation_id: str) -> QuotaReservation:
        return self.store.transition(
            reservation_id,
            target="succeeded",
            now=_utc(self._now()),
        )

    def refund(self, reservation_id: str) -> QuotaReservation:
        return self.store.transition(
            reservation_id,
            target="refunded",
            now=_utc(self._now()),
        )

    def recover_stale(
        self,
        *,
        now: datetime | None = None,
        limit: int = 100,
    ) -> int:
        current = _utc(now or self._now())
        return self.store.recover_stale(
            cutoff=current - self.stale_after,
            now=current,
            limit=limit,
        )

    def trial_status(self, identity_id: str) -> TrialQuotaStatus:
        current = _utc(self._now())
        lifetime = self._trial_specs(identity_id, current)[0]
        return TrialQuotaStatus(
            remaining_total=max(
                0,
                lifetime.limit - self.store.bucket_count(lifetime),
            )
        )

    def registered_status(
        self,
        user_id: str,
    ) -> RegisteredQuotaStatus:
        current = _utc(self._now())
        daily = self._registered_spec(user_id, current)
        occupied, reserved = self.store.bucket_usage(daily)
        return RegisteredQuotaStatus(
            daily_token_limit=daily.limit,
            used_tokens=max(0, occupied - reserved),
            reserved_tokens=reserved,
            remaining_tokens=max(0, daily.limit - occupied),
            day_resets_at=daily.resets_at,
        )

    def _trial_specs(
        self,
        identity_id: str,
        now: datetime,
    ) -> tuple[QuotaBucketSpec, QuotaBucketSpec]:
        day_key, day_reset = _beijing_day(now)
        return (
            QuotaBucketSpec(
                bucket_type="trial_total",
                subject_key=identity_id,
                period_key="lifetime",
                limit=self.trial_total_limit,
                exceeded_code="trial_quota_exceeded",
            ),
            QuotaBucketSpec(
                bucket_type="trial_global_day",
                subject_key="global",
                period_key=day_key,
                limit=self.trial_global_daily_limit,
                exceeded_code="trial_daily_capacity_exceeded",
                resets_at=day_reset,
            ),
        )

    def _registered_spec(
        self,
        user_id: str,
        now: datetime,
        estimate: int | None = None,
    ) -> QuotaBucketSpec:
        day_key, day_reset = _beijing_day(now)
        return QuotaBucketSpec(
                bucket_type="registered_token_day",
                subject_key=user_id,
                period_key=day_key,
                limit=self.registered_daily_token_limit,
                admission_tokens=estimate,
                exceeded_code="daily_token_quota_exceeded",
                resets_at=day_reset,
            )


class QuotaCallController:
    def __init__(
        self,
        service: QuotaService,
        *,
        kind: QuotaKind,
        subject_id: str,
        logical_call_id: str,
    ) -> None:
        self._service = service
        self._kind = kind
        self._subject_id = subject_id
        self._logical_call_id = logical_call_id
        self._reservation: QuotaReservation | None = None

    @property
    def reservation_id(self) -> str | None:
        return (
            self._reservation.id
            if self._reservation is not None
            else None
        )

    def reserve(self) -> QuotaReservation:
        if self._reservation is not None:
            return self._reservation
        if self._kind == "trial":
            self._reservation = self._service.reserve_trial(
                identity_id=self._subject_id,
                logical_call_id=self._logical_call_id,
            )
        else:
            raise ValueError('注册用户必须使用平台调用 token 配额')
        return self._reservation

    def succeed(self) -> None:
        if (
            self._reservation is not None
            and self._reservation.status == "reserved"
        ):
            self._reservation = self._service.succeed(
                self._reservation.id
            )

    def refund(self) -> None:
        if (
            self._reservation is not None
            and self._reservation.status == "reserved"
        ):
            self._reservation = self._service.refund(
                self._reservation.id
            )


def _beijing_day(now: datetime) -> tuple[str, datetime]:
    local = _utc(now).astimezone(BEIJING)
    next_day = (local + timedelta(days=1)).date()
    reset = datetime.combine(
        next_day,
        datetime.min.time(),
        tzinfo=BEIJING,
    ).astimezone(UTC)
    return local.date().isoformat(), reset


def _or_all(predicates: Sequence[object]) -> object:
    from sqlalchemy import or_

    if not predicates:
        raise ValueError("配额预留至少需要一个桶")
    return or_(*predicates)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("时间必须包含时区")
    return value.astimezone(UTC)
