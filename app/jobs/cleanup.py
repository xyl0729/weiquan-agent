from __future__ import annotations

import argparse
import asyncio
import inspect
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.engine import Engine

from app.attachments.drafts import OcrDraftStore
from app.db.tables import (
    auth_sessions,
    auth_tokens,
    consultation_attachments,
    consultation_deletion_outbox,
    consultation_sessions,
    provider_call_results,
    quota_buckets,
    quota_reservation_buckets,
    quota_reservations,
    security_rate_limits,
    trial_identities,
    trial_ip_grants,
    users,
)


class CleanupStore(Protocol):
    def purge_expired_consultations(
        self, *, cutoff: datetime, limit: int
    ) -> int: ...

    def purge_expired_attachments(
        self, *, cutoff: datetime, limit: int
    ) -> int: ...

    def purge_expired_auth_sessions(
        self, *, cutoff: datetime, limit: int
    ) -> int: ...

    def purge_expired_auth_tokens(
        self, *, cutoff: datetime, limit: int
    ) -> int: ...

    def purge_expired_rate_limits(
        self, *, cutoff: datetime, limit: int
    ) -> int: ...

    def expire_pending_users(
        self,
        *,
        cutoff: datetime,
        limit: int,
        now: datetime | None = None,
    ) -> int: ...

    def purge_expired_trial_ip_grants(
        self, *, cutoff: datetime, limit: int
    ) -> int: ...

    def purge_expired_trial_identities(
        self, *, cutoff: datetime, limit: int
    ) -> int: ...

    def purge_completed_deletion_outbox(
        self, *, cutoff: datetime, limit: int
    ) -> int: ...


class PendingDeletionProcessor(Protocol):
    def resume_pending(self, *, limit: int) -> int: ...


class StaleQuotaRecoverer(Protocol):
    def recover_stale(
        self,
        *,
        now: datetime | None = None,
        limit: int = 100,
    ) -> int: ...


@dataclass(frozen=True, slots=True)
class CleanupReport:
    pending_deletions: int = 0
    stale_quota_reservations: int = 0
    consultations: int = 0
    attachments: int = 0
    attachment_sidecars: int = 0
    auth_sessions: int = 0
    auth_tokens: int = 0
    rate_limits: int = 0
    pending_users: int = 0
    trial_ip_grants: int = 0
    trial_identities: int = 0
    deletion_outbox: int = 0
    quota_reservations: int = 0
    quota_buckets: int = 0
    provider_call_results: int = 0

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


class CleanupJob:
    def __init__(
        self,
        *,
        store: CleanupStore,
        deletion_processor: PendingDeletionProcessor | None = None,
        quota_service: StaleQuotaRecoverer | None = None,
        draft_store: OcrDraftStore | None = None,
        pending_user_ttl: timedelta = timedelta(hours=24),
        deletion_outbox_retention: timedelta = timedelta(days=35),
        quota_retention: timedelta = timedelta(days=7),
        provider_health_retention: timedelta = timedelta(days=7),
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if pending_user_ttl <= timedelta(0):
            raise ValueError("待验证账号保留期必须大于零")
        if deletion_outbox_retention <= timedelta(0):
            raise ValueError("删除清单保留期必须大于零")
        if quota_retention <= timedelta(0):
            raise ValueError("配额记录保留期必须大于零")
        if provider_health_retention <= timedelta(0):
            raise ValueError("模型健康记录保留期必须大于零")
        self.store = store
        self.deletion_processor = deletion_processor
        self.quota_service = quota_service
        self.draft_store = draft_store
        self.pending_user_ttl = pending_user_ttl
        self.deletion_outbox_retention = deletion_outbox_retention
        self.quota_retention = quota_retention
        self.provider_health_retention = provider_health_retention
        self._now = now or (lambda: datetime.now(UTC))

    def run_once(self, *, limit: int = 100) -> CleanupReport:
        bounded = _bounded_limit(limit)
        current = _utc(self._now())
        pending = (
            self.deletion_processor.resume_pending(limit=bounded)
            if self.deletion_processor is not None
            else 0
        )
        stale_quota = (
            self.quota_service.recover_stale(now=current, limit=bounded)
            if self.quota_service is not None
            else 0
        )
        consultations = self.store.purge_expired_consultations(
            cutoff=current,
            limit=bounded,
        )
        attachments = self.store.purge_expired_attachments(
            cutoff=current,
            limit=bounded,
        )
        attachment_sidecars = self._purge_orphan_sidecars(
            current=current,
            limit=bounded,
        )
        pending_users = self._expire_pending_users(
            cutoff=current - self.pending_user_ttl,
            now=current,
            limit=bounded,
        )
        quota_cutoff = current - self.quota_retention
        health_cutoff = current - self.provider_health_retention
        purge_quota_reservations = getattr(
            self.store,
            "purge_expired_quota_reservations",
            None,
        )
        purge_quota_buckets = getattr(
            self.store,
            "purge_expired_quota_buckets",
            None,
        )
        purge_provider_results = getattr(
            self.store,
            "purge_expired_provider_call_results",
            None,
        )
        expired_quota_reservations = (
            purge_quota_reservations(cutoff=quota_cutoff, limit=bounded)
            if callable(purge_quota_reservations)
            else 0
        )
        expired_quota_buckets = (
            purge_quota_buckets(cutoff=quota_cutoff, limit=bounded)
            if callable(purge_quota_buckets)
            else 0
        )
        expired_provider_results = (
            purge_provider_results(cutoff=health_cutoff, limit=bounded)
            if callable(purge_provider_results)
            else 0
        )
        return CleanupReport(
            pending_deletions=pending,
            stale_quota_reservations=stale_quota,
            consultations=consultations,
            attachments=attachments,
            attachment_sidecars=attachment_sidecars,
            auth_sessions=self.store.purge_expired_auth_sessions(
                cutoff=current,
                limit=bounded,
            ),
            auth_tokens=self.store.purge_expired_auth_tokens(
                cutoff=current,
                limit=bounded,
            ),
            rate_limits=self.store.purge_expired_rate_limits(
                cutoff=current,
                limit=bounded,
            ),
            pending_users=pending_users,
            trial_ip_grants=(
                self.store.purge_expired_trial_ip_grants(
                    cutoff=current,
                    limit=bounded,
                )
            ),
            trial_identities=(
                self.store.purge_expired_trial_identities(
                    cutoff=current,
                    limit=bounded,
                )
            ),
            deletion_outbox=(
                self.store.purge_completed_deletion_outbox(
                    cutoff=current - self.deletion_outbox_retention,
                    limit=bounded,
                )
            ),
            quota_reservations=expired_quota_reservations,
            quota_buckets=expired_quota_buckets,
            provider_call_results=expired_provider_results,
        )

    def _expire_pending_users(
        self,
        *,
        cutoff: datetime,
        now: datetime,
        limit: int,
    ) -> int:
        method = self.store.expire_pending_users
        params = inspect.signature(method).parameters
        if "now" in params or any(
            param.kind == inspect.Parameter.VAR_KEYWORD
            for param in params.values()
        ):
            return method(cutoff=cutoff, limit=limit, now=now)
        return method(cutoff=cutoff, limit=limit)

    def _purge_orphan_sidecars(
        self,
        *,
        current: datetime,
        limit: int,
    ) -> int:
        if self.draft_store is None:
            return 0
        checker = getattr(self.store, "has_active_attachment", None)
        if not callable(checker):
            return 0
        return self.draft_store.cleanup_orphans(
            lambda owner_id, attachment_id: bool(
                checker(owner_id, attachment_id, now=current)
            ),
            limit=limit,
        )


class PostgresCleanupStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def purge_expired_consultations(
        self,
        *,
        cutoff: datetime,
        limit: int,
    ) -> int:
        targets = _targets(
            consultation_sessions.c.id,
            consultation_sessions.c.expires_at <= _utc(cutoff),
            consultation_sessions.c.deleted_at.is_(None),
            ordered_at=consultation_sessions.c.expires_at,
            limit=limit,
        )
        return self._delete(
            consultation_sessions,
            consultation_sessions.c.id.in_(targets),
        )

    def purge_expired_attachments(
        self,
        *,
        cutoff: datetime,
        limit: int,
    ) -> int:
        from app.db.postgres import (
            DEFAULT_ATTACHMENT_RESERVATION_LEASE_SECONDS,
        )

        current = _utc(cutoff)
        legacy_cutoff = current - timedelta(
            seconds=DEFAULT_ATTACHMENT_RESERVATION_LEASE_SECONDS
        )
        expired_reservation = or_(
            and_(
                consultation_attachments.c.reserved_until.is_not(None),
                consultation_attachments.c.reserved_until <= current,
            ),
            and_(
                consultation_attachments.c.reserved_until.is_(None),
                consultation_attachments.c.reserved_at.is_not(None),
                consultation_attachments.c.reserved_at <= legacy_cutoff,
            ),
        )
        expired_lease_targets = (
            select(consultation_attachments.c.id)
            .where(
                consultation_attachments.c.status == "confirmed",
                consultation_attachments.c.session_id.is_(None),
                consultation_attachments.c.turn_id.is_(None),
                consultation_attachments.c.reservation_id.is_not(None),
                consultation_attachments.c.expires_at > current,
                expired_reservation,
            )
            .order_by(
                func.coalesce(
                    consultation_attachments.c.reserved_until,
                    consultation_attachments.c.reserved_at,
                ),
                consultation_attachments.c.id,
            )
            .limit(_bounded_limit(limit))
        )
        with self.engine.begin() as connection:
            connection.execute(
                update(consultation_attachments)
                .where(
                    consultation_attachments.c.id.in_(expired_lease_targets)
                )
                .values(
                    reservation_id=None,
                    reservation_owner=None,
                    reserved_at=None,
                    reserved_until=None,
                    turn_position=None,
                    updated_at=current,
                )
            )
        targets = _targets(
            consultation_attachments.c.id,
            consultation_attachments.c.session_id.is_(None),
            or_(
                consultation_attachments.c.reservation_id.is_(None),
                expired_reservation,
            ),
            consultation_attachments.c.expires_at <= current,
            ordered_at=consultation_attachments.c.expires_at,
            limit=limit,
        )
        return self._delete(
            consultation_attachments,
            consultation_attachments.c.id.in_(targets),
        )

    def has_active_attachment(
        self,
        owner_id: str,
        attachment_id: str,
        *,
        now: datetime,
    ) -> bool:
        current = _utc(now)
        with self.engine.connect() as connection:
            found = connection.execute(
                select(consultation_attachments.c.id).where(
                    consultation_attachments.c.owner_id == owner_id,
                    consultation_attachments.c.id == attachment_id,
                    consultation_attachments.c.status.in_(
                        ("processing", "review_required")
                    ),
                    or_(
                        consultation_attachments.c.expires_at.is_(None),
                        consultation_attachments.c.expires_at > current,
                    ),
                )
            ).scalar_one_or_none()
        return found is not None

    def purge_expired_auth_sessions(
        self,
        *,
        cutoff: datetime,
        limit: int,
    ) -> int:
        targets = _targets(
            auth_sessions.c.id,
            auth_sessions.c.expires_at <= _utc(cutoff),
            ordered_at=auth_sessions.c.expires_at,
            limit=limit,
        )
        return self._delete(
            auth_sessions,
            auth_sessions.c.id.in_(targets),
        )

    def purge_expired_auth_tokens(
        self,
        *,
        cutoff: datetime,
        limit: int,
    ) -> int:
        current = _utc(cutoff)
        targets = _targets(
            auth_tokens.c.id,
            or_(
                auth_tokens.c.expires_at <= current,
                auth_tokens.c.consumed_at <= current,
                auth_tokens.c.invalidated_at <= current,
            ),
            ordered_at=auth_tokens.c.expires_at,
            limit=limit,
        )
        return self._delete(auth_tokens, auth_tokens.c.id.in_(targets))

    def purge_expired_rate_limits(
        self,
        *,
        cutoff: datetime,
        limit: int,
    ) -> int:
        targets = _targets(
            security_rate_limits.c.id,
            security_rate_limits.c.expires_at <= _utc(cutoff),
            ordered_at=security_rate_limits.c.expires_at,
            limit=limit,
        )
        return self._delete(
            security_rate_limits,
            security_rate_limits.c.id.in_(targets),
        )

    def expire_pending_users(
        self,
        *,
        cutoff: datetime,
        limit: int,
        now: datetime | None = None,
    ) -> int:
        cutoff_utc = _utc(cutoff)
        deleted_at = _utc(now) if now is not None else datetime.now(UTC)
        targets = _targets(
            users.c.id,
            users.c.status == "pending_verification",
            users.c.created_at <= cutoff_utc,
            ordered_at=users.c.created_at,
            limit=limit,
        )
        with self.engine.begin() as connection:
            result = connection.execute(
                update(users)
                .where(
                    users.c.id.in_(targets),
                    users.c.status == "pending_verification",
                )
                .values(
                    email_normalized=None,
                    password_hash=None,
                    status="deleted",
                    deleted_at=deleted_at,
                    updated_at=deleted_at,
                )
            )
        return max(int(result.rowcount or 0), 0)

    def purge_expired_trial_ip_grants(
        self,
        *,
        cutoff: datetime,
        limit: int,
    ) -> int:
        targets = _targets(
            trial_ip_grants.c.id,
            trial_ip_grants.c.expires_at <= _utc(cutoff),
            ordered_at=trial_ip_grants.c.expires_at,
            limit=limit,
        )
        return self._delete(
            trial_ip_grants,
            trial_ip_grants.c.id.in_(targets),
        )

    def purge_expired_trial_identities(
        self,
        *,
        cutoff: datetime,
        limit: int,
    ) -> int:
        targets = _targets(
            trial_identities.c.id,
            trial_identities.c.expires_at <= _utc(cutoff),
            ordered_at=trial_identities.c.expires_at,
            limit=limit,
        )
        return self._delete(
            trial_identities,
            trial_identities.c.id.in_(targets),
        )

    def purge_completed_deletion_outbox(
        self,
        *,
        cutoff: datetime,
        limit: int,
    ) -> int:
        targets = _targets(
            consultation_deletion_outbox.c.session_id,
            consultation_deletion_outbox.c.completed_at.is_not(None),
            consultation_deletion_outbox.c.completed_at <= _utc(cutoff),
            ordered_at=consultation_deletion_outbox.c.completed_at,
            limit=limit,
        )
        return self._delete(
            consultation_deletion_outbox,
            consultation_deletion_outbox.c.session_id.in_(targets),
        )

    def purge_expired_quota_reservations(
        self,
        *,
        cutoff: datetime,
        limit: int,
    ) -> int:
        targets = _targets(
            quota_reservations.c.id,
            quota_reservations.c.status.in_(("succeeded", "refunded")),
            quota_reservations.c.updated_at <= _utc(cutoff),
            ordered_at=quota_reservations.c.updated_at,
            limit=limit,
        )
        return self._delete(
            quota_reservations,
            quota_reservations.c.id.in_(targets),
        )

    def purge_expired_quota_buckets(
        self,
        *,
        cutoff: datetime,
        limit: int,
    ) -> int:
        referenced = select(quota_reservation_buckets.c.bucket_id).where(
            quota_reservation_buckets.c.bucket_id == quota_buckets.c.id
        )
        targets = _targets(
            quota_buckets.c.id,
            quota_buckets.c.resets_at.is_not(None),
            quota_buckets.c.resets_at <= _utc(cutoff),
            ~referenced.exists(),
            ordered_at=quota_buckets.c.resets_at,
            limit=limit,
        )
        return self._delete(
            quota_buckets,
            quota_buckets.c.id.in_(targets),
        )

    def purge_expired_provider_call_results(
        self,
        *,
        cutoff: datetime,
        limit: int,
    ) -> int:
        targets = _targets(
            provider_call_results.c.id,
            provider_call_results.c.occurred_at <= _utc(cutoff),
            ordered_at=provider_call_results.c.occurred_at,
            limit=limit,
        )
        return self._delete(
            provider_call_results,
            provider_call_results.c.id.in_(targets),
        )

    def _delete(self, table: object, condition: object) -> int:
        with self.engine.begin() as connection:
            result = connection.execute(delete(table).where(condition))
        return max(int(result.rowcount or 0), 0)


def _targets(
    identifier: object,
    *conditions: object,
    ordered_at: object,
    limit: int,
) -> object:
    bounded = _bounded_limit(limit)
    return (
        select(identifier)
        .where(*conditions)
        .order_by(ordered_at, identifier)
        .limit(bounded)
    )


def _bounded_limit(limit: int) -> int:
    normalized = int(limit)
    if not 1 <= normalized <= 1000:
        raise ValueError("limit 必须在 1 到 1000 之间")
    return normalized


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("清理时间必须包含时区")
    return value.astimezone(UTC)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="运行一次有界生产数据清理",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="每类资源本次最多处理数量（1-1000）",
    )
    arguments = parser.parse_args(argv)
    limit = _bounded_limit(arguments.limit)

    from app.billing.gateway import PaymentGatewayRegistry
    from app.billing.reconciliation import reconcile_legacy_orders
    from app.billing.service import CaseEntitlementService
    from app.config import get_settings
    from app.db.engine import create_database_engine
    from app.db.postgres import PostgresApplicationStore
    from app.deps import build_deletion_service
    from app.limits.reservations import PostgresQuotaStore, QuotaService

    settings = get_settings()
    if settings.deployment_mode != "production":
        parser.error("清理 CLI 仅允许在 production 模式运行")
    engine = create_database_engine(settings)
    try:
        repository = PostgresApplicationStore(
            engine,
            retention_days=settings.session_retention_days,
            attachment_draft_ttl_seconds=(
                settings.attachment_draft_ttl_seconds
            ),
        )
        quota_service = QuotaService(
            PostgresQuotaStore(engine),
            stale_after=timedelta(
                seconds=settings.quota_reservation_stale_seconds
            ),
        )
        job = CleanupJob(
            store=PostgresCleanupStore(engine),
            deletion_processor=build_deletion_service(
                settings,
                repository,
            ),
            quota_service=quota_service,
            draft_store=OcrDraftStore(settings.attachment_temp_path),
            pending_user_ttl=timedelta(
                hours=settings.pending_registration_ttl_hours
            ),
        )
        report = job.run_once(limit=limit).to_dict()
        report["legacy_checkout_orders_settled"] = asyncio.run(reconcile_legacy_orders(
            CaseEntitlementService(repository), PaymentGatewayRegistry(settings), limit=limit,
        ))
        print(
            json.dumps(
                report,
                ensure_ascii=True,
                separators=(",", ":"),
                sort_keys=True,
            )
        )
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
