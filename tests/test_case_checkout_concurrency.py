import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from multiprocessing import get_context
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.billing.gateway import PaymentGatewayError, PaymentInitResult, VerifiedClosedTrade, VerifiedPaymentNotice
from app.billing.reconciliation import apply_gateway_payment, reconcile_legacy_orders, record_notice
from app.billing.service import CaseEntitlementService
from app.db.session import SessionStore
from app.jobs import cleanup
from tests.test_cleanup_jobs import RecordingCleanupStore
from tests.test_stage1b2_payment_gateways import checkout, keys, order_url, place


class FakePayments:
    def __init__(self, client):
        self.client = client
        self.live = {}
        self.closed = set()
        self.paid = {}
        self.creates = []
        self.close_attempts = []
        self.fail_create = False
        self.fail_close = False
        self.on_create = None
        self.on_close = None

    def install(self):
        for channel in ("wechat", "alipay"):
            self.client.app.state.payment_gateways._channels[channel] = FakeChannel(self, channel)
        return self


class FakeChannel:
    def __init__(self, payments, channel):
        self.payments = payments
        self.channel = channel

    async def create_native_payment(self, *, order_id, amount_fen, **kwargs):
        state = self.payments
        if order_id in state.closed:
            raise PaymentGatewayError()
        state.creates.append((self.channel, order_id))
        state.live[order_id] = self.channel
        if state.on_create:
            await state.on_create(order_id, self.channel)
        if state.fail_create:
            raise PaymentGatewayError()
        return PaymentInitResult(self.channel, f"https://example.test/{order_id}", 900)

    async def close_payment(self, *, order_id):
        state = self.payments
        state.close_attempts.append(order_id)
        if state.on_close:
            return await state.on_close(order_id, self.channel)
        if state.fail_close or (order_id not in state.live and order_id not in state.closed):
            raise PaymentGatewayError()
        state.live.pop(order_id, None)
        state.closed.add(order_id)
        return None

    async def query_payment(self, *, order_id):
        if order_id in self.payments.paid:
            return self.payments.paid[order_id]
        if order_id in self.payments.live:
            return "pending"
        if order_id in self.payments.closed:
            return "closed"
        raise PaymentGatewayError()

    def verify_webhook(self, *, headers, raw_body):
        order_id, trade = raw_body.decode().split()
        self.payments.live.pop(order_id, None)
        notice = VerifiedPaymentNotice(self.channel, order_id, trade, 1990, "CNY", "paid")
        self.payments.paid[order_id] = notice
        return notice


def test_two_tabs_reuse_one_merchant_order(checkout):
    client, store, _, _ = checkout
    payments = FakePayments(client).install()
    sid = store.create_session().id
    barrier = Barrier(2)

    def submit(key):
        barrier.wait(timeout=5)
        return place(client, sid, "wechat", key=key)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, ["tab-1", "tab-2"]))
    assert [response.status_code for response in responses] == [200, 200]
    ids = {response.json()["order_id"] for response in responses}
    assert len(ids) == 1 and payments.live.keys() == ids
    assert len(payments.creates) == 1
    assert place(client, sid, "alipay", key="new-channel").status_code == 200
    assert place(client, sid, "wechat", key="tab-2").status_code == 409
    assert len(payments.live) == 1


def test_timeout_retains_order_until_old_channel_confirms_closure(checkout):
    client, store, _, _ = checkout
    payments = FakePayments(client).install()
    sid = store.create_session().id
    payments.fail_create = payments.fail_close = True
    assert place(client, sid, "wechat", key="uncertain").status_code == 503
    old_id, = payments.live
    assert place(client, sid, "alipay").status_code == 503
    assert payments.live == {old_id: "wechat"}
    assert place(client, sid, "wechat", key="retry-in-another-tab").status_code == 503
    assert payments.creates == [("wechat", old_id)]

    payments.fail_create = payments.fail_close = False
    replacement = place(client, sid, "alipay")
    assert replacement.status_code == 200
    assert payments.closed == {old_id}
    assert payments.live == {replacement.json()["order_id"]: "alipay"}


def test_callback_can_arrive_before_checkout_response(checkout):
    client, store, _, _ = checkout
    payments = FakePayments(client).install()
    sid = store.create_session().id

    async def notice(order_id, channel):
        import httpx

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://test") as sender:
            response = await sender.post(f"/api/billing/webhooks/{channel}", content=f"{order_id} first")
        assert response.status_code == 200

    payments.on_create = notice
    response = place(client, sid, "wechat")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "case_entitlement_already_active"
    assert client.get(order_url(sid) + "/" + payments.creates[0][1]).json()["status"] == "paid"


def test_same_channel_can_replace_an_order_with_an_unrecoverable_qr(checkout):
    client, store, _, _ = checkout
    payments = FakePayments(client).install()
    sid = store.create_session().id
    payments.fail_create = True
    assert place(client, sid, "alipay", key="lost-response").status_code == 503
    old_id, = payments.live
    assert place(client, sid, "alipay", key="lost-response").status_code == 409
    assert payments.closed == {old_id} and not payments.live
    payments.fail_create = False
    assert place(client, sid, "alipay", key="lost-response").status_code == 409
    fresh = place(client, sid, "alipay")
    assert fresh.status_code == 200
    assert set(payments.live) == {fresh.json()["order_id"]}


@pytest.mark.parametrize("callback_first", [False, True])
def test_legacy_double_order_records_both_late_payments(checkout, callback_first):
    client, store, _, _ = checkout
    payments = FakePayments(client).install()
    session = store.create_session()
    service = CaseEntitlementService(store)
    orders = []
    for channel in ("alipay", "wechat"):
        order = service.create_order(
            owner_id=session.owner_id, session_id=session.id, idempotency_key=uuid4().hex,
            amount_fen=1990, provider_channel=channel,
        )
        payments.live[order["order_id"]] = channel
        orders.append(order)

    if callback_first:
        response = client.post("/api/billing/webhooks/alipay", content=f"{orders[0]['order_id']} alipay-trade")
        assert response.status_code == 200
        assert not payments.live
    else:
        checkout_response = place(client, session.id, "alipay")
        assert checkout_response.status_code == 200
        assert checkout_response.json()["order_id"] == orders[0]["order_id"]
        assert payments.live == {orders[0]["order_id"]: "alipay"}
    for order in orders:
        channel, order_id = order["provider_channel"], order["order_id"]
        for _ in range(2):
            response = client.post(f"/api/billing/webhooks/{channel}", content=f"{order_id} {channel}-trade")
            assert response.status_code == 200
        assert client.get(order_url(session.id) + "/" + order_id).json()["status"] == "paid"
    with store.transaction() as db:
        assert db.execute("SELECT count(*), sum(amount_fen) FROM case_billing_ledger").fetchone()[:] == (2, 3980)
    assert place(client, session.id, "alipay").status_code == 409


def test_payment_wins_the_channel_switch_race(checkout):
    client, store, _, _ = checkout
    payments = FakePayments(client).install()
    sid = store.create_session().id
    first = place(client, sid, "wechat").json()

    async def paid(order_id, channel):
        payments.live.pop(order_id)
        return VerifiedPaymentNotice(channel, order_id, "paid-during-close", 1990, "CNY", "paid")

    payments.on_close = paid
    switched = place(client, sid, "alipay")
    assert switched.status_code == 409
    assert switched.json()["detail"]["code"] == "case_entitlement_already_active"
    assert payments.creates == [("wechat", first["order_id"])]
    for _ in range(2):
        callback = client.post("/api/billing/webhooks/wechat", content=f"{first['order_id']} paid-during-close")
        assert callback.status_code == 200
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM case_billing_ledger").fetchone()[0] == 1


@pytest.mark.parametrize("matching", [False, True])
def test_alipay_closed_trade_reconciles_payment_committed_during_close(checkout, monkeypatch, matching):
    client, store, _, _ = checkout
    payments = FakePayments(client).install()
    case = store.create_session()
    old = place(client, case.id, "alipay").json()
    service = CaseEntitlementService(store)

    async def close(order_id, channel):
        payments.live.pop(order_id)
        # The callback got a signed paid query before close got the signed CLOSED query.
        service.capture_payment_and_grant(
            order_id=order_id, owner_id=case.owner_id, provider_channel=channel,
            provider_trade_no="earlier-trade", amount_fen=1990, current_state_verified=True,
        )
        return VerifiedClosedTrade(channel, order_id, "earlier-trade" if matching else "other-trade", 1990, "CNY")

    payments.on_close = close
    response = place(client, case.id, "wechat")
    assert response.status_code == (200 if matching else 409)
    current = service.find_order(old["order_id"])
    assert (current["status"], current["payment_reconciliation"]) == (
        ("refunded", None) if matching else ("paid", "review")
    )
    with store.transaction() as db:
        expected = (2, 0) if matching else (1, 1990)
        assert db.execute("SELECT count(*), sum(amount_fen) FROM case_billing_ledger").fetchone()[:] == expected
    if not matching:
        async def query(*, order_id):
            return VerifiedClosedTrade("alipay", order_id, "earlier-trade", 1990, "CNY")

        gateways = client.app.state.payment_gateways
        monkeypatch.setattr(gateways.get("alipay"), "query_payment", query)
        worker = CaseEntitlementService(store, now=lambda: datetime.now(UTC) + timedelta(hours=1))
        assert asyncio.run(reconcile_legacy_orders(worker, gateways)) == 1
        assert worker.find_order(old["order_id"])["status"] == "refunded"


def test_active_pass_is_reported_while_a_legacy_order_remains_uncertain(checkout):
    client, store, _, _ = checkout
    payments = FakePayments(client).install()
    session = store.create_session()
    first = place(client, session.id, "wechat").json()
    legacy = CaseEntitlementService(store).create_order(
        owner_id=session.owner_id, session_id=session.id, idempotency_key="legacy", amount_fen=1990,
        provider_channel="alipay",
    )
    payments.live[legacy["order_id"]] = "alipay"
    payments.fail_close = True
    response = client.post("/api/billing/webhooks/wechat", content=f"{first['order_id']} first")
    assert response.status_code == 200
    retry = place(client, session.id, "alipay")
    assert retry.status_code == 409
    assert retry.json()["detail"]["code"] == "case_entitlement_already_active"
    assert payments.live == {legacy["order_id"]: "alipay"}


@pytest.mark.parametrize("provider_result", ["closed", "paid", "refunded", "closed_after_original_refund"])
def test_legacy_close_retries_after_gateway_recovers(checkout, monkeypatch, provider_result):
    client, store, _, _ = checkout
    payments = FakePayments(client).install()
    session = store.create_session()
    first = place(client, session.id, "wechat").json()
    legacy = CaseEntitlementService(store).create_order(
        owner_id=session.owner_id, session_id=session.id, idempotency_key="legacy-before-restart", amount_fen=1990,
        provider_channel="alipay",
    )
    old_id = legacy["order_id"]
    payments.live[old_id] = "alipay"
    payments.fail_close = True
    response = client.post("/api/billing/webhooks/wechat", content=f"{first['order_id']} first")
    assert response.status_code == 200
    assert payments.close_attempts == [old_id]
    assert CaseEntitlementService(store).find_order(old_id)["status"] == "pending"

    # Each invocation represents a fresh process launched by the cleanup timer.
    # The original callback is acknowledged and no further request drives recovery.
    now = datetime.now(UTC) + timedelta(hours=1)
    monkeypatch.setattr("app.config.get_settings", lambda: client.app.state.settings.model_copy(
        update={"deployment_mode": "production"},
    ))
    monkeypatch.setattr("app.db.engine.create_database_engine", lambda settings: SimpleNamespace(dispose=lambda: None))
    monkeypatch.setattr("app.db.postgres.PostgresApplicationStore", lambda *args, **kwargs: SessionStore(store.path))
    monkeypatch.setattr("app.deps.build_deletion_service", lambda *args: None)
    monkeypatch.setattr("app.limits.reservations.PostgresQuotaStore", lambda engine: None)
    monkeypatch.setattr("app.limits.reservations.QuotaService", lambda *args, **kwargs: None)
    monkeypatch.setattr(cleanup, "PostgresCleanupStore", lambda engine: RecordingCleanupStore())
    monkeypatch.setattr("app.billing.gateway.PaymentGatewayRegistry", lambda settings: client.app.state.payment_gateways)
    monkeypatch.setattr(
        "app.billing.service.CaseEntitlementService", lambda repository: CaseEntitlementService(repository, now=lambda: now),
    )

    assert cleanup.main(["--limit", "1"]) == 0
    assert payments.close_attempts == [old_id, old_id]
    assert CaseEntitlementService(store).find_order(old_id)["status"] == "pending"
    assert cleanup.main(["--limit", "1"]) == 0
    assert payments.close_attempts == [old_id, old_id]

    if provider_result == "closed_after_original_refund":
        CaseEntitlementService(store).record_refund_and_revoke(
            order_id=first["order_id"], owner_id=session.owner_id, idempotency_key="original-payment-refund",
        )
    if provider_result == "paid":
        async def confirmed_payment(order_id, channel):
            payments.live.pop(order_id)
            return VerifiedPaymentNotice(channel, order_id, "late-paid", 1990, "CNY", "paid")

        payments.on_close = confirmed_payment
    elif provider_result == "refunded":
        async def callback_and_refund(order_id, channel):
            import httpx

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://test") as sender:
                callback = await sender.post(f"/api/billing/webhooks/{channel}", content=f"{order_id} late-paid")
            assert callback.status_code == 200
            await asyncio.to_thread(
                CaseEntitlementService(store).record_refund_and_revoke,
                order_id=order_id, owner_id=session.owner_id, idempotency_key="refund-racing-close",
            )
            raise PaymentGatewayError()

        payments.on_close = callback_and_refund
    payments.fail_close = False
    now += timedelta(hours=1)
    assert cleanup.main(["--limit", "1"]) == 0
    assert payments.close_attempts == [old_id, old_id, old_id]
    expected_status = "closed" if provider_result == "closed_after_original_refund" else provider_result
    assert CaseEntitlementService(store).find_order(old_id)["status"] == expected_status
    assert not payments.live
    assert len(payments.creates) == 1
    if provider_result in {"paid", "refunded"}:
        replay = client.post("/api/billing/webhooks/alipay", content=f"{old_id} late-paid")
        assert replay.status_code == 200
    with store.transaction() as db:
        expected = {"closed": (1, 1990), "paid": (2, 3980), "refunded": (3, 1990),
                    "closed_after_original_refund": (2, 0)}
        assert db.execute("SELECT count(*), sum(amount_fen) FROM case_billing_ledger").fetchone()[:] == expected[provider_result]


@pytest.mark.parametrize("refund_winner", [False, True])
def test_periodic_close_rechecks_after_checkout_lock_contention(checkout, refund_winner):
    client, store, _, _ = checkout
    payments = FakePayments(client).install()
    case = store.create_session()
    first = place(client, case.id, "wechat").json()
    service = CaseEntitlementService(store)
    legacy = service.create_order(
        owner_id=case.owner_id, session_id=case.id, idempotency_key="legacy-in-flight", amount_fen=1990,
        provider_channel="alipay",
    )
    legacy_id = legacy["order_id"]
    payments.live[legacy_id] = "alipay"
    gateways = client.app.state.payment_gateways
    worker = CaseEntitlementService(store, now=lambda: datetime.now(UTC) + timedelta(hours=1))

    with service.checkout_lock(case.id):
        paid = client.post("/api/billing/webhooks/wechat", content=f"{first['order_id']} first")
        assert paid.status_code == 200
        assert asyncio.run(reconcile_legacy_orders(worker, gateways)) == 0
        assert not payments.close_attempts
        if refund_winner:
            service.record_refund_and_revoke(
                order_id=first["order_id"], owner_id=case.owner_id, idempotency_key="first-refund",
            )

    if refund_winner:
        payments.fail_close = True
        assert place(client, case.id, "alipay").status_code == 503
        assert payments.creates == [("wechat", first["order_id"])]
        payments.close_attempts.clear()
        payments.fail_close = False
    assert asyncio.run(reconcile_legacy_orders(worker, gateways)) == 1
    assert payments.close_attempts == [legacy_id]
    assert service.find_order(legacy_id)["status"] == "closed"
    if refund_winner:
        new_checkout = place(client, case.id, "alipay")
        assert new_checkout.status_code == 200
        assert new_checkout.json()["order_id"] != legacy_id
        assert service.find_order(first["order_id"])["status"] == "refunded"
        assert asyncio.run(reconcile_legacy_orders(worker, gateways)) == 0
        assert payments.live == {new_checkout.json()["order_id"]: "alipay"}


def _sqlite_worker(path, scope, key, ready, result):
    service = CaseEntitlementService(SessionStore(Path(path)))
    ready.wait(timeout=15)
    with service.checkout_lock(scope["session_id"]):
        order = service.create_order(
            **scope, idempotency_key=key, amount_fen=1990, provider_channel="wechat", checkout=True,
        )
        code, _ = service.cached_payment(order)
        if not code:
            service.save_payment_code(order["order_id"], "weixin://wxpay/bizpayurl?process", 900)
        result.put((order["order_id"], not code))


def _sqlite_payment_recovery_worker(path, order_id, result):
    service = CaseEntitlementService(SessionStore(Path(path)))
    state = VerifiedPaymentNotice("alipay", order_id, "conflicting-trade", 1990, "CNY", "refunded")
    outcome = asyncio.run(apply_gateway_payment(service, service.find_order(order_id), state))
    result.put(outcome is None)


def test_alipay_conflict_is_visible_to_another_process(checkout):
    client, store, _, _ = checkout
    case = store.create_session()
    order = place(client, case.id, "alipay").json()
    service = CaseEntitlementService(store)
    assert asyncio.run(record_notice(service, service.find_order(order["order_id"]), VerifiedPaymentNotice(
        "alipay", order["order_id"], "original-trade", 1990, "CNY", "paid",
    ))) is None
    context = get_context("spawn")
    result = context.Queue()
    worker = context.Process(target=_sqlite_payment_recovery_worker, args=(str(store.path), order["order_id"], result))
    worker.start()
    try:
        assert result.get(timeout=20)
    finally:
        worker.join(timeout=5)
        if worker.is_alive():
            worker.terminate()
            worker.join(timeout=5)
    assert worker.exitcode == 0
    assert service.find_order(order["order_id"])["payment_reconciliation"] == "review"
    assert not service.has_active_entitlement(case.id, case.owner_id)
    with store.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM case_billing_ledger").fetchone()[0] == 0


def test_sqlite_checkout_serializes_separate_worker_processes(checkout):
    _, store, _, _ = checkout
    case = store.create_session()
    scope = {"session_id": case.id, "owner_id": case.owner_id}
    context = get_context("spawn")
    ready, result = context.Barrier(2), context.Queue()
    workers = [
        context.Process(target=_sqlite_worker, args=(str(store.path), scope, str(index), ready, result))
        for index in range(2)
    ]
    for worker in workers:
        worker.start()
    try:
        results = [result.get(timeout=25) for _ in workers]
    finally:
        for worker in workers:
            worker.join(timeout=5)
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)
    assert all(worker.exitcode == 0 for worker in workers)
    assert len({order_id for order_id, _ in results}) == 1
    assert sum(created for _, created in results) == 1


def test_sqlite_v9_upgrade_preserves_existing_orders_and_key_bindings(checkout):
    client, store, _, _ = checkout
    payments = FakePayments(client).install()
    sid = store.create_session().id
    before = place(client, sid, "wechat", key="original-key").json()
    with store.transaction(immediate=True) as db:
        db.execute("DROP TABLE case_checkout_keys")
        db.execute("ALTER TABLE case_entitlement_orders DROP COLUMN checkout_code_url")
        db.execute("ALTER TABLE case_entitlement_orders DROP COLUMN checkout_code_expires_at")
        db.execute("ALTER TABLE case_entitlement_orders DROP COLUMN payment_reconciliation")
        db.execute("ALTER TABLE case_entitlement_orders DROP COLUMN close_required")
        db.execute("ALTER TABLE case_entitlement_orders DROP COLUMN payment_evidence")
        db.execute("PRAGMA user_version = 9")
    store.initialize()
    store.initialize()
    assert place(client, sid, "alipay", key="original-key").status_code == 409
    replay = place(client, sid, "wechat", key="original-key")
    assert replay.status_code == 200
    assert replay.json()["order_id"] == before["order_id"]
    assert set(payments.live) == {before["order_id"]}


def test_sqlite_v10_reconstructs_legacy_obligation_after_original_refund(checkout):
    _, store, _, _ = checkout
    case = store.create_session()
    service = CaseEntitlementService(store)
    scope = dict(owner_id=case.owner_id, session_id=case.id, amount_fen=1990, provider_channel="wechat")
    first = service.create_order(**scope, idempotency_key="winner")
    legacy = service.create_order(**scope, idempotency_key="legacy")
    service.capture_payment_and_grant(
        order_id=first["order_id"], provider_trade_no="winner-trade",
        **{key: scope[key] for key in ("owner_id", "amount_fen", "provider_channel")},
    )
    service.record_refund_and_revoke(
        order_id=first["order_id"], owner_id=case.owner_id, idempotency_key="winner-refund",
    )
    with store.transaction(immediate=True) as db:
        db.execute("ALTER TABLE case_entitlement_orders DROP COLUMN payment_reconciliation")
        db.execute("ALTER TABLE case_entitlement_orders DROP COLUMN close_required")
        db.execute("ALTER TABLE case_entitlement_orders DROP COLUMN payment_evidence")
        db.execute("PRAGMA user_version = 10")
    store.initialize()
    assert service.find_order(legacy["order_id"])["close_required"]


def test_sqlite_v11_keeps_preexisting_review_and_recovers_close_obligation(checkout):
    _, store, _, _ = checkout
    case = store.create_session()
    service = CaseEntitlementService(store)
    scope = dict(owner_id=case.owner_id, session_id=case.id, amount_fen=1990)
    paid = service.create_order(**scope, provider_channel="wechat", idempotency_key="v11-paid")
    old = service.create_order(**scope, provider_channel="alipay", idempotency_key="v11-old")
    service.capture_payment_and_grant(
        order_id=paid["order_id"], owner_id=case.owner_id, provider_channel="wechat",
        provider_trade_no="v11-paid-trade", amount_fen=1990,
    )
    service.record_refund_and_revoke(
        order_id=paid["order_id"], owner_id=case.owner_id, idempotency_key="v11-paid-refund",
    )
    service.mark_order_reconciliation(old["order_id"], review=True)
    with store.transaction(immediate=True) as db:
        db.execute("ALTER TABLE case_entitlement_orders DROP COLUMN close_required")
        db.execute("ALTER TABLE case_entitlement_orders DROP COLUMN payment_evidence")
        db.execute("PRAGMA user_version = 11")

    reopened_store = SessionStore(store.path)
    reopened_store.initialize()
    reopened = CaseEntitlementService(reopened_store)
    order = reopened.find_order(old["order_id"])
    assert order["close_required"] and order["payment_reconciliation"] == "review"
    assert asyncio.run(apply_gateway_payment(reopened, order, VerifiedPaymentNotice(
        "alipay", old["order_id"], "previously-unrecorded", 1990, "CNY", "paid",
    ))) is None
    assert not reopened.has_active_entitlement(case.id, case.owner_id)
