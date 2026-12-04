"""WeChat Pay v3 Native checkout, authenticated notices and full refunds."""
from __future__ import annotations

import base64
import json
import re
import secrets
import time
from collections.abc import Mapping
from uuid import UUID

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.billing.gateway import (
    PaymentGatewayError,
    PaymentInitResult,
    PaymentSignatureError,
    RefundResult,
    VerifiedPaymentNotice,
    load_rsa_private_key,
    load_rsa_public_key,
    payment_identifier,
    provider_request,
    rsa_sign,
    rsa_verify,
)
from app.config import Settings


_REFUNDS = "/v3/refund/domestic/refunds"


class WechatPayV3Gateway:
    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None):
        self._client = client
        self._mchid = settings.wechat_pay_mchid
        self._appid = settings.wechat_pay_appid
        self._merchant_serial = settings.wechat_pay_serial_no
        self._base_url = settings.wechat_pay_base_url.rstrip("/")
        self._skew = settings.wechat_pay_webhook_max_skew_seconds
        self._private_key = load_rsa_private_key(settings.wechat_pay_private_key_pem.get_secret_value())
        self._platform_key, cert_serial = load_rsa_public_key(settings.wechat_pay_platform_public_key_pem)
        self._platform_serial = settings.wechat_pay_platform_serial_no or cert_serial
        if any(not re.fullmatch(r"[A-Za-z0-9_-]+", value) for value in (
            self._mchid, self._merchant_serial, self._platform_serial or "unset",
        )):
            raise ValueError("Invalid WeChat merchant or certificate identifier")
        if len(key := settings.wechat_pay_api_v3_key.get_secret_value().encode()) != 32:
            raise ValueError("Invalid WeChat API v3 key length")
        self._cipher = AESGCM(key)

    def _verify_signature(self, headers: Mapping[str, str], body: bytes) -> None:
        fields = {name.lower(): value for name, value in headers.items()}
        stamp, nonce, signature = (fields.get(f"wechatpay-{name}", "") for name in ("timestamp", "nonce", "signature"))
        serial = fields.get("wechatpay-serial", "")
        if (
            not re.fullmatch(r"[0-9]{1,12}", stamp)
            or abs(int(time.time()) - int(stamp)) > self._skew
            or not re.fullmatch(r"[!-~]{1,128}", nonce) or not signature
            or (self._platform_serial and serial.upper() != self._platform_serial.upper())
        ):
            raise PaymentSignatureError()
        rsa_verify(self._platform_key, signature, f"{stamp}\n{nonce}\n".encode() + body + b"\n")

    async def _request(self, method: str, path: str, payload: dict | None = None, *, no_content: bool = False) -> dict:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode() if payload is not None else b""
        stamp, nonce = int(time.time()), secrets.token_hex(16)
        signature = rsa_sign(self._private_key, f"{method}\n{path}\n{stamp}\n{nonce}\n".encode() + body + b"\n")
        auth = (
            f'WECHATPAY2-SHA256-RSA2048 mchid="{self._mchid}",nonce_str="{nonce}",'
            f'timestamp="{stamp}",serial_no="{self._merchant_serial}",signature="{signature}"'
        )
        headers = {"Authorization": auth, "Accept": "application/json", "Content-Type": "application/json"}
        if self._platform_serial is not None:
            headers["Wechatpay-Serial"] = self._platform_serial
        response = await provider_request(self._client, method, self._base_url + path, content=body, headers=headers)
        self._verify_signature(response.headers, response.content)
        if no_content:
            if response.status_code != 204 or response.content:
                raise PaymentGatewayError()
            return {}
        try:
            data = response.json()
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
        raise PaymentGatewayError()

    async def create_native_payment(
        self, *, order_id: str, amount_fen: int, currency: str, description: str, notify_url: str,
    ) -> PaymentInitResult:
        data = await self._request("POST", "/v3/pay/transactions/native", {
            "appid": self._appid, "mchid": self._mchid, "description": description,
            "out_trade_no": UUID(order_id).hex, "notify_url": notify_url,
            "amount": {"total": amount_fen, "currency": currency},
        })
        code_url = data.get("code_url")
        if not isinstance(code_url, str) or not code_url.startswith("weixin://wxpay/"):
            raise PaymentGatewayError()
        return PaymentInitResult("wechat", code_url, 7200)

    async def query_payment(self, *, order_id: str):
        merchant_order = UUID(order_id).hex
        path = f"/v3/pay/transactions/out-trade-no/{merchant_order}?mchid={self._mchid}"
        data = await self._request("GET", path)
        if (data.get("out_trade_no"), data.get("mchid"), data.get("appid")) != (merchant_order, self._mchid, self._appid):
            raise PaymentGatewayError()
        status = data.get("trade_state")
        if status == "CLOSED":
            return "closed"
        if status in ("NOTPAY", "USERPAYING"):
            return "pending"
        if status == "SUCCESS":
            try:
                amount, currency = data["amount"]["total"], data["amount"]["currency"]
                trade = payment_identifier(data.get("transaction_id"))
                if type(amount) is int and 0 < amount <= 10_000_000 and currency == "CNY":
                    return VerifiedPaymentNotice("wechat", order_id, trade, amount, currency, "paid")
            except (KeyError, TypeError, ValueError):
                pass
        raise PaymentGatewayError()

    async def close_payment(self, *, order_id: str) -> VerifiedPaymentNotice | None:
        path = f"/v3/pay/transactions/out-trade-no/{UUID(order_id).hex}/close"
        try:
            await self._request("POST", path, {"mchid": self._mchid}, no_content=True)
        except PaymentGatewayError:
            state = await self.query_payment(order_id=order_id)
            if isinstance(state, VerifiedPaymentNotice):
                return state
            if state != "closed":
                raise PaymentGatewayError() from None
        return None

    def verify_webhook(self, *, headers: Mapping[str, str], raw_body: bytes) -> VerifiedPaymentNotice:
        self._verify_signature(headers, raw_body)
        try:
            event = json.loads(raw_body)
            resource = event["resource"]
            if event["event_type"] != "TRANSACTION.SUCCESS" or resource["algorithm"] != "AEAD_AES_256_GCM":
                raise ValueError()
            message = self._cipher.decrypt(
                resource["nonce"].encode(),
                base64.b64decode(resource["ciphertext"], validate=True),
                resource.get("associated_data", "").encode(),
            )
            data = json.loads(message)
            order_id = data["out_trade_no"]
            trade = payment_identifier(data["transaction_id"])
            amount, currency = data["amount"]["total"], data["amount"]["currency"]
            if (
                data["mchid"] != self._mchid or data["appid"] != self._appid or data["trade_state"] != "SUCCESS"
                or not isinstance(order_id, str) or not re.fullmatch(r"[0-9a-f]{32}", order_id)
                or type(amount) is not int or not 0 < amount <= 10_000_000 or currency != "CNY"
            ):
                raise ValueError()
        except InvalidTag:
            raise PaymentSignatureError() from None
        except (AttributeError, KeyError, TypeError, ValueError):
            raise ValueError("Invalid WeChat payment notice") from None
        return VerifiedPaymentNotice("wechat", str(UUID(order_id)), trade, amount, currency, "paid")

    async def create_refund(
        self, *, order_id: str, provider_trade_no: str, refund_idempotency_key: str,
        amount_fen: int, currency: str, reason: str,
    ) -> RefundResult:
        data = await self._request("POST", _REFUNDS, {
            "transaction_id": provider_trade_no, "out_refund_no": refund_idempotency_key, "reason": reason,
            "amount": {"refund": amount_fen, "total": amount_fen, "currency": currency},
        })
        if data.get("status") == "PROCESSING":
            data = await self._request("GET", f"{_REFUNDS}/{refund_idempotency_key}")
        status = data.get("status")
        amount = data.get("amount")
        if (
            status not in ("SUCCESS", "PROCESSING")
            or data.get("transaction_id") != provider_trade_no or data.get("out_refund_no") != refund_idempotency_key
            or not isinstance(amount, dict) or amount.get("refund") != amount_fen or amount.get("total") != amount_fen
        ):
            raise PaymentGatewayError()
        try:
            refund_no = payment_identifier(data.get("refund_id"))
        except ValueError:
            raise PaymentGatewayError() from None
        return RefundResult("wechat", refund_no, "succeeded" if status == "SUCCESS" else "processing")
