import logging
import os
from pathlib import Path

import pytest


pytestmark = pytest.mark.integration
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_upgrade_head_is_repeatable_on_postgres() -> None:
    database_url = os.getenv("TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("TEST_POSTGRES_URL is not configured")

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option(
        "sqlalchemy.url",
        database_url.replace("%", "%%"),
    )

    command.upgrade(config, "head")
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            first = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        command.upgrade(config, "head")
        with engine.connect() as connection:
            second = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
    finally:
        engine.dispose()

    assert first == "20261025_0011"
    assert second == first


def test_migrated_schema_matches_metadata_on_postgres() -> None:
    database_url = os.getenv("TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("TEST_POSTGRES_URL is not configured")

    from alembic import command
    from alembic.config import Config

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option(
        "sqlalchemy.url",
        database_url.replace("%", "%%"),
    )
    logger = logging.getLogger("weiquan.migration-probe")
    logger.disabled = False

    command.upgrade(config, "head")
    command.check(config)

    assert logger.disabled is False


def test_audit_sequence_upgrade_preserves_existing_records():
    """Upgrade a separate synthetic schema from the previously deployed revision."""
    database_url = os.getenv('TEST_POSTGRES_URL')
    if not database_url:
        pytest.skip('TEST_POSTGRES_URL is not configured')
    from datetime import datetime, UTC, timedelta
    from uuid import uuid4
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, insert, text
    from sqlalchemy.engine import make_url
    from app.db.postgres import PostgresApplicationStore
    from app.db.tables import users, content_audit_records

    schema = 'audit_upgrade_' + uuid4().hex
    admin = create_engine(database_url)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    url = make_url(database_url).update_query_dict({'options': f'-csearch_path={schema}'})
    engine = create_engine(url)
    config = Config(str(PROJECT_ROOT / 'alembic.ini'))
    config.set_main_option('sqlalchemy.url', url.render_as_string(hide_password=False).replace('%', '%%'))
    def upgrade(revision):
        with engine.begin() as connection:
            config.attributes['connection'] = connection
            try:
                command.upgrade(config, revision)
            finally:
                config.attributes.pop('connection', None)

    try:
        upgrade('20260810_0006')
        now = datetime.now(UTC)
        owner, record_id, audit_id = (str(uuid4()) for _ in range(3))
        with engine.begin() as connection:
            connection.execute(insert(users).values(id=owner, created_at=now))
        store = PostgresApplicationStore(engine)
        # Seed using the legacy schema, not the current store's newer columns.
        from types import SimpleNamespace
        session = SimpleNamespace(id=str(uuid4()))
        with engine.begin() as connection:
            connection.execute(text("""INSERT INTO consultation_sessions
                (id, owner_id, facts, followup_round, status, created_at, updated_at, expires_at)
                VALUES (:id, :owner, '{}'::jsonb, 0, 'collecting', :now, :now, :expiry)"""),
                {"id":session.id,"owner":owner,"now":now,"expiry":now+timedelta(days=30)})
        with engine.begin() as connection:
            connection.execute(insert(content_audit_records).values(
                id=record_id, owner_id=owner, session_id=session.id, audit_id=audit_id,
                stage='existing', status='ok', created_at=now, citations=[]))
        upgrade('head')
        records = store.list_audit_records(audit_id=audit_id, owner_id=owner)
        assert len(records) == 1 and records[0].id == record_id
        store.add_audit_record(session.id, owner_id=owner, audit_id=audit_id, stage='new', status='ok', now=now)
        assert [row.stage for row in store.list_audit_records(audit_id=audit_id, owner_id=owner)] == ['existing', 'new']
        upgrade('head')
        assert len(store.list_audit_records(audit_id=audit_id, owner_id=owner)) == 2
    finally:
        engine.dispose()
        # Only the uniquely created synthetic schema is removed, never public/user schemas.
        assert schema.startswith('audit_upgrade_') and len(schema) == 46
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()
