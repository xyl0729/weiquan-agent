from __future__ import annotations

import base64
import hashlib
import hmac

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.schemas import (
    AuthAcceptedResponse,
    AuthCsrfResponse,
    AuthUserResponse,
    CaptchaConfigResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RegisteredQuotaResponse,
    RegisterRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    UserResponse,
    VerifyEmailRequest,
)
from app.auth.dependencies import (
    get_auth_service,
    require_auth_context,
    require_csrf_context,
    require_same_origin,
)
from app.auth.errors import AuthenticationFailedError
from app.auth.models import AuthContext, UserRecord
from app.auth.service import AuthService
from app.auth.tokens import token_digest
from app.config import Settings
from app.deps import (
    get_active_settings,
    get_quota_service,
    request_client_ip,
)
from app.limits.reservations import QuotaService


router = APIRouter(prefix="/api/auth", tags=["authentication"])
same_origin = [Depends(require_same_origin)]


@router.get(
    "/captcha-config",
    response_model=CaptchaConfigResponse,
)
def captcha_config(
    settings: Settings = Depends(get_active_settings),
) -> CaptchaConfigResponse:
    enabled = (
        settings.deployment_mode == "production"
        and settings.captcha_enabled
    )
    return CaptchaConfigResponse(
        enabled=enabled,
        scene_id=settings.captcha_scene_id if enabled else "",
        prefix=settings.captcha_prefix if enabled else "",
    )


@router.post(
    "/register",
    response_model=AuthAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=same_origin,
)
def register(
    payload: RegisterRequest,
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> AuthAcceptedResponse:
    service.register(
        email=payload.email,
        password=payload.password.get_secret_value(),
        captcha_token=(
            payload.captcha_token.get_secret_value()
            if payload.captcha_token is not None
            else ""
        ),
        privacy_version=payload.privacy_version,
        privacy_accepted=payload.privacy_accepted,
        client_key=request_client_ip(request),
    )
    return AuthAcceptedResponse(status="accepted")


@router.post(
    "/resend-verification",
    response_model=AuthAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=same_origin,
)
def resend_verification(
    payload: ResendVerificationRequest,
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> AuthAcceptedResponse:
    service.resend_verification(
        email=payload.email,
        client_key=request_client_ip(request),
    )
    return AuthAcceptedResponse(status="accepted")


@router.post(
    "/verify",
    response_model=AuthUserResponse,
    dependencies=same_origin,
)
def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    service: AuthService = Depends(get_auth_service),
    quota: QuotaService = Depends(get_quota_service),
) -> AuthUserResponse:
    user = service.verify_email(
        email=payload.email,
        code=payload.code.get_secret_value(),
        client_key=request_client_ip(request),
    )
    return _auth_user_response(user, service=service, quota=quota)


@router.post(
    "/login",
    response_model=AuthUserResponse,
    dependencies=same_origin,
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_active_settings),
    service: AuthService = Depends(get_auth_service),
    quota: QuotaService = Depends(get_quota_service),
) -> AuthUserResponse:
    result = service.login(
        email=payload.email,
        password=payload.password.get_secret_value(),
        client_key=request_client_ip(request),
    )
    prior_token = request.cookies.get(settings.cookie_name, "").strip()
    if prior_token and prior_token != result.session_token:
        service.logout(prior_token)
    response.set_cookie(
        key=settings.cookie_name,
        value=result.session_token,
        max_age=settings.auth_session_ttl_seconds,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return _auth_user_response(
        result.user,
        service=service,
        quota=quota,
    )


@router.get("/me", response_model=AuthUserResponse)
def me(
    context: AuthContext = Depends(require_auth_context),
    service: AuthService = Depends(get_auth_service),
    quota: QuotaService = Depends(get_quota_service),
) -> AuthUserResponse:
    return _auth_user_response(
        context.user,
        service=service,
        quota=quota,
    )


@router.get("/csrf", response_model=AuthCsrfResponse)
def csrf(
    request: Request,
    context: AuthContext = Depends(require_auth_context),
    service: AuthService = Depends(get_auth_service),
) -> AuthCsrfResponse:
    secret = getattr(service, "_rate_limit_secret", None)
    store = getattr(service, "store", None)
    clock = getattr(service, "_clock", None)
    if (
        isinstance(secret, (bytes, bytearray))
        and store is not None
        and callable(clock)
    ):
        derived_token = _derive_session_csrf_token(
            secret=bytes(secret),
            session_id=context.session.id,
            session_token_digest=context.session.token_digest,
        )
        derived_digest = token_digest(derived_token)
        if context.session.csrf_digest != derived_digest:
            stored = store.set_csrf_digest(
                token_digest=context.session.token_digest,
                csrf_digest=derived_digest,
                now=clock(),
            )
            if not stored:
                raise AuthenticationFailedError()
        return AuthCsrfResponse(csrf_token=derived_token)

    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.cookie_name, "")
    return AuthCsrfResponse(csrf_token=service.issue_csrf(token))


def _derive_session_csrf_token(
    *,
    secret: bytes,
    session_id: str,
    session_token_digest: str,
) -> str:
    mac = hmac.new(
        secret,
        f"weiquan-session-csrf-v1:{session_id}:{session_token_digest}".encode(
            "utf-8"
        ),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode("ascii")


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    settings: Settings = Depends(get_active_settings),
    context: AuthContext = Depends(require_csrf_context),
    service: AuthService = Depends(get_auth_service),
) -> Response:
    del context
    token = request.cookies.get(settings.cookie_name, "")
    service.logout(token)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        key=settings.cookie_name,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return response


@router.post(
    "/forgot-password",
    response_model=AuthAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=same_origin,
)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> AuthAcceptedResponse:
    service.forgot_password(
        email=payload.email,
        client_key=request_client_ip(request),
    )
    return AuthAcceptedResponse(status="accepted")


@router.post(
    "/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=same_origin,
)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> Response:
    service.reset_password(
        token=payload.token.get_secret_value(),
        new_password=payload.new_password.get_secret_value(),
        client_key=request_client_ip(request),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/change-password",
    response_model=AuthUserResponse,
)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_active_settings),
    context: AuthContext = Depends(require_csrf_context),
    service: AuthService = Depends(get_auth_service),
    quota: QuotaService = Depends(get_quota_service),
) -> AuthUserResponse:
    result = service.change_password(
        user_id=context.user.id,
        current_password=payload.current_password.get_secret_value(),
        new_password=payload.new_password.get_secret_value(),
        client_key=request_client_ip(request),
    )
    response.set_cookie(
        key=settings.cookie_name,
        value=result.session_token,
        max_age=settings.auth_session_ttl_seconds,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return _auth_user_response(
        result.user,
        service=service,
        quota=quota,
    )


def _auth_user_response(
    user: UserRecord,
    *,
    service: AuthService,
    quota: QuotaService,
) -> AuthUserResponse:
    quota_status = quota.registered_status(user.id)
    return AuthUserResponse(
        user=UserResponse(
            id=user.id,
            email=user.email,
            role=user.role,
            status=user.status,
            verified_at=user.verified_at,
            created_at=user.created_at,
        ),
        quota=RegisteredQuotaResponse.model_validate(
            quota_status.model_dump()
        ),
        privacy_version=service.policy.version,
        privacy_acceptance_required=(
            service.requires_privacy_acceptance(
                user_id=user.id,
                context="consultation",
            )
        ),
    )
