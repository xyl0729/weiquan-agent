"""Real registration/login/CSRF/privacy; no auth dependency overrides.

No app.main import (its module-level app loads .env). Only external mail,
CAPTCHA and model adapters are offline test implementations.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4
import json

from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
import pytest

from app.agent.errors import ProviderError, SafeApplicationError
from app.agent.models import UsageInfo
from app.api.auth import router as auth_router
from app.api.errors import safe_error_detail, safe_error_status
from app.api.privacy import router as privacy_router
from app.api.regeneration import router as regeneration_router
from app.api.sessions import router as sessions_router
from app.auth.passwords import PasswordManager
from app.auth.service import AuthService
from app.auth.store import InMemoryAuthStore
from app.deps import initialize_trial_dependencies
from app.integrations.captcha import DisabledCaptchaVerifier
from app.integrations.directmail import InMemoryMailSender
from app.limits.circuit import DailySpendCircuit
from app.limits.rate_limit import DailyRateLimiter, hash_client_identifier
from app.limits.usage import ProviderUsageControls, UsagePricer, UsageTracker
from app.privacy.policy import PrivacyPolicy
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run

ORIGIN = "http://testserver"
POLICY = "2026-09-29"
MESSAGE = "网购商品有质量问题，商家拒绝退货，价款800元"
PRIVATE_MARKER = "PRIVATE-REGENERATION-SNAPSHOT-NOT-FOR-CLIENT"


class UsageProvider(FakeProvider):
    async def compose_grounded_answer(self, packet, *, timeout_seconds=None):
        result = await super().compose_grounded_answer(packet, timeout_seconds=timeout_seconds)
        return result.model_copy(update={"usage": UsageInfo(input_tokens=3, output_tokens=4, total_tokens=7)})


def register_login(client, mailer, email):
    registered = client.post("/api/auth/register", headers={"Origin": ORIGIN}, json={
        "email": email, "password": "review-password-12345", "privacy_version": POLICY,
        "privacy_accepted": True})
    assert registered.status_code == 202, registered.text
    recipient, code = mailer.verification_messages[-1]
    assert recipient == email
    verified = client.post("/api/auth/verify", headers={"Origin": ORIGIN}, json={"email": email, "code": code})
    assert verified.status_code == 200, verified.text
    return login(client, email)


def login(client, email):
    response = client.post("/api/auth/login", headers={"Origin": ORIGIN}, json={
        "email": email, "password": "review-password-12345"})
    assert response.status_code == 200, response.text
    csrf = client.get("/api/auth/csrf")
    assert csrf.status_code == 200
    return response.json()["user"]["id"], {"Origin": ORIGIN, "X-CSRF-Token": csrf.json()["csrf_token"]}


def accept_privacy(client, headers):
    result = client.post("/api/privacy/accept", headers=headers,
                         json={"context": "consultation", "policy_version": POLICY})
    assert result.status_code == 200, result.text


def raw_response(store, turn_id):
    with store._connect() as connection:
        row = connection.execute("SELECT response_json FROM turns WHERE id=?", (turn_id,)).fetchone()
    return json.loads(row["response_json"])


@pytest.fixture
def api(tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider(composition_error=ProviderError("provider_timeout")))
    settings = pipeline.settings.model_copy(update={"deployment_mode": "test", "public_base_url": ORIGIN,
        "cors_origins": ORIGIN, "cookie_secure": False, "privacy_policy_version": POLICY})
    pipeline.settings = settings
    app = FastAPI()
    app.state.settings = settings
    app.state.consultation_pipeline = pipeline
    app.state.session_store = store
    mailer = InMemoryMailSender()
    app.state.auth_service = AuthService(
        store=InMemoryAuthStore(),
        passwords=PasswordManager(PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)),
        mailer=mailer, captcha=DisabledCaptchaVerifier(),
        policy=PrivacyPolicy(version=POLICY, text="Review privacy policy"),
        public_base_url=ORIGIN, rate_limit_secret=b"review-only-not-a-real-secret-key")
    @app.exception_handler(SafeApplicationError)
    async def safe_error(request, exc):
        return JSONResponse(safe_error_detail(exc.code, exc.safe_message), status_code=safe_error_status(exc))
    for router in (auth_router, privacy_router, regeneration_router, sessions_router):
        app.include_router(router)
    client = TestClient(app)
    owner, headers = register_login(client, mailer, "owner@example.com")
    _, quota = initialize_trial_dependencies(app)
    reservation = quota.reserve_registered(user_id=owner, logical_call_id=str(uuid4()))
    quota.succeed(reservation.id)
    initial = run(pipeline.consult(message=MESSAGE, jurisdiction="CN", owner_id=owner))
    assert initial.degraded
    with store.transaction(immediate=True) as connection:
        raw = json.loads(connection.execute("SELECT response_json FROM turns WHERE id=?", (initial.turn_id,)).fetchone()[0])
        raw["_regeneration"]["review_marker"] = PRIVATE_MARKER
        connection.execute("UPDATE turns SET response_json=? WHERE id=?", (json.dumps(raw), initial.turn_id))
    provider = UsageProvider()
    pipeline.provider = provider
    assert app.dependency_overrides == {}
    context = SimpleNamespace(app=app, client=client, mailer=mailer, owner=owner, headers=headers,
        pipeline=pipeline, provider=provider, store=store, quota=quota, initial=initial,
        url=f"/api/sessions/{initial.session_id}/turns/{initial.turn_id}/regenerate",
        history_url=f"/api/sessions/{initial.session_id}")
    yield context
    client.close()


def guard_no_quota_writes(api, monkeypatch):
    before = deepcopy((api.quota.store._counts, api.quota.store._reservations, api.quota.store._logical))
    def unexpected(*args, **kwargs):
        pytest.fail("Regeneration must not reserve, consume, refund or recover quota")
    for method in ("reserve", "transition", "recover_stale"):
        monkeypatch.setattr(api.quota.store, method, unexpected)
    return before


def assert_quota_unchanged(api, before):
    assert (api.quota.store._counts, api.quota.store._reservations, api.quota.store._logical) == before


@pytest.mark.parametrize(("headers_kind", "code"), [
    ("no_origin", "same_origin_required"), ("foreign_origin", "same_origin_required"),
    ("null_origin", "same_origin_required"), ("no_csrf", "csrf_invalid"), ("forged_csrf", "csrf_invalid"),
])
def test_registered_identity_must_pass_real_origin_and_csrf(api, monkeypatch, headers_kind, code):
    accept_privacy(api.client, api.headers)
    before = raw_response(api.store, api.initial.turn_id)
    quota = guard_no_quota_writes(api, monkeypatch)
    headers = dict(api.headers)
    if headers_kind == "no_origin":
        headers.pop("Origin")
    elif headers_kind == "foreign_origin":
        headers["Origin"] = "https://attacker.example"
    elif headers_kind == "null_origin":
        headers["Origin"] = "null"
    elif headers_kind == "no_csrf":
        headers.pop("X-CSRF-Token")
    else:
        headers["X-CSRF-Token"] = "forged-token"
    result = api.client.post(api.url, headers=headers)
    assert result.status_code == 403 and result.json()["detail"]["code"] == code
    assert raw_response(api.store, api.initial.turn_id) == before
    assert api.provider.composition_calls == 0
    assert_quota_unchanged(api, quota)


@pytest.mark.parametrize("cookie_kind", ["missing", "trial", "forged_registered"])
def test_nonregistered_identity_is_not_authorized(api, monkeypatch, cookie_kind):
    quota = guard_no_quota_writes(api, monkeypatch)
    api.client.cookies.clear()
    if cookie_kind == "trial":
        api.client.cookies.set("trial_identity", "trial-is-not-registered")
    elif cookie_kind == "forged_registered":
        api.client.cookies.set(api.app.state.settings.cookie_name, "forged-auth-cookie")
    result = api.client.post(api.url, headers=api.headers)
    assert result.status_code == 401
    assert result.json()["detail"]["code"] == "registration_required"
    assert api.provider.composition_calls == 0
    assert_quota_unchanged(api, quota)


def test_consultation_privacy_is_required_after_registration_acceptance(api, monkeypatch):
    quota = guard_no_quota_writes(api, monkeypatch)
    original = raw_response(api.store, api.initial.turn_id)
    assert api.client.get("/api/auth/me").json()["privacy_acceptance_required"] is True
    response = api.client.post(api.url, headers=api.headers)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "privacy_acceptance_required"
    assert raw_response(api.store, api.initial.turn_id) == original
    assert api.provider.composition_calls == 0
    accept_privacy(api.client, api.headers)
    response = api.client.post(api.url, headers=api.headers)
    assert response.status_code == 200, response.text
    assert api.provider.composition_calls == 1
    assert_quota_unchanged(api, quota)


def test_csrf_is_bound_to_the_actual_login_session(api, monkeypatch):
    accept_privacy(api.client, api.headers)
    quota = guard_no_quota_writes(api, monkeypatch)
    with TestClient(api.app) as second:
        owner, second_headers = login(second, "owner@example.com")
        assert owner == api.owner and second_headers["X-CSRF-Token"] != api.headers["X-CSRF-Token"]
        rejected = second.post(api.url, headers=api.headers)
        assert rejected.status_code == 403 and rejected.json()["detail"]["code"] == "csrf_invalid"
        assert api.provider.composition_calls == 0
        accepted = second.post(api.url, headers=second_headers)
        assert accepted.status_code == 200, accepted.text
    assert_quota_unchanged(api, quota)


def test_other_owner_cannot_read_delete_or_regenerate_existing_turn(api, monkeypatch):
    accept_privacy(api.client, api.headers)
    original = raw_response(api.store, api.initial.turn_id)
    with TestClient(api.app) as intruder:
        other, headers = register_login(intruder, api.mailer, "other@example.com")
        assert other != api.owner
        accept_privacy(intruder, headers)
        quota = guard_no_quota_writes(api, monkeypatch)
        known = intruder.post(api.url, headers=headers)
        missing = intruder.post(f"/api/sessions/{uuid4()}/turns/{uuid4()}/regenerate", headers=headers)
        assert known.status_code == missing.status_code == 422
        assert known.json()["detail"]["code"] == "session_not_found"
        assert known.json() == missing.json()
        assert intruder.get(api.history_url).status_code == 422
        assert intruder.delete(api.history_url, headers=headers).status_code == 204
        assert intruder.delete(f"/api/sessions/{uuid4()}", headers=headers).status_code == 204
        assert intruder.get("/api/sessions").json()["sessions"] == []
        assert PRIVATE_MARKER not in known.text
    assert raw_response(api.store, api.initial.turn_id) == original
    assert api.provider.composition_calls == 0
    assert_quota_unchanged(api, quota)


def test_api_and_history_hide_snapshot_and_usage_is_accounted_without_new_quota(api, monkeypatch):
    accept_privacy(api.client, api.headers)
    before = api.store.list_turns(api.initial.session_id, owner_id=api.owner)[0]
    original_history = api.client.get(api.history_url)
    assert original_history.status_code == 200, original_history.text
    # Exhaust real daily quota: regeneration costs provider tokens, not a new consultation.
    while api.quota.registered_status(api.owner).remaining_daily:
        reservation = api.quota.reserve_registered(user_id=api.owner, logical_call_id=str(uuid4()))
        api.quota.succeed(reservation.id)
    quota_before = api.quota.registered_status(api.owner).model_dump(mode="json")
    quota = guard_no_quota_writes(api, monkeypatch)
    controls = ProviderUsageControls(enabled=True, provider=api.provider.name,
        rate_limiter=DailyRateLimiter(api.store, limit=100),
        circuit=DailySpendCircuit(api.store, provider=api.provider.name, limit_usd=1),
        pricer=UsagePricer(input_per_million=1, output_per_million=2), tracker=UsageTracker(api.store))
    api.pipeline.usage_controls_by_provider[api.provider.name] = controls
    result = api.client.post(api.url, headers=api.headers)
    assert result.status_code == 200, result.text
    body = result.json()
    history = api.client.get(api.history_url)
    assert history.status_code == 200, history.text
    assert body["turn_id"] == api.initial.turn_id and body["degraded"] is False
    assert body["quota"] == quota_before and body["quota"]["remaining_daily"] == 0
    assert len(history.json()["turns"]) == 1
    public_history = history.json()["turns"][0]["response"]
    for field in ("usage", "reply", "plan", "guidance", "degraded"):
        assert public_history.get(field) == body.get(field)
    claim_id = raw_response(api.store, api.initial.turn_id)["_regeneration"]["attempts"][-1]["claim_id"]
    for response in (original_history, result, history, api.client.get("/api/sessions")):
        assert "_regeneration" not in response.text
        assert PRIVATE_MARKER not in response.text
        assert claim_id not in response.text
    after = api.store.list_turns(api.initial.session_id, owner_id=api.owner)[0]
    assert after.usage.total_tokens == before.usage.total_tokens + 7
    assert after.usage.estimated_cost_usd == pytest.approx((before.usage.estimated_cost_usd or 0) + 11 / 1_000_000)
    ledger = api.store.get_usage(day=datetime.now(UTC).date(), client_hash=hash_client_identifier("0.0.0.0"), provider=api.provider.name)
    assert ledger.request_count == 1 and ledger.total_tokens == 7
    assert ledger.estimated_cost_usd == pytest.approx(11 / 1_000_000)
    repeat = api.client.post(api.url, headers=api.headers)
    assert repeat.status_code == 409
    assert api.provider.composition_calls == 1
    assert api.store.get_usage(day=ledger.day, client_hash=ledger.client_hash, provider=ledger.provider) == ledger
    assert_quota_unchanged(api, quota)
