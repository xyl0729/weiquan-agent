"""Payment HTTP contracts with actual RSA2, AES-GCM and the case ledger."""
import asyncio
import base64
import json
import re
import secrets
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl, urlencode
from uuid import UUID, uuid4

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.billing.reconciliation import reconcile_legacy_orders
from app.billing.service import CaseEntitlementService
from app.config import Settings
from app.db.session import SessionStore
from app.health.drain import begin_drain, reset_drain
from app.main import create_app
from tests.test_admin_api import ORIGIN, _add_user, _application, _login
from tests.test_config import production_values
from tests.test_pipeline import make_pipeline


def sign(key, message):
    return base64.b64encode(key.sign(message, padding.PKCS1v15(), hashes.SHA256())).decode()


def canonical(params):
    return "&".join(f"{key}={params[key]}" for key in sorted(params)).encode()


def wechat_headers(key, body, *, offset=0, serial="PUB_KEY_ID_FIXTURE"):
    stamp = str(int(time.time()) + offset)
    nonce = "signed-notice-nonce"
    return {
        "Wechatpay-Timestamp": stamp, "Wechatpay-Nonce": nonce, "Wechatpay-Serial": serial,
        "Wechatpay-Signature": sign(key, f"{stamp}\n{nonce}\n".encode() + body + b"\n"),
    }


@pytest.fixture
def keys():
    return (
        rsa.generate_private_key(public_exponent=65537, key_size=2048),
        rsa.generate_private_key(public_exponent=65537, key_size=2048),
        secrets.token_hex(16).encode(),
    )


@pytest.fixture
def checkout(tmp_path, keys):
    from app.billing.gateway import PaymentGatewayRegistry

    merchant, platform, aes_key = keys
    private_pem = SecretStr(merchant.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ).decode())
    public_pem = platform.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    calls = []
    mode = {}
    alipay_paid = set()

    def upstream(request):
        if request.url.host == "api.mch.weixin.qq.com":
            auth = request.headers["Authorization"]
            assert auth.startswith("WECHATPAY2-SHA256-RSA2048 ")
            assert request.headers["Wechatpay-Serial"] == "PUB_KEY_ID_FIXTURE"
            fields = dict(re.findall(r'(\w+)="([^"]+)"', auth))
            assert fields["mchid"] == "merchant" and fields["serial_no"] == "merchant-serial"
            message = (f"{request.method}\n{request.url.raw_path.decode()}\n{fields['timestamp']}\n"
                       f"{fields['nonce_str']}\n").encode() + request.content + b"\n"
            merchant.public_key().verify(base64.b64decode(fields["signature"]), message, padding.PKCS1v15(), hashes.SHA256())
            payload = json.loads(request.content) if request.content else {}
            calls.append((request.url.path, payload))
            if request.url.path == "/v3/pay/transactions/native":
                if mode.get("fail_order"):
                    return httpx.Response(500, json={"message": "upstream private error"})
                data = {"code_url": "weixin://wxpay/bizpayurl?pr=fixture"}
            elif request.url.path.startswith("/v3/pay/transactions/out-trade-no/"):
                order_id = request.url.path.split("/")[5]
                if request.method == "POST":
                    assert request.url.path.endswith("/close") and payload == {"mchid": "merchant"}
                    if mode.get("reject_close"):
                        return httpx.Response(500)
                    response_headers = {} if mode.get("unsigned_close") else wechat_headers(platform, b"")
                    return httpx.Response(204, headers=response_headers)
                assert request.url.params["mchid"] == "merchant"
                data = {"out_trade_no": order_id, "mchid": "merchant", "appid": "wx-app",
                        "trade_state": mode.get("query_state", "NOTPAY"), "transaction_id": "wechat-query-trade",
                        "amount": {"total": 1990, "currency": "CNY"}}
            else:
                data = {"refund_id": "wechat-refund", "status": mode.get("refund_status", "SUCCESS"),
                        "out_refund_no": payload.get("out_refund_no", request.url.path.rsplit("/", 1)[-1]),
                        "transaction_id": "wechat-trade", "amount": {"refund": 1990, "total": 1990}}
            body = json.dumps(data).encode()
            return httpx.Response(200, content=body, headers=wechat_headers(platform, body))
        assert request.url.host == "openapi.alipay.com"
        params = dict(parse_qsl(request.content.decode()))
        signature = params.pop("sign")
        merchant.public_key().verify(base64.b64decode(signature), canonical(params), padding.PKCS1v15(), hashes.SHA256())
        assert params["sign_type"] == "RSA2" and params["app_id"] == "alipay-app"
        method, payload = params["method"], json.loads(params["biz_content"])
        calls.append((method, payload))
        if method == "alipay.trade.precreate":
            data = {"out_trade_no": payload["out_trade_no"], "qr_code": "https://qr.alipay.com/fixture"}
        elif method == "alipay.trade.close":
            if mode.get("reject_close"):
                return httpx.Response(500)
            data = {"out_trade_no": payload["out_trade_no"]}
        elif method == "alipay.trade.query":
            order_id = payload["out_trade_no"]
            default_state = "TRADE_SUCCESS" if order_id in alipay_paid else "WAIT_BUYER_PAY"
            data = {"out_trade_no": order_id, "trade_status": mode.get("query_state", default_state),
                    "trade_no": mode.get("query_trade_no", "alipay-trade"), "total_amount": "19.90"}
            data.update(mode.get("query_fields", {}))
        elif method == "alipay.trade.refund":
            data = {"trade_no": payload["trade_no"], "refund_fee": "19.90",
                    "fund_change": mode.get("fund_change", "Y")}
        else:
            assert method == "alipay.trade.fastpay.refund.query"
            data = {"trade_no": payload["trade_no"], "out_request_no": payload["out_request_no"],
                    "refund_amount": "19.90", "refund_status": mode.get("alipay_refund_status")}
        # Deliberate whitespace and escaped Unicode require verifying the original JSON bytes.
        signed = json.dumps({"code": "10000", "msg": "成功", **data}, indent=1)
        if mode.get("unsigned_response"):
            return httpx.Response(200, content=f'{{"{method.replace(".", "_")}_response": {signed}}}')
        signature = sign(merchant if mode.get("bad_response_signature") else platform, signed.encode())
        return httpx.Response(200, content=f'{{"{method.replace(".", "_")}_response": {signed}, "sign": "{signature}"}}')

    upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    pipeline, case_store = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(update={
        "wechat_pay_mchid": "merchant", "wechat_pay_appid": "wx-app", "wechat_pay_serial_no": "merchant-serial",
        "wechat_pay_private_key_pem": private_pem, "wechat_pay_platform_public_key_pem": public_pem,
        "wechat_pay_platform_serial_no": "PUB_KEY_ID_FIXTURE",
        "wechat_pay_api_v3_key": SecretStr(aes_key.decode()), "wechat_pay_notify_url": "https://example.com/wechat",
        "alipay_app_id": "alipay-app", "alipay_private_key_pem": private_pem, "alipay_public_key_pem": public_pem,
        "alipay_notify_url": "https://example.com/alipay",
    })
    app, auth, auth_store, _ = _application()
    app.state.settings = settings
    app.state.session_store = case_store
    app.state.alipay_paid = alipay_paid
    app.state.payment_gateways = PaymentGatewayRegistry(settings, client=upstream_client)
    with TestClient(app) as client:
        yield client, case_store, calls, mode
        client.portal.call(upstream_client.aclose)


def order_url(sid):
    return f"/api/sessions/{sid}/entitlement/orders"


def place(client, sid, channel, *, key=None):
    return client.post(order_url(sid), json={"channel": channel},
                       headers={"Idempotency-Key": key or uuid4().hex})


def notice(client, keys, channel, order, *, offset=0, serial="PUB_KEY_ID_FIXTURE", forged=False, tamper=False, **changes):
    merchant, platform, aes_key = keys
    key = merchant if forged else platform
    if channel == "wechat":
        data = {
            "appid": "wx-app", "mchid": "merchant", "trade_state": "SUCCESS",
            "out_trade_no": UUID(order["order_id"]).hex, "transaction_id": "wechat-trade",
            "amount": {"total": 1990, "currency": "CNY"}, **changes,
        }
        nonce = secrets.token_bytes(6).hex()
        encrypted = AESGCM(aes_key).encrypt(nonce.encode(), json.dumps(data).encode(), b"transaction")
        raw = json.dumps({"event_type": "TRANSACTION.SUCCESS", "resource": {
            "algorithm": "AEAD_AES_256_GCM", "nonce": nonce, "associated_data": "transaction",
            "ciphertext": base64.b64encode(encrypted).decode(),
        }}).encode()
        headers = wechat_headers(key, raw, offset=offset, serial=serial)
    else:
        client.app.state.alipay_paid.add(order["order_id"])
        params = {
            "app_id": "alipay-app", "out_trade_no": order["order_id"], "trade_no": "alipay-trade",
            "trade_status": "TRADE_SUCCESS", "total_amount": "19.90", **changes,
        }
        signature = sign(key, canonical(params))
        if tamper:
            params["total_amount"] = "0.01"
        raw = urlencode(params | {"sign_type": "RSA2", "sign": signature}).encode()
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
    # A separate browser session models providers with no auth cookies or CSRF token.
    return TestClient(client.app).post(f"/api/billing/webhooks/{channel}", content=raw, headers=headers)


@pytest.mark.parametrize("channel", ["wechat", "alipay"])
def test_webhook_stops_reading_when_body_exceeds_64_kib(checkout, channel):
    client, _, _, _ = checkout
    tail_read = False

    async def oversized_body():
        nonlocal tail_read
        yield b"x" * (32 * 1024)
        yield b"x" * (32 * 1024)
        yield b"x"
        tail_read = True
        yield b"tail"

    async def send_webhooks():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url=ORIGIN) as sender:
            url = f"/api/billing/webhooks/{channel}"
            at_limit = await sender.post(url, content=b"x" * (64 * 1024))
            assert at_limit.status_code == 401
            return await sender.post(url, content=oversized_body())

    response = asyncio.run(send_webhooks())
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "webhook_payload_too_large"
    assert not tail_read


def test_unsigned_alipay_success_cannot_initialize_payment(checkout):
    client, store, calls, mode = checkout
    sid = store.create_session().id
    mode["unsigned_response"] = True

    blocked = place(client, sid, "alipay")

    assert calls[0][0] == "alipay.trade.precreate"
    assert blocked.status_code == 503 and blocked.json()["detail"]["code"] == "payment_gateway_unavailable"
    assert "code_url" not in blocked.json()


def test_checkout_rejects_client_amount(checkout):
    client, store, calls, _ = checkout
    sid = store.create_session().id
    blocked = client.post(order_url(sid), json={"channel": "wechat", "amount_fen": 1},
                          headers={"Idempotency-Key": uuid4().hex})

    assert blocked.status_code == 422 and blocked.json()["detail"]["code"] == "request_validation"
    assert calls == []
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM case_entitlement_orders").fetchone()[0] == 0


def test_checkout_binds_material_snapshot_to_order_and_pass(checkout, keys):
    client, store, _, _ = checkout
    sid = store.create_session().id
    headers = {"Idempotency-Key": uuid4().hex}
    bad_fingerprint = client.post(order_url(sid), json={
        "channel": "wechat", "material_snapshot_fingerprint": "bad-fingerprint",
    }, headers=headers)
    assert bad_fingerprint.status_code == 422
    fingerprint = "0123456789abcdef"
    started = client.post(order_url(sid), json={
        "channel": "wechat", "material_snapshot_fingerprint": fingerprint,
    }, headers=headers)

    assert started.status_code == 200, started.text
    order = started.json()
    assert order["amount_fen"] == 1990
    with store.transaction() as db:
        saved = db.execute(
            "SELECT material_snapshot_fingerprint FROM case_entitlement_orders WHERE order_id = ?",
            (order["order_id"],),
        ).fetchone()
    assert saved[0] == fingerprint
    assert notice(client, keys, "wechat", order).status_code == 200
    status = client.get(f"/api/sessions/{sid}/entitlement").json()
    assert status["entitlement"]["material_snapshot_fingerprint"] == fingerprint


@pytest.mark.parametrize("channel", ["wechat", "alipay"])
def test_verified_payment_only_grants_once(checkout, keys, channel):
    client, store, calls, _ = checkout
    sid, other_sid = store.create_session().id, store.create_session().id
    status = client.get(f"/api/sessions/{sid}/entitlement").json()
    assert status["enabled_payment_channels"] == ["wechat", "alipay"]
    key = uuid4().hex
    started = place(client, sid, channel, key=key)
    assert started.status_code == 200, started.text
    order = started.json()
    assert order["amount_fen"] == 1990 and order["currency"] == "CNY"
    assert order["channel"] == channel and order["code_url"] and order["expires_in_seconds"] > 0
    assert client.get(order_url(sid) + "/" + order["order_id"]).json()["status"] == "pending"
    retry = place(client, sid, channel, key=key).json()
    assert (retry["order_id"], retry["code_url"]) == (order["order_id"], order["code_url"])
    assert len(calls) == 1
    method, payload = calls[0]
    if channel == "wechat":
        assert method == "/v3/pay/transactions/native" and payload["amount"] == {"total": 1990, "currency": "CNY"}
        assert payload["out_trade_no"] == UUID(order["order_id"]).hex
    else:
        assert method == "alipay.trade.precreate" and payload["total_amount"] == "19.90"

    assert notice(client, keys, channel, order, forged=True).status_code == 401
    if channel == "wechat":
        assert notice(client, keys, channel, order, offset=-301).status_code == 401
        assert notice(client, keys, channel, order, serial="WRONG").status_code == 401
        assert notice(client, keys, channel, order, mchid="other").status_code == 400
        bad_amount = {"amount": {"total": 1989, "currency": "CNY"}}
        assert notice(client, keys, channel, order, **bad_amount).status_code == 409
    else:
        assert notice(client, keys, channel, order, tamper=True).status_code == 401
        assert notice(client, keys, channel, order, app_id="other").status_code == 400
        assert notice(client, keys, channel, order, total_amount="19.901").status_code == 400
    assert client.get(order_url(sid) + "/" + order["order_id"]).json()["status"] == "pending"
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM case_billing_ledger").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM case_entitlements").fetchone()[0] == 0

    begin_drain(client.app)
    for _ in range(2):
        paid = notice(client, keys, channel, order)
        assert paid.status_code == 200, paid.text
        if channel == "wechat":
            assert paid.json() == {"code": "SUCCESS", "message": "成功"}
        else:
            assert paid.text == "success" and paid.headers["content-type"].startswith("text/plain")
    reset_drain(client.app)
    paid = client.get(order_url(sid) + "/" + order["order_id"]).json()
    assert paid["status"] == "paid" and paid["has_pro_pass"] and paid["paid_at"]
    assert "provider_trade_no" not in paid and "idempotency_key" not in paid
    assert place(client, sid, channel).json()["detail"]["code"] == "case_entitlement_already_active"
    other = place(client, other_sid, channel).json()
    assert notice(client, keys, channel, other).status_code == 409
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM case_billing_ledger").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM case_entitlements").fetchone()[0] == 1


def test_unconfigured_channel_and_drain_do_not_create_orders(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    sid = store.create_session().id
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        status = client.get(f"/api/sessions/{sid}/entitlement").json()
        assert status["price_fen"] == 1990 and status["currency"] == "CNY"
        assert status["sku_code"] == "case_pro_pass" and status["enabled_payment_channels"] == []
        blocked = place(client, sid, "wechat")
        assert blocked.status_code == 503 and blocked.json()["detail"]["code"] == "payment_channel_unavailable"
        begin_drain(client.app, retry_after_seconds=41)
        blocked = place(client, sid, "wechat")
        assert blocked.status_code == 503 and blocked.headers["Retry-After"] == "41"
        assert client.get(f"/api/sessions/{sid}/entitlement").status_code == 200
        with store.transaction() as db:
            assert db.execute("SELECT count(*) FROM case_entitlement_orders").fetchone()[0] == 0


def test_order_creation_retry_and_case_scope(checkout):
    client, store, calls, mode = checkout
    sid, same_owner = store.create_session().id, store.create_session().id
    other = store.create_session(owner_id=str(uuid4())).id
    client.app.state.settings.case_pro_pass_price_fen = 2345
    assert place(client, other, "wechat").status_code == 404
    key = uuid4().hex
    mode["fail_order"] = True
    failed = place(client, sid, "wechat", key=key)
    assert failed.status_code == 503 and "upstream private error" not in failed.text
    client.app.state.settings.case_pro_pass_price_fen = 3456
    mode["fail_order"] = False
    retried = place(client, sid, "wechat", key=key)
    assert retried.status_code == 200, retried.text
    order = retried.json()
    first_create, retry_create = [call for call in calls if call[0] == "/v3/pay/transactions/native"]
    assert first_create == retry_create
    assert order["amount_fen"] == calls[0][1]["amount"]["total"] == 2345
    for foreign_sid in (same_owner, other):
        assert client.get(order_url(foreign_sid) + "/" + order["order_id"]).status_code == 404
    assert place(client, sid, "alipay", key=key).status_code == 409
    mode["bad_response_signature"] = True
    assert place(client, same_owner, "alipay").status_code == 503


@pytest.mark.parametrize("channel", ["wechat", "alipay"])
def test_checkout_switch_requires_authentic_close(checkout, channel):
    client, store, calls, mode = checkout
    sid = store.create_session().id
    other_channel = "alipay" if channel == "wechat" else "wechat"
    original = place(client, sid, channel).json()
    mode["unsigned_close" if channel == "wechat" else "unsigned_response"] = True
    assert place(client, sid, other_channel).status_code == 503
    assert client.get(order_url(sid) + "/" + original["order_id"]).json()["status"] == "pending"
    assert len([method for method, _ in calls if method in {"/v3/pay/transactions/native", "alipay.trade.precreate"}]) == 1
    mode.clear()
    assert place(client, sid, other_channel).status_code == 200
    assert client.get(order_url(sid) + "/" + original["order_id"]).json()["status"] == "closed"


def test_checkout_switch_accepts_signed_terminal_query_after_close_error(checkout):
    client, store, _, mode = checkout
    sid = store.create_session().id
    original = place(client, sid, "wechat").json()
    mode.update(reject_close=True, query_state="CLOSED")
    assert place(client, sid, "alipay").status_code == 200
    assert client.get(order_url(sid) + "/" + original["order_id"]).json()["status"] == "closed"


@pytest.mark.parametrize("payment_proof", [None, "settled_at", "refund_receipt"])
def test_alipay_closed_query_preserves_refund_or_holds_for_review(checkout, keys, payment_proof):
    client, store, calls, mode = checkout
    sid = store.create_session().id
    original = place(client, sid, "alipay").json()
    mode.update(reject_close=True, query_state="TRADE_CLOSED",
                query_trade_no="alipay-trade" if payment_proof else "different-trade")
    if payment_proof == "settled_at":
        mode["query_fields"] = {"send_pay_date": "2026-12-04 12:30:00"}
    elif payment_proof == "refund_receipt":
        mode["alipay_refund_status"] = "REFUND_SUCCESS"

    switched = place(client, sid, "wechat")
    assert switched.status_code == 200
    order_path = order_url(sid) + "/" + original["order_id"]
    for _ in range(2):
        webhook = notice(client, keys, "alipay", original)
        assert webhook.status_code == (200 if payment_proof else 503)
    final = client.get(order_path).json()
    assert final["status"] == ("refunded" if payment_proof else "closed")
    if not payment_proof:
        assert final["payment_reconciliation"] == "review"
        assert len([call for call in calls if call[0] == "alipay.trade.precreate"]) == 1
    assert not final["has_pro_pass"]
    with store.transaction() as db:
        entries = db.execute("SELECT entry_type, amount_fen FROM case_billing_ledger ORDER BY entry_type").fetchall()
        assert [tuple(row) for row in entries] == ([("payment_captured", 1990), ("refund_issued", -1990)] if payment_proof else [])


def test_alipay_late_notice_for_locally_closed_order_requires_current_evidence(checkout, keys):
    client, store, _, mode = checkout
    sid = store.create_session().id
    original = place(client, sid, "alipay").json()
    replacement = place(client, sid, "wechat")
    assert replacement.status_code == 200
    mode.update(query_state="TRADE_SUCCESS", query_trade_no="alipay-trade")
    assert notice(client, keys, "alipay", original).status_code == 503
    state = client.get(order_url(sid) + "/" + original["order_id"]).json()
    assert state["status"] == "closed"
    assert state["payment_reconciliation"] == "review" and not state["has_pro_pass"]
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM case_billing_ledger").fetchone()[0] == 0
    mode.update(query_state="TRADE_CLOSED", query_fields={"send_pay_date": "2026-12-04 12:30:00"})
    worker = CaseEntitlementService(store, now=lambda: datetime.now(UTC) + timedelta(hours=1))
    assert asyncio.run(reconcile_legacy_orders(worker, client.app.state.payment_gateways)) == 1
    assert worker.find_order(original["order_id"])["status"] == "refunded"
    assert worker.find_order(replacement.json()["order_id"])["status"] == "pending"


def test_temporary_alipay_query_does_not_lose_existing_close_obligation(checkout, keys):
    client, store, _, mode = checkout
    case = store.create_session()
    first = place(client, case.id, "wechat").json()
    legacy = CaseEntitlementService(store).create_order(
        owner_id=case.owner_id, session_id=case.id, idempotency_key="legacy-alipay",
        amount_fen=1990, provider_channel="alipay",
    )
    mode.update(reject_close=True, query_state="WAIT_BUYER_PAY")
    assert notice(client, keys, "wechat", first).status_code == 200
    assert notice(client, keys, "alipay", legacy).status_code == 503
    worker = CaseEntitlementService(store, now=lambda: datetime.now(UTC) + timedelta(hours=1))
    assert worker.find_order(legacy["order_id"])["close_required"]
    mode.clear()
    assert asyncio.run(reconcile_legacy_orders(worker, client.app.state.payment_gateways)) == 0
    assert worker.find_order(legacy["order_id"])["status"] == "closed"


@pytest.mark.parametrize("payout_evidence", [False, True])
def test_alipay_matching_first_delayed_success_records_refund_on_closed_trade(checkout, keys, payout_evidence):
    client, store, _, mode = checkout
    sid = store.create_session().id
    original = place(client, sid, "alipay").json()
    mode.update(query_state="TRADE_CLOSED", query_trade_no="alipay-trade")
    if payout_evidence:
        mode["query_fields"] = {"send_pay_date": "2026-12-04 12:30:00"}
    for _ in range(2):
        webhook = notice(client, keys, "alipay", original)
        assert webhook.status_code == 200
    final = client.get(order_url(sid) + "/" + original["order_id"]).json()
    assert final["status"] == "refunded"
    assert not final["has_pro_pass"]
    with store.transaction() as db:
        assert db.execute("SELECT count(*), sum(amount_fen) FROM case_billing_ledger").fetchone()[:] == (2, 0)


@pytest.mark.parametrize("channel", ["alipay", "wechat"])
@pytest.mark.parametrize("periodic", [False, True])
def test_alipay_review_releases_checkout_only_after_verified_closure(checkout, keys, channel, periodic):
    client, store, calls, mode = checkout
    case = store.create_session()
    old = place(client, case.id, "alipay", key="old-qr").json()
    order_id = old["order_id"]
    order_path = order_url(case.id) + "/" + order_id
    mode["query_state"] = "WAIT_BUYER_PAY"
    assert notice(client, keys, "alipay", old).status_code == 503
    assert client.get(order_path).json()["payment_reconciliation"] == "review"
    entitlement_path = f"/api/sessions/{case.id}/entitlement"
    assert client.get(entitlement_path).json()["checkout_order_id"] == order_id
    assert place(client, case.id, channel).status_code == 503
    mode.update(query_state="TRADE_CLOSED", query_fields={"out_trade_no": str(uuid4())})
    assert place(client, case.id, channel).status_code == 503
    assert client.get(order_path).json()["status"] == "pending"
    assert len([call for call in calls if call[0] in {"alipay.trade.precreate", "/v3/pay/transactions/native"}]) == 1
    mode["query_fields"] = {"trade_no": None}
    if periodic:
        worker = CaseEntitlementService(store, now=lambda: datetime.now(UTC) + timedelta(hours=1))
        assert asyncio.run(reconcile_legacy_orders(worker, client.app.state.payment_gateways)) == 0
        assert worker.find_order(order_id)["status"] == "closed"

    fresh = place(client, case.id, channel)
    assert fresh.status_code == 200
    assert fresh.json()["order_id"] != order_id
    final = client.get(order_path).json()
    assert (final["status"], final["payment_reconciliation"]) == ("closed", "review")
    assert client.get(entitlement_path).json()["checkout_order_id"] == fresh.json()["order_id"]
    assert place(client, case.id, "alipay", key="old-qr").status_code == 409


@pytest.mark.parametrize("conflicting_query", [{"trade_no": "other"}, {"total_amount": "19.89"}, {"currency": "USD"}, {}])
def test_alipay_closed_callback_evidence_is_bound_to_original_order(checkout, keys, conflicting_query):
    client, store, _, mode = checkout
    sid = store.create_session().id
    original = place(client, sid, "alipay").json()
    mode.update(reject_close=True, query_state="TRADE_CLOSED", query_fields=conflicting_query)
    replacement = place(client, sid, "wechat")
    assert replacement.status_code == 200
    assert notice(client, keys, "wechat", replacement.json()).status_code == 200
    for _ in range(2):
        response = notice(client, keys, "alipay", original)
        assert response.status_code == (503 if conflicting_query else 200)
    with store.transaction() as db:
        entries = db.execute(
            "SELECT entry_type, amount_fen FROM case_billing_ledger WHERE order_id = ? ORDER BY entry_type",
            (original["order_id"],),
        ).fetchall()
        assert [tuple(row) for row in entries] == ([] if conflicting_query else [
            ("payment_captured", 1990), ("refund_issued", -1990),
        ])
        states = dict(db.execute("SELECT order_id, status FROM case_entitlements"))
        assert states[replacement.json()["order_id"]] == "active"
        assert states.get(original["order_id"]) == (None if conflicting_query else "revoked")
    old = client.get(order_url(sid) + "/" + original["order_id"]).json()
    assert (old["status"], old["payment_reconciliation"]) == (
        ("closed", "review") if conflicting_query else ("refunded", None)
    )


@pytest.mark.parametrize("query_state", ["TRADE_SUCCESS", "TRADE_CLOSED"])
def test_alipay_conflicting_query_cannot_settle_after_restart(checkout, keys, query_state):
    client, store, _, mode = checkout
    case = store.create_session()
    order = place(client, case.id, "alipay").json()
    mode.update(query_state=query_state, query_trade_no="conflicting-trade")
    if query_state == "TRADE_CLOSED":
        mode["query_fields"] = {"send_pay_date": "2026-12-04 12:30:00"}
    assert notice(client, keys, "alipay", order).status_code == 503

    for hours in (1, 2):
        worker = CaseEntitlementService(SessionStore(store.path), now=lambda: datetime.now(UTC) + timedelta(hours=hours))
        assert asyncio.run(reconcile_legacy_orders(worker, client.app.state.payment_gateways)) == 0
        assert not worker.has_active_entitlement(case.id, case.owner_id)
        row = worker.find_order(order["order_id"])
        assert row["payment_reconciliation"] == "review"
        evidence = json.loads(row["payment_evidence"])
        assert evidence["notice"] == ["alipay-trade", 1990, "CNY"]
        assert evidence["query_conflict"]["identity"] == ["conflicting-trade", 1990, "CNY"]
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM case_billing_ledger").fetchone()[0] == 0

    mode["query_trade_no"] = "alipay-trade"
    worker = CaseEntitlementService(SessionStore(store.path), now=lambda: datetime.now(UTC) + timedelta(hours=3))
    assert asyncio.run(reconcile_legacy_orders(worker, client.app.state.payment_gateways)) == 1
    assert notice(client, keys, "alipay", order).status_code == 200
    with store.transaction() as db:
        entries = db.execute("SELECT entry_type, amount_fen FROM case_billing_ledger ORDER BY entry_type").fetchall()
        assert [tuple(row) for row in entries] == (
            [("payment_captured", 1990), ("refund_issued", -1990)]
            if query_state == "TRADE_CLOSED" else [("payment_captured", 1990)]
        )


@pytest.mark.parametrize("close_required", [False, True])
def test_alipay_amount_conflict_cannot_settle_after_restart(checkout, keys, close_required):
    client, store, _, mode = checkout
    case = store.create_session()
    order = place(client, case.id, "alipay").json()
    if close_required:
        CaseEntitlementService(store).mark_order_reconciliation(order["order_id"])
    response = notice(client, keys, "alipay", order, total_amount="19.89", trade_no="conflicting-trade")
    assert response.status_code == 409

    mode.update(query_state="TRADE_SUCCESS", query_trade_no="alipay-trade")
    if close_required:
        mode["reject_close"] = True
    for hours in (1, 2):
        worker = CaseEntitlementService(SessionStore(store.path), now=lambda: datetime.now(UTC) + timedelta(hours=hours))
        assert asyncio.run(reconcile_legacy_orders(worker, client.app.state.payment_gateways)) == 0
        assert not worker.has_active_entitlement(case.id, case.owner_id)
        row = worker.find_order(order["order_id"])
        assert (row["status"], row["payment_reconciliation"]) == ("pending", "review")
        evidence = json.loads(row["payment_evidence"])
        assert evidence["notice"] == ["conflicting-trade", 1989, "CNY"]
        assert evidence["query_conflict"]["identity"] == ["alipay-trade", 1990, "CNY"]
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM case_billing_ledger").fetchone()[0] == 0


@pytest.mark.parametrize("review_first", [True, False])
def test_alipay_review_does_not_hide_legacy_close_obligation(checkout, keys, review_first):
    client, store, calls, mode = checkout
    case = store.create_session()
    winner = place(client, case.id, "wechat").json()
    service = CaseEntitlementService(store)
    old = service.create_order(
        owner_id=case.owner_id, session_id=case.id, idempotency_key="legacy-review",
        amount_fen=1990, provider_channel="alipay",
    )
    mode.update(reject_close=True, query_state="TRADE_SUCCESS", query_trade_no="conflicting-trade")
    if review_first:
        assert notice(client, keys, "alipay", old).status_code == 503
    else:
        mode["query_state"] = "WAIT_BUYER_PAY"
    assert notice(client, keys, "wechat", winner).status_code == 200
    if not review_first:
        mode["query_state"] = "TRADE_SUCCESS"
        assert notice(client, keys, "alipay", old).status_code == 503
    service.record_refund_and_revoke(
        order_id=winner["order_id"], owner_id=case.owner_id, idempotency_key="winner-refund",
    )
    mode.update(reject_close=True, query_state="WAIT_BUYER_PAY")
    calls.clear()

    current = datetime.now(UTC) + timedelta(hours=1)
    worker = CaseEntitlementService(SessionStore(store.path), now=lambda: current)
    assert asyncio.run(reconcile_legacy_orders(worker, client.app.state.payment_gateways)) == 0
    pending = worker.find_order(old["order_id"])
    assert (pending["status"], pending["payment_reconciliation"]) == ("pending", "review")
    assert pending["close_required"]
    calls.clear()
    current += timedelta(hours=1)
    mode["reject_close"] = False
    assert asyncio.run(reconcile_legacy_orders(worker, client.app.state.payment_gateways)) == 0
    assert ("alipay.trade.close", {"out_trade_no": old["order_id"]}) in calls
    state = worker.find_order(old["order_id"])
    assert (state["status"], state["payment_reconciliation"]) == ("closed", "review")
    assert not state["close_required"]
    assert state["payment_evidence"] == pending["payment_evidence"]
    assert place(client, case.id, "alipay").status_code == 200
    with store.transaction() as db:
        entries = db.execute("SELECT order_id, amount_fen FROM case_billing_ledger ORDER BY entry_type").fetchall()
        assert [tuple(row) for row in entries] == [(winner["order_id"], 1990), (winner["order_id"], -1990)]


def test_checkout_requires_registered_owner_and_csrf(checkout):
    client, store, _, _ = checkout
    auth = client.app.state.auth_service
    owner = _add_user(auth, auth.store, email="owner@example.com", role="user")
    _add_user(auth, auth.store, email="stranger@example.com", role="user")
    sid = store.create_session(owner_id=owner).id
    client.app.state.settings.deployment_mode = "test"
    assert place(client, sid, "alipay").status_code == 401
    csrf = _login(client, email="owner@example.com")
    assert place(client, sid, "alipay").status_code == 403
    started = client.post(order_url(sid), json={"channel": "alipay"}, headers={
        "Origin": ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": uuid4().hex,
    })
    assert started.status_code == 200, started.text
    order = order_url(sid) + "/" + started.json()["order_id"]
    assert client.get(order).status_code == 200
    stranger = TestClient(client.app)
    _login(stranger, email="stranger@example.com")
    assert stranger.get(order).status_code == 404


@pytest.mark.parametrize("channel", ["wechat", "alipay"])
def test_admin_refund_waits_for_confirmation_and_reconciles(checkout, keys, channel):
    client, store, calls, mode = checkout
    sid = store.create_session().id
    order = place(client, sid, channel).json()
    assert notice(client, keys, channel, order).status_code == 200
    refund = f"/api/admin/billing/orders/{order['order_id']}/refund"
    report = "/api/admin/billing/reconciliation?day=" + datetime.now(UTC).date().isoformat()
    assert client.get(report).status_code == 401
    assert client.post(refund, headers={"Origin": ORIGIN}).status_code == 403

    auth = client.app.state.auth_service
    _add_user(auth, auth.store, email="buyer@example.com", role="user")
    _add_user(auth, auth.store, email="admin@example.com", role="admin")
    regular = TestClient(client.app)
    csrf = _login(regular, email="buyer@example.com")
    assert regular.get(report).status_code == 403
    assert regular.post(refund, headers={"Origin": ORIGIN, "X-CSRF-Token": csrf}).status_code == 403

    admin = TestClient(client.app)
    csrf = _login(admin, email="admin@example.com")
    assert admin.post(refund, headers={"Origin": ORIGIN}).status_code == 403
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
    gateway_call_count = len(calls)
    assert admin.post(refund, headers=headers, json={"skip_gateway": True}).status_code == 422
    assert len(calls) == gateway_call_count
    if channel == "alipay":
        mode["unsigned_response"] = True
        assert admin.post(refund, headers=headers).status_code == 503
        assert client.get(order_url(sid) + "/" + order["order_id"]).json()["has_pro_pass"]
        with store.transaction() as db:
            assert db.execute("SELECT count(*) FROM case_billing_ledger").fetchone()[0] == 1
        del mode["unsigned_response"]
    mode.update(refund_status="PROCESSING", fund_change="N")
    assert admin.post(refund, headers=headers).status_code == 202
    assert client.get(order_url(sid) + "/" + order["order_id"]).json()["has_pro_pass"]
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM case_billing_ledger").fetchone()[0] == 1

    mode.update(refund_status="SUCCESS", alipay_refund_status="REFUND_SUCCESS")
    assert admin.post(refund, headers=headers).status_code == 200
    gateway_call_count = len(calls)
    assert admin.post(refund, headers=headers).status_code == 200
    assert len(calls) == gateway_call_count
    requests = [payload for method, payload in calls if method in {
        "/v3/refund/domestic/refunds", "alipay.trade.refund",
    }]
    key_field = "out_refund_no" if channel == "wechat" else "out_request_no"
    assert len(requests) == (2 if channel == "wechat" else 3)
    assert len({request[key_field] for request in requests}) == 1
    assert notice(client, keys, channel, order).status_code == 200
    status = client.get(order_url(sid) + "/" + order["order_id"]).json()
    assert status["status"] == "refunded" and not status["has_pro_pass"] and status["refunded_at"]
    data = admin.get(report).json()
    assert data["received_fen"] == data["refunded_fen"] == 1990
    assert data["net_fen"] == data["discrepancy_fen"] == 0
    with store.transaction() as db:
        entries = db.execute("SELECT entry_type, amount_fen FROM case_billing_ledger ORDER BY created_at").fetchall()
    assert [tuple(row) for row in entries] == [("payment_captured", 1990), ("refund_issued", -1990)]


def test_wechat_certificate_serial_and_single_channel(checkout, keys):
    from app.billing.gateway import PaymentGatewayRegistry

    client, store, _, _ = checkout
    sid = store.create_session().id
    order = place(client, sid, "wechat").json()
    _, platform, _ = keys
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Fixture platform")])
    now = datetime.now(UTC)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(platform.public_key())
                   .serial_number(0xABCD).not_valid_before(now - timedelta(days=1))
                   .not_valid_after(now + timedelta(days=1)).sign(platform, hashes.SHA256()))
    settings = client.app.state.settings.model_copy(update={
        "alipay_app_id": None,
        "wechat_pay_platform_public_key_pem": certificate.public_bytes(serialization.Encoding.PEM).decode(),
        "wechat_pay_platform_serial_no": None,
    })
    client.app.state.payment_gateways = PaymentGatewayRegistry(settings)
    assert client.get(f"/api/sessions/{sid}/entitlement").json()["enabled_payment_channels"] == ["wechat"]
    assert notice(client, keys, "wechat", order).status_code == 401
    assert notice(client, keys, "wechat", order, serial="ABCD").status_code == 200


@pytest.mark.parametrize("field,url", [
    ("wechat_pay_base_url", "https://api.mch.weixin.qq.com.evil.test"),
    ("wechat_pay_base_url", "https://api.mch.weixin.qq.com@evil.test"),
    ("wechat_pay_notify_url", "http://merchant.example.test/wechat"),
    ("alipay_gateway_url", "http://openapi.alipay.com/gateway.do"),
    ("alipay_gateway_url", "https://openapi.alipay.com:8443/gateway.do"),
    ("alipay_notify_url", "https:///alipay"),
])
def test_production_validates_enabled_payment_urls(tmp_path, checkout, field, url):
    client, _, _, _ = checkout
    values = production_values(tmp_path)
    values.update({key: value for key, value in client.app.state.settings.model_dump().items()
                   if key.startswith(("wechat_pay_", "alipay_"))})
    assert Settings(**values).configured_payment_channels == ["wechat", "alipay"]
    with pytest.raises(ValidationError, match="payment (gateway|notification) URL|payment gateway must") as error:
        Settings(**(values | {field: url}))
    assert "BEGIN PRIVATE KEY" not in str(error.value)
    assert values["wechat_pay_api_v3_key"].get_secret_value() not in str(error.value)
