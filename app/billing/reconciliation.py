"""Reconcile old payable orders with authoritative gateway results."""

import logging
from contextlib import asynccontextmanager
from functools import partial

import anyio

from app.agent.errors import StorageUnavailableError
from app.billing.gateway import (
    PaymentGatewayError, PaymentGatewayRegistry, PaymentReviewRequiredError, VerifiedClosedTrade, VerifiedPaymentNotice,
)
from app.billing.service import BillingConflictError, CaseEntitlementService, PaymentRequiresCurrentStateError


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


async def record_notice(
    service: CaseEntitlementService, order: dict, notice: VerifiedPaymentNotice, *,
    current_state_verified: bool = False, requires_prior_payment: bool = False,
) -> dict | None:
    if (notice.order_id, notice.channel) != (order["order_id"], order["provider_channel"]) or (
        notice.paid_status != "paid" and not (current_state_verified and notice.paid_status == "refunded")
    ):
        raise PaymentGatewayError()
    try:
        entitlement = await anyio.to_thread.run_sync(partial(
            service.capture_payment_and_grant,
            order_id=notice.order_id, owner_id=order["owner_id"], amount_fen=notice.amount_fen,
            currency=notice.currency, provider_channel=notice.channel, provider_trade_no=notice.provider_trade_no,
            current_state_verified=current_state_verified, fully_refunded=notice.paid_status == "refunded",
            requires_prior_payment=requires_prior_payment,
        ))
    except PaymentRequiresCurrentStateError as exc:
        if not current_state_verified:
            raise
        await anyio.to_thread.run_sync(partial(service.mark_order_reconciliation, order["order_id"], review=True))
        raise PaymentReviewRequiredError() from exc
    except BillingConflictError:
        if notice.paid_status == "refunded":
            await _retire_for_review(service, order, notice)
        raise
    if not current_state_verified and (notice.amount_fen, notice.currency) != (order["amount_fen"], order["currency"]):
        # Report the conflict only after the authenticated evidence has committed.
        raise BillingConflictError("实收金额或币种与订单不符")
    return entitlement


async def _retire_for_review(
    service: CaseEntitlementService, order: dict, state: VerifiedClosedTrade | VerifiedPaymentNotice,
) -> None:
    if (state.order_id, state.channel) != (order["order_id"], order["provider_channel"]):
        raise PaymentGatewayError()
    await anyio.to_thread.run_sync(partial(
        service.close_order_for_payment, order["order_id"], review=True,
        observed_identity=(state.provider_trade_no, state.amount_fen, state.currency),
    ))


async def apply_gateway_payment(
    service: CaseEntitlementService, order: dict, state: VerifiedClosedTrade | VerifiedPaymentNotice,
) -> dict | None:
    if isinstance(state, VerifiedClosedTrade) or (
        isinstance(state, VerifiedPaymentNotice) and state.paid_status == "refunded"
    ):
        await _retire_for_review(service, order, state)
    if isinstance(state, VerifiedClosedTrade):
        if state.provider_trade_no is None or state.amount_fen is None or state.currency is None:
            return None
        return await record_notice(service, order, VerifiedPaymentNotice(
            state.channel, state.order_id, state.provider_trade_no, state.amount_fen, state.currency, "refunded",
        ), current_state_verified=True, requires_prior_payment=True)
    return await record_notice(service, order, state, current_state_verified=True)


async def close_checkout_order(service: CaseEntitlementService, gateways: PaymentGatewayRegistry, order: dict) -> bool:
    order = await anyio.to_thread.run_sync(service.mark_order_reconciliation, order["order_id"])
    if order["status"] != "pending" and order["payment_reconciliation"] != "review":
        return True
    try:
        gateway = gateways.get(order["provider_channel"])
        if order["payment_reconciliation"] == "review" and not order["close_required"]:
            state = await gateway.query_payment(order_id=order["order_id"])
            if state == "pending":
                raise PaymentReviewRequiredError()
            result = None if state == "closed" else state
        else:
            result = await gateway.close_payment(order_id=order["order_id"])
    except PaymentGatewayError:
        # A callback can commit while the gateway rejects a close on a paid order.
        current = await anyio.to_thread.run_sync(service.find_order, order["order_id"])
        if current["status"] not in {"paid", "refunded"} or current["payment_reconciliation"] == "review":
            raise
        return True
    if result is None:
        return await anyio.to_thread.run_sync(service.close_order_for_payment, order["order_id"])
    try:
        return await apply_gateway_payment(service, order, result) is not None
    except BillingConflictError:
        if isinstance(result, VerifiedPaymentNotice) and result.paid_status != "refunded":
            raise
        # The closed trade is authoritative, but its money evidence conflicts with local records.
        return False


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
                    settled += int(await close_checkout_order(service, gateways, order))
        except (BillingConflictError, PaymentGatewayError, StorageUnavailableError):
            logger.warning("Checkout close not confirmed for order %s", order["order_id"])
    return settled
