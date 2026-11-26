from __future__ import annotations

from datetime import timedelta

import pytest

from app.auth.errors import (
    AuthenticationFailedError,
    AuthRateLimitError,
    CsrfInvalidError,
    VerificationCodeInvalidError,
)
from app.config import Settings
from app.security.network import client_ip_from_request
from tests.test_auth_api import (
    ORIGIN,
    _client,
    _register_and_verify,
)
from tests.test_auth_service import (
    _activate,
    _service,
)
from tests.test_network_identity import _request


def test_passwords_use_argon2id_and_never_store_plaintext() -> None:
    service, store, mailer, _, _ = _service()
    _activate(service, mailer)

    user = store.get_user_by_email("user@example.com")

    assert user is not None
    assert user.password_hash.startswith("$argon2id$")
    assert "password-12345" not in user.password_hash


def test_sessions_are_independent_and_csrf_tokens_rotate() -> None:
    service, _, mailer, _, _ = _service()
    user_id = _activate(service, mailer)
    first_session = service.login(
        email="user@example.com",
        password="password-12345",
        client_key="198.51.100.10",
    )
    second_session = service.login(
        email="user@example.com",
        password="password-12345",
        client_key="198.51.100.11",
    )

    first_csrf = service.issue_csrf(first_session.session_token)
    rotated_csrf = service.issue_csrf(first_session.session_token)

    assert first_session.session_token != second_session.session_token
    assert service.authenticate(first_session.session_token).user.id == user_id
    assert service.authenticate(second_session.session_token).user.id == user_id
    assert first_csrf != rotated_csrf
    assert rotated_csrf not in {
        first_session.session_token,
        second_session.session_token,
    }
    with pytest.raises(CsrfInvalidError):
        service.validate_csrf(first_session.session_token, first_csrf)
    assert (
        service.validate_csrf(
            first_session.session_token,
            rotated_csrf,
        ).user.id
        == user_id
    )


def test_production_cookie_and_same_origin_controls_fail_closed() -> None:
    client, mailer = _client(secure_cookie=True)
    _register_and_verify(client, mailer)

    login = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={
            "email": "user@example.com",
            "password": "password-12345",
        },
    )
    cookie = login.headers["set-cookie"]
    no_origin = client.post("/api/auth/logout")
    foreign_origin = client.post(
        "/api/auth/logout",
        headers={
            "Origin": "https://attacker.example",
            "X-CSRF-Token": "forged",
        },
    )

    assert login.status_code == 200
    assert "HttpOnly" in cookie
    assert "Secure" in cookie
    assert "SameSite=lax" in cookie
    assert no_origin.status_code == foreign_origin.status_code == 403
    assert no_origin.json() == foreign_origin.json()
    assert no_origin.json()["detail"]["code"] == "same_origin_required"


def test_login_and_password_reset_do_not_enumerate_accounts() -> None:
    client, mailer = _client()
    _register_and_verify(client, mailer)

    missing_login = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={
            "email": "missing@example.com",
            "password": "password-12345",
        },
    )
    wrong_password = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={
            "email": "user@example.com",
            "password": "wrong-password",
        },
    )
    reset_responses = [
        client.post(
            "/api/auth/forgot-password",
            headers={"Origin": ORIGIN},
            json={"email": email},
        )
        for email in (
            "user@example.com",
            "missing@example.com",
            "not-an-email",
        )
    ]

    assert missing_login.status_code == wrong_password.status_code == 401
    assert missing_login.json() == wrong_password.json()
    assert all(response.status_code == 202 for response in reset_responses)
    assert len({response.text for response in reset_responses}) == 1
    assert len(mailer.reset_url) > 0


def test_untrusted_proxy_headers_cannot_bypass_auth_rate_limit() -> None:
    service, _, _, _, _ = _service()
    first = _request(
        peer="198.51.100.7",
        headers={"X-Forwarded-For": "203.0.113.1"},
    )
    second = _request(
        peer="198.51.100.7",
        headers={"X-Forwarded-For": "203.0.113.2"},
    )
    first_key = client_ip_from_request(first)
    second_key = client_ip_from_request(second)

    assert first_key == second_key == "198.51.100.7"
    for _ in range(20):
        with pytest.raises(AuthenticationFailedError):
            service.login(
                email="missing@example.com",
                password="password-12345",
                client_key=first_key,
            )
    with pytest.raises(AuthRateLimitError):
        service.login(
            email="missing@example.com",
            password="password-12345",
            client_key=second_key,
        )


def test_duplicate_pending_registration_replaces_password_and_invalidates_prior_code() -> None:
    service, _, mailer, _, clock = _service()

    service.register(
        email="victim@example.com",
        password="AttackerPassword123!",
        captcha_token="captcha-ok",
        privacy_version="2026-08-10",
        privacy_accepted=True,
        client_key="198.51.100.1",
    )
    attacker_code = mailer.verification[-1][1]

    clock.current += timedelta(minutes=2)
    service.register(
        email="victim@example.com",
        password="VictimPassword456!",
        captcha_token="captcha-ok",
        privacy_version="2026-08-10",
        privacy_accepted=True,
        client_key="198.51.100.2",
    )
    victim_code = mailer.verification[-1][1]
    assert victim_code != attacker_code

    with pytest.raises(VerificationCodeInvalidError):
        service.verify_email(
            email="victim@example.com",
            code=attacker_code,
            client_key="198.51.100.2",
        )

    verified = service.verify_email(
        email="victim@example.com",
        code=victim_code,
        client_key="198.51.100.2",
    )
    assert verified.status == "active"

    with pytest.raises(AuthenticationFailedError):
        service.login(
            email="victim@example.com",
            password="AttackerPassword123!",
            client_key="198.51.100.1",
        )
    logged_in = service.login(
        email="victim@example.com",
        password="VictimPassword456!",
        client_key="198.51.100.2",
    )
    assert logged_in.user.id == verified.id


def test_verification_code_locks_out_after_five_failed_attempts_across_ips() -> None:
    service, _, mailer, _, clock = _service()
    service.register(
        email="otp@example.com",
        password="VictimPassword456!",
        captcha_token="captcha-ok",
        privacy_version="2026-08-10",
        privacy_accepted=True,
        client_key="198.51.100.1",
    )
    real_code = mailer.verification[-1][1]

    wrong_codes = [
        f"{(int(real_code) + offset) % 1_000_000:06d}"
        for offset in range(1, 6)
    ]
    for index, wrong_code in enumerate(wrong_codes):
        with pytest.raises(VerificationCodeInvalidError):
            service.verify_email(
                email="otp@example.com",
                code=wrong_code,
                client_key=f"203.0.113.{index + 10}",
            )

    # Even the true code is now invalidated after 5 failed attempts.
    with pytest.raises(VerificationCodeInvalidError):
        service.verify_email(
            email="otp@example.com",
            code=real_code,
            client_key="203.0.113.99",
        )

    # A freshly issued verification code works cleanly.
    clock.current += timedelta(minutes=2)
    service.resend_verification(
        email="otp@example.com",
        client_key="203.0.113.99",
    )
    fresh_code = mailer.verification[-1][1]
    assert (
        service.verify_email(
            email="otp@example.com",
            code=fresh_code,
            client_key="203.0.113.99",
        ).status
        == "active"
    )


def test_per_email_rate_limits_and_cooldowns_block_distributed_abuse() -> None:
    service, _, mailer, _, clock = _service()
    _activate(service, mailer, email="target@example.com")

    # Distributed login spraying across distinct IPs hits per-email limit (20/hr).
    for index in range(20):
        with pytest.raises(AuthenticationFailedError):
            service.login(
                email="target@example.com",
                password="wrong-password",
                client_key=f"198.51.100.{index + 1}",
            )
    with pytest.raises(AuthRateLimitError):
        service.login(
            email="target@example.com",
            password="wrong-password",
            client_key="198.51.100.99",
        )

    # Forgot-password cooldown blocks rapid distributed email bombing.
    service.forgot_password(
        email="target@example.com",
        client_key="203.0.113.1",
    )
    with pytest.raises(AuthRateLimitError):
        service.forgot_password(
            email="target@example.com",
            client_key="203.0.113.2",
        )
    clock.current += timedelta(seconds=61)
    service.forgot_password(
        email="target@example.com",
        client_key="203.0.113.3",
    )


def test_login_password_and_reset_token_enforce_max_length() -> None:
    client, _ = _client()

    oversized_login = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={
            "email": "user@example.com",
            "password": "p" * 129,
        },
    )
    oversized_reset = client.post(
        "/api/auth/reset-password",
        headers={"Origin": ORIGIN},
        json={
            "token": "t" * 257,
            "new_password": "valid-password-123",
        },
    )

    assert oversized_login.status_code == 422
    assert oversized_login.json()["detail"]["code"] == "request_validation"
    assert oversized_reset.status_code == 422
    assert oversized_reset.json()["detail"]["code"] == "request_validation"


def test_settings_validate_trusted_proxy_cidrs() -> None:
    from pydantic import ValidationError

    valid = Settings(
        _env_file=None,
        trusted_proxy_cidrs="127.0.0.0/8, ::1/128, 172.16.0.0/12",
    )
    assert valid.trusted_proxy_cidrs == "127.0.0.0/8,::1/128,172.16.0.0/12"
    assert len(valid.trusted_proxy_networks) == 3

    with pytest.raises(ValidationError):
        Settings(_env_file=None, trusted_proxy_cidrs="not-a-cidr")


def test_change_password_enforces_rate_limits_and_max_length() -> None:
    service, _, mailer, _, _ = _service()
    user_id = _activate(service, mailer, email="changer@example.com")

    for index in range(10):
        with pytest.raises(AuthenticationFailedError):
            service.change_password(
                user_id=user_id,
                current_password="wrong-password",
                new_password="valid-new-password-1",
                client_key=f"198.51.100.{index + 1}",
            )
    with pytest.raises(AuthRateLimitError):
        service.change_password(
            user_id=user_id,
            current_password="password-12345",
            new_password="valid-new-password-1",
            client_key="198.51.100.99",
        )

    client, api_mailer = _client()
    _register_and_verify(client, api_mailer, email="bounds@example.com")
    assert (
        client.post(
            "/api/auth/login",
            headers={"Origin": ORIGIN},
            json={
                "email": "bounds@example.com",
                "password": "password-12345",
            },
        ).status_code
        == 200
    )
    csrf = client.get("/api/auth/csrf").json()["csrf_token"]
    oversized = client.post(
        "/api/auth/change-password",
        headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
        json={
            "current_password": "p" * 129,
            "new_password": "valid-password-123",
        },
    )
    assert oversized.status_code == 422
    assert oversized.json()["detail"]["code"] == "request_validation"
