"""Transactional, provider-independent orders and full refunds for a case pass."""
from __future__ import annotations

import json
import re
import sqlite3
import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from math import ceil
from threading import BoundedSemaphore
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.agent.errors import SessionNotFoundError, StorageUnavailableError
from app.db.engine import database_transaction
from app.db.postgres import PostgresApplicationStore
from app.db.session import SessionStore


CASE_PRO_PASS = "case_pro_pass"
_LEGACY_CLOSE_RETRY_INTERVAL = timedelta(minutes=30)
# The application pool has five regular connections plus overflow. Leave
# connections available for callbacks while checkout waits on payment providers.
_POSTGRES_CHECKOUT_SLOTS = BoundedSemaphore(4)
PaymentIdentity = tuple[str | None, int | None, str | None]


class BillingConflictError(RuntimeError):
    """The operation conflicts with an existing order or ledger entry."""


class CaseEntitlementAlreadyActiveError(BillingConflictError):
    """This case already has an active pass."""


class PaymentRequiresCurrentStateError(BillingConflictError):
    """First Alipay settlement requires the current authenticated trade state."""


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
        self._checkout_connection = None

    @contextmanager
    def checkout_lock(self, session_id: str, *, wait: bool = True):
        """Serialize gateway operations across workers without blocking payment callbacks."""
        if self._sqlite:
            # The sidecar holds only SQLite's checkout mutex. The application
            # database must stay writable while a gateway call is in flight.
            try:
                connection = sqlite3.connect(
                    f"{self._store.path}.checkout-lock", timeout=5 if wait else 0, check_same_thread=False,
                )
                try:
                    connection.execute("BEGIN IMMEDIATE")
                    yield
                finally:
                    connection.close()
            except sqlite3.Error as exc:
                raise StorageUnavailableError() from exc
            return

        arguments = {"session_id": session_id}
        lock_key = "hashtext('case_checkout'), hashtext(:session_id)"
        deadline = time.monotonic() + 5
        if not _POSTGRES_CHECKOUT_SLOTS.acquire(blocking=False):
            raise StorageUnavailableError()
        try:
            while True:
                with self._store.engine.connect() as connection:
                    acquired = connection.execute(text(f"SELECT pg_try_advisory_lock({lock_key})"), arguments).scalar_one()
                    if acquired:
                        try:
                            connection.commit()
                            self._checkout_connection = connection
                            yield
                        finally:
                            self._checkout_connection = None
                            try:
                                connection.rollback()
                                connection.execute(text(f"SELECT pg_advisory_unlock({lock_key})"), arguments)
                                connection.commit()
                            except SQLAlchemyError:
                                connection.invalidate()
                        return
                if not wait or time.monotonic() >= deadline:
                    raise StorageUnavailableError()
                time.sleep(0.05)
        except SQLAlchemyError as exc:
            raise StorageUnavailableError() from exc
        finally:
            _POSTGRES_CHECKOUT_SLOTS.release()

    @contextmanager
    def _transaction(self, *, write: bool = False):
        if self._sqlite:
            try:
                with self._store.transaction(immediate=write) as connection:
                    yield lambda statement, params: connection.execute(statement, params)
            except sqlite3.Error as exc:
                raise StorageUnavailableError() from exc
        else:
            locked_connection = self._checkout_connection
            if locked_connection is not None and locked_connection.invalidated:
                raise StorageUnavailableError()
            try:
                transaction = (locked_connection.begin() if locked_connection is not None
                               else database_transaction(self._store.engine))
                with transaction as active_connection:
                    connection = locked_connection if locked_connection is not None else active_connection

                    def execute(statement, params):
                        result = connection.execute(text(statement), params)
                        return result.mappings() if result.returns_rows else result

                    yield execute
            except SQLAlchemyError as exc:
                raise StorageUnavailableError() from exc

    def _timestamp(self) -> str:
        return self._now().astimezone(UTC).isoformat(timespec="microseconds")

    @staticmethod
    def _pending_orders(execute, params: dict) -> list[dict]:
        return [dict(row) for row in execute("""
            SELECT * FROM case_entitlement_orders
            WHERE owner_id = :owner_id AND session_id = :session_id AND sku_code = :sku_code AND status = 'pending'
            ORDER BY created_at, order_id
        """, params)]

    @staticmethod
    def _checkout_replay(execute, params: dict) -> dict | None:
        replay = _row(execute("""
            SELECT o.*, k.material_snapshot_fingerprint AS request_fingerprint
            FROM case_checkout_keys k JOIN case_entitlement_orders o ON o.order_id = k.order_id
            WHERE k.owner_id = :owner_id AND k.idempotency_key = :idempotency_key
        """, params))
        if replay is not None and (
            any(replay[key] != params[key] for key in ("session_id", "sku_code"))
            or (params["provider_channel"] is not None and replay["provider_channel"] != params["provider_channel"])
            or replay["request_fingerprint"] != params["material_snapshot_fingerprint"]
        ):
            raise BillingConflictError("下单幂等键已用于不同的订单参数")
        return replay

    def checkout_orders(self, **params) -> tuple[dict | None, list[dict], bool]:
        with self._transaction() as execute:
            return (
                self._checkout_replay(execute, params),
                self._pending_orders(execute, params),
                self._has_active_entitlement(execute, params["session_id"], params["owner_id"], params["sku_code"]),
            )

    def _legacy_close_candidates(
        self, execute, *, limit: int, paid_order_id: str | None, order_id: str | None = None,
    ) -> list[dict]:
        cutoff = self._now().astimezone(UTC)
        if paid_order_id is None:
            cutoff -= _LEGACY_CLOSE_RETRY_INTERVAL
        return [dict(row) for row in execute("""
            SELECT pending.* FROM case_entitlement_orders pending
            WHERE (pending.status = 'pending' AND pending.close_required
                   OR pending.status IN ('pending', 'closed', 'paid') AND pending.payment_reconciliation = 'review')
                AND pending.order_id = COALESCE(:order_id, pending.order_id)
                AND pending.updated_at <= :cutoff
                AND (CAST(:paid_order_id AS VARCHAR(36)) IS NULL OR EXISTS (
                    SELECT 1 FROM case_entitlement_orders paid
                    WHERE paid.order_id = :paid_order_id AND paid.status IN ('paid', 'refunded')
                        AND pending.owner_id = paid.owner_id AND pending.session_id = paid.session_id
                        AND pending.sku_code = paid.sku_code AND pending.created_at <= paid.paid_at
                        AND pending.updated_at <= paid.paid_at
                ))
            ORDER BY pending.updated_at, pending.order_id
            LIMIT :limit
        """, dict(order_id=order_id, paid_order_id=paid_order_id, limit=limit,
                  cutoff=cutoff.isoformat(timespec="microseconds")))]

    def pending_legacy_orders(self, *, limit: int, paid_order_id: str | None = None) -> list[dict]:
        with self._transaction() as execute:
            return self._legacy_close_candidates(execute, paid_order_id=paid_order_id, limit=limit)

    def begin_legacy_close_attempt(self, order_id: str, paid_order_id: str | None) -> bool:
        """Recheck eligibility inside the checkout lock and persist the retry time."""
        with self._transaction(write=True) as execute:
            if not self._legacy_close_candidates(execute, paid_order_id=paid_order_id, order_id=order_id, limit=1):
                return False
            return execute("""
                UPDATE case_entitlement_orders SET updated_at = :now
                WHERE order_id = :order_id AND status IN ('pending', 'closed', 'paid')
                    AND (close_required OR payment_reconciliation = 'review') RETURNING order_id
            """, dict(order_id=order_id, now=self._timestamp())).fetchone() is not None

    def _lock_checkout_order(self, execute, order_id: str) -> dict:
        return _row(execute(
            "SELECT * FROM case_entitlement_orders WHERE order_id = :order_id" + ("" if self._sqlite else " FOR UPDATE"),
            {"order_id": order_id},
        ))

    def mark_order_reconciliation(self, order_id: str, *, review: bool = False) -> dict:
        with self._transaction(write=True) as execute:
            order = self._lock_checkout_order(execute, order_id)
            if review:
                if order["status"] != "refunded":
                    self._save_payment_review(execute, order, json.loads(order["payment_evidence"] or "{}"))
                return self._lock_checkout_order(execute, order_id)
            execute("""
                UPDATE case_entitlement_orders
                SET close_required = TRUE, checkout_code_url = NULL, checkout_code_expires_at = NULL,
                    updated_at = :now
                WHERE order_id = :order_id AND status = 'pending' AND NOT close_required
                    AND payment_reconciliation IS NULL
            """, dict(order_id=order_id, now=self._timestamp()))
            return self._lock_checkout_order(execute, order_id)

    def _remember_payment_notice(self, execute, order: dict, identity: PaymentIdentity) -> None:
        """Save the authenticated callback under the same row lock as settlement."""
        evidence = json.loads(order["payment_evidence"] or "{}")
        notice = list(identity)
        if "notice" not in evidence:
            evidence["notice"] = notice
        elif evidence["notice"] != notice:
            evidence.setdefault("other_notice", notice)
        self._save_payment_review(execute, order, evidence)

    def _save_payment_review(self, execute, order: dict, evidence: dict) -> None:
        data = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))
        if order["payment_reconciliation"] == "review" and order["payment_evidence"] == data:
            return
        execute("""
            UPDATE case_entitlement_orders SET payment_reconciliation = 'review',
                payment_evidence = :evidence, updated_at = :now, checkout_code_url = NULL, checkout_code_expires_at = NULL
            WHERE order_id = :order_id
        """, dict(order_id=order["order_id"], evidence=data, now=self._timestamp()))

    def _accept_payment_identity(self, execute, order: dict, identity: PaymentIdentity, *, state: str) -> bool:
        evidence = json.loads(order["payment_evidence"] or "{}")
        expected = [evidence["notice"]] if "notice" in evidence else []
        if order["provider_trade_no"] is not None:
            expected.append((order["provider_trade_no"], order["amount_fen"], order["currency"]))
        if any(
            observed is not None and observed != known
            for anchor in expected for observed, known in zip(identity, anchor)
        ):
            evidence["query_conflict"] = {"state": state, "identity": list(identity)}
            self._save_payment_review(execute, order, evidence)
            return False
        return "other_notice" not in evidence and (not evidence.get("prior_review") or bool(expected))

    def close_order_for_payment(
        self, order_id: str, *, review: bool = False,
        observed_identity: PaymentIdentity | None = None,
    ) -> bool:
        """Retire a code after authenticated closure, preserving any financial review."""
        with self._transaction(write=True) as execute:
            current = self._lock_checkout_order(execute, order_id)
            now = self._timestamp()
            if observed_identity is not None and current["status"] != "refunded":
                self._accept_payment_identity(execute, current, observed_identity, state="closed")
            if current["status"] == "paid" and current["provider_channel"] == "alipay":
                review = True
            execute("""
                UPDATE case_entitlement_orders SET
                    status = CASE WHEN status = 'pending' THEN 'closed' ELSE status END,
                    updated_at = :now,
                    checkout_code_url = NULL, checkout_code_expires_at = NULL, close_required = FALSE,
                    payment_reconciliation = CASE
                        WHEN :review OR payment_reconciliation = 'review' THEN 'review' ELSE NULL END
                WHERE order_id = :order_id AND (status = 'pending'
                    OR (status IN ('closed', 'paid') AND payment_reconciliation IS NULL AND :review))
            """, dict(order_id=order_id, review=review, now=now))
            return current["status"] == "refunded" or not (review or current["payment_reconciliation"] == "review")

    def cached_payment(self, order: dict) -> tuple[str, int]:
        expires_at = order["checkout_code_expires_at"]
        if order["status"] == "pending" and not order["close_required"] and order["payment_reconciliation"] is None and expires_at:
            remaining = ceil((datetime.fromisoformat(expires_at) - self._now()).total_seconds())
            if remaining > 0:
                return order["checkout_code_url"], remaining
        return "", 0

    def save_payment_code(self, order_id: str, code_url: str, expires_in_seconds: int) -> dict:
        with self._transaction(write=True) as execute:
            now = self._now().astimezone(UTC)
            execute("""
                UPDATE case_entitlement_orders
                SET checkout_code_url = :code_url, checkout_code_expires_at = :expires_at
                WHERE order_id = :order_id AND status = 'pending' AND NOT close_required AND payment_reconciliation IS NULL
            """, dict(order_id=order_id, code_url=code_url,
                expires_at=(now + timedelta(seconds=expires_in_seconds)).isoformat(timespec="microseconds")))
            return _row(execute("SELECT * FROM case_entitlement_orders WHERE order_id = :order_id", {"order_id": order_id}))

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
            if checkout:
                if self._has_active_entitlement(execute, params["session_id"], params["owner_id"], params["sku_code"]):
                    raise CaseEntitlementAlreadyActiveError()
                replay = self._checkout_replay(execute, params)
                pending = self._pending_orders(execute, params)
                if len(pending) > 1 or (replay is not None and replay["status"] != "pending"):
                    raise BillingConflictError()
                if pending:
                    order = pending[0]
                    if order["provider_channel"] != provider_channel or order["close_required"] or order["payment_reconciliation"] is not None:
                        raise BillingConflictError()
                    self._bind_checkout_key(execute, order, params)
                    return order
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
            self._bind_checkout_key(execute, order, params)
            return order

    @staticmethod
    def _bind_checkout_key(execute, order: dict, params: dict) -> None:
        bound = params | {"order_id": order["order_id"]}
        execute("""
            INSERT INTO case_checkout_keys (owner_id, idempotency_key, order_id, session_id, material_snapshot_fingerprint)
            VALUES (:owner_id, :idempotency_key, :order_id, :session_id, :material_snapshot_fingerprint)
            ON CONFLICT (owner_id, idempotency_key) DO NOTHING
        """, bound)
        binding = CaseEntitlementService._checkout_replay(execute, params)
        if binding["order_id"] != order["order_id"]:
            raise BillingConflictError("下单幂等键已用于不同的订单参数")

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
        current_state_verified: bool = False,
        fully_refunded: bool = False,
        requires_prior_payment: bool = False,
    ) -> dict | None:
        _identifier(provider_channel, 64)
        _identifier(provider_trade_no, 128)
        with self._transaction(write=True) as execute:
            if not self._sqlite:
                # Match the order-creation lock order even if the case has
                # expired. The payment itself still belongs in the ledger.
                execute("""
                    SELECT s.id FROM consultation_sessions s JOIN case_entitlement_orders o
                        ON s.id = CAST(o.session_id AS UUID) AND s.owner_id = CAST(o.owner_id AS UUID)
                    WHERE o.order_id = :order_id AND o.owner_id = :owner_id FOR UPDATE OF s
                """, dict(order_id=str(UUID(order_id)), owner_id=str(UUID(owner_id)))).fetchone()
            order = self._lock_order(execute, order_id=order_id, owner_id=owner_id)
            if order["provider_channel"] not in {None, provider_channel}:
                raise BillingConflictError("订单状态或支付渠道不允许入账")
            if provider_channel == "alipay" and current_state_verified and order["status"] != "refunded":
                if not self._accept_payment_identity(execute, order, (provider_trade_no, amount_fen, currency),
                        state="closed" if requires_prior_payment else ("refunded" if fully_refunded else "paid")):
                    return None
                evidence = json.loads(order["payment_evidence"] or "{}")
                if requires_prior_payment and "notice" not in evidence and order["status"] != "paid":
                    return None
            if provider_channel == "alipay" and not current_state_verified and (
                order["status"] in {"pending", "closed"} or
                (order["status"] == "paid" and order["payment_reconciliation"] == "review")
            ):
                _money(amount_fen, currency)
                self._remember_payment_notice(execute, order, (provider_trade_no, amount_fen, currency))
                return None
            if (order["amount_fen"], order["currency"]) != (amount_fen, currency):
                raise BillingConflictError("实收金额或币种与订单不符")
            _money(amount_fen, currency)
            if order["status"] in {"paid", "refunded"}:
                if (order["provider_channel"], order["provider_trade_no"]) != (provider_channel, provider_trade_no):
                    raise BillingConflictError("此订单已绑定其他支付交易")
                if order["status"] == "paid":
                    if fully_refunded:
                        self._record_full_refund(execute, order, f"refund:provider:{order_id}", self._timestamp())
                    elif order["payment_reconciliation"] == "review":
                        raise PaymentRequiresCurrentStateError()
                return self._entitlement(execute, order)
            if order["status"] not in {"pending", "closed"}:
                raise BillingConflictError("订单状态或支付渠道不允许入账")
            if provider_channel == "alipay" and order["status"] == "closed" and not fully_refunded:
                raise PaymentRequiresCurrentStateError()
            now = self._timestamp()
            order |= dict(provider_channel=provider_channel, provider_trade_no=provider_trade_no,
                now=now, entitlement_id=str(uuid4()), status="refunded" if fully_refunded else "paid",
                revoked_at=now if fully_refunded else None, entitlement_status="revoked" if fully_refunded else "active")
            try:
                execute("""
                    UPDATE case_entitlement_orders SET status = :status, provider_channel = :provider_channel,
                        provider_trade_no = :provider_trade_no, paid_at = :now, updated_at = :now,
                        refunded_at = :revoked_at, checkout_code_url = NULL, checkout_code_expires_at = NULL,
                        payment_reconciliation = NULL, close_required = FALSE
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
            if fully_refunded:
                self._append_refund(execute, order, f"refund:provider:{order_id}", now)
            execute("""
                INSERT INTO case_entitlements (entitlement_id, owner_id, session_id, order_id, sku_code, status,
                    material_snapshot_fingerprint, granted_at, revoked_at)
                VALUES (:entitlement_id, :owner_id, :session_id, :order_id, :sku_code, :entitlement_status,
                    :material_snapshot_fingerprint, :now, :revoked_at)
            """, order)
            if not fully_refunded:
                execute("""
                    UPDATE case_entitlement_orders SET close_required = TRUE,
                        checkout_code_url = NULL, checkout_code_expires_at = NULL
                    WHERE owner_id = :owner_id AND session_id = :session_id AND sku_code = :sku_code
                        AND status = 'pending' AND provider_channel IS NOT NULL
                        AND NOT close_required AND created_at <= :now
                """, order)
            return self._entitlement(execute, order)

    def _append_refund(self, execute, order: dict, key: str, now: str) -> None:
        if not self._append_ledger(execute, order, key=key, entry_type="refund_issued",
                now=now, amount_fen=-order["amount_fen"]):
            raise BillingConflictError("此退款幂等键已用于其他订单")

    def _record_full_refund(self, execute, order: dict, key: str, now: str) -> None:
        self._append_refund(execute, order, key, now)
        order["now"] = now
        execute("""
            UPDATE case_entitlement_orders SET status = 'refunded', refunded_at = :now, updated_at = :now,
                payment_reconciliation = NULL, close_required = FALSE
            WHERE order_id = :order_id
        """, order)
        execute("""
            UPDATE case_entitlements SET status = 'revoked', revoked_at = :now WHERE order_id = :order_id
        """, order)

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
            self._record_full_refund(execute, order, key, self._timestamp())
            return self._entitlement(execute, order)

    _active_entitlement_query = """
        SELECT 1 FROM case_entitlement_orders o JOIN case_entitlements e ON e.order_id = o.order_id
        WHERE o.owner_id = :owner_id AND o.session_id = :session_id AND o.sku_code = :sku
            AND o.status = 'paid' AND e.status = 'active' LIMIT 1
    """

    def _has_active_entitlement(self, execute, session_id: str, owner_id: str, sku_code: str = CASE_PRO_PASS) -> bool:
        return execute(self._active_entitlement_query, dict(
            owner_id=owner_id, session_id=session_id, sku=sku_code,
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
                    e.entitlement_id, e.status AS entitlement_status, e.material_snapshot_fingerprint, e.granted_at, e.revoked_at,
                    (SELECT p.order_id FROM case_entitlement_orders p
                     WHERE p.owner_id = o.owner_id AND p.session_id = o.session_id AND p.sku_code = o.sku_code
                         AND p.status = 'pending'
                     ORDER BY CASE WHEN p.close_required OR p.payment_reconciliation IS NOT NULL THEN 0 ELSE 1 END,
                         p.created_at, p.order_id LIMIT 1) AS checkout_order_id
                FROM case_entitlement_orders o LEFT JOIN case_entitlements e ON e.order_id = o.order_id
                WHERE o.owner_id = :owner_id AND o.session_id = :session_id AND o.sku_code = :sku
                ORDER BY CASE WHEN o.status = 'paid' AND e.status = 'active' THEN 0 ELSE 1 END,
                    o.created_at DESC, o.order_id DESC LIMIT 1
            """, dict(owner_id=owner_id, session_id=session_id, sku=CASE_PRO_PASS)))
        if row is None:
            return dict(has_pro_pass=False, entitlement=None, order=None, checkout_order_id=None)
        entitlement = None
        if row["entitlement_id"] is not None:
            entitlement = {key: row[key] for key in (
                "entitlement_id", "order_id", "sku_code", "material_snapshot_fingerprint", "granted_at", "revoked_at",
            )} | {"status": row["entitlement_status"]}
        return dict(has_pro_pass=row["status"] == "paid" and row["entitlement_status"] == "active",
            checkout_order_id=row["checkout_order_id"],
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
