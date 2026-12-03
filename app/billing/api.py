"""Case checkout, provider callbacks and administrator billing operations."""
import asyncio
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from app.agent.errors import SessionNotFoundError
from app.api.admin import require_read_admin, require_write_admin
from app.auth.dependencies import require_read_principal, require_write_principal
from app.auth.principal import Principal
from app.billing.gateway import PaymentChannelUnavailableError, PaymentGatewayError, PaymentGatewayRegistry, PaymentSignatureError
from app.billing.service import CASE_PRO_PASS, BillingConflictError, CaseEntitlementAlreadyActiveError, CaseEntitlementService
from app.config import Settings
from app.db.contracts import SessionRepository
from app.deps import get_active_settings, get_session_store
from app.health.drain import require_accepting_new_work


router = APIRouter(prefix="/api/sessions", tags=["case entitlements"])
webhook_router = APIRouter(prefix="/api/billing/webhooks", tags=["payment webhooks"])
admin_router = APIRouter(prefix="/api/admin/billing", tags=["admin"])
PaymentChannel = Literal["wechat", "alipay"]
MAX_WEBHOOK_BODY_BYTES = 64 * 1024


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: PaymentChannel
    material_snapshot_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{16,64}$")


class RefundRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(default="单案专业通行证退款", min_length=1, max_length=80)


def _gateways(request: Request) -> PaymentGatewayRegistry:
    return request.app.state.payment_gateways


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def _provider_error(exc: PaymentGatewayError) -> HTTPException:
    if isinstance(exc, PaymentChannelUnavailableError):
        return _error(503, "payment_channel_unavailable", "该支付渠道尚未启用")
    return _error(503, "payment_gateway_unavailable", "支付网关暂不可用，请稍后重试")


def _case_not_found(exc: SessionNotFoundError) -> HTTPException:
    return _error(404, exc.code, exc.safe_message)


def _public_order(order: dict) -> dict:
    return {key: order[key] for key in (
        "order_id", "sku_code", "status", "amount_fen", "currency", "created_at", "updated_at", "paid_at", "refunded_at",
    )} | {"channel": order["provider_channel"]}


@router.get("/{sid}/entitlement")
def get_case_entitlement(
    sid: UUID,
    principal: Principal = Depends(require_read_principal),
    settings: Settings = Depends(get_active_settings),
    store: SessionRepository = Depends(get_session_store),
    gateways: PaymentGatewayRegistry = Depends(_gateways),
) -> dict:
    try:
        status = CaseEntitlementService(store).get_case_entitlement_status(str(sid), principal.user_id)
    except SessionNotFoundError as exc:
        raise _case_not_found(exc) from None
    return {
        "enforcement_enabled": settings.require_case_entitlement_for_ai_tools,
        "price_fen": settings.case_pro_pass_price_fen,
        "currency": "CNY",
        "sku_code": CASE_PRO_PASS,
        "enabled_payment_channels": gateways.enabled_channels(),
        **status,
    }


@router.post("/{sid}/entitlement/orders")
async def create_case_order(
    sid: UUID,
    payload: CheckoutRequest,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]+$"),
    principal: Principal = Depends(require_write_principal),
    settings: Settings = Depends(get_active_settings),
    store: SessionRepository = Depends(get_session_store),
    gateways: PaymentGatewayRegistry = Depends(_gateways),
) -> dict:
    require_accepting_new_work(request)
    service = CaseEntitlementService(store)
    scope = {"session_id": str(sid), "owner_id": principal.user_id}
    try:
        status = await asyncio.to_thread(service.get_case_entitlement_status, **scope)
        if status["has_pro_pass"]:
            raise CaseEntitlementAlreadyActiveError()
        gateway = gateways.get(payload.channel)
        order = await asyncio.to_thread(
            service.create_order, **scope, idempotency_key=idempotency_key,
            amount_fen=settings.case_pro_pass_price_fen, provider_channel=payload.channel, checkout=True,
            material_snapshot_fingerprint=payload.material_snapshot_fingerprint,
        )
        if order["status"] != "pending":
            raise BillingConflictError()
        notify_url = settings.wechat_pay_notify_url if payload.channel == "wechat" else settings.alipay_notify_url
        payment = await gateway.create_native_payment(
            order_id=order["order_id"], amount_fen=order["amount_fen"], currency=order["currency"],
            description="单案专业通行证", notify_url=notify_url,
        )
    except SessionNotFoundError as exc:
        raise _case_not_found(exc) from None
    except CaseEntitlementAlreadyActiveError:
        raise _error(409, "case_entitlement_already_active", "本案已有有效的专业通行证") from None
    except BillingConflictError:
        raise _error(409, "billing_order_conflict", "订单状态或下单幂等键冲突") from None
    except PaymentGatewayError as exc:
        raise _provider_error(exc) from None
    return _public_order(order) | {"code_url": payment.code_url, "expires_in_seconds": payment.expires_in_seconds}


@router.get("/{sid}/entitlement/orders/{order_id}")
def get_case_order(
    sid: UUID,
    order_id: UUID,
    principal: Principal = Depends(require_read_principal),
    store: SessionRepository = Depends(get_session_store),
) -> dict:
    try:
        order = CaseEntitlementService(store).get_order(str(order_id), principal.user_id, str(sid))
    except SessionNotFoundError as exc:
        raise _case_not_found(exc) from None
    if order is None:
        raise _error(404, "billing_order_not_found", "未找到该订单")
    return _public_order(order) | {"has_pro_pass": bool(order["has_pro_pass"])}


@webhook_router.post("/{channel}")
async def receive_payment_webhook(
    channel: PaymentChannel,
    request: Request,
    store: SessionRepository = Depends(get_session_store),
    gateways: PaymentGatewayRegistry = Depends(_gateways),
) -> Response:
    raw_body = bytearray()
    async for chunk in request.stream():
        if len(raw_body) + len(chunk) > MAX_WEBHOOK_BODY_BYTES:
            raise _error(413, "webhook_payload_too_large", "支付回调请求体超过大小限制")
        raw_body.extend(chunk)

    try:
        gateway = gateways.get(channel)
        notice = gateway.verify_webhook(headers=request.headers, raw_body=bytes(raw_body))
    except PaymentSignatureError:
        raise _error(401, "payment_signature_invalid", "支付回调验签失败") from None
    except ValueError:
        raise _error(400, "payment_notice_invalid", "支付回调内容无效") from None
    except PaymentGatewayError as exc:
        raise _provider_error(exc) from None
    service = CaseEntitlementService(store)
    order = await asyncio.to_thread(service.find_order, notice.order_id)
    if order is None:
        raise _error(400, "billing_order_not_found", "未找到该订单")
    if notice.paid_status != "paid" or notice.channel != channel or order["provider_channel"] != channel:
        raise _error(409, "billing_payment_conflict", "订单渠道或交易状态不符")
    try:
        await asyncio.to_thread(
            service.capture_payment_and_grant,
            order_id=notice.order_id, owner_id=order["owner_id"], amount_fen=notice.amount_fen,
            currency=notice.currency, provider_channel=channel, provider_trade_no=notice.provider_trade_no,
        )
    except BillingConflictError:
        raise _error(409, "billing_payment_conflict", "订单金额、状态或交易号冲突") from None
    if channel == "wechat":
        return JSONResponse({"code": "SUCCESS", "message": "成功"})
    return PlainTextResponse("success")


@admin_router.post("/orders/{order_id}/refund", dependencies=[Depends(require_write_admin)])
async def refund_case_order(
    order_id: UUID,
    payload: RefundRequest | None = None,
    store: SessionRepository = Depends(get_session_store),
    gateways: PaymentGatewayRegistry = Depends(_gateways),
) -> Response:
    service = CaseEntitlementService(store)
    order = await asyncio.to_thread(service.find_order, str(order_id))
    if order is None:
        raise _error(404, "billing_order_not_found", "未找到该订单")
    response = {"order_id": str(order_id), "status": "refunded"}
    if order["status"] == "refunded":
        return JSONResponse(response)
    if order["status"] != "paid":
        raise _error(409, "billing_refund_conflict", "只有已支付订单可以退款")
    # One full refund per order. The same merchant refund number survives a retry after
    # timeouts, an incomplete local transaction or concurrent administrator requests.
    refund_key = order_id.hex
    try:
        gateway = gateways.get(order["provider_channel"])
        result = await gateway.create_refund(
            order_id=str(order_id), provider_trade_no=order["provider_trade_no"], refund_idempotency_key=refund_key,
            amount_fen=order["amount_fen"], currency=order["currency"], reason=(payload or RefundRequest()).reason,
        )
        if result.status == "processing":
            return JSONResponse(response | {"status": "processing"}, status_code=202)
        await asyncio.to_thread(
            service.record_refund_and_revoke, order_id=str(order_id), owner_id=order["owner_id"],
            idempotency_key=refund_key,
        )
    except BillingConflictError:
        raise _error(409, "billing_refund_conflict", "订单退款状态冲突") from None
    except PaymentGatewayError as exc:
        raise _provider_error(exc) from None
    return JSONResponse(response)


@admin_router.get("/reconciliation", dependencies=[Depends(require_read_admin)])
def reconcile_daily_billing(day: date, store: SessionRepository = Depends(get_session_store)) -> dict:
    if day == date.max:
        raise _error(422, "request_validation", "对账日期无效")
    return CaseEntitlementService(store).daily_reconciliation(day)
