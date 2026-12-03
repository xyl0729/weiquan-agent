"""Transactional, provider-independent orders and full refunds for a case pass."""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.agent.errors import SessionNotFoundError, StorageUnavailableError
from app.db.engine import database_transaction
from app.db.postgres import PostgresApplicationStore
from app.db.session import SessionStore


CASE_PRO_PASS = "case_pro_pass"


class BillingConflictError(RuntimeError):
    """The operation conflicts with an existing order or ledger entry."""


class CaseEntitlementAlreadyActiveError(BillingConflictError):
    """This case already has an active pass."""


def _identifier(value: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise ValueError("无效的订单或支付标识")
    return value


def _money(amount_fen: int, currency: str) -> None:
    if type(amount_fen) is not int or not 0 < amount_fen < 2**63:
        raise ValueError("支付金额必须为正整数分")
    if currency != "CNY":
        raise ValueError("单案专业通行证以人民币分结算")


def _row(result):
    row = result.fetchone()
    return None if row is None else dict(row)


class CaseEntitlementService:
    def __init__(
        self,
        store: SessionStore | PostgresApplicationStore,
        *,
        now: Callable[[], datetime] | None = None,
    ):
        self._store = store
        self._sqlite = isinstance(store, SessionStore)
        self._now = now or (lambda: datetime.now(UTC))

    @contextmanager
    def _transaction(self, *, write: bool = False):
        if self._sqlite:
            try:
                with self._store.transaction(immediate=write) as connection:
                    yield lambda statement, params: connection.execute(statement, params)
            except sqlite3.Error as exc:
                raise StorageUnavailableError() from exc
        else:
            with database_transaction(self._store.engine) as connection:
                def execute(statement, params):
                    result = connection.execute(text(statement), params)
                    return result.mappings() if result.returns_rows else result

                yield execute

    def _timestamp(self) -> str:
        return self._now().astimezone(UTC).isoformat(timespec="microseconds")

    def create_order(
        self,
        *,
        owner_id: str,
        session_id: str,
        idempotency_key: str,
        amount_fen: int,
        sku_code: str = CASE_PRO_PASS,
        currency: str = "CNY",
        provider_channel: str | None = None,
        material_snapshot_fingerprint: str | None = None,
        checkout: bool = False,
    ) -> dict:
        _money(amount_fen, currency)
        if material_snapshot_fingerprint is not None and not re.fullmatch(r"[0-9a-f]{16,64}", material_snapshot_fingerprint):
            raise ValueError("无效的材料快照指纹")
        params = dict(
            order_id=str(uuid4()), owner_id=str(UUID(owner_id)), session_id=str(UUID(session_id)),
            idempotency_key=_identifier(idempotency_key, 128), amount_fen=amount_fen,
            sku_code=_identifier(sku_code, 64), currency=currency,
            provider_channel=_identifier(provider_channel, 64) if provider_channel is not None else None,
            material_snapshot_fingerprint=material_snapshot_fingerprint,
        )
        with self._transaction(write=True) as execute:
            params["now"] = self._timestamp()
            if self._sqlite:
                case_lookup = "SELECT id FROM sessions WHERE id = :session_id AND owner_id = :owner_id"
                if not self._store.retain_expired:
                    case_lookup += " AND expires_at > :now"
            else:
                case_lookup = """SELECT id FROM consultation_sessions
                    WHERE id = CAST(:session_id AS UUID) AND owner_id = CAST(:owner_id AS UUID)
                    AND deleted_at IS NULL AND expires_at > CAST(:now AS TIMESTAMPTZ) FOR UPDATE"""
            if execute(case_lookup, params).fetchone() is None:
                raise SessionNotFoundError()
            if checkout and self._has_active_entitlement(execute, params["session_id"], params["owner_id"]):
                raise CaseEntitlementAlreadyActiveError()
            execute("""
                INSERT INTO case_entitlement_orders (order_id, owner_id, session_id, sku_code, amount_fen, currency,
                    idempotency_key, provider_channel, material_snapshot_fingerprint, created_at, updated_at)
                VALUES (:order_id, :owner_id, :session_id, :sku_code, :amount_fen, :currency,
                    :idempotency_key, :provider_channel, :material_snapshot_fingerprint, :now, :now)
                ON CONFLICT (owner_id, idempotency_key) DO NOTHING
            """, params)
            order = _row(execute("""
                SELECT * FROM case_entitlement_orders WHERE owner_id = :owner_id AND idempotency_key = :idempotency_key
            """, params))
            # Checkout replays keep the original price even if the configured price has changed.
            if (
                any(order[key] != params[key] for key in ("session_id", "currency", "sku_code", "material_snapshot_fingerprint"))
                or (not checkout and order["amount_fen"] != amount_fen)
                or (provider_channel is not None and order["provider_channel"] != provider_channel)
            ):
                raise BillingConflictError("下单幂等键已用于不同的订单参数")
            return order

    def find_order(self, order_id: str) -> dict | None:
        """Find the order by merchant order ID for authenticated callbacks and admins."""
        with self._transaction() as execute:
            return _row(execute(
                "SELECT * FROM case_entitlement_orders WHERE order_id = :order_id",
                {"order_id": str(UUID(order_id))},
            ))

    def get_order(self, order_id: str, owner_id: str, session_id: str) -> dict | None:
        session_id, owner_id = str(UUID(session_id)), str(UUID(owner_id))
        self._store.require_session(session_id, owner_id=owner_id)
        with self._transaction() as execute:
            return _row(execute(f"""
                SELECT o.*, EXISTS ({self._active_entitlement_query}) AS has_pro_pass
                FROM case_entitlement_orders o
                WHERE o.order_id = :order_id AND o.owner_id = :owner_id AND o.session_id = :session_id
            """, dict(order_id=str(UUID(order_id)), owner_id=owner_id, session_id=session_id, sku=CASE_PRO_PASS)))

    def _lock_order(self, execute, *, order_id: str, owner_id: str) -> dict:
        order = _row(execute("""
            SELECT * FROM case_entitlement_orders WHERE order_id = :order_id AND owner_id = :owner_id
        """ + ("" if self._sqlite else " FOR UPDATE"), dict(order_id=str(UUID(order_id)), owner_id=str(UUID(owner_id)))))
        if order is None:
            raise BillingConflictError("未找到该用户的订单")
        return order

    @staticmethod
    def _entitlement(execute, order: dict) -> dict:
        entitlement = _row(execute("SELECT * FROM case_entitlements WHERE order_id = :order_id", order))
        if entitlement is None:
            raise StorageUnavailableError("订单权益记录不完整")
        return entitlement

    @staticmethod
    def _append_ledger(execute, order: dict, *, key: str, entry_type: str, now: str, amount_fen: int) -> bool:
        entry = order | dict(entry_id=str(uuid4()), ledger_key=key, entry_type=entry_type,
            now=now, recorded_day=now[:10], entry_amount=amount_fen)
        try:
            return execute("""
                INSERT INTO case_billing_ledger (entry_id, order_id, owner_id, session_id, entry_type, amount_fen,
                    currency, provider_channel, provider_trade_no, idempotency_key, recorded_day, created_at)
                VALUES (:entry_id, :order_id, :owner_id, :session_id, :entry_type, :entry_amount,
                    :currency, :provider_channel, :provider_trade_no, :ledger_key, :recorded_day, :now)
                ON CONFLICT DO NOTHING RETURNING entry_id
            """, entry).fetchone() is not None
        except sqlite3.IntegrityError as exc:
            if str(exc) == "case billing ledger entry already exists":
                return False
            raise

    def capture_payment_and_grant(
        self,
        *,
        order_id: str,
        owner_id: str,
        amount_fen: int,
        provider_channel: str,
        provider_trade_no: str,
        currency: str = "CNY",
    ) -> dict:
        _money(amount_fen, currency)
        _identifier(provider_channel, 64)
        _identifier(provider_trade_no, 128)
        with self._transaction(write=True) as execute:
            order = self._lock_order(execute, order_id=order_id, owner_id=owner_id)
            if (order["amount_fen"], order["currency"]) != (amount_fen, currency):
                raise BillingConflictError("实收金额或币种与订单不符")
            if order["status"] in {"paid", "refunded"}:
                if (order["provider_channel"], order["provider_trade_no"]) != (provider_channel, provider_trade_no):
                    raise BillingConflictError("此订单已绑定其他支付交易")
                return self._entitlement(execute, order)
            if order["status"] != "pending" or order["provider_channel"] not in {None, provider_channel}:
                raise BillingConflictError("订单状态或支付渠道不允许入账")
            now = self._timestamp()
            order |= dict(provider_channel=provider_channel, provider_trade_no=provider_trade_no,
                now=now, entitlement_id=str(uuid4()))
            try:
                execute("""
                    UPDATE case_entitlement_orders SET status = 'paid', provider_channel = :provider_channel,
                        provider_trade_no = :provider_trade_no, paid_at = :now, updated_at = :now
                    WHERE order_id = :order_id
                """, order)
            except (IntegrityError, sqlite3.IntegrityError) as exc:
                if isinstance(exc, IntegrityError):
                    trade_conflict = getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "uq_case_order_provider_trade_no"
                else:
                    trade_conflict = str(exc) == "UNIQUE constraint failed: case_entitlement_orders.provider_trade_no"
                if trade_conflict:
                    raise BillingConflictError("此支付交易号已用于其他订单") from None
                raise
            if not self._append_ledger(execute, order, key=f"payment:{order['order_id']}",
                    entry_type="payment_captured", now=now, amount_fen=amount_fen):
                raise BillingConflictError("订单已有支付分录")
            execute("""
                INSERT INTO case_entitlements (entitlement_id, owner_id, session_id, order_id, sku_code, status,
                    material_snapshot_fingerprint, granted_at)
                VALUES (:entitlement_id, :owner_id, :session_id, :order_id, :sku_code, 'active',
                    :material_snapshot_fingerprint, :now)
            """, order)
            return self._entitlement(execute, order)

    def record_refund_and_revoke(self, *, order_id: str, owner_id: str, idempotency_key: str) -> dict:
        key = f"refund:{_identifier(idempotency_key, 128)}"
        with self._transaction(write=True) as execute:
            order = self._lock_order(execute, order_id=order_id, owner_id=owner_id)
            if order["status"] == "refunded":
                entry = execute("""
                    SELECT 1 FROM case_billing_ledger WHERE order_id = :order_id AND idempotency_key = :key
                        AND entry_type = 'refund_issued'
                """, dict(order_id=order["order_id"], key=key)).fetchone()
                if entry is not None:
                    return self._entitlement(execute, order)
            if order["status"] != "paid":
                raise BillingConflictError("只有已支付订单可以退款")
            now = self._timestamp()
            if not self._append_ledger(execute, order, key=key, entry_type="refund_issued",
                    now=now, amount_fen=-order["amount_fen"]):
                raise BillingConflictError("此退款幂等键已用于其他订单")
            order["now"] = now
            execute("""
                UPDATE case_entitlement_orders SET status = 'refunded', refunded_at = :now, updated_at = :now
                WHERE order_id = :order_id
            """, order)
            execute("""
                UPDATE case_entitlements SET status = 'revoked', revoked_at = :now WHERE order_id = :order_id
            """, order)
            return self._entitlement(execute, order)

    _active_entitlement_query = """
        SELECT 1 FROM case_entitlement_orders o JOIN case_entitlements e ON e.order_id = o.order_id
        WHERE o.owner_id = :owner_id AND o.session_id = :session_id AND o.sku_code = :sku
            AND o.status = 'paid' AND e.status = 'active' LIMIT 1
    """

    def _has_active_entitlement(self, execute, session_id: str, owner_id: str) -> bool:
        return execute(self._active_entitlement_query, dict(
            owner_id=owner_id, session_id=session_id, sku=CASE_PRO_PASS,
        )).fetchone() is not None

    def has_active_entitlement(self, session_id: str, owner_id: str) -> bool:
        with self._transaction() as execute:
            return self._has_active_entitlement(execute, str(UUID(session_id)), str(UUID(owner_id)))

    def get_case_entitlement_status(self, session_id: str, owner_id: str) -> dict:
        session_id, owner_id = str(UUID(session_id)), str(UUID(owner_id))
        self._store.require_session(session_id, owner_id=owner_id)
        with self._transaction() as execute:
            row = _row(execute("""
                SELECT o.order_id, o.sku_code, o.amount_fen, o.currency, o.status, o.created_at, o.paid_at, o.refunded_at,
                    e.entitlement_id, e.status AS entitlement_status, e.material_snapshot_fingerprint, e.granted_at, e.revoked_at
                FROM case_entitlement_orders o LEFT JOIN case_entitlements e ON e.order_id = o.order_id
                WHERE o.owner_id = :owner_id AND o.session_id = :session_id AND o.sku_code = :sku
                ORDER BY CASE WHEN o.status = 'paid' AND e.status = 'active' THEN 0 ELSE 1 END,
                    o.created_at DESC, o.order_id DESC LIMIT 1
            """, dict(owner_id=owner_id, session_id=session_id, sku=CASE_PRO_PASS)))
        if row is None:
            return dict(has_pro_pass=False, entitlement=None, order=None)
        entitlement = None
        if row["entitlement_id"] is not None:
            entitlement = {key: row[key] for key in (
                "entitlement_id", "order_id", "sku_code", "material_snapshot_fingerprint", "granted_at", "revoked_at",
            )} | {"status": row["entitlement_status"]}
        return dict(has_pro_pass=row["status"] == "paid" and row["entitlement_status"] == "active",
            entitlement=entitlement, order={key: row[key] for key in (
                "order_id", "sku_code", "amount_fen", "currency", "status", "created_at", "paid_at", "refunded_at",
            )})

    def daily_reconciliation(self, day: date | str) -> dict:
        """Report UTC movements, same-day grants still active at close, and revocations."""
        day = date.fromisoformat(day) if isinstance(day, str) else day
        with self._transaction() as execute:
            report = _row(execute("""
                WITH movements AS (
                    SELECT COALESCE(SUM(CASE WHEN entry_type = 'payment_captured' THEN amount_fen ELSE 0 END), 0) AS received_fen,
                           COALESCE(SUM(CASE WHEN entry_type = 'refund_issued' THEN -amount_fen ELSE 0 END), 0) AS refunded_fen,
                           COUNT(DISTINCT order_id) AS order_count
                    FROM case_billing_ledger WHERE recorded_day = :day
                ), expected AS (
                    SELECT COALESCE(SUM(CASE WHEN paid_at >= :day AND paid_at < :next_day THEN amount_fen ELSE 0 END), 0) AS received_fen,
                           COALESCE(SUM(CASE WHEN refunded_at >= :day AND refunded_at < :next_day THEN amount_fen ELSE 0 END), 0) AS refunded_fen
                    FROM case_entitlement_orders WHERE status IN ('paid', 'refunded')
                )
                SELECT movements.*, movements.received_fen - movements.refunded_fen AS net_fen,
                       (SELECT COUNT(*) FROM case_entitlements WHERE granted_at >= :day AND granted_at < :next_day
                            AND (revoked_at IS NULL OR revoked_at >= :next_day)) AS active_entitlement_count,
                       (SELECT COUNT(*) FROM case_entitlements WHERE revoked_at >= :day AND revoked_at < :next_day) AS revoked_entitlement_count,
                       movements.received_fen - expected.received_fen AS receipt_discrepancy_fen,
                       movements.refunded_fen - expected.refunded_fen AS refund_discrepancy_fen
                FROM movements CROSS JOIN expected
            """, dict(day=day.isoformat(), next_day=(day + timedelta(days=1)).isoformat())))
        report = {key: int(value) for key, value in report.items()}
        report["discrepancy_fen"] = abs(report["receipt_discrepancy_fen"]) + abs(report["refund_discrepancy_fen"])
        return {"recorded_day": day.isoformat(), **report}
