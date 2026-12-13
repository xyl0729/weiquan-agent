"""Alipay face-to-face checkout and full refunds with RSA2 signatures."""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qsl
from uuid import UUID

import httpx

from app.billing.gateway import (
    PaymentGatewayError,
    PaymentInitResult,
    PaymentSignatureError,
    RefundResult,
    VerifiedClosedTrade,
    VerifiedPaymentNotice,
    load_rsa_private_key,
    load_rsa_public_key,
    payment_identifier,
    provider_request,
    rsa_sign,
    rsa_verify,
)
from app.config import Settings


_CHINA_TIME = timezone(timedelta(hours=8))
_WHITESPACE = re.compile(r"\s*")


def _canonical(params: Mapping[str, str]) -> bytes:
    return "&".join(f"{key}={params[key]}" for key in sorted(params) if params[key]).encode("utf-8")


def _amount_fen(value: str) -> int:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,2})?", value):
        raise ValueError("Invalid Alipay amount")
    return int(Decimal(value) * 100)


def _trade_currency(data: Mapping) -> str | None:
    # The domestic product uses CNY when no currency field is supplied.
    supplied = [data[key] for key in ("currency", "trans_currency") if key in data]
    currency = supplied[0] if supplied else "CNY"
    if isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency) and all(value == currency for value in supplied):
        return currency
    return None


def _raw_response_member(body: str, member: str) -> bytes:
    """Locate the exact top-level value that Alipay signed, including its whitespace and escapes."""
    decoder = json.JSONDecoder()
    start = _WHITESPACE.match(body).end() + 1
    signed = None
    while True:
        key, end = decoder.raw_decode(body, _WHITESPACE.match(body, start).end())
        colon = _WHITESPACE.match(body, end).end()
        start = _WHITESPACE.match(body, colon + 1).end()
        _, end = decoder.raw_decode(body, start)
        if key == member:
            if signed is not None:
                raise PaymentSignatureError()
            signed = body[start:end].encode("utf-8")
        separator = _WHITESPACE.match(body, end).end()
        if body[separator] == "}":
            break
        start = separator + 1
    if signed is None:
        raise PaymentSignatureError()
    return signed


class AlipayGateway:
    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None):
        self._client = client
        self._app_id = settings.alipay_app_id
        self._url = settings.alipay_gateway_url
        self._private_key = load_rsa_private_key(settings.alipay_private_key_pem.get_secret_value())
        self._alipay_key, _ = load_rsa_public_key(settings.alipay_public_key_pem)

    async def _request(self, method: str, payload: dict, *, notify_url: str | None = None) -> dict:
        params = {
            "app_id": self._app_id, "method": method, "format": "JSON", "charset": "utf-8",
            "sign_type": "RSA2", "timestamp": datetime.now(_CHINA_TIME).strftime("%Y-%m-%d %H:%M:%S"),
            "version": "1.0", "biz_content": json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        }
        if notify_url:
            params["notify_url"] = notify_url
        params["sign"] = rsa_sign(self._private_key, _canonical(params))
        response = await provider_request(self._client, "POST", self._url, data=params)
        member = method.replace(".", "_") + "_response"
        try:
            body = response.content.decode("utf-8")
            envelope = json.loads(body)
            data = envelope[member]
            if isinstance(data, dict) and data.get("code") == "10000":
                signature = envelope.get("sign")
                if not isinstance(signature, str) or not signature:
                    raise PaymentSignatureError()
                rsa_verify(self._alipay_key, signature, _raw_response_member(body, member))
                return data
        except (KeyError, TypeError, ValueError):
            pass
        raise PaymentGatewayError()

    async def create_native_payment(
        self, *, order_id: str, amount_fen: int, currency: str, description: str, notify_url: str,
    ) -> PaymentInitResult:
        data = await self._request("alipay.trade.precreate", {
            "out_trade_no": order_id, "total_amount": str(Decimal(amount_fen).scaleb(-2)),
            "subject": description, "timeout_express": "15m",
        }, notify_url=notify_url)
        qr = data.get("qr_code")
        if data.get("out_trade_no") != order_id or not isinstance(qr, str) or not qr.startswith("https://"):
            raise PaymentGatewayError()
        return PaymentInitResult("alipay", qr, 900)

    async def query_payment(self, *, order_id: str):
        data = await self._request("alipay.trade.query", {"out_trade_no": order_id})
        if data.get("out_trade_no") != order_id:
            raise PaymentGatewayError()
        state = data.get("trade_status")
        if state == "TRADE_CLOSED":
            return await self._closed_payment(order_id, data)
        if state == "WAIT_BUYER_PAY":
            return "pending"
        if state in ("TRADE_SUCCESS", "TRADE_FINISHED"):
            try:
                trade = payment_identifier(data.get("trade_no"))
                amount = _amount_fen(data.get("total_amount"))
                currency = _trade_currency(data)
                if 0 < amount <= 10_000_000 and currency is not None:
                    return VerifiedPaymentNotice("alipay", order_id, trade, amount, currency, "paid")
            except ValueError:
                pass
        raise PaymentGatewayError()

    async def _closed_payment(self, order_id: str, data: dict) -> VerifiedPaymentNotice | VerifiedClosedTrade:
        try:
            trade = payment_identifier(data.get("trade_no"))
        except ValueError:
            trade = None
        try:
            amount = _amount_fen(data.get("total_amount"))
        except ValueError:
            amount = None
        currency = _trade_currency(data)
        closed = VerifiedClosedTrade("alipay", order_id, trade, amount, currency)
        if trade is None or amount is None or not 0 < amount <= 10_000_000 or currency != "CNY":
            return closed

        # A signed payout timestamp establishes that this CLOSED transaction
        # previously paid. Alipay defines that combination as fully refunded.
        try:
            datetime.strptime(data.get("send_pay_date"), "%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            identity = {"trade_no": trade, "out_request_no": UUID(order_id).hex}
            try:
                refund = await self._request("alipay.trade.fastpay.refund.query", identity)
                if (
                    any(refund.get(key) != value for key, value in identity.items())
                    or refund.get("out_trade_no", order_id) != order_id
                    or refund.get("refund_status") != "REFUND_SUCCESS"
                    or _trade_currency(refund) != "CNY"
                    or _amount_fen(refund.get("total_amount", data["total_amount"])) != amount
                    or _amount_fen(refund.get("refund_amount")) != amount
                ):
                    raise ValueError()
            except (PaymentGatewayError, ValueError):
                return closed
        return VerifiedPaymentNotice("alipay", order_id, trade, amount, "CNY", "refunded")

    async def close_payment(self, *, order_id: str) -> VerifiedPaymentNotice | VerifiedClosedTrade | None:
        try:
            data = await self._request("alipay.trade.close", {"out_trade_no": order_id})
            if data.get("out_trade_no") != order_id:
                raise PaymentGatewayError()
        except PaymentGatewayError:
            state = await self.query_payment(order_id=order_id)
            if isinstance(state, (VerifiedPaymentNotice, VerifiedClosedTrade)):
                return state
            if state != "closed":
                raise PaymentGatewayError() from None
        return None

    def verify_webhook(self, *, headers: Mapping[str, str], raw_body: bytes) -> VerifiedPaymentNotice:
        try:
            pairs = parse_qsl(raw_body.decode("ascii"), keep_blank_values=True, strict_parsing=True,
                              errors="strict", max_num_fields=100)
            params = dict(pairs)
            if len(pairs) != len(params) or not all(key.isascii() for key in params):
                raise ValueError()
            if params.pop("sign_type") != "RSA2":
                raise ValueError()
            signature = params.pop("sign")
        except (KeyError, ValueError):
            raise PaymentSignatureError() from None
        rsa_verify(self._alipay_key, signature, _canonical(params))

        order_id = str(UUID(params.get("out_trade_no", "")))
        trade = payment_identifier(params.get("trade_no"))
        amount = _amount_fen(params.get("total_amount"))
        if (
            params["out_trade_no"] != order_id or params.get("app_id") != self._app_id
            or params.get("trade_status") not in ("TRADE_SUCCESS", "TRADE_FINISHED")
            or _trade_currency(params) != "CNY"
            or not 0 < amount <= 10_000_000
        ):
            raise ValueError("Invalid Alipay payment notice")
        return VerifiedPaymentNotice("alipay", order_id, trade, amount, "CNY", "paid")

    async def create_refund(
        self, *, order_id: str, provider_trade_no: str, refund_idempotency_key: str,
        amount_fen: int, currency: str, reason: str,
    ) -> RefundResult:
        identity = {"trade_no": provider_trade_no, "out_request_no": refund_idempotency_key}
        data = await self._request("alipay.trade.refund", identity | {
            "refund_amount": str(Decimal(amount_fen).scaleb(-2)), "refund_reason": reason,
        })
        if data.get("trade_no") != provider_trade_no:
            raise PaymentGatewayError()
        if data.get("fund_change") != "Y":
            data = await self._request("alipay.trade.fastpay.refund.query", identity)
            if any(data.get(field) != value for field, value in identity.items()):
                raise PaymentGatewayError()
            if data.get("refund_status") != "REFUND_SUCCESS":
                return RefundResult("alipay", refund_idempotency_key, "processing")
            amount = data.get("refund_amount")
        else:
            amount = data.get("refund_fee")
        try:
            if _amount_fen(amount) == amount_fen:
                return RefundResult("alipay", refund_idempotency_key, "succeeded")
        except ValueError:
            pass
        raise PaymentGatewayError()
