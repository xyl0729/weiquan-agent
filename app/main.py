from contextlib import asynccontextmanager
from collections.abc import Awaitable, Callable
import hashlib
import hmac
import importlib.util
import logging
import os
import re
import signal
import threading
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
import httpx

from app.agent.errors import SafeApplicationError, ServiceDrainingError
from app.attachments.errors import AttachmentServiceUnavailableError
from app.api.admin import router as admin_router
from app.api.attachments import router as attachments_router
from app.api.auth import router as auth_router
from app.api.document_generation import router as document_generation_router
from app.api.material_analysis import router as material_analysis_router
from app.api.material_crosscheck import router as material_crosscheck_router
from app.api.skills import router as skills_router
from app.api.practical_skills import router as practical_skills_router
from app.api.document_comparison import router as document_comparison_router
from app.api.consult import router as consult_router
from app.api.regeneration import router as regeneration_router
from app.api.errors import safe_error_detail, safe_error_status
from app.api.health import router as health_router
from app.api.privacy import router as privacy_router
from app.api.providers import router as providers_router
from app.api.runtime import router as runtime_router
from app.api.sessions import router as sessions_router
from app.api.streaming import drain_background_consults
from app.api.trial import router as trial_router
from app.api.tools import router as tools_router
from app.api.calculators import router as calculators_router
from app.api.channels import router as channels_router
from app.auth.dependencies import initialize_auth_dependencies
from app.config import Settings, get_settings
from app.deps import (
    initialize_attachment_dependencies,
    initialize_llm_http_client,
    initialize_trial_dependencies,
)
from app.health.drain import (
    begin_drain,
    initialize_drain_controller,
    reset_drain,
)
from app.observability.logging import configure_safe_json_logging
from app.observability.metrics import OperationalMetrics
from app.observability.request_context import RequestContextMiddleware


WEB_ROOT = Path(__file__).resolve().parent / "web"
CAPTCHA_SCRIPT_ORIGIN = "https://o.alicdn.com"
CAPTCHA_SDK_HOST_SUFFIX = ".captcha-sdk.aliyuncs.com"
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": (
        "camera=(), microphone=(), geolocation=(), payment=()"
    ),
}


def _content_security_policy(settings: Settings) -> str:
    script_sources = ["'self'"]
    connect_sources = ["'self'"]
    directives = [
        "default-src 'self'",
        "base-uri 'none'",
        "object-src 'none'",
        "frame-ancestors 'none'",
        "form-action 'self'",
    ]
    captcha_enabled = (
        settings.deployment_mode == "production"
        and settings.captcha_enabled
    )
    if captcha_enabled:
        captcha_origin = (
            f"https://{settings.captcha_prefix}{CAPTCHA_SDK_HOST_SUFFIX}"
        )
        script_sources.append(CAPTCHA_SCRIPT_ORIGIN)
        connect_sources.append(captcha_origin)
    directives.extend(
        [
            f"script-src {' '.join(script_sources)}",
            "style-src 'self'",
            "img-src 'self' data:",
            f"connect-src {' '.join(connect_sources)}",
            "font-src 'self'",
        ]
    )
    if captcha_enabled:
        directives.append(f"frame-src {captcha_origin}")
    return "; ".join(directives)


def _security_headers(settings: Settings) -> dict[str, str]:
    return {
        **SECURITY_HEADERS,
        "Content-Security-Policy": _content_security_policy(settings),
    }


def probe_ocr_readiness() -> bool:
    """Verify OCR runtime dependencies exist without loading ONNX models in the web process.

    Actual OCR runs inside the isolated attachment worker subprocess, so
    constructing and discarding RapidOcrEngine() here would waste startup
    latency and memory on an unused inference session.
    """
    try:
        return all(
            importlib.util.find_spec(module) is not None
            for module in ("rapidocr_onnxruntime", "onnxruntime", "numpy")
        )
    except Exception:
        return False


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    settings: Settings = application.state.settings
    drain = initialize_drain_controller(
        application,
        retry_after_seconds=settings.shutdown_retry_after_seconds,
    )
    reset_drain(application)
    previous_sigterm: Any = None
    installed_sigterm = False
    if (
        hasattr(signal, "SIGTERM")
        and threading.current_thread() is threading.main_thread()
    ):
        previous_sigterm = signal.getsignal(signal.SIGTERM)

        def _handle_sigterm(signum: int, frame: Any) -> None:
            drain.mark_draining_signal_safe(reason="sigterm")
            application.state.draining = True
            if callable(previous_sigterm):
                previous_sigterm(signum, frame)
            elif previous_sigterm == signal.SIG_DFL:
                signal.signal(signal.SIGTERM, signal.SIG_DFL)
                os.kill(os.getpid(), signal.SIGTERM)

        signal.signal(signal.SIGTERM, _handle_sigterm)
        installed_sigterm = True
    if settings.deployment_mode in {"production", "local"}:
        configure_safe_json_logging(settings.logs_path)
    initialize_auth_dependencies(application)
    _, quota = initialize_trial_dependencies(application)
    quota.recover_stale(limit=100)
    initialize_llm_http_client(application)
    try:
        _, service = initialize_attachment_dependencies(application)
        recovery_ready = True
        try:
            service.recover(owner_id=None, limit=100)
            service.purge_expired(limit=100)
        except AttachmentServiceUnavailableError:
            recovery_ready = False
        application.state.ocr_ready = (
            probe_ocr_readiness() if recovery_ready else False
        )
        yield
    finally:
        begin_drain(application, reason="shutdown")
        try:
            await drain_background_consults(
                timeout=settings.shutdown_drain_timeout_seconds,
            )
        finally:
            if installed_sigterm:
                signal.signal(signal.SIGTERM, previous_sigterm)
            for attr in ("llm_http_client", "custom_llm_http_client"):
                http_client = getattr(application.state, attr, None)
                if isinstance(http_client, httpx.AsyncClient) and not http_client.is_closed:
                    await http_client.aclose()
            engine = getattr(application.state, "database_engine", None)
            if engine is not None:
                engine.dispose()


def create_app(
    settings: Settings | None = None,
    *,
    pipeline: object | None = None,
    web_root: Path | None = None,
) -> FastAPI:
    selected_web_root = web_root.resolve() if web_root is not None else WEB_ROOT
    if web_root is not None and not (selected_web_root / "index.html").is_file():
        raise RuntimeError("Vue build is missing; run npm ci and npm run build in frontend/")
    active_settings = settings or get_settings()
    application = FastAPI(
        title="维权作战 Agent",
        version="0.1.0",
        description="信息整理与文书辅助工具，不构成法律意见。",
        lifespan=_lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key"],
    )
    application.add_middleware(
        RequestContextMiddleware,
        identity_secret=_request_log_identity_secret(active_settings),
        logger=logging.getLogger("weiquan.request"),
    )
    security_headers = _security_headers(active_settings)

    @application.middleware("http")
    async def add_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        response.headers.update(security_headers)
        if request.url.path.startswith("/api/"):
            existing_cache_control = response.headers.get("Cache-Control")
            response.headers["Cache-Control"] = "no-store" + (
                f", {existing_cache_control}" if existing_cache_control else ""
            )
        elif response.status_code in {200, 206, 304} and re.fullmatch(
            r"/static/assets/[\w.-]+-[\w-]{8,}\.(?:js|css)", request.url.path, flags=re.ASCII,
        ):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = (
                "no-cache, max-age=0, must-revalidate"
            )
        return response

    application.state.settings = active_settings
    application.state.ocr_ready = False
    application.state.operational_metrics = OperationalMetrics()
    initialize_drain_controller(
        application,
        retry_after_seconds=active_settings.shutdown_retry_after_seconds,
    )
    if pipeline is not None:
        application.state.consultation_pipeline = pipeline
        pipeline_store = getattr(pipeline, "store", None)
        if pipeline_store is not None:
            application.state.session_store = pipeline_store
    application.add_exception_handler(
        RequestValidationError,
        _request_validation_handler,
    )
    application.add_exception_handler(
        SafeApplicationError,
        _safe_error_handler,
    )
    application.include_router(health_router)
    application.include_router(runtime_router)
    application.include_router(auth_router)
    application.include_router(privacy_router)
    application.include_router(trial_router)
    application.include_router(attachments_router)
    application.include_router(consult_router)
    application.include_router(regeneration_router)
    application.include_router(providers_router)
    application.include_router(sessions_router)
    from app.api.workbench import router as workbench_router
    application.include_router(workbench_router)
    from app.api.battle_pack import router as battle_pack_router
    from app.billing.api import admin_router as billing_admin_router, router as case_entitlement_router, webhook_router
    from app.billing.gateway import PaymentGatewayRegistry
    application.state.payment_gateways = PaymentGatewayRegistry(active_settings)
    application.include_router(battle_pack_router)
    application.include_router(case_entitlement_router)
    application.include_router(webhook_router)
    application.include_router(billing_admin_router)
    application.include_router(admin_router)
    application.include_router(tools_router)
    application.include_router(calculators_router)
    application.include_router(channels_router)
    application.include_router(document_generation_router)
    application.include_router(material_analysis_router)
    application.include_router(material_crosscheck_router)
    application.include_router(skills_router)
    application.include_router(practical_skills_router)
    application.include_router(document_comparison_router)
    application.mount(
        "/static",
        StaticFiles(directory=selected_web_root),
        name="static",
    )

    @application.get("/", include_in_schema=False)
    def web_index() -> FileResponse:
        return FileResponse(selected_web_root / "index.html")

    return application


async def _request_validation_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    del request, exc
    return _error_response(
        422,
        "request_validation",
        "请求字段无效",
    )


async def _safe_error_handler(
    request: Request,
    exc: SafeApplicationError,
) -> JSONResponse:
    del request
    headers = (
        {"Retry-After": str(exc.retry_after_seconds)}
        if isinstance(exc, ServiceDrainingError)
        else None
    )
    return _error_response(
        safe_error_status(exc),
        exc.code,
        exc.safe_message,
        review_issues=getattr(exc, 'review_issues', None),
        headers=headers,
    )


def _error_response(
    status_code: int,
    code: str,
    message: str,
    review_issues=None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=safe_error_detail(code, message, review_issues),
        headers=headers,
    )


def _request_log_identity_secret(settings: Settings) -> bytes:
    getter = getattr(settings.ip_hmac_secret, "get_secret_value", None)
    if getter is None:
        seed = b"weiquan-local-request-log-seed-v1"
    else:
        seed = str(getter()).encode("utf-8")
    return hmac.new(
        seed,
        b"weiquan-request-log-identity-v1",
        hashlib.sha256,
    ).digest()


app = create_app()
