from concurrent.futures import ThreadPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

from app.billing.gateway import PaymentGatewayError, PaymentInitResult, VerifiedPaymentNotice
from app.billing.service import CaseEntitlementService
from app.db.session import SessionStore
from tests.test_stage1b2_payment_gateways import checkout, keys, order_url, place


class FakePayments:
    def __init__(self, client):
        self.client = client
        self.live = {}
        self.closed = set()
        self.creates = []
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
        if state.on_close:
            return await state.on_close(order_id, self.channel)
        if state.fail_close or (order_id not in state.live and order_id not in state.closed):
            raise PaymentGatewayError()
        state.live.pop(order_id, None)
        state.closed.add(order_id)
        return None

    async def query_payment(self, *, order_id):
        if order_id in self.payments.live:
            return "pending"
        if order_id in self.payments.closed:
            return "closed"
        raise PaymentGatewayError()

    def verify_webhook(self, *, headers, raw_body):
        order_id, trade = raw_body.decode().split()
        self.payments.live.pop(order_id, None)
        return VerifiedPaymentNotice(self.channel, order_id, trade, 1990, "CNY", "paid")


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

    payments.fail_create = payments.fail_close = False
    retry = place(client, sid, "wechat", key="retry-in-another-tab")
    assert retry.json()["order_id"] == old_id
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
    for channel in ("wechat", "alipay"):
        order = service.create_order(
            owner_id=session.owner_id, session_id=session.id, idempotency_key=uuid4().hex,
            amount_fen=1990, provider_channel=channel,
        )
        payments.live[order["order_id"]] = channel
        orders.append(order)

    if callback_first:
        response = client.post("/api/billing/webhooks/wechat", content=f"{orders[0]['order_id']} wechat-trade")
        assert response.status_code == 200
        assert not payments.live
    else:
        checkout_response = place(client, session.id, "wechat")
        assert checkout_response.status_code == 200
        assert checkout_response.json()["order_id"] == orders[0]["order_id"]
        assert payments.live == {orders[0]["order_id"]: "wechat"}
    for order in reversed(orders):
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
        db.execute("PRAGMA user_version = 9")
    store.initialize()
    store.initialize()
    assert place(client, sid, "alipay", key="original-key").status_code == 409
    replay = place(client, sid, "wechat", key="original-key")
    assert replay.status_code == 200
    assert replay.json()["order_id"] == before["order_id"]
    assert set(payments.live) == {before["order_id"]}
