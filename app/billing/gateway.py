"""Shared payment contracts and configuration-driven channel registration."""
from __future__ import annotations

import base64
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

import httpx
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.config import Settings


class PaymentGatewayError(RuntimeError):
    """The provider request could not be completed or trusted."""


class PaymentSignatureError(PaymentGatewayError):
    """A provider message failed authenticity checks."""


class PaymentReviewRequiredError(PaymentGatewayError):
    """The available evidence does not establish the money movement."""


class PaymentChannelUnavailableError(PaymentGatewayError):
    """The selected payment channel has no usable configuration."""


@dataclass(frozen=True)
class PaymentInitResult:
    channel: str
    code_url: str
    expires_in_seconds: int


@dataclass(frozen=True)
class VerifiedPaymentNotice:
    channel: str
    order_id: str
    provider_trade_no: str
    amount_fen: int
    currency: str
    paid_status: str


@dataclass(frozen=True)
class VerifiedClosedTrade:
    """The code is no longer payable. Financial settlement is still unknown."""

    channel: str
    order_id: str
    provider_trade_no: str | None = None
    amount_fen: int | None = None
    currency: str | None = None


@dataclass(frozen=True)
class RefundResult:
    channel: str
    refund_no: str
    status: Literal["succeeded", "processing"]


class PaymentGateway(Protocol):
    async def create_native_payment(
        self, *, order_id: str, amount_fen: int, currency: str, description: str, notify_url: str,
    ) -> PaymentInitResult: ...

    async def query_payment(
        self, *, order_id: str,
    ) -> Literal["pending", "closed"] | VerifiedPaymentNotice | VerifiedClosedTrade: ...

    async def close_payment(self, *, order_id: str) -> VerifiedPaymentNotice | VerifiedClosedTrade | None:
        """Return verified financial evidence or a confirmed close. Raise when still payable or unknown."""
        ...

    def verify_webhook(self, *, headers: Mapping[str, str], raw_body: bytes) -> VerifiedPaymentNotice: ...

    async def create_refund(
        self, *, order_id: str, provider_trade_no: str, refund_idempotency_key: str,
        amount_fen: int, currency: str, reason: str,
    ) -> RefundResult: ...


class PaymentGatewayRegistry:
    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None):
        from app.billing.alipay import AlipayGateway
        from app.billing.wechat import WechatPayV3Gateway

        self._channels: dict[str, PaymentGateway] = {}
        adapters = {"wechat": WechatPayV3Gateway, "alipay": AlipayGateway}
        for channel in settings.configured_payment_channels:
            try:
                self._channels[channel] = adapters[channel](settings, client=client)
            except (ValueError, TypeError, UnsupportedAlgorithm):
                # Unusable credentials disable this channel. Errors may contain configuration values.
                continue

    def enabled_channels(self) -> list[str]:
        return list(self._channels)

    def get(self, channel: str) -> PaymentGateway:
        try:
            return self._channels[channel]
        except KeyError:
            raise PaymentChannelUnavailableError() from None


def load_rsa_private_key(pem: str) -> rsa.RSAPrivateKey:
    key = serialization.load_pem_private_key(pem.encode(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size != 2048:
        raise ValueError("Expected an RSA-2048 private key")
    return key


def load_rsa_public_key(pem: str) -> tuple[rsa.RSAPublicKey, str | None]:
    serial = None
    if "-----BEGIN CERTIFICATE-----" in pem:
        cert = x509.load_pem_x509_certificate(pem.encode())
        key = cert.public_key()
        serial = format(cert.serial_number, "X")
    else:
        key = serialization.load_pem_public_key(pem.encode())
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size != 2048:
        raise ValueError("Expected an RSA-2048 public key")
    return key, serial


def rsa_sign(key: rsa.RSAPrivateKey, message: bytes) -> str:
    return base64.b64encode(key.sign(message, padding.PKCS1v15(), hashes.SHA256())).decode("ascii")


def rsa_verify(key: rsa.RSAPublicKey, signature: str, message: bytes) -> None:
    try:
        key.verify(base64.b64decode(signature, validate=True), message, padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, ValueError, TypeError):
        raise PaymentSignatureError() from None


async def provider_request(client: httpx.AsyncClient | None, method: str, url: str, **kwargs) -> httpx.Response:
    try:
        if client is None:
            async with httpx.AsyncClient(timeout=10.0, trust_env=False) as owned_client:
                response = await owned_client.request(method, url, follow_redirects=False, **kwargs)
        else:
            response = await client.request(method, url, follow_redirects=False, **kwargs)
        return response.raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL):
        raise PaymentGatewayError() from None


def payment_identifier(value: object, *, limit: int = 128) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise ValueError("Invalid payment identifier")
    return value
