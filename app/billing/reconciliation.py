"""Reconcile old payable orders with authoritative gateway results."""

import logging
from contextlib import asynccontextmanager
from functools import partial

import anyio

from app.agent.errors import StorageUnavailableError
from app.billing.gateway import PaymentGatewayError, PaymentGatewayRegistry, VerifiedPaymentNotice
from app.billing.service import BillingConflictError, CaseEntitlementService


logger = logging.getLogger(__name__)
_LEGACY_CLOSE_BATCH = 10


@asynccontextmanager
async def checkout_gateway_lock(service: CaseEntitlementService, session_id: str, *, wait: bool = True):
    guard = service.checkout_lock(session_id, wait=wait)
    await anyio.to_thread.run_sync(guard.__enter__)
    try:
        yield
    finally:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(guard.__exit__, None, None, None)


async def record_notice(service: CaseEntitlementService, order: dict, notice: VerifiedPaymentNotice) -> dict:
    if (notice.order_id, notice.channel, notice.paid_status) != (
        order["order_id"], order["provider_channel"], "paid",
    ):
        raise PaymentGatewayError()
    return await anyio.to_thread.run_sync(partial(
        service.capture_payment_and_grant,
        order_id=notice.order_id, owner_id=order["owner_id"], amount_fen=notice.amount_fen,
        currency=notice.currency, provider_channel=notice.channel, provider_trade_no=notice.provider_trade_no,
    ))


async def close_checkout_order(service: CaseEntitlementService, gateways: PaymentGatewayRegistry, order: dict) -> None:
    try:
        notice = await gateways.get(order["provider_channel"]).close_payment(order_id=order["order_id"])
    except PaymentGatewayError:
        # A callback can commit while the gateway rejects a close on a paid order.
        current = await anyio.to_thread.run_sync(service.find_order, order["order_id"])
        if current["status"] not in {"paid", "refunded"}:
            raise
        return
    if notice is not None:
        await record_notice(service, order, notice)
    else:
        await anyio.to_thread.run_sync(service.close_unpaid_order, order["order_id"])


async def try_close_paid_scope_orders(
    service: CaseEntitlementService, gateways: PaymentGatewayRegistry, orders: list[dict],
) -> None:
    for order in orders:
        try:
            await close_checkout_order(service, gateways, order)
        except (BillingConflictError, PaymentGatewayError, StorageUnavailableError):
            logger.warning("Checkout close not confirmed for order %s", order["order_id"])


async def reconcile_legacy_orders(
    service: CaseEntitlementService, gateways: PaymentGatewayRegistry, *,
    limit: int = _LEGACY_CLOSE_BATCH, paid_order_id: str | None = None,
) -> int:
    if not gateways.enabled_channels():
        return 0
    settled = 0
    try:
        candidates = await anyio.to_thread.run_sync(partial(
            service.pending_legacy_orders, limit=min(limit, _LEGACY_CLOSE_BATCH), paid_order_id=paid_order_id,
        ))
    except StorageUnavailableError:
        if paid_order_id is None:
            raise
        logger.warning("Pending checkout reconciliation deferred for order %s", paid_order_id)
        return 0
    for order in candidates:
        try:
            async with checkout_gateway_lock(service, order["session_id"], wait=False):
                claimed = await anyio.to_thread.run_sync(
                    service.begin_legacy_close_attempt, order["order_id"], paid_order_id,
                )
                if claimed:
                    await close_checkout_order(service, gateways, order)
                    settled += 1
        except (BillingConflictError, PaymentGatewayError, StorageUnavailableError):
            logger.warning("Checkout close not confirmed for order %s", order["order_id"])
    return settled
