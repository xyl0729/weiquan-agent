from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import case, func, insert, select
from sqlalchemy.engine import Engine

from app.admin.models import (
    AdminAccountDiagnostics,
    AdminAction,
    AdminActionResult,
    AdminAuditEvent,
    AdminDiagnostics,
    AdminProviderDiagnostics,
)
from app.agent.errors import RequestInputError
from app.auth.store import AuthStore
from app.health.service import ProviderHealthService
from app.limits.quota import RegisteredQuotaStatus
from app.limits.reservations import (
    InMemoryQuotaStore,
    PostgresQuotaStore,
    QuotaService,
    _beijing_day,
)
from app.providers.health import (
    InMemoryProviderHealthStore,
    PostgresProviderHealthStore,
)


class AdminAuditStore(Protocol):
    def add(self, event: AdminAuditEvent) -> None: ...


class InMemoryAdminAuditStore:
    def __init__(self) -> None:
        self.events: list[AdminAuditEvent] = []

    def add(self, event: AdminAuditEvent) -> None:
        if any(existing.id == event.id for existing in self.events):
            return
        self.events.append(event)


class PostgresAdminAuditStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def add(self, event: AdminAuditEvent) -> None:
        from app.db.tables import admin_audit_events

        values = event.model_dump(mode="python")
        values["id"] = str(values["id"])
        with self.engine.begin() as connection:
            connection.execute(insert(admin_audit_events).values(**values))


class AdminService:
    def __init__(
        self,
        *,
        auth_store: AuthStore,
        quota_service: QuotaService,
        provider_health: ProviderHealthService,
        audit_store: AdminAuditStore,
        provider_name: str | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.auth_store = auth_store
        self.quota_service = quota_service
        self.provider_health = provider_health
        self.audit_store = audit_store
        self.provider_name = (
            provider_name.strip()
            if isinstance(provider_name, str) and provider_name.strip()
            else None
        )
        self._now = now or (lambda: datetime.now(UTC))

    def diagnostics(self) -> AdminDiagnostics:
        users = self.auth_store.list_users()
        quotas_by_user = self._batch_registered_quotas(
            [user.id for user in users]
        )
        accounts = [
            AdminAccountDiagnostics(
                user_id=user.id,
                status=user.status,
                email_verified=user.verified_at is not None,
                created_at=user.created_at,
                quota=quotas_by_user[user.id],
            )
            for user in users
        ]
        current = _utc(self._now())
        active_provider = self._resolve_active_provider()
        provider = self._provider_diagnostics(active_provider, current=current)
        return AdminDiagnostics(
            accounts=accounts,
            provider=provider,
        )

    def _batch_registered_quotas(
        self,
        user_ids: Sequence[str],
    ) -> dict[str, RegisteredQuotaStatus]:
        if not user_ids:
            return {}
        quota_clock = getattr(self.quota_service, "_now", None)
        quota_now = _utc(quota_clock() if callable(quota_clock) else self._now())
        day_key, day_reset = _beijing_day(quota_now)
        daily_limit = self.quota_service.registered_daily_token_limit
        store = self.quota_service.store

        if isinstance(store, PostgresQuotaStore):
            from app.db.tables import (
                quota_buckets,
                quota_reservation_buckets,
                quota_reservations,
            )

            usage_by_user: dict[str, tuple[int, int]] = {}
            with store._engine.connect() as connection:
                rows = connection.execute(
                    select(
                        quota_buckets.c.subject_key,
                        quota_buckets.c.used_count,
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        quota_reservations.c.status == "reserved",
                                        quota_reservations.c.amount,
                                    ),
                                    else_=0,
                                )
                            ),
                            0,
                        ).label("reserved_count"),
                    )
                    .select_from(quota_buckets)
                    .outerjoin(
                        quota_reservation_buckets,
                        quota_buckets.c.id == quota_reservation_buckets.c.bucket_id,
                    )
                    .outerjoin(
                        quota_reservations,
                        quota_reservation_buckets.c.reservation_id
                        == quota_reservations.c.id,
                    )
                    .where(
                        quota_buckets.c.bucket_type == "registered_token_day",
                        quota_buckets.c.period_key == day_key,
                        quota_buckets.c.subject_key.in_(tuple(user_ids)),
                    )
                    .group_by(
                        quota_buckets.c.id,
                        quota_buckets.c.subject_key,
                    )
                ).all()
            for subject_key, used_count, reserved_count in rows:
                usage_by_user[str(subject_key)] = (
                    int(used_count),
                    int(reserved_count or 0),
                )
            return {
                user_id: _registered_quota_status(
                    daily_limit=daily_limit,
                    day_reset=day_reset,
                    occupied=usage_by_user.get(user_id, (0, 0))[0],
                    reserved=usage_by_user.get(user_id, (0, 0))[1],
                )
                for user_id in user_ids
            }

        if isinstance(store, InMemoryQuotaStore):
            target_keys = {
                ("registered_token_day", user_id, day_key): user_id
                for user_id in user_ids
            }
            reserved_by_user: dict[str, int] = {}
            occupied_by_user: dict[str, int] = {}
            with store._lock:
                for key, user_id in target_keys.items():
                    occupied_by_user[user_id] = store._counts.get(key, 0)
                for reservation in store._reservations.values():
                    if reservation.status != "reserved":
                        continue
                    for bucket_key in reservation.bucket_keys:
                        matched_user = target_keys.get(bucket_key)
                        if matched_user is not None:
                            reserved_by_user[matched_user] = (
                                reserved_by_user.get(matched_user, 0)
                                + reservation.amount
                            )
            return {
                user_id: _registered_quota_status(
                    daily_limit=daily_limit,
                    day_reset=day_reset,
                    occupied=occupied_by_user.get(user_id, 0),
                    reserved=reserved_by_user.get(user_id, 0),
                )
                for user_id in user_ids
            }

        return {
            user_id: self.quota_service.registered_status(user_id)
            for user_id in user_ids
        }

    def _resolve_active_provider(self) -> str:
        if self.provider_name and self.provider_name != "fake":
            return self.provider_name
        store = self.provider_health.store
        if isinstance(store, InMemoryProviderHealthStore):
            with store._lock:
                latest_provider: str | None = None
                latest_at: datetime | None = None
                for result in store._results:
                    if latest_at is None or result.occurred_at >= latest_at:
                        latest_at = result.occurred_at
                        latest_provider = result.provider
                if latest_provider:
                    return latest_provider
                if store._states:
                    return max(
                        store._states.values(),
                        key=lambda state: state.updated_at,
                    ).provider
        elif isinstance(store, PostgresProviderHealthStore):
            from app.db.tables import (
                provider_call_results,
                provider_health_states,
            )

            with store._engine.connect() as connection:
                latest = connection.execute(
                    select(provider_call_results.c.provider)
                    .order_by(provider_call_results.c.occurred_at.desc())
                    .limit(1)
                ).scalar_one_or_none()
                if latest:
                    return str(latest)
                state_provider = connection.execute(
                    select(provider_health_states.c.provider)
                    .order_by(provider_health_states.c.updated_at.desc())
                    .limit(1)
                ).scalar_one_or_none()
                if state_provider:
                    return str(state_provider)
        env_provider = os.environ.get("LLM_PROVIDER", "").strip()
        if env_provider and env_provider != "fake":
            return env_provider
        return "deepseek"

    def _provider_diagnostics(
        self,
        provider_name: str,
        *,
        current: datetime,
    ) -> AdminProviderDiagnostics:
        state = self.provider_health.status(
            provider_name,
            now=current,
        )
        results = tuple(
            self.provider_health.store.recent_results(
                provider_name,
                since=current - self.provider_health.window,
                limit=self.provider_health.sample_limit,
            )
        )
        error_categories = sorted(
            {
                result.outcome
                for result in results
                if result.outcome != "success"
            }
        )
        return AdminProviderDiagnostics(
            provider=provider_name,
            status=state.status,
            sample_count=len(results),
            success_count=sum(
                result.outcome == "success" for result in results
            ),
            error_categories=error_categories,
            last_result_at=(
                results[0].occurred_at if results else None
            ),
        )

    def revoke_user_sessions(
        self,
        *,
        admin_id: str,
        target_user_id: str,
    ) -> AdminActionResult:
        now = _utc(self._now())
        exists = self.auth_store.get_user_by_id(target_user_id) is not None
        if exists:
            self.auth_store.revoke_user_sessions(
                user_id=target_user_id,
                now=now,
            )
        return self._record_action(
            admin_id=admin_id,
            target_user_id=target_user_id,
            action="revoke_sessions",
            succeeded=exists,
            occurred_at=now,
        )

    def disable_user(
        self,
        *,
        admin_id: str,
        target_user_id: str,
    ) -> AdminActionResult:
        if str(admin_id) == str(target_user_id):
            raise RequestInputError("不能停用当前登录的管理员账号")
        now = _utc(self._now())
        disabled = self.auth_store.disable_user(
            user_id=target_user_id,
            now=now,
        )
        return self._record_action(
            admin_id=admin_id,
            target_user_id=target_user_id,
            action="disable_user",
            succeeded=disabled is not None,
            occurred_at=now,
        )

    def _record_action(
        self,
        *,
        admin_id: str,
        target_user_id: str,
        action: AdminAction,
        succeeded: bool,
        occurred_at: datetime,
    ) -> AdminActionResult:
        result = "succeeded" if succeeded else "not_found"
        self.audit_store.add(
            AdminAuditEvent(
                admin_id=admin_id,
                target_user_id=target_user_id,
                action=action,
                occurred_at=occurred_at,
                result=result,
            )
        )
        return AdminActionResult(
            action=action,
            target_user_id=target_user_id,
            result=result,
        )


def _registered_quota_status(
    *,
    daily_limit: int,
    day_reset: datetime,
    occupied: int,
    reserved: int,
) -> RegisteredQuotaStatus:
    return RegisteredQuotaStatus(
        daily_token_limit=daily_limit,
        used_tokens=max(0, occupied - reserved),
        reserved_tokens=reserved,
        remaining_tokens=max(0, daily_limit - occupied),
        day_resets_at=day_reset,
    )


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("时间必须包含时区")
    return value.astimezone(UTC)

