from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.limits.quota import QuotaExceededError
from app.limits.reservations import (
    InMemoryQuotaStore,
    QuotaService,
)


NOW = datetime(2026, 8, 10, 15, 59, tzinfo=UTC)
TRIAL_ID = "11111111-1111-4111-8111-111111111111"
USER_ID = "22222222-2222-4222-8222-222222222222"


def test_token_quota_settles_actual_usage_and_recovers_stale_reservation():
    service = _service()
    first = service.reserve_tokens(user_id=USER_ID, tokens=30000)
    assert service.registered_status(USER_ID).remaining_tokens == 70000
    service.settle_tokens(first.id, 12000)
    service.settle_tokens(first.id, 12000)
    pending = service.reserve_tokens(user_id=USER_ID, tokens=20000)
    assert service.recover_stale(now=NOW + timedelta(minutes=2)) == 0
    active = service.registered_status(USER_ID)
    assert (active.used_tokens, active.reserved_tokens, active.remaining_tokens) == (12000, 20000, 68000)
    assert service.store.get_reservation(pending.id).status == 'reserved'
    with pytest.raises(QuotaExceededError):
        service.reserve_tokens(user_id=USER_ID, tokens=68001)
    assert service.recover_stale(now=NOW + timedelta(minutes=10)) == 1
    recovered = service.registered_status(USER_ID)
    assert (recovered.used_tokens, recovered.reserved_tokens, recovered.remaining_tokens) == (12000, 0, 88000)
    assert service.store.get_reservation(pending.id).status == 'refunded'
    assert service.registered_status('another-user').remaining_tokens == 100000


def test_settle_tokens_rejects_negative_or_boolean_amounts():
    service = _service()
    reservation = service.reserve_tokens(user_id=USER_ID, tokens=5000)
    for invalid in (-1, -500, True, False):
        with pytest.raises(ValueError):
            service.settle_tokens(reservation.id, invalid)  # type: ignore[arg-type]
    assert service.store.get_reservation(reservation.id).status == 'reserved'


def test_token_quota_preserves_actual_overrun_and_resets_at_beijing_midnight():
    store = InMemoryQuotaStore()
    service = _service(store=store)
    call = service.reserve_tokens(user_id=USER_ID, tokens=80000)
    service.settle_tokens(call.id, 100100)
    status = service.registered_status(USER_ID)
    assert status.used_tokens == 100100 and status.remaining_tokens == 0
    assert status.day_resets_at == datetime(2026, 8, 10, 16, tzinfo=UTC)
    assert _service(store=store, now=NOW + timedelta(minutes=2)).registered_status(USER_ID).remaining_tokens == 100000


def _service(
    *,
    now: datetime = NOW,
    store: InMemoryQuotaStore | None = None,
) -> QuotaService:
    return QuotaService(
        store or InMemoryQuotaStore(),
        registered_daily_token_limit=100000,
        now=lambda: now,
    )


def test_trial_five_calls_then_sixth_is_rejected() -> None:
    service = _service()

    for _ in range(5):
        reservation = service.reserve_trial(
            identity_id=TRIAL_ID,
            logical_call_id=str(uuid4()),
        )
        assert service.succeed(reservation.id).status == "succeeded"

    status = service.trial_status(TRIAL_ID)
    assert status.remaining_total == 0
    with pytest.raises(QuotaExceededError) as caught:
        service.reserve_trial(
            identity_id=TRIAL_ID,
            logical_call_id=str(uuid4()),
        )
    assert caught.value.code == "trial_quota_exceeded"


def test_global_trial_day_rejects_the_51st_reservation() -> None:
    service = _service()

    for index in range(50):
        identity_id = f"00000000-0000-4000-8000-{index:012d}"
        service.succeed(
            service.reserve_trial(
                identity_id=identity_id,
                logical_call_id=str(uuid4()),
            ).id
        )

    fresh_identity = "99999999-9999-4999-8999-999999999999"
    with pytest.raises(QuotaExceededError) as caught:
        service.reserve_trial(
            identity_id=fresh_identity,
            logical_call_id=str(uuid4()),
        )
    assert caught.value.code == "trial_daily_capacity_exceeded"
    assert service.trial_status(fresh_identity).remaining_total == 5


def test_token_quota_allows_more_than_ten_small_calls():
    service = _service()
    for _ in range(20):
        call = service.reserve_tokens(user_id=USER_ID, tokens=1000)
        service.settle_tokens(call.id, 100)
    assert service.registered_status(USER_ID).used_tokens == 2000


def test_reserve_success_and_refund_are_idempotent() -> None:
    service = _service()
    logical_call_id = str(uuid4())

    first = service.reserve_trial(
        identity_id=TRIAL_ID,
        logical_call_id=logical_call_id,
    )
    duplicate = service.reserve_trial(
        identity_id=TRIAL_ID,
        logical_call_id=logical_call_id,
    )
    assert duplicate.id == first.id
    assert service.trial_status(TRIAL_ID).remaining_total == 4

    refunded = service.refund(first.id)
    refunded_again = service.refund(first.id)
    assert refunded.status == refunded_again.status == "refunded"
    assert service.trial_status(TRIAL_ID).remaining_total == 5

    succeeded_after_refund = service.succeed(first.id)
    assert succeeded_after_refund.status == "refunded"
    assert service.trial_status(TRIAL_ID).remaining_total == 5


def test_stale_reservations_are_refunded_but_successes_are_not() -> None:
    store = InMemoryQuotaStore()
    service = _service(store=store)
    stale = service.reserve_trial(
        identity_id=TRIAL_ID,
        logical_call_id=str(uuid4()),
    )
    succeeded = service.reserve_trial(
        identity_id=TRIAL_ID,
        logical_call_id=str(uuid4()),
    )
    service.succeed(succeeded.id)

    recovered = service.recover_stale(
        now=NOW + timedelta(minutes=5, seconds=1)
    )

    assert recovered == 1
    assert store.get_reservation(stale.id).status == "refunded"
    assert store.get_reservation(succeeded.id).status == "succeeded"
    assert service.trial_status(TRIAL_ID).remaining_total == 4


def test_concurrent_trial_reservations_do_not_exceed_limit() -> None:
    service = _service()

    def reserve(index: int) -> str:
        try:
            return service.reserve_trial(
                identity_id=TRIAL_ID,
                logical_call_id=f"10000000-0000-4000-8000-{index:012d}",
            ).status
        except QuotaExceededError:
            return "rejected"

    with ThreadPoolExecutor(max_workers=12) as executor:
        statuses = list(executor.map(reserve, range(20)))

    assert statuses.count("reserved") == 5
    assert statuses.count("rejected") == 15
    assert service.trial_status(TRIAL_ID).remaining_total == 0

def test_platform_budget_is_shared_with_trial_and_resets_at_beijing_midnight():
    from datetime import UTC, datetime, timedelta
    from app.limits.quota import QuotaExceededError
    from app.limits.reservations import InMemoryQuotaStore, QuotaService

    now = datetime(2026, 11, 23, 15, 59, tzinfo=UTC)
    quota = QuotaService(InMemoryQuotaStore(), platform_daily_token_limit=100, now=lambda: now)
    first = quota.reserve_tokens(user_id="user-a", tokens=70)
    with pytest.raises(QuotaExceededError, match="平台"):
        quota.reserve_tokens(user_id=None, tokens=40)
    quota.settle_tokens(first.id, 50)
    quota.reserve_tokens(user_id=None, tokens=50)
    assert quota.platform_remaining_tokens() == 0
    assert quota.registered_status("user-a").used_tokens == 50
    now += timedelta(minutes=1)
    assert quota.platform_remaining_tokens() == 100
