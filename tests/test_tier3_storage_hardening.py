"""Focused Tier 3 Wave 1 unit tests for storage, N+1/locking, cleanup, attachments, CSRF, and observability hardening."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
import io
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sqlite3
import sys
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError

from app.admin.service import AdminService, InMemoryAdminAuditStore
from app.agent.errors import RequestInputError, StorageUnavailableError
from app.agent.models import UsageInfo
from app.api import health as health_api
from app.attachments.drafts import OcrDraftStore
from app.attachments.errors import AttachmentResourceLimitError
from app.attachments.extractors import LocalDocumentExtractor, OcrSpan
from app.attachments.models import ExtractionBlock, ExtractionResult
from app.attachments.service import AttachmentService
from app.attachments.store import AttachmentStore
from app.auth.store import InMemoryAuthStore, PostgresAuthStore
from app.cases.export import CaseExportService
from app.cases.review import CaseReviewService
from app.cases.workbench import WorkbenchService
from app.config import Settings
from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID
from app.db.engine import (
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    DEFAULT_STATEMENT_TIMEOUT_MS,
    SUPPORTED_DATABASE_REVISIONS,
    create_database_engine,
)
from app.db.postgres import PostgresApplicationStore
from app.db.session import SessionStore
from app.deletion.service import DeletionIntent, DeletionService
from app.health.service import ProviderHealthService
from app.history.service import SessionHistoryService
from app.integrations.oss import AliyunPrivateObjectStore, InMemoryPrivateObjectStore
from app.jobs.cleanup import CleanupJob, PostgresCleanupStore
from app.limits.reservations import InMemoryQuotaStore, PostgresQuotaStore, QuotaService
from app.main import create_app
from app.observability.logging import (
    SAFE_LOG_FIELDS,
    SafeJsonFormatter,
    configure_safe_json_logging,
)
from app.playbooks.registry import PlaybookRegistry
from app.providers.health import InMemoryProviderHealthStore
from tests.test_attachments_service import CONTENT_TYPE, FakeWorker, _chunks, _multipart, _part
from tests.test_auth_api import ORIGIN, _client, _register_and_verify
from tests.test_case_management import MESSAGE
from tests.test_deletion_manifests import RecordingEncryptor
from tests.test_pipeline import make_pipeline, run


PROJECT_ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 25, 8, 0, tzinfo=UTC)


class _SqlRecorderResult:
    def __init__(self, *, rows=None, scalar=None, rowcount: int = 1) -> None:
        self._rows = list(rows or [])
        self._scalar = scalar
        self.rowcount = rowcount

    def mappings(self) -> "_SqlRecorderResult":
        return self

    def one_or_none(self):
        return self._rows[0] if self._rows else None

    def one(self):
        return self._rows[0]

    def all(self):
        return list(self._rows)

    def scalar_one_or_none(self):
        return self._scalar

    def scalar_one(self):
        return self._scalar


class _RecordingEngine:
    def __init__(self, handler=None) -> None:
        self.modes: list[str] = []
        self.statements: list[tuple[str, dict[str, object]]] = []
        self._handler = handler

    @contextmanager
    def connect(self):
        self.modes.append("connect")
        yield self

    @contextmanager
    def begin(self):
        self.modes.append("begin")
        yield self

    def execute(self, statement, params=None):
        compiled = statement.compile(dialect=postgresql.dialect())
        sql = str(compiled)
        bound = dict(compiled.params)
        if params:
            bound.update(params)
        self.statements.append((sql, bound))
        if self._handler is not None:
            return self._handler(sql, bound)
        return _SqlRecorderResult()


# ---------------------------------------------------------------------------
# 1. Postgres Read-Only Locking, Capacity Sync, SQLite WAL/Immediate/Parity & Engine Timeouts
# ---------------------------------------------------------------------------


def test_postgres_read_methods_use_connect_without_for_update() -> None:
    engine = _RecordingEngine()
    store = PostgresApplicationStore(engine, now=lambda: NOW)  # type: ignore[arg-type]
    sid = str(uuid4())
    owner = str(uuid4())

    assert store.get_session(sid, owner_id=owner) is None
    assert store.get_session_history(sid, owner_id=owner) is None
    assert store.list_turns(sid, owner_id=owner) == []

    assert engine.modes == ["connect", "connect", "connect"]
    assert all("FOR UPDATE" not in sql.upper() for sql, _ in engine.statements)


def test_postgres_sync_registration_capacity_writes_singleton_row() -> None:
    engine = _RecordingEngine()
    app_store = PostgresApplicationStore(
        engine,  # type: ignore[arg-type]
        registration_capacity_limit=250,
        now=lambda: NOW,
    )
    assert app_store.sync_registration_capacity() == 250
    assert engine.modes == ["begin"]
    sql, bound = engine.statements[-1]
    assert "registration_capacity" in sql
    assert 250 in bound.values()

    auth_engine = _RecordingEngine()
    auth_store = PostgresAuthStore(auth_engine, capacity_limit=300)  # type: ignore[arg-type]
    assert auth_store.sync_registration_capacity(300, now=NOW) == 300
    assert "registration_capacity" in auth_engine.statements[-1][0]


def test_sqlite_enables_wal_uses_begin_immediate_and_aligns_retain_expired(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "wal-parity.db"
    store = SessionStore(db_path, ttl_hours=1, retain_expired=False, now=lambda: NOW)
    store.initialize()

    with sqlite3.connect(db_path) as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert str(mode).lower() == "wal"

    seen_immediate: list[bool] = []
    original_tx = store.transaction

    @contextmanager
    def tracking_tx(*, immediate: bool = False):
        seen_immediate.append(immediate)
        with original_tx(immediate=immediate) as conn:
            yield conn

    store.transaction = tracking_tx  # type: ignore[method-assign]
    session = store.create_session()
    store.update_session(session.id, status="need_more_facts")
    turn = store.add_turn(
        session.id,
        user_message="测试押金问题",
        facts={},
        rule_matches=[],
        response={"status": "need_more_facts"},
    )
    assert seen_immediate == [True, True, True]

    store.transaction = original_tx  # type: ignore[method-assign]
    attachments = AttachmentStore(store, now=lambda: NOW)
    processing = attachments.create_processing(
        original_name="合同.pdf",
        media_type="application/pdf",
        size_bytes=120,
        sha256="a" * 64,
    )
    attachments.save_extraction(
        processing.id,
        ExtractionResult(
            media_type="application/pdf",
            page_count=1,
            extraction_method="direct_text",
            blocks=(
                ExtractionBlock(
                    page_number=1,
                    block_index=0,
                    text="押金 2000 元",
                    confidence=1,
                ),
            ),
        ),
    )
    confirmed = attachments.confirm(processing.id, "押金 2000 元")
    res_id = attachments.reserve([confirmed.id])
    attachments.bind_reserved(
        res_id,
        session_id=session.id,
        turn_id=turn.id,
        expected_ids=[confirmed.id],
    )

    expired_clock = lambda: NOW + timedelta(hours=2)
    store._now = expired_clock
    attachments._now = expired_clock

    # With retain_expired=False, expired session turns and bound attachments are hidden.
    assert store.list_turns(session.id) == []
    assert attachments.get_optional(confirmed.id) is None
    assert attachments.list_for_turn(turn.id) == []

    # With retain_expired=True (local mode), workbench overview retains expired local cases.
    retained = SessionStore(db_path, ttl_hours=1, retain_expired=True, now=expired_clock)
    from app.cases.workbench_schemas import WorkbenchSave

    retained.save_case_workbench(
        session.id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
        payload=WorkbenchSave(
            expected_latest_turn_id=turn.id,
            expected_revision=0,
            evidence=[],
            reminders=[
                {
                    "id": str(uuid4()),
                    "title": "本地保留案件提醒",
                    "date": "2026-12-01",
                    "done": False,
                }
            ],
        ),
    )
    assert len(retained.list_workbench_overview(owner_id=LOCAL_DEVELOPMENT_OWNER_ID)) == 1
    assert store.list_workbench_overview(owner_id=LOCAL_DEVELOPMENT_OWNER_ID) == []


def test_engine_connect_args_include_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_create_engine(url: str, **kwargs: object) -> object:
        captured["url"] = url
        captured.update(kwargs)
        return object()

    monkeypatch.setattr("app.db.engine.sa_create_engine", fake_create_engine)
    settings = Settings(
        _env_file=None,
        deployment_mode="test",
        database_url="postgresql+psycopg://u:p@127.0.0.1:5432/db",
    )
    create_database_engine(settings)
    assert captured["connect_args"] == {
        "connect_timeout": DEFAULT_CONNECT_TIMEOUT_SECONDS,
        "options": f"-c timezone=UTC -c statement_timeout={DEFAULT_STATEMENT_TIMEOUT_MS}",
    }


# ---------------------------------------------------------------------------
# 2. History SQLAlchemyError Mapping & Batched Search, Case Load Dedup & Null/Orphan Guards, Admin Batching
# ---------------------------------------------------------------------------


def test_history_service_maps_sqlalchemy_error_and_avoids_n_plus_1_search(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline, store = make_pipeline(tmp_path)
    first = run(pipeline.consult(message=MESSAGE))
    second = run(pipeline.consult(message="健身房突然关门不退预付卡余额"))
    run(pipeline.consult(message="第二轮补充：教练确认门店已注销", session_id=second.session_id))

    history_calls: list[str] = []
    original_get_history = store.get_session_history

    def spy_get_history(session_id: str, **kwargs):
        history_calls.append(session_id)
        return original_get_history(session_id, **kwargs)

    monkeypatch.setattr(store, "get_session_history", spy_get_history)
    service = SessionHistoryService(store, pipeline.registry)

    matched = service.list_sessions(owner_id=LOCAL_DEVELOPMENT_OWNER_ID, q="门店已注销")
    assert [item.session_id for item in matched] == [second.session_id]
    assert history_calls == []

    # SQLAlchemyError maps cleanly to StorageUnavailableError across operations.
    def broken(*args, **kwargs):
        raise OperationalError("SELECT 1", {}, RuntimeError("pg-secret"))

    monkeypatch.setattr(store, "list_sessions", broken)
    with pytest.raises(StorageUnavailableError):
        service.list_sessions(owner_id=LOCAL_DEVELOPMENT_OWNER_ID)

    monkeypatch.setattr(store, "get_session_history", broken)
    with pytest.raises(StorageUnavailableError):
        service.get_session(first.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)

    monkeypatch.setattr(store, "delete_session", broken)
    with pytest.raises(StorageUnavailableError):
        service.delete_session(first.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)


def test_case_review_and_handoff_load_history_once_and_guard_null_and_orphan_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline, store = make_pipeline(tmp_path)
    result = run(pipeline.consult(message=MESSAGE))
    history = SessionHistoryService(store, pipeline.registry)

    load_count = 0
    original_get_history = store.get_session_history

    def counting_history(*args, **kwargs):
        nonlocal load_count
        load_count += 1
        return original_get_history(*args, **kwargs)

    monkeypatch.setattr(store, "get_session_history", counting_history)

    review = CaseReviewService(history)
    review.read(result.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)
    assert load_count == 1

    load_count = 0
    workbench = WorkbenchService(history)
    workbench.handoff(result.session_id, LOCAL_DEVELOPMENT_OWNER_ID)
    assert load_count == 1

    # Guard export.py against guidance['direct_answer'] is None.
    guidance_result = run(pipeline.consult(message="保洁服务有划痕争议，先要求提供作业记录。"))
    guidance_turns = store.list_turns(guidance_result.session_id)
    null_answer_response = dict(guidance_turns[-1].response)
    null_answer_guidance = dict(null_answer_response["guidance"])
    null_answer_guidance["direct_answer"] = None
    null_answer_response["guidance"] = null_answer_guidance
    with store.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE turns SET response_json = ? WHERE id = ?",
            (json.dumps(null_answer_response, ensure_ascii=False), guidance_turns[-1].id),
        )
    exported = CaseExportService(history).read(
        guidance_result.session_id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )
    assert "null" not in exported.content
    assert "本轮一般指导" in exported.content

    # Guard workbench.py handoff against orphaned evidence_id references.
    orphan_id = str(uuid4())
    monkeypatch.setattr(
        store,
        "get_case_workbench",
        lambda sid, *, owner_id: {
            "evidence": [],
            "reminders": [],
            "versions": [],
            "timeline": [
                {
                    "id": str(uuid4()),
                    "happened_on": "2026-10-01",
                    "title": "签署协议",
                    "notes": "已核对",
                    "confirmed": True,
                    "evidence_ids": [orphan_id],
                }
            ],
            "claims": [
                {
                    "id": str(uuid4()),
                    "title": "要求退还押金",
                    "gaps": "",
                    "links": [
                        {
                            "evidence_id": orphan_id,
                            "relation": "supports",
                            "locator": "第1页",
                        }
                    ],
                }
            ],
            "revision": 1,
            "updated_at": NOW.isoformat(),
        },
    )
    handoff = workbench.handoff(result.session_id, LOCAL_DEVELOPMENT_OWNER_ID)
    assert "（关联证据已移除）" in handoff["content"]


def test_admin_service_batches_postgres_quotas_blocks_self_disable_and_reports_active_provider() -> None:
    auth = InMemoryAuthStore()
    admin_id = auth.create_verified_user(
        email="admin@example.com",
        password_hash="hash",
        role="admin",
        policy_version="v1",
        now=NOW,
    ).user.id
    user_ids = [
        auth.create_verified_user(
            email=f"u{i}@example.com",
            password_hash="hash",
            role="user",
            policy_version="v1",
            now=NOW,
        ).user.id
        for i in range(5)
    ]

    pg_engine = _RecordingEngine(
        handler=lambda sql, bound: _SqlRecorderResult(
            rows=[(user_ids[0], 3000, 500)]
        )
    )
    quota = QuotaService(PostgresQuotaStore(pg_engine), now=lambda: NOW)  # type: ignore[arg-type]
    health = ProviderHealthService(InMemoryProviderHealthStore(), now=lambda: NOW)
    health.record(
        provider="qwen",
        model="qwen3.8-27b",
        outcome="success",
        duration_ms=100,
        usage=UsageInfo(),
        occurred_at=NOW,
    )
    service = AdminService(
        auth_store=auth,
        quota_service=quota,
        provider_health=health,
        audit_store=InMemoryAdminAuditStore(),
        now=lambda: NOW,
    )

    diag = service.diagnostics()
    assert len(pg_engine.statements) == 1
    assert diag.provider.provider == "qwen"
    assert diag.provider.status == "healthy"
    by_user = {acc.user_id: acc.quota for acc in diag.accounts}
    assert by_user[user_ids[0]].used_tokens == 2500
    assert by_user[user_ids[0]].reserved_tokens == 500
    assert by_user[user_ids[1]].used_tokens == 0

    with pytest.raises(RequestInputError):
        service.disable_user(admin_id=admin_id, target_user_id=admin_id)
    assert auth.get_user_by_id(admin_id).status == "active"


# ---------------------------------------------------------------------------
# 3. Multi-Tab CSRF Idempotency
# ---------------------------------------------------------------------------


def test_get_csrf_is_idempotent_across_multiple_tabs() -> None:
    client, mailer = _client()
    _register_and_verify(client, mailer)
    logged_in = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": "user@example.com", "password": "password-12345"},
    )
    assert logged_in.status_code == 200

    tab_a_csrf = client.get("/api/auth/csrf").json()["csrf_token"]
    tab_b_csrf = client.get("/api/auth/csrf").json()["csrf_token"]
    assert tab_a_csrf == tab_b_csrf

    # Tab A's token remains valid even after Tab B refreshed /api/auth/csrf.
    accepted = client.post(
        "/api/privacy/accept",
        headers={"Origin": ORIGIN, "X-CSRF-Token": tab_a_csrf},
        json={"context": "consultation", "policy_version": "2026-08-10"},
    )
    assert accepted.status_code == 200


# ---------------------------------------------------------------------------
# 4. Attachment Orphan Grace Window, 0o600 Temp Files, PDF Bomb Early Stop & CleanupJob
# ---------------------------------------------------------------------------


def test_attachment_orphan_grace_window_and_no_hot_path_orphan_sweep(
    tmp_path: Path,
    project_attachment_temp_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sessions = SessionStore(tmp_path / "app.db")
    sessions.initialize()
    store = AttachmentStore(sessions)
    service = AttachmentService(
        store,
        temp_dir=project_attachment_temp_dir,
        max_file_bytes=10 * 1024 * 1024,
        max_pdf_pages=20,
        max_image_pixels=25_000_000,
        max_extracted_chars=200_000,
        low_confidence_threshold=0.75,
        extraction_timeout_seconds=5,
        worker=FakeWorker(),
        orphan_grace_seconds=300,
    )
    project_attachment_temp_dir.mkdir(parents=True, exist_ok=True)
    sibling_active = project_attachment_temp_dir / f"{uuid4().hex}.source"
    sibling_active.write_bytes(b"%PDF-sibling-worker")
    stale_orphan = project_attachment_temp_dir / f"{uuid4().hex}.source"
    stale_orphan.write_bytes(b"%PDF-old-orphan")
    old_epoch = time.time() - 600
    os.utime(stale_orphan, (old_epoch, old_epoch))

    open_modes: list[int] = []
    real_os_open = os.open

    def spy_open(path, flags, mode=0o777, *args, **kwargs):
        if str(path).endswith(".source"):
            open_modes.append(mode)
        return real_os_open(path, flags, mode, *args, **kwargs)

    monkeypatch.setattr(os, "open", spy_open)

    body = _multipart(
        _part(
            name="file",
            filename="upload.pdf",
            media_type="application/pdf",
            data=b"%PDF-1.7\nhello",
        )
    )
    record = asyncio.run(service.process_multipart(CONTENT_TYPE, _chunks(body)))
    assert record.status == "review_required"
    assert open_modes == [0o600]
    # Upload hot path must NOT unlink sibling or stale files.
    assert sibling_active.exists()
    assert stale_orphan.exists()

    # Explicit cleanup_orphans respects grace window: removes stale, keeps fresh sibling.
    removed = service.cleanup_orphans()
    assert removed == 1
    assert not stale_orphan.exists()
    assert sibling_active.exists()


def test_pdf_extractor_stops_immediately_when_cumulative_chars_exceed_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pdf_path = tmp_path / "bomb.pdf"
    pdf_path.write_bytes(b"%PDF-1.7\nfake")

    extracted_pages: list[int] = []

    class FakePage:
        def __init__(self, index: int, text: str) -> None:
            self._index = index
            self._text = text

        def extract_text(self) -> str:
            extracted_pages.append(self._index)
            return self._text

    class FakeReader:
        is_encrypted = False
        root_object: dict[str, object] = {}

        def __init__(self) -> None:
            self.pages = [FakePage(i, "A" * 60) for i in range(10)]

    ocr_called = False

    def fail_ocr(*args, **kwargs):
        nonlocal ocr_called
        ocr_called = True
        raise AssertionError("OCR should not run after direct text exceeds limit")

    extractor = LocalDocumentExtractor(max_extracted_chars=100, ocr_factory=fail_ocr)
    monkeypatch.setattr(LocalDocumentExtractor, "_open_pdf", staticmethod(lambda _: FakeReader()))
    monkeypatch.setattr(LocalDocumentExtractor, "_reject_active_pdf_content", staticmethod(lambda _: None))

    with pytest.raises(AttachmentResourceLimitError) as caught:
        extractor.extract(pdf_path)

    assert caught.value.code == "attachment_extracted_text_too_long"
    # Page 0 (60 chars) + Page 1 (120 > 100) stops immediately on page 1 without touching pages 2..9.
    assert extracted_pages == [0, 1]
    assert not ocr_called

    # Also verify OCR loop stops per page once cumulative chars exceed max_extracted_chars.
    ocr_pages_called: list[int] = []

    class FakeScanReader:
        is_encrypted = False
        root_object: dict[str, object] = {}

        def __init__(self) -> None:
            self.pages = [FakePage(i, "") for i in range(5)]

    class FakeDoc:
        def __len__(self) -> int:
            return 5

        def close(self) -> None:
            pass

    def fake_ocr_page(self, doc, page_index: int):
        del doc
        ocr_pages_called.append(page_index)
        return (
            ExtractionBlock(
                page_number=page_index + 1,
                block_index=0,
                text="B" * 60,
                confidence=0.95,
            ),
        )

    monkeypatch.setattr(LocalDocumentExtractor, "_open_pdf", staticmethod(lambda _: FakeScanReader()))
    monkeypatch.setattr("app.attachments.extractors.pdfium.PdfDocument", lambda _: FakeDoc())
    monkeypatch.setattr(LocalDocumentExtractor, "_ocr_pdf_page", fake_ocr_page)

    with pytest.raises(AttachmentResourceLimitError) as caught_ocr:
        extractor.extract(pdf_path)
    assert caught_ocr.value.code == "attachment_extracted_text_too_long"
    assert ocr_pages_called == [0, 1]


def test_postgres_cleanup_store_sql_guards_and_sidecar_purge(tmp_path: Path) -> None:
    engine = _RecordingEngine()
    pg_store = PostgresCleanupStore(engine)  # type: ignore[arg-type]

    # 1. expire_pending_users uses `now` for deleted_at/updated_at, NOT `cutoff`.
    cutoff = NOW - timedelta(hours=24)
    pg_store.expire_pending_users(cutoff=cutoff, limit=10, now=NOW)
    sql, bound = engine.statements[-1]
    assert "UPDATE users" in sql
    assert NOW in bound.values()
    assert cutoff in bound.values()

    # 2. purge_expired_attachments guards reservation_id IS NULL.
    pg_store.purge_expired_attachments(cutoff=NOW, limit=10)
    attach_sql, _ = engine.statements[-1]
    assert "reservation_id IS NULL" in attach_sql

    # 3. Retention sweeps cover quota_reservations, quota_buckets (with NOT EXISTS guard), and provider_call_results.
    pg_store.purge_expired_quota_reservations(cutoff=NOW - timedelta(days=7), limit=10)
    assert "DELETE FROM quota_reservations" in engine.statements[-1][0]
    pg_store.purge_expired_quota_buckets(cutoff=NOW - timedelta(days=7), limit=10)
    bucket_sql = engine.statements[-1][0]
    assert "DELETE FROM quota_buckets" in bucket_sql
    assert "quota_reservation_buckets" in bucket_sql
    pg_store.purge_expired_provider_call_results(cutoff=NOW - timedelta(days=7), limit=10)
    assert "DELETE FROM provider_call_results" in engine.statements[-1][0]

    # 4. CleanupJob purges orphaned .ocr.json sidecars while preserving active ones.
    drafts = OcrDraftStore(tmp_path / "drafts")
    owner = str(uuid4())
    active_id = str(uuid4())
    expired_id = str(uuid4())
    sample = ExtractionResult(
        media_type="application/pdf",
        page_count=1,
        extraction_method="direct_text",
        blocks=(ExtractionBlock(page_number=1, block_index=0, text="PII text", confidence=1),),
    )
    active_path = drafts.save(active_id, sample, owner_id=owner)
    expired_path = drafts.save(expired_id, sample, owner_id=owner)

    class SidecarAwareStore:
        def __getattr__(self, name: str):
            return lambda **kwargs: 0

        def has_active_attachment(self, owner_id: str, attachment_id: str, *, now: datetime) -> bool:
            del now
            return owner_id == owner and attachment_id == active_id

    report = CleanupJob(
        store=SidecarAwareStore(),  # type: ignore[arg-type]
        draft_store=drafts,
        now=lambda: NOW,
    ).run_once(limit=10)
    assert report.attachment_sidecars == 1
    assert active_path.exists()
    assert not expired_path.exists()


# ---------------------------------------------------------------------------
# 5. SafeJsonFormatter Metadata + Rotation, /ready Caching + DB Probe, OSS Timeout, Deletion Clock Skew
# ---------------------------------------------------------------------------


def test_safe_logging_includes_timestamp_level_exception_type_and_rotates(
    tmp_path: Path,
) -> None:
    stream = io.StringIO()
    logger = logging.getLogger("test.tier3.safe")
    logger.handlers.clear()
    logger.propagate = False
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler(stream)
    handler.setFormatter(SafeJsonFormatter())
    logger.addHandler(handler)

    try:
        raise ValueError("SECRET-PII-SHOULD-NOT-APPEAR")
    except ValueError:
        logger.exception("consult.failed")

    raw = stream.getvalue()
    payload = json.loads(raw)
    assert set(payload) <= SAFE_LOG_FIELDS
    assert payload["event"] == "consult.failed"
    assert payload["level"] == "ERROR"
    assert payload["timestamp"].endswith("Z")
    assert payload["exception_type"] == "ValueError"
    assert "SECRET-PII-SHOULD-NOT-APPEAR" not in raw
    assert "traceback" not in raw.casefold()

    configure_safe_json_logging(tmp_path, filename="rotated.jsonl")
    target = os.path.normcase(str((tmp_path / "rotated.jsonl").resolve()))
    matched = [
        h
        for h in logging.getLogger("weiquan").handlers
        if isinstance(h, RotatingFileHandler)
        and os.path.normcase(h.baseFilename) == target
    ]
    assert len(matched) == 1
    assert matched[0].maxBytes == 20 * 1024 * 1024
    assert matched[0].backupCount == 5


def test_ready_caches_static_checks_and_probes_postgres_revision_in_production(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    health_api.clear_readiness_cache()
    pipeline, _ = make_pipeline(tmp_path)
    app = create_app(pipeline.settings, pipeline=pipeline)
    parse_calls = 0
    original_from_dir = PlaybookRegistry.from_directory

    def counting_from_dir(path):
        nonlocal parse_calls
        parse_calls += 1
        return original_from_dir(path)

    monkeypatch.setattr(PlaybookRegistry, "from_directory", classmethod(lambda cls, path: counting_from_dir(path)))
    req = SimpleNamespace(app=app)
    first = health_api._readiness_checks(req, pipeline.settings)  # type: ignore[arg-type]
    second = health_api._readiness_checks(req, pipeline.settings)  # type: ignore[arg-type]
    assert first["playbooks"] == second["playbooks"] == "ok"
    assert parse_calls == 1

    # Production readiness invokes probe_database() and fails closed on schema drift.
    probed: list[set[str]] = []

    def fake_probe(engine, *, supported_revisions: set[str]) -> str:
        del engine
        probed.append(set(supported_revisions))
        return next(iter(supported_revisions))

    monkeypatch.setattr(health_api, "probe_database", fake_probe)
    prod_settings = pipeline.settings.model_copy(update={"deployment_mode": "production"})
    prod_app = SimpleNamespace(state=SimpleNamespace(database_engine=object()))
    checks = health_api._readiness_checks(SimpleNamespace(app=prod_app), prod_settings)  # type: ignore[arg-type]
    assert checks["session_database"] == "ok"
    assert probed == [set(SUPPORTED_DATABASE_REVISIONS)]

    def drift_probe(engine, *, supported_revisions: set[str]) -> str:
        del engine, supported_revisions
        from app.db.engine import MigrationVersionError

        raise MigrationVersionError("future")

    monkeypatch.setattr(health_api, "probe_database", drift_probe)
    drifted = health_api._readiness_checks(SimpleNamespace(app=prod_app), prod_settings)  # type: ignore[arg-type]
    assert drifted["session_database"] == "unavailable"


def test_oss_passes_explicit_connect_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class FakeOss2:
        @staticmethod
        def Auth(key_id: str, key_secret: str):
            return (key_id, key_secret)

        @staticmethod
        def Bucket(auth, endpoint: str, bucket_name: str, **kwargs):
            captured.update(
                auth=auth,
                endpoint=endpoint,
                bucket_name=bucket_name,
                kwargs=kwargs,
            )
            return object()

    monkeypatch.setitem(sys.modules, "oss2", FakeOss2)
    AliyunPrivateObjectStore.from_credentials(
        access_key_id="id",
        access_key_secret="secret",
        endpoint="https://oss-cn-hangzhou.aliyuncs.com",
        bucket_name="weiquan-private",
    )
    assert captured["kwargs"] == {"connect_timeout": 10}


def test_deletion_service_clamps_timestamps_against_ntp_clock_skew() -> None:
    deleted_at = NOW
    skewed_earlier = NOW - timedelta(seconds=5)
    recorded: dict[str, datetime] = {}

    class SkewCheckingRepo:
        def begin_session_deletion(self, session_id: str, *, owner_id: str, deleted_at: datetime):
            del owner_id
            return DeletionIntent(session_id=session_id, deleted_at=deleted_at)

        def mark_deletion_manifest_uploaded(
            self,
            session_id: str,
            *,
            deleted_at: datetime,
            uploaded_at: datetime,
        ) -> DeletionIntent:
            assert uploaded_at >= deleted_at
            recorded["uploaded_at"] = uploaded_at
            return DeletionIntent(
                session_id=session_id,
                deleted_at=deleted_at,
                manifest_uploaded_at=uploaded_at,
            )

        def complete_session_deletion(
            self,
            session_id: str,
            *,
            deleted_at: datetime,
            completed_at: datetime,
        ) -> bool:
            del session_id
            assert completed_at >= deleted_at
            recorded["completed_at"] = completed_at
            return True

        def record_deletion_failure(self, *args, **kwargs) -> None:
            raise AssertionError("should not fail")

        def list_pending_deletions(self, *, limit: int) -> list[DeletionIntent]:
            del limit
            return [DeletionIntent(session_id=str(uuid4()), deleted_at=deleted_at)]

    service = DeletionService(
        repository=SkewCheckingRepo(),
        encryptor=RecordingEncryptor(),
        object_store=InMemoryPrivateObjectStore(),
        now=lambda: skewed_earlier,
    )
    assert service.resume_pending(limit=5) == 1
    assert recorded["uploaded_at"] == deleted_at
    assert recorded["completed_at"] == deleted_at
