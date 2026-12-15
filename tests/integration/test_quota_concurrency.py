from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest


pytestmark = pytest.mark.integration
NOW = datetime(2026, 8, 10, 8, 0, tzinfo=UTC)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
TRIAL_ID = "77777777-7777-4777-8777-777777777777"


def test_postgres_token_quota_is_durable_and_serializes_reservations():
    database_url = os.getenv('TEST_POSTGRES_URL')
    if not database_url:
        pytest.skip('TEST_POSTGRES_URL is not configured')
    from uuid import uuid4
    from sqlalchemy import create_engine
    from alembic import command
    from alembic.config import Config
    from app.limits.reservations import QuotaService, PostgresQuotaStore
    from app.limits.quota import QuotaExceededError
    config = Config(str(PROJECT_ROOT / 'alembic.ini'))
    config.set_main_option('sqlalchemy.url', database_url.replace('%', '%%'))
    command.upgrade(config, 'head')
    engine = create_engine(database_url)
    user = str(uuid4())
    service = QuotaService(PostgresQuotaStore(engine), registered_daily_token_limit=100000, now=lambda: NOW)
    def reserve(_):
        try:
            return service.reserve_tokens(user_id=user, tokens=30000)
        except QuotaExceededError:
            return None
    try:
        with ThreadPoolExecutor(max_workers=5) as executor:
            calls = [call for call in executor.map(reserve, range(5)) if call is not None]
        assert len(calls) == 3
        service.settle_tokens(calls[0].id, 12345)
        service.settle_tokens(calls[0].id, 12345)
        fresh = QuotaService(PostgresQuotaStore(engine), registered_daily_token_limit=100000, now=lambda: NOW)
        status = fresh.registered_status(user)
        assert (status.used_tokens, status.reserved_tokens, status.remaining_tokens) == (12345, 60000, 27655)
        service.settle_tokens(calls[1].id, 110000)
        assert fresh.registered_status(user).used_tokens == 122345
        assert fresh.registered_status(user).remaining_tokens == 0
        assert fresh.registered_status(str(uuid4())).remaining_tokens == 100000
    finally:
        engine.dispose()


def test_postgres_quota_serializes_concurrent_trial_reservations() -> None:
    database_url = os.getenv("TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("TEST_POSTGRES_URL is not configured")

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, delete

    from app.db.tables import (
        quota_buckets,
        quota_reservation_buckets,
        quota_reservations,
    )
    from app.limits.quota import QuotaExceededError
    from app.limits.reservations import PostgresQuotaStore, QuotaService

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option(
        "sqlalchemy.url",
        database_url.replace("%", "%%"),
    )
    command.upgrade(config, "head")
    engine = create_engine(
        database_url,
        pool_size=20,
        max_overflow=20,
        pool_pre_ping=True,
    )
    service = QuotaService(
        PostgresQuotaStore(engine),
        now=lambda: NOW,
    )

    try:
        with engine.begin() as connection:
            connection.execute(delete(quota_reservation_buckets))
            connection.execute(delete(quota_reservations))
            connection.execute(delete(quota_buckets))

        def reserve(index: int) -> str:
            try:
                service.reserve_trial(
                    identity_id=TRIAL_ID,
                    logical_call_id=(
                        f"80000000-0000-4000-8000-{index:012d}"
                    ),
                )
                return "reserved"
            except QuotaExceededError:
                return "rejected"

        with ThreadPoolExecutor(max_workers=20) as executor:
            statuses = list(executor.map(reserve, range(40)))

        assert statuses.count("reserved") == 5
        assert statuses.count("rejected") == 35
        assert service.trial_status(TRIAL_ID).remaining_total == 0
    finally:
        with engine.begin() as connection:
            connection.execute(delete(quota_reservation_buckets))
            connection.execute(delete(quota_reservations))
            connection.execute(delete(quota_buckets))
        engine.dispose()

def test_postgres_platform_budget_is_shared_by_accounts_and_trial():
    database_url = os.getenv("TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("TEST_POSTGRES_URL is not configured")
    from datetime import timedelta
    from uuid import uuid4

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine
    from app.limits.quota import QuotaExceededError
    from app.limits.reservations import PostgresQuotaStore, QuotaService

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    engine = create_engine(database_url)
    service = QuotaService(PostgresQuotaStore(engine), platform_daily_token_limit=100, now=lambda: NOW + timedelta(days=1))
    def reserve(owner):
        try:
            return service.reserve_tokens(tokens=40, user_id=owner)
        except QuotaExceededError as exc:
            assert exc.code == "platform_token_quota_exceeded"
            return None

    try:
        with ThreadPoolExecutor(max_workers=5) as executor:
            attempts = list(executor.map(reserve, [None, str(uuid4()), str(uuid4()), None, str(uuid4())]))
        accepted = [item for item in attempts if item is not None]
        assert len(accepted) == 2 and service.platform_remaining_tokens() == 20
        service.settle_tokens(accepted[0].id, 10)
        service.settle_tokens(accepted[0].id, 10)
        assert service.platform_remaining_tokens() == 50
    finally:
        engine.dispose()


def test_postgres_personal_credit_is_atomic_and_capped():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine
    from app.limits.reservations import QuotaService, PostgresQuotaStore
    from tests.test_account_billing import check_credit_concurrency

    url = os.getenv('TEST_POSTGRES_URL')
    if not url:
        pytest.skip('TEST_POSTGRES_URL is not configured')
    config = Config(str(PROJECT_ROOT / 'alembic.ini'))
    config.set_main_option('sqlalchemy.url', url.replace('%', '%%'))
    command.upgrade(config, 'head')
    engine = create_engine(url)
    try:
        quota = QuotaService(PostgresQuotaStore(engine), platform_daily_token_limit=1000000,
                             now=lambda: datetime(2040, 1, 14, tzinfo=UTC))
        check_credit_concurrency(quota)
    finally:
        engine.dispose()
