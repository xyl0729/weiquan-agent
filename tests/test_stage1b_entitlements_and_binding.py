"""Case-bound AI requests, entitlement transitions, and reconciliation."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import os
import sqlite3
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.agent.errors import SessionNotFoundError, StorageUnavailableError
from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID as OWNER
from app.db.engine import MigrationVersionError, SUPPORTED_DATABASE_REVISIONS, probe_database
from app.health.drain import begin_drain, reset_drain
from app.main import create_app
from app.providers.fake import FakeProvider
from tests.test_ai_material_analysis import AnalysisProvider, TEXT
from tests.test_auth_api import ORIGIN, _client as auth_client, _register_and_verify
from tests.test_document_generation_api import DraftProvider
from tests.test_history import _bind_attachments
from tests.test_material_crosscheck import CrossCheckProvider
from tests.test_material_crosscheck_api import BODY
from tests.test_pipeline import create_confirmed_attachment, make_pipeline
from tests.test_practical_skills_api import PracticalProvider, body as skill_body


class ToolProvider(AnalysisProvider, CrossCheckProvider, DraftProvider, PracticalProvider):
    def __init__(self):
        self.calls = []


TOOLS = [
    ('materials/analyze', {'text': TEXT}),
    ('contracts/analyze', {'text': TEXT}),
    ('materials/crosscheck', BODY),
    ('documents/generate', {'kind': 'complaint_letter', 'facts': '已付款，尚未交付。'}),
    ('skills/analyze', skill_body()),
]


@pytest.mark.parametrize('route,payload', TOOLS)
def test_case_binding_and_unbound_compatibility(tmp_path, route, payload):
    provider = ToolProvider()
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    case = store.create_session().id
    foreign = store.create_session(owner_id=str(uuid4())).id
    url = f'/api/tools/{route}'
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        plain = client.post(url, json=payload)
        assert plain.status_code == 200, plain.text
        assert plain.json().get('session_id') is None
        for sid in (foreign, str(uuid4())):
            response = client.post(url, json=payload | {'session_id': sid})
            assert response.status_code == 404
            assert response.json()['detail']['code'] == 'session_not_found'
        bound = client.post(url, json=payload | {'session_id': case.upper()})
        repeated = client.post(url, json=payload | {'session_id': case})
        assert bound.status_code == repeated.status_code == 200, bound.text
        assert bound.json()['session_id'] == case
        fingerprint = bound.json()['material_snapshot_fingerprint']
        assert len(fingerprint) == 16 and int(fingerprint, 16) >= 0
        assert repeated.json()['material_snapshot_fingerprint'] == fingerprint


@pytest.mark.parametrize('route,payload', TOOLS)
def test_every_tool_rejects_cross_case_attachment(tmp_path, route, payload):
    provider = ToolProvider()
    pipeline, store = make_pipeline(tmp_path)
    other = asyncio.run(pipeline.consult(message='房东不退押金'))
    pipeline.provider = provider
    case = store.create_session().id
    texts = [s['text'] for s in payload.get('sources', [])] or [TEXT]
    attachments = [create_confirmed_attachment(pipeline, text=t) for t in texts]
    foreign = pipeline.attachments.create_processing(owner_id=str(uuid4()), original_name='private.pdf',
        media_type='application/pdf', size_bytes=5, sha256='c' * 64).id
    request = {key: value for key, value in payload.items() if key not in {'text', 'sources'}}
    request |= {'session_id': case, 'attachment_ids': attachments}
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        url = f'/api/tools/{route}'
        confirmed = client.post(url, json=request)
        assert confirmed.status_code == 200, confirmed.text
        if route == 'materials/crosscheck':
            reordered = client.post(url, json=request | {'attachment_ids': attachments[::-1]})
            assert reordered.status_code == 200, reordered.text
            assert reordered.json()['material_snapshot_fingerprint'] == confirmed.json()['material_snapshot_fingerprint']
        _bind_attachments(pipeline.attachments, session_id=other.session_id,
            turn_id=other.turn_id, attachment_ids=attachments[:1])
        response = client.post(url, json=request)
        assert response.status_code == 422
        assert response.json()['detail']['code'] == 'cross_case_attachment_forbidden'
        owned = client.post(url, json=request | {'session_id': other.session_id})
        assert owned.status_code == 200, owned.text
        response = client.post(url, json=request | {'attachment_ids': [foreign, *attachments[1:]]})
        assert response.status_code == 404
        pipeline.provider = FakeProvider()
        response = client.post(url, json=request)
        assert response.status_code == 422
        assert response.json()['detail']['code'] == 'cross_case_attachment_forbidden'


def _order(service, sid, key='order'):
    return service.create_order(owner_id=OWNER, session_id=sid, idempotency_key=key, amount_fen=1990,
        material_snapshot_fingerprint='0123456789abcdef')


def _capture(service, order, trade='capture-trade', channel='fixture'):
    return service.capture_payment_and_grant(order_id=order['order_id'], owner_id=OWNER,
        amount_fen=order['amount_fen'], provider_channel=channel, provider_trade_no=trade)


def _assert_checkout_order_survives_newer_refund(service, store):
    sid = store.create_session(owner_id=OWNER).id
    pending = _order(service, sid, str(uuid4()))
    service.mark_order_reconciliation(pending['order_id'], review=True)
    newer = _order(service, sid, str(uuid4()))
    _capture(service, newer, trade=str(uuid4()))
    service.record_refund_and_revoke(order_id=newer['order_id'], owner_id=OWNER, idempotency_key=str(uuid4()))
    status = service.get_case_entitlement_status(sid, OWNER)
    assert not status['has_pro_pass']
    assert status['order']['order_id'] == newer['order_id']
    assert status['order']['status'] == 'refunded'
    assert status['checkout_order_id'] == pending['order_id']
    service.close_order_for_payment(pending['order_id'], review=True)
    assert service.get_case_entitlement_status(sid, OWNER)['checkout_order_id'] is None


def test_checkout_status_restores_older_review_order_after_a_newer_refund(tmp_path):
    from app.billing.service import CaseEntitlementService

    _, store = make_pipeline(tmp_path)
    _assert_checkout_order_survives_newer_refund(CaseEntitlementService(store), store)


def test_capture_replay_refund_and_reconciliation(tmp_path):
    from app.billing.service import BillingConflictError, CaseEntitlementService

    _, store = make_pipeline(tmp_path)
    current = datetime.now(UTC)
    service = CaseEntitlementService(store, now=lambda: current)
    sid, other_sid = store.create_session().id, store.create_session().id
    with pytest.raises(SessionNotFoundError):
        _order(service, store.create_session(owner_id=str(uuid4())).id)
    order = _order(service, sid)
    assert _order(service, sid) == order
    with pytest.raises(BillingConflictError):
        _order(service, other_sid)
    with pytest.raises(BillingConflictError):
        service.capture_payment_and_grant(order_id=order['order_id'], owner_id=OWNER, amount_fen=1,
            provider_channel='fixture', provider_trade_no='undercapture')
    assert _order(service, sid)['status'] == 'pending'
    with ThreadPoolExecutor(max_workers=2) as executor:
        grants = list(executor.map(lambda _: _capture(service, order), range(2)))
    assert grants[0] == grants[1] == _capture(service, order)
    assert service.has_active_entitlement(sid, OWNER)
    assert not service.has_active_entitlement(sid, str(uuid4()))
    other = _order(service, other_sid, 'other-order')
    with pytest.raises(BillingConflictError):
        _capture(service, other, channel='different-channel')
    assert not service.has_active_entitlement(other_sid, OWNER)
    payment_day = current.date()
    current += timedelta(days=1)
    refund = dict(order_id=order['order_id'], owner_id=OWNER, idempotency_key='refund')
    revoked = service.record_refund_and_revoke(**refund)
    assert service.record_refund_and_revoke(**refund) == revoked
    assert _capture(service, order) == revoked
    with pytest.raises(BillingConflictError):
        service.record_refund_and_revoke(**(refund | {'idempotency_key': 'another-refund'}))
    assert not service.has_active_entitlement(sid, OWNER)
    with store.transaction() as conn:
        rows = conn.execute('SELECT entry_type, amount_fen FROM case_billing_ledger ORDER BY recorded_day').fetchall()
    assert [tuple(row) for row in rows] == [('payment_captured', 1990), ('refund_issued', -1990)]
    for statement in ('UPDATE case_billing_ledger SET amount_fen = 1', 'DELETE FROM case_billing_ledger',
                      'INSERT OR REPLACE INTO case_billing_ledger SELECT * FROM case_billing_ledger'):
        with pytest.raises(sqlite3.IntegrityError, match='case billing ledger'), store.transaction(immediate=True) as conn:
            conn.execute(statement)
    expected = [(payment_day, 1990, 0, 1, 0), (current.date(), 0, 1990, 0, 1)]
    for day, received, returned, active, revoked_count in expected:
        report = service.daily_reconciliation(day)
        assert (report['received_fen'], report['refunded_fen'], report['net_fen']) == (received, returned, received - returned)
        assert (report['order_count'], report['active_entitlement_count'], report['revoked_entitlement_count']) == (1, active, revoked_count)
        assert report['discrepancy_fen'] == 0
    with store.transaction(immediate=True) as conn:
        conn.execute('UPDATE case_entitlement_orders SET amount_fen = 2000 WHERE order_id = ?', (order['order_id'],))
    assert service.daily_reconciliation(payment_day)['discrepancy_fen'] == 10
    assert service.daily_reconciliation(current.date())['discrepancy_fen'] == 10


def test_feature_gate_updates_immediately_and_read_status_preserves_drain(tmp_path):
    from app.billing.service import CaseEntitlementService

    pipeline, store = make_pipeline(tmp_path)
    sid = asyncio.run(pipeline.consult(message='房东不退押金')).session_id
    foreign = store.create_session(owner_id=str(uuid4())).id
    provider = ToolProvider()
    pipeline.provider = provider
    settings = pipeline.settings.model_copy(update={'require_case_entitlement_for_ai_tools': True})
    app = create_app(settings, pipeline=pipeline)
    service = CaseEntitlementService(store)
    pack = f'/api/sessions/{sid}/battle-pack'
    status = f'/api/sessions/{sid}/entitlement'
    with TestClient(app) as client:
        def assert_locked(response):
            assert response.status_code == 402, response.text
            assert response.json()['detail']['code'] == 'case_entitlement_required'

        for route, payload in TOOLS:
            url = f'/api/tools/{route}'
            assert_locked(client.post(url, json=payload))
            assert_locked(client.post(url, json=payload | {'session_id': sid}))
        assert_locked(client.post(pack))
        assert_locked(client.get(pack))
        assert not provider.calls
        assert client.post(f'/api/sessions/{foreign}/battle-pack').status_code == 404
        assert client.get(f'/api/sessions/{foreign}/entitlement').status_code == 404
        assert client.get(status).json()['enforcement_enabled'] is True
        assert client.get(status).json()['has_pro_pass'] is False
        order = _order(service, sid)
        _capture(service, order)
        data = client.get(status).json()
        assert data['has_pro_pass'] is True
        assert data['entitlement']['material_snapshot_fingerprint'] == '0123456789abcdef'
        assert data['order']['status'] == 'paid'
        assert 'capture-trade' not in str(data) and 'idempotency_key' not in str(data)
        for route, payload in TOOLS:
            response = client.post(f'/api/tools/{route}', json=payload | {'session_id': sid})
            assert response.status_code == 200, response.text
        assert client.post(f'/api/skills/analyze', json=skill_body() | {'session_id': sid}).status_code == 200
        assert client.post(pack).status_code == 200
        service.record_refund_and_revoke(order_id=order['order_id'], owner_id=OWNER, idempotency_key='refund')
        for route, payload in TOOLS:
            assert_locked(client.post(f'/api/tools/{route}', json=payload | {'session_id': sid}))
        assert_locked(client.post(pack))
        begin_drain(app)
        try:
            data = client.get(status).json()
            assert data['has_pro_pass'] is False
            assert data['entitlement']['status'] == 'revoked'
        finally:
            reset_drain(app)


def test_byok_and_rule_tools_are_exempt_but_byok_case_isolation_remains(tmp_path, monkeypatch):
    from app.api import material_analysis

    pipeline, store = make_pipeline(tmp_path, provider=ToolProvider())
    settings = pipeline.settings.model_copy(update={'require_case_entitlement_for_ai_tools': True})
    provider = ToolProvider()
    monkeypatch.setattr(material_analysis, 'resolve_custom_provider', lambda profile, *_: provider if profile else None)
    payload = {'text': TEXT, 'custom_provider': {'base_url': 'https://example.com', 'model': 'fixture',
        'data_processing_accepted': True, 'api_key': 'fixture-key'}}
    with TestClient(create_app(settings, pipeline=pipeline)) as client:
        assert client.post('/api/tools/materials/review', json={'text': TEXT}).status_code == 200
        assert client.post('/api/tools/materials/analyze', json=payload).status_code == 200
        sid = store.create_session().id
        assert client.post('/api/tools/materials/analyze', json=payload | {'session_id': sid}).status_code == 200
        foreign = store.create_session(owner_id=str(uuid4())).id
        assert client.post('/api/tools/materials/analyze', json=payload | {'session_id': foreign}).status_code == 404


def test_entitlement_status_requires_registered_read_principal(tmp_path):
    client, mailer = auth_client()
    _, store = make_pipeline(tmp_path)
    client.app.state.session_store = store
    foreign = store.create_session(owner_id=str(uuid4())).id
    assert client.get(f'/api/sessions/{foreign}/entitlement').status_code == 401
    _register_and_verify(client, mailer)
    assert client.post('/api/auth/login', headers={'Origin': ORIGIN}, json={
        'email': 'user@example.com', 'password': 'password-12345',
    }).status_code == 200
    owner = client.get('/api/auth/me').json()['user']['id']
    sid = store.create_session(owner_id=owner).id
    assert client.get(f'/api/sessions/{sid}/entitlement').json() == {
        'enforcement_enabled': False, 'has_pro_pass': False, 'entitlement': None, 'order': None, 'checkout_order_id': None,
        'price_fen': 1990, 'currency': 'CNY', 'sku_code': 'case_pro_pass', 'enabled_payment_channels': [],
    }
    response = client.get(f'/api/sessions/{foreign}/entitlement')
    assert response.status_code == 404 and response.json()['detail']['code'] == 'session_not_found'


def test_failed_grant_and_failed_revoke_roll_back_every_write(tmp_path):
    from app.billing.service import CaseEntitlementService

    _, store = make_pipeline(tmp_path)
    service = CaseEntitlementService(store)
    sid = store.create_session().id
    order = _order(service, sid)
    with store.transaction(immediate=True) as conn:
        conn.execute("""CREATE TRIGGER fail_grant BEFORE INSERT ON case_entitlements
            BEGIN SELECT RAISE(ABORT, 'test rollback'); END""")
    with pytest.raises(StorageUnavailableError):
        _capture(service, order)
    assert _order(service, sid)['status'] == 'pending'
    assert service.daily_reconciliation(datetime.now(UTC).date())['order_count'] == 0
    with store.transaction(immediate=True) as conn:
        conn.execute('DROP TRIGGER fail_grant')
    _capture(service, order)
    with store.transaction(immediate=True) as conn:
        conn.execute("""CREATE TRIGGER fail_revoke BEFORE UPDATE ON case_entitlements
            BEGIN SELECT RAISE(ABORT, 'test rollback'); END""")
    with pytest.raises(StorageUnavailableError):
        service.record_refund_and_revoke(order_id=order['order_id'], owner_id=OWNER, idempotency_key='refund')
    assert _order(service, sid)['status'] == 'paid'
    assert service.has_active_entitlement(sid, OWNER)
    assert service.daily_reconciliation(datetime.now(UTC).date())['refunded_fen'] == 0


def test_existing_sqlite_v8_case_survives_billing_schema_upgrade(tmp_path):
    from app.billing.service import CaseEntitlementService

    _, store = make_pipeline(tmp_path)
    sid = store.create_session().id
    with store.transaction(immediate=True) as conn:
        conn.execute('DROP TABLE case_checkout_keys')
        conn.execute('DROP TABLE case_billing_ledger')
        conn.execute('DROP TABLE case_entitlements')
        conn.execute('DROP TABLE case_entitlement_orders')
        conn.execute('PRAGMA user_version = 8')
    store.initialize()
    assert store.require_session(sid, owner_id=OWNER).id == sid
    service = CaseEntitlementService(store)
    assert _capture(service, _order(service, sid))['status'] == 'active'


def test_readiness_uses_current_alembic_revision(tmp_path):
    assert set(ScriptDirectory.from_config(Config('alembic.ini')).get_heads()) == SUPPORTED_DATABASE_REVISIONS == {'20261204_0017'}
    pipeline, _ = make_pipeline(tmp_path)
    app = create_app(pipeline.settings, pipeline=pipeline)
    engine = create_engine('sqlite:///' + (tmp_path / 'probe.db').as_posix())
    app.state.database_engine = engine
    app.state.settings = pipeline.settings.model_copy(update={'deployment_mode': 'production'})
    try:
        with engine.begin() as conn:
            conn.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)'))
            conn.execute(text("INSERT INTO alembic_version VALUES ('20261204_0017')"))
        assert probe_database(engine, supported_revisions=set(SUPPORTED_DATABASE_REVISIONS)) == '20261204_0017'
        client = TestClient(app)
        assert client.get('/ready').json()['checks']['session_database'] == 'ok'
        with engine.begin() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = '20261202_0013'"))
        with pytest.raises(MigrationVersionError):
            probe_database(engine, supported_revisions=set(SUPPORTED_DATABASE_REVISIONS))
        response = client.get('/ready')
        assert response.status_code == 503 and response.json()['checks']['session_database'] == 'unavailable'
    finally:
        engine.dispose()


@pytest.mark.integration
def test_postgres_migration_and_concurrent_billing_transactions():
    url = os.getenv('TEST_POSTGRES_URL')
    if not url:
        pytest.skip('TEST_POSTGRES_URL is not configured')

    from alembic import command
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import DBAPIError

    from app.billing.gateway import VerifiedPaymentNotice
    from app.billing.reconciliation import record_notice
    from app.billing.service import BillingConflictError, CaseEntitlementAlreadyActiveError, CaseEntitlementService
    from app.db.postgres import PostgresApplicationStore
    from app.db.tables import users

    schema = 'stage1b_' + uuid4().hex
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(make_url(url).update_query_dict({'options': f'-csearch_path={schema}'}))
    config = Config('alembic.ini')

    def migrate(operation, revision):
        with engine.begin() as conn:
            config.attributes['connection'] = conn
            operation(config, revision)

    try:
        migrate(command.upgrade, '20261202_0014')
        with engine.begin() as conn:
            conn.execute(users.insert().values(id=OWNER))
        store = PostgresApplicationStore(engine)
        legacy_case = store.create_session(owner_id=OWNER).id
        legacy_id = str(uuid4())
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO case_entitlement_orders
                    (order_id, owner_id, session_id, amount_fen, idempotency_key, provider_channel, created_at, updated_at)
                VALUES (:order_id, :owner_id, :session_id, 1990, 'legacy-key', 'wechat', :now, :now)
            """), dict(order_id=legacy_id, owner_id=OWNER, session_id=legacy_case, now=datetime.now(UTC).isoformat()))
        with pytest.raises(MigrationVersionError):
            probe_database(engine, supported_revisions=set(SUPPORTED_DATABASE_REVISIONS))
        migrate(command.upgrade, 'head')
        assert probe_database(engine, supported_revisions=set(SUPPORTED_DATABASE_REVISIONS)) == '20261204_0017'
        service = CaseEntitlementService(store)
        assert service.create_order(
            owner_id=OWNER, session_id=legacy_case, idempotency_key='legacy-key',
            amount_fen=1990, provider_channel='wechat', checkout=True,
        )["order_id"] == legacy_id

        checkout_case = store.create_session(owner_id=OWNER).id

        def reserve_and_initialize(key):
            checkout = CaseEntitlementService(PostgresApplicationStore(engine))
            with checkout.checkout_lock(checkout_case):
                order = checkout.create_order(
                    owner_id=OWNER, session_id=checkout_case, idempotency_key=key,
                    amount_fen=1990, provider_channel='wechat', checkout=True,
                )
                code, _ = checkout.cached_payment(order)
                if not code:
                    checkout.save_payment_code(order["order_id"], 'weixin://wxpay/bizpayurl?postgres', 900)
                return order["order_id"], not code

        with ThreadPoolExecutor(max_workers=2) as executor:
            reservations = list(executor.map(reserve_and_initialize, ['checkout-1', 'checkout-2']))
        assert len({order_id for order_id, _ in reservations}) == 1
        assert sum(created for _, created in reservations) == 1

        sid = store.create_session(owner_id=OWNER).id
        orders = [_order(service, sid, key) for key in ('first', 'second')]
        legacy_pending = service.create_order(
            owner_id=OWNER, session_id=sid, idempotency_key='legacy-pending',
            amount_fen=1990, provider_channel='wechat',
        )
        assert service.find_order(orders[0]['order_id']) == orders[0]
        assert service.get_order(orders[0]['order_id'], OWNER, sid)['has_pro_pass'] is False
        other_sid = store.create_session(owner_id=OWNER).id
        assert service.get_order(orders[0]['order_id'], OWNER, other_sid) is None

        def capture(order):
            try:
                return _capture(service, order)
            except BillingConflictError:
                return None

        with ThreadPoolExecutor(max_workers=2) as executor:
            first, second = executor.map(capture, orders)
        assert (first is None) != (second is None)
        grant = first or second
        order = orders[0] if first else orders[1]
        assert _capture(service, order) == grant
        cleanup = CaseEntitlementService(store, now=lambda: datetime.now(UTC) + timedelta(hours=1))
        assert [candidate["order_id"] for candidate in cleanup.pending_legacy_orders(
            limit=1, paid_order_id=order["order_id"],
        )] == [legacy_pending["order_id"]]
        assert [candidate["order_id"] for candidate in cleanup.pending_legacy_orders(limit=1)] == [
            legacy_pending["order_id"],
        ]
        with cleanup.checkout_lock(sid, wait=False):
            assert cleanup.begin_legacy_close_attempt(legacy_pending["order_id"], None)
            assert not cleanup.begin_legacy_close_attempt(legacy_pending["order_id"], None)
            reviewed = cleanup.mark_order_reconciliation(legacy_pending["order_id"], review=True)
            assert reviewed["close_required"] and reviewed["payment_reconciliation"] == "review"
        assert service.find_order(legacy_pending["order_id"])["status"] == "pending"
        assert service.get_case_entitlement_status(sid, OWNER)['has_pro_pass'] is True
        assert service.get_order(order['order_id'], OWNER, sid)['has_pro_pass'] is True
        with pytest.raises(CaseEntitlementAlreadyActiveError):
            service.create_order(owner_id=OWNER, session_id=sid, idempotency_key='new-checkout',
                                 amount_fen=1990, provider_channel='wechat', checkout=True)
        failed_order = orders[1] if first else orders[0]
        _capture(service, failed_order, trade='second-trade')
        refund = dict(owner_id=OWNER, order_id=order['order_id'], idempotency_key='refund-key')
        revoked = service.record_refund_and_revoke(**refund)
        assert service.record_refund_and_revoke(**refund) == revoked
        with pytest.raises(BillingConflictError):
            service.record_refund_and_revoke(**(refund | {'order_id': failed_order['order_id']}))
        assert service.has_active_entitlement(sid, OWNER)
        service.record_refund_and_revoke(**(refund | {'order_id': failed_order['order_id'], 'idempotency_key': 'refund-second'}))
        assert not service.has_active_entitlement(sid, OWNER)
        report = service.daily_reconciliation(datetime.now(UTC).date())
        assert report['received_fen'] == report['refunded_fen'] == 3980
        assert report['order_count'] == 2 and report['discrepancy_fen'] == 0
        with pytest.raises(DBAPIError, match='append-only'), engine.begin() as conn:
            conn.execute(text('UPDATE case_billing_ledger SET amount_fen = 1'))

        review_case = store.create_session(owner_id=OWNER).id
        checkout_args = dict(owner_id=OWNER, session_id=review_case, amount_fen=1990, provider_channel='alipay', checkout=True)
        old = service.create_order(**checkout_args, idempotency_key='review-old')
        assert asyncio.run(record_notice(service, old, VerifiedPaymentNotice(
            'alipay', old['order_id'], 'pg-old-refund', 1990, 'CNY', 'paid',
        ))) is None
        assert not service.close_order_for_payment(old['order_id'], review=True)
        with service.checkout_lock(review_case):
            fresh = service.create_order(**checkout_args, idempotency_key='review-fresh')
        assert fresh['order_id'] != old['order_id']
        asyncio.run(record_notice(service, fresh, VerifiedPaymentNotice(
            'alipay', fresh['order_id'], 'pg-new-payment', 1990, 'CNY', 'paid',
        ), current_state_verified=True))
        recovery = CaseEntitlementService(PostgresApplicationStore(engine))
        for _ in range(2):
            assert asyncio.run(record_notice(recovery, old, VerifiedPaymentNotice(
                'alipay', old['order_id'], 'conflicting-trade', 1990, 'CNY', 'refunded',
            ), current_state_verified=True)) is None
        assert recovery.find_order(old["order_id"])["status"] == "closed"
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM case_billing_ledger WHERE order_id = :id"),
                                {"id": old["order_id"]}).scalar_one() == 0
        for _ in range(2):
            entitlement = asyncio.run(record_notice(service, old, VerifiedPaymentNotice(
                'alipay', old['order_id'], 'pg-old-refund', 1990, 'CNY', 'refunded',
            ), current_state_verified=True))
            assert entitlement['status'] == 'revoked'
        assert service.get_case_entitlement_status(review_case, OWNER)['entitlement']['order_id'] == fresh['order_id']
        with engine.connect() as conn:
            entries = conn.execute(text("""
                SELECT entry_type, amount_fen FROM case_billing_ledger WHERE order_id = :order_id ORDER BY entry_type
            """), {'order_id': old['order_id']}).all()
        assert entries == [('payment_captured', 1990), ('refund_issued', -1990)]

        _assert_checkout_order_survives_newer_refund(service, store)

        migrate(command.downgrade, '20261204_0016')
        migrate(command.upgrade, 'head')
        legacy_review = service.find_order(legacy_pending["order_id"])
        assert legacy_review["close_required"] and legacy_review["payment_reconciliation"] == "review"
        migrate(command.downgrade, '20261204_0015')
        with pytest.raises(MigrationVersionError):
            probe_database(engine, supported_revisions=set(SUPPORTED_DATABASE_REVISIONS))
        migrate(command.upgrade, 'head')
        assert service.find_order(legacy_pending["order_id"])["close_required"]
        migrate(command.downgrade, '20261202_0013')
        with engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('case_billing_ledger')")).scalar_one() is None
            assert conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == '20261202_0013'
        migrate(command.upgrade, 'head')
        assert probe_database(engine, supported_revisions=set(SUPPORTED_DATABASE_REVISIONS)) == '20261204_0017'
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()
