"""Stage 0 S0-2 regression & contract tests:
- P0 #2A: Attachment reservation owner lease, expiry reclamation, and late-bind rejection
- P0 #2B + Idempotency Claim: Deleted session terminal state guard (no outbox PK collision)
  and persistent pre-call idempotency claim preventing concurrent LLM double-spend (JSON & SSE)
- P0 #3: cost_unknown -> platform reconcile_pending hold (never leaks platform budget,
  never bills user conservative estimate, supports ops reconciliation closure)
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import sqlite3
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy.dialects import postgresql

from app.agent.errors import (
    ConsultationInProgressError,
    ConsultationSessionDeletedError,
    ProviderError,
)
from app.attachments.errors import AttachmentStateConflictError
from app.attachments.models import ExtractionBlock, ExtractionResult
from app.attachments.service import AttachmentService
from app.attachments.store import AttachmentStore
from app.db.contracts import (
    AttachmentBindingCommand,
    ConsultationCommitCommand,
    LOCAL_DEVELOPMENT_OWNER_ID,
    SessionUpdateCommand,
    TurnWriteCommand,
)
from app.db.postgres import PostgresApplicationStore
from app.db.session import (
    ATTACHMENT_SCHEMA_SQL,
    BASE_SCHEMA_SQL,
    OWNER_SCHEMA_SQL,
    SCHEMA_VERSION,
    SessionStore,
)
from app.db.tables import (
    consultation_attachments,
    consultation_idempotency_claims,
    metadata,
    quota_reservations,
)
from app.execution.bounded import BoundedExecutor
from app.jobs.cleanup import CleanupJob, PostgresCleanupStore
from app.limits.reservations import (
    InMemoryQuotaStore,
    PostgresQuotaStore,
    QuotaService,
    token_quota_scope,
)
from app.main import create_app
from app.providers.content_review import ContentReviewRequired
from app.providers.deepseek import DeepSeekProvider
from app.providers.fake import FakeProvider
from tests.test_consult_stream import FIRST_MESSAGE, ORIGIN, parse_events
from tests.test_pipeline import make_pipeline, run
from tests.test_upstream_streaming_phase1b import _sample_packet


NOW = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)


def _extraction(text: str = "合同押金 3000 元") -> ExtractionResult:
    return ExtractionResult(
        media_type="application/pdf",
        page_count=1,
        extraction_method="direct_text",
        blocks=(
            ExtractionBlock(
                page_number=1,
                block_index=0,
                text=text,
                confidence=1.0,
            ),
        ),
    )


def _confirmed_attachment(
    store: AttachmentStore,
    *,
    owner_id: str = LOCAL_DEVELOPMENT_OWNER_ID,
    text: str = "合同押金 3000 元",
    now: datetime = NOW,
):
    rec = store.create_processing(
        owner_id=owner_id,
        original_name="contract.pdf",
        media_type="application/pdf",
        size_bytes=512,
        sha256="b" * 64,
        now=now,
    )
    store.save_extraction(rec.id, _extraction(text), owner_id=owner_id, now=now)
    return store.confirm(rec.id, text, owner_id=owner_id, now=now)


class _SqlResult:
    def __init__(self, rows: list[Any] | None = None, rowcount: int = 1) -> None:
        self._rows = list(rows or [])
        self.rowcount = rowcount

    def mappings(self) -> "_SqlResult":
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def one(self) -> Any:
        assert len(self._rows) == 1
        return self._rows[0]

    def one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self) -> Any:
        if not self._rows:
            return None
        row = self._rows[0]
        return row[0] if isinstance(row, tuple) else row

    def scalar_one(self) -> Any:
        assert len(self._rows) == 1
        row = self._rows[0]
        return row[0] if isinstance(row, tuple) else row

    def scalars(self) -> "_SqlResult":
        return self


class _RecordingPgEngine:
    def __init__(self, handler=None) -> None:
        self.statements: list[tuple[str, dict[str, Any]]] = []
        self._handler = handler

    @contextmanager
    def begin(self):
        yield self

    @contextmanager
    def connect(self):
        yield self

    def execute(self, statement, params=None):
        del params
        compiled = statement.compile(dialect=postgresql.dialect())
        sql = str(compiled)
        bound = dict(compiled.params)
        self.statements.append((sql, bound))
        if self._handler is not None:
            return self._handler(sql, bound)
        return _SqlResult()


# ---------------------------------------------------------------------------
# 1. [P0 #2A] Attachment Reservation Owner Lease & Stale Recovery
# ---------------------------------------------------------------------------


def test_attachment_reservation_persists_owner_and_lease_and_reclaims_on_startup_recovery(
    tmp_path: Path,
    project_attachment_temp_dir: Path,
) -> None:
    clock = [NOW]
    sessions = SessionStore(tmp_path / "app.db", now=lambda: clock[0])
    sessions.initialize()
    attachments = AttachmentStore(
        sessions,
        draft_ttl_seconds=3600,
        now=lambda: clock[0],
    )
    service = AttachmentService(
        attachments,
        temp_dir=project_attachment_temp_dir,
        max_file_bytes=10 * 1024 * 1024,
        max_pdf_pages=20,
        max_image_pixels=25_000_000,
        max_extracted_chars=200_000,
        low_confidence_threshold=0.75,
        extraction_timeout_seconds=5,
    )

    confirmed = _confirmed_attachment(attachments, now=clock[0])
    reservation_owner = f"worker-{uuid4().hex[:8]}"
    reservation_id = attachments.reserve(
        [confirmed.id],
        reservation_owner=reservation_owner,
        lease_seconds=120,
        now=clock[0],
    )

    reserved = attachments.get(confirmed.id, now=clock[0])
    assert reserved.reservation_id == reservation_id
    assert reserved.reservation_owner == reservation_owner
    assert reserved.reserved_until == NOW + timedelta(seconds=120)

    # Before lease expiry: startup recovery must NOT release active reservation,
    # and single-attachment delete must still reject with 409.
    clock[0] = NOW + timedelta(seconds=60)
    recovered_active, _ = service.recover(now=clock[0], limit=100)
    assert recovered_active == 0
    with pytest.raises(AttachmentStateConflictError):
        service.delete(confirmed.id, now=clock[0])

    # After lease expiry (simulating hard crash where finally never ran):
    # startup recovery reclaims the expired reservation so attachment can be deleted.
    clock[0] = NOW + timedelta(seconds=121)
    recovered_expired, _ = service.recover(now=clock[0], limit=100)
    assert recovered_expired == 1
    after = attachments.get(confirmed.id, now=clock[0])
    assert after.status == "confirmed"
    assert after.reservation_id is None
    assert after.reservation_owner is None
    assert after.reserved_at is None
    assert after.reserved_until is None

    service.delete(confirmed.id, now=clock[0])
    assert attachments.get_optional(confirmed.id, now=clock[0]) is None


def test_expired_attachment_reservation_allows_direct_delete_and_ttl_purge_without_resurrection(
    tmp_path: Path,
) -> None:
    clock = [NOW]
    sessions = SessionStore(tmp_path / "app.db", now=lambda: clock[0])
    sessions.initialize()
    attachments = AttachmentStore(
        sessions,
        draft_ttl_seconds=600,
        now=lambda: clock[0],
    )

    att_a = _confirmed_attachment(attachments, text="附件A已确认", now=clock[0])
    att_b = _confirmed_attachment(attachments, text="附件B已确认", now=clock[0])
    owner_a = "holder-a"
    owner_b = "holder-b"
    res_a = attachments.reserve(
        [att_a.id],
        reservation_owner=owner_a,
        lease_seconds=60,
        now=clock[0],
    )
    res_b = attachments.reserve(
        [att_b.id],
        reservation_owner=owner_b,
        lease_seconds=60,
        now=clock[0],
    )

    # Advance past lease (60s) but before draft TTL (600s): direct delete succeeds on att_a.
    clock[0] = NOW + timedelta(seconds=61)
    attachments.delete(att_a.id, now=clock[0])
    assert attachments.get_optional(att_a.id, now=clock[0]) is None

    # Late commit attempting to bind deleted att_a must be rejected and NEVER resurrect it.
    session = sessions.create_session(now=clock[0])
    with pytest.raises(AttachmentStateConflictError):
        sessions.persist_session_turn(
            ConsultationCommitCommand(
                owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
                session_id=session.id,
                session=SessionUpdateCommand(None, {}, 0, "need_more_facts", None),
                turn=TurnWriteCommand(
                    turn_id=str(uuid4()),
                    user_message="迟到提交",
                    facts={},
                    rule_matches=(),
                    response={"status": "need_more_facts"},
                ),
                attachment_binding=AttachmentBindingCommand(
                    reservation_id=res_a,
                    attachment_ids=(att_a.id,),
                    reservation_owner=owner_a,
                ),
                occurred_at=clock[0],
            )
        )
    assert sessions.list_turns(session.id) == []
    assert attachments.get_optional(att_a.id, now=clock[0]) is None

    # Advance past draft TTL (600s): att_b still has expired reservation_id,
    # yet TTL purge cleans it up cleanly.
    clock[0] = NOW + timedelta(seconds=601)
    purged = attachments.purge_expired(now=clock[0], limit=100)
    assert purged == 1
    with sessions._connect() as conn:
        remaining = conn.execute("SELECT COUNT(*) FROM attachments").fetchone()[0]
    assert remaining == 0
    # Late bind on purged att_b is also rejected.
    late_turn = sessions.add_turn(
        session.id,
        user_message="补测迟到绑定",
        facts={},
        rule_matches=[],
        response={"status": "need_more_facts"},
        now=clock[0],
    )
    with pytest.raises(AttachmentStateConflictError):
        attachments.bind_reserved(
            res_b,
            session_id=session.id,
            turn_id=late_turn.id,
            expected_ids=[att_b.id],
            reservation_owner=owner_b,
            now=clock[0],
        )


def test_late_attachment_bind_rejected_on_wrong_owner_or_expired_lease(
    tmp_path: Path,
) -> None:
    clock = [NOW]
    sessions = SessionStore(tmp_path / "app.db", now=lambda: clock[0])
    sessions.initialize()
    attachments = AttachmentStore(
        sessions,
        draft_ttl_seconds=3600,
        now=lambda: clock[0],
    )
    att = _confirmed_attachment(attachments, now=clock[0])
    session = sessions.create_session(now=clock[0])
    turn = sessions.add_turn(
        session.id,
        user_message="测试绑定",
        facts={},
        rule_matches=[],
        response={"status": "need_more_facts"},
        now=clock[0],
    )

    res_a = attachments.reserve(
        [att.id],
        reservation_owner="owner-a",
        lease_seconds=60,
        now=clock[0],
    )

    # Wrong owner cannot bind even while lease is valid.
    with pytest.raises(AttachmentStateConflictError):
        attachments.bind_reserved(
            res_a,
            session_id=session.id,
            turn_id=turn.id,
            expected_ids=[att.id],
            reservation_owner="owner-b",
            now=clock[0] + timedelta(seconds=10),
        )

    # Once lease expires, even the original owner's late bind is rejected before cleanup runs.
    clock[0] = NOW + timedelta(seconds=60)
    with pytest.raises(AttachmentStateConflictError):
        attachments.bind_reserved(
            res_a,
            session_id=session.id,
            turn_id=turn.id,
            expected_ids=[att.id],
            reservation_owner="owner-a",
            now=clock[0],
        )

    # A fresh holder can reclaim the expired reservation; old holder's late release cannot touch it.
    res_b = attachments.reserve(
        [att.id],
        reservation_owner="owner-b",
        lease_seconds=120,
        now=clock[0],
    )
    assert attachments.release(res_a, reservation_owner="owner-a", now=clock[0]) == 0
    assert attachments.release(res_b, reservation_owner="owner-a", now=clock[0]) == 0

    bound = attachments.bind_reserved(
        res_b,
        session_id=session.id,
        turn_id=turn.id,
        expected_ids=[att.id],
        reservation_owner="owner-b",
        now=clock[0] + timedelta(seconds=5),
    )
    assert len(bound) == 1
    assert bound[0].status == "bound"
    assert bound[0].reservation_id is None
    assert bound[0].reservation_owner is None
    assert bound[0].reserved_until is None


def test_legacy_sqlite_v7_migration_smoothly_adds_s02_columns_and_handles_null_lease(
    tmp_path: Path,
) -> None:
    from app.db.case_progress import SQLITE_ACTION_SCHEMA
    from app.db.letter_drafts import SQLITE_LETTER_SCHEMA
    from app.db.workbench import SQLITE_WORKBENCH_SCHEMA

    db_path = tmp_path / "legacy_v7.db"
    att_id = str(uuid4())
    res_id = str(uuid4())
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            "\n".join(
                (
                    BASE_SCHEMA_SQL,
                    ATTACHMENT_SCHEMA_SQL,
                    OWNER_SCHEMA_SQL,
                    "ALTER TABLE sessions ADD COLUMN case_metadata_json TEXT NOT NULL DEFAULT '{}';",
                    SQLITE_ACTION_SCHEMA,
                    SQLITE_LETTER_SCHEMA,
                    SQLITE_WORKBENCH_SCHEMA,
                    "PRAGMA user_version = 7;",
                )
            )
        )
        # Seed a legacy v7 confirmed row with an abandoned reservation (no reservation_owner / reserved_until).
        conn.execute(
            """
            INSERT INTO attachments (
                id, owner_id, status, original_name, media_type, size_bytes,
                sha256, page_count, extraction_method, extracted_blocks_json,
                confirmed_text, warnings_json, error_code, reservation_id,
                reserved_at, turn_position, created_at, updated_at, expires_at
            ) VALUES (
                ?, ?, 'confirmed', 'legacy.pdf', 'application/pdf', 100,
                ?, 1, 'direct_text', '[{"page_number":1,"block_index":0,"text":"旧文字","confidence":1.0}]',
                '旧文字', '[]', NULL, ?, ?, 0, ?, ?, ?
            )
            """,
            (
                att_id,
                LOCAL_DEVELOPMENT_OWNER_ID,
                "c" * 64,
                res_id,
                NOW.isoformat(),
                NOW.isoformat(),
                NOW.isoformat(),
                (NOW + timedelta(hours=1)).isoformat(),
            ),
        )

    store = SessionStore(db_path, now=lambda: NOW + timedelta(minutes=10))
    store.initialize()
    attachments = AttachmentStore(
        store,
        reservation_lease_seconds=300,
        now=lambda: NOW + timedelta(minutes=10),
    )

    with sqlite3.connect(db_path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 12
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(attachments)").fetchall()
        }
        assert {"reservation_owner", "reserved_until"} <= cols

    # Legacy row with NULL reserved_until is readable and reclaimed after legacy lease cutoff.
    loaded = attachments.get(att_id, now=NOW + timedelta(minutes=10))
    assert loaded.reservation_id == res_id
    assert loaded.reservation_owner is None
    assert loaded.reserved_until is None

    assert attachments.release_expired_reservations(now=NOW + timedelta(minutes=10)) == 1
    released = attachments.get(att_id, now=NOW + timedelta(minutes=10))
    assert released.reservation_id is None
    attachments.delete(att_id, now=NOW + timedelta(minutes=10))
    assert attachments.get_optional(att_id, now=NOW + timedelta(minutes=10)) is None


def test_postgres_attachment_lease_sql_contracts_and_cleanup_reclamation() -> None:
    assert {"reservation_owner", "reserved_until"} <= set(
        consultation_attachments.c.keys()
    )
    assert "consultation_idempotency_claims" in metadata.tables
    assert {"owner_id", "idempotency_key", "session_id", "turn_id", "status", "claim_token", "lease_expires_at"} <= set(
        consultation_idempotency_claims.c.keys()
    )
    assert "request_sent" in set(quota_reservations.c.keys())

    # Verify PostgresCleanupStore releases expired leases and purges expired rows with expired leases.
    engine = _RecordingPgEngine()
    cleanup = PostgresCleanupStore(engine)  # type: ignore[arg-type]
    cleanup.purge_expired_attachments(cutoff=NOW, limit=25)
    assert len(engine.statements) == 2
    release_sql, _ = engine.statements[0]
    delete_sql, _ = engine.statements[1]
    assert "UPDATE consultation_attachments" in release_sql
    assert "reserved_until" in release_sql
    assert "reservation_owner" in release_sql
    assert "DELETE FROM consultation_attachments" in delete_sql
    assert "reservation_id IS NULL" in delete_sql
    assert "reserved_until" in delete_sql

    # Verify PostgresApplicationStore.release_expired_reservations compiles cleanly.
    pg_store = PostgresApplicationStore(engine, now=lambda: NOW)  # type: ignore[arg-type]
    pg_store.release_expired_reservations(owner_id=LOCAL_DEVELOPMENT_OWNER_ID, now=NOW, limit=10)
    reclaim_sql, _ = engine.statements[-1]
    assert "UPDATE consultation_attachments" in reclaim_sql
    assert "reserved_until" in reclaim_sql
    assert "reservation_owner" in reclaim_sql


# ---------------------------------------------------------------------------
# 2. [P0 #2B + Pre-Call Claim] Deletion Terminal State & Concurrent Double-Spend
# ---------------------------------------------------------------------------


def test_deleted_session_idempotency_key_never_recreates_session_or_collides_with_outbox(
    tmp_path: Path,
) -> None:
    llm_calls = 0

    class CountingProvider(FakeProvider):
        async def compose_grounded_answer(self, *args, **kwargs):
            nonlocal llm_calls
            llm_calls += 1
            return await super().compose_grounded_answer(*args, **kwargs)

    pipeline, store = make_pipeline(tmp_path, provider=CountingProvider())
    key = str(uuid4())
    headers = {"Idempotency-Key": key}

    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        first = client.post("/api/consult", json={"message": FIRST_MESSAGE}, headers=headers)
        assert first.status_code == 200
        session_id = first.json()["session_id"]
        assert llm_calls == 1

        deleted = client.delete(f"/api/sessions/{session_id}")
        assert deleted.status_code == 204
        assert store.get_session(session_id) is None
        assert store.is_session_deleted(session_id) is True

        # Reusing the same Idempotency-Key after physical deletion must NOT recreate session_id
        # on either JSON or SSE endpoint, and must NOT invoke the LLM.
        retry_json = client.post("/api/consult", json={"message": FIRST_MESSAGE}, headers=headers)
        assert retry_json.status_code == 409
        assert retry_json.json()["detail"]["code"] == "consultation_session_deleted"

        retry_sse = client.post("/api/consult/stream", json={"message": FIRST_MESSAGE}, headers=headers)
        assert retry_sse.status_code == 409
        assert retry_sse.json()["detail"]["code"] == "consultation_session_deleted"

        assert client.get(f"/api/consult/result/{key}").status_code == 404
        assert store.get_session(session_id) is None
        assert store.list_sessions() == []
        assert llm_calls == 1

    # Direct create_session with a deleted session_id is also refused at repository layer.
    with pytest.raises(ConsultationSessionDeletedError):
        store.create_session(session_id=session_id, reuse_existing=True)


def test_postgres_deletion_outbox_blocks_session_recreation_and_idempotency_claim() -> None:
    session_id = str(uuid4())
    turn_id = str(uuid4())
    key = str(uuid4())

    def handler(sql: str, bound: dict[str, Any]) -> _SqlResult:
        del bound
        if "FROM consultation_deletion_outbox" in sql:
            return _SqlResult(rows=[(session_id,)])
        return _SqlResult(rows=[])

    engine = _RecordingPgEngine(handler=handler)
    pg_store = PostgresApplicationStore(engine, now=lambda: NOW)  # type: ignore[arg-type]

    # 1. create_session checks consultation_deletion_outbox before inserting and raises 409 error.
    with pytest.raises(ConsultationSessionDeletedError):
        pg_store.create_session(
            owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
            session_id=session_id,
            reuse_existing=True,
        )
    assert any("consultation_deletion_outbox" in sql for sql, _ in engine.statements)
    assert not any("INSERT INTO consultation_sessions" in sql for sql, _ in engine.statements)

    # 2. claim_consultation_idempotency detects outbox record and returns outcome == 'deleted'.
    engine.statements.clear()
    claim = pg_store.claim_consultation_idempotency(
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
        idempotency_key=key,
        session_id=session_id,
        turn_id=turn_id,
        now=NOW,
    )
    assert claim.outcome == "deleted"
    assert any("consultation_deletion_outbox" in sql for sql, _ in engine.statements)
    assert any("UPDATE consultation_idempotency_claims" in sql for sql, _ in engine.statements)


@pytest.mark.parametrize(
    ("first_mode", "second_mode"),
    [
        ("json", "json"),
        ("sse", "sse"),
        ("json", "sse"),
        ("sse", "json"),
    ],
)
def test_concurrent_same_idempotency_key_json_and_sse_calls_llm_only_once(
    tmp_path: Path,
    first_mode: str,
    second_mode: str,
) -> None:
    async def scenario() -> None:
        entered = asyncio.Event()
        gate = asyncio.Event()
        compose_calls = 0

        class GatedCountingProvider(FakeProvider):
            async def compose_grounded_answer(self, *args, **kwargs):
                nonlocal compose_calls
                compose_calls += 1
                entered.set()
                await gate.wait()
                return await super().compose_grounded_answer(*args, **kwargs)

        pipeline, store = make_pipeline(tmp_path, provider=GatedCountingProvider())
        app = create_app(pipeline.settings, pipeline=pipeline)
        headers = {"Idempotency-Key": str(uuid4())}
        url1 = "/api/consult/stream" if first_mode == "sse" else "/api/consult"
        url2 = "/api/consult/stream" if second_mode == "sse" else "/api/consult"

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=ORIGIN,
        ) as client:
            first_task = asyncio.create_task(
                client.post(url1, json={"message": FIRST_MESSAGE}, headers=headers)
            )
            try:
                await asyncio.wait_for(entered.wait(), timeout=2.0)
                second = await client.post(
                    url2,
                    json={"message": FIRST_MESSAGE},
                    headers=headers,
                )
                assert second.status_code == 409
                assert second.json()["detail"]["code"] == "consultation_in_progress"
                assert compose_calls == 1
                gate.set()
                first = await first_task
            finally:
                gate.set()
                if not first_task.done():
                    first_task.cancel()
                    await asyncio.gather(first_task, return_exceptions=True)

            assert first.status_code == 200
            if first_mode == "sse":
                event_name, first_payload = parse_events(first.text)[-1]
                assert event_name == "result"
            else:
                first_payload = first.json()

            # After completion, replay returns the identical result without calling LLM again.
            replay = await client.post(
                url2,
                json={"message": FIRST_MESSAGE},
                headers=headers,
            )
            assert replay.status_code == 200
            if second_mode == "sse":
                event_name, replay_payload = parse_events(replay.text)[-1]
                assert event_name == "result"
            else:
                replay_payload = replay.json()

        assert compose_calls == 1
        assert replay_payload == first_payload
        assert len(store.list_sessions()) == 1

    run(scenario())


def test_failed_consult_releases_idempotency_claim_and_expired_claim_reclaims(
    tmp_path: Path,
) -> None:
    should_fail = True
    calls = 0

    class FlakyProvider(FakeProvider):
        content_review_enabled = True

        async def compose_grounded_answer(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            if should_fail:
                raise ContentReviewRequired(
                    [
                        {
                            "category": "unsupported_fact",
                            "excerpt": "",
                            "question": "请补充事实",
                        }
                    ]
                )
            return await super().compose_grounded_answer(*args, **kwargs)

    pipeline, store = make_pipeline(tmp_path, provider=FlakyProvider())
    key = str(uuid4())
    headers = {"Idempotency-Key": key}

    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        failed = client.post("/api/consult", json={"message": FIRST_MESSAGE}, headers=headers)
        assert failed.status_code == 422
        assert calls == 1

        # Claim was released on pre-commit failure, so retry with the same key succeeds.
        should_fail = False
        retried = client.post("/api/consult", json={"message": FIRST_MESSAGE}, headers=headers)
        assert retried.status_code == 200
        assert calls == 2

    # Hard-crash lease expiry: an abandoned in_flight claim can be reclaimed once lease expires.
    clock = [NOW]
    lease_store = SessionStore(tmp_path / "lease.db", now=lambda: clock[0])
    lease_store.initialize()
    k2 = str(uuid4())
    s2 = str(uuid4())
    t2 = str(uuid4())
    first_claim = lease_store.claim_consultation_idempotency(
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
        idempotency_key=k2,
        session_id=s2,
        turn_id=t2,
        lease_seconds=30,
        now=clock[0],
    )
    assert first_claim.outcome == "claimed"

    # Active lease rejects competing claim.
    competing = lease_store.claim_consultation_idempotency(
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
        idempotency_key=k2,
        session_id=s2,
        turn_id=t2,
        lease_seconds=30,
        now=clock[0] + timedelta(seconds=15),
    )
    assert competing.outcome == "in_flight"

    # Expired lease is atomically reclaimed by a new holder.
    reclaimed = lease_store.claim_consultation_idempotency(
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
        idempotency_key=k2,
        session_id=s2,
        turn_id=t2,
        lease_seconds=30,
        now=clock[0] + timedelta(seconds=31),
    )
    assert reclaimed.outcome == "claimed"
    assert reclaimed.claim_token != first_claim.claim_token

    # Stale holder releasing with old token must NOT evict the new holder's claim.
    assert (
        lease_store.release_consultation_idempotency(
            owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
            idempotency_key=k2,
            claim_token=first_claim.claim_token,
        )
        is False
    )
    still_held = lease_store.claim_consultation_idempotency(
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
        idempotency_key=k2,
        session_id=s2,
        turn_id=t2,
        lease_seconds=30,
        now=clock[0] + timedelta(seconds=40),
    )
    assert still_held.outcome == "in_flight"

    # Direct pipeline.consult also rejects in_flight claims with 409 error.
    pipeline_direct, _ = make_pipeline(tmp_path / "direct")
    k3 = uuid4()
    s3, t3 = pipeline_direct._request_ids(LOCAL_DEVELOPMENT_OWNER_ID, k3, None)
    pipeline_direct.store.claim_consultation_idempotency(
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
        idempotency_key=str(k3),
        session_id=s3,
        turn_id=t3,
        lease_seconds=60,
    )
    with pytest.raises(ConsultationInProgressError):
        run(pipeline_direct.consult(message=FIRST_MESSAGE, request_key=k3))


# ---------------------------------------------------------------------------
# 3. [P0 #3] cost_unknown -> Platform Risk Hold & Billing Reconciliation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["sse_eof", "json_missing_usage", "sse_partial_usage"])
def test_cost_unknown_holds_platform_budget_without_billing_user_and_supports_reconciliation(
    mode: str,
) -> None:
    limit = 60_000
    quota = QuotaService(
        InMemoryQuotaStore(),
        registered_daily_token_limit=limit,
        platform_daily_token_limit=limit,
    )
    packet = _sample_packet()

    class _Stream(httpx.AsyncByteStream):
        def __init__(self, chunks: list[bytes]) -> None:
            self._chunks = chunks

        async def __aiter__(self) -> AsyncIterator[bytes]:
            for chunk in self._chunks:
                yield chunk

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        if mode == "sse_eof":
            frame = f"data: {json.dumps({'choices': [{'delta': {'content': '部分内容'}}]}, ensure_ascii=False)}\n\n".encode()
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=_Stream([frame]),
            )
        if mode == "sse_partial_usage":
            body = json.dumps(
                {
                    "direct_reply": "可以先书面沟通并核对相关依据。",
                    "actions": ["向商家书面确认延迟原因"],
                    "evidence": ["保存沟通截图"],
                    "next_question": None,
                    "used_statute_ids": [],
                    "letter_body": None,
                },
                ensure_ascii=False,
            )
            frames = [
                f"data: {json.dumps({'choices': [{'delta': {'content': body}}]}, ensure_ascii=False)}\n\n".encode(),
                f"data: {json.dumps({'choices': [], 'usage': {'prompt_tokens': 50}})}\n\n".encode(),
                b"data: [DONE]\n\n",
            ]
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=_Stream(frames),
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "{}"}}]},
        )

    async def exercise() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            trust_env=False,
        ) as client:
            provider = DeepSeekProvider(
                api_key="synthetic",
                client=client,
                max_retries=0,
                platform_quota=quota,
            )
            with token_quota_scope(quota, "user-unknown-cost"):
                if mode == "sse_eof":
                    with pytest.raises(ProviderError):
                        await provider.compose_grounded_answer(packet)
                elif mode == "sse_partial_usage":
                    result = await provider.compose_grounded_answer(packet)
                    assert result.usage.accounting_complete is False
                else:
                    _, usage, _ = await provider._request({"messages": [], "max_tokens": 128})
                    assert usage.accounting_complete is False

    run(exercise())

    # User side: NEVER billed conservative estimate, and NOT locked out by reserved tokens.
    user_status = quota.registered_status("user-unknown-cost")
    assert user_status.used_tokens == 0
    assert user_status.reserved_tokens == 0
    assert user_status.remaining_tokens == limit

    # Platform side: reserved budget stays held as reconcile_pending, NOT leaked back.
    pending = quota.list_reconcile_pending()
    assert len(pending) == 1
    hold = pending[0]
    assert hold.status == "reconcile_pending"
    assert hold.request_sent is True
    assert hold.amount > 0
    assert quota.platform_reconcile_pending_tokens() == hold.amount
    assert quota.platform_remaining_tokens() == limit - hold.amount

    # Ordinary refund/settle cannot silently bypass reconciliation closure.
    assert quota.refund(hold.id).status == "reconcile_pending"
    assert quota.settle_tokens(hold.id, 10).status == "reconcile_pending"
    assert quota.platform_remaining_tokens() == limit - hold.amount

    # Admin/billing reconciliation settles actual platform tokens and releases over-reserved hold.
    closed = quota.reconcile_unknown_cost(hold.id, actual_tokens=350)
    assert closed.status == "succeeded"
    assert closed.amount == 350
    assert quota.platform_reconcile_pending_tokens() == 0
    assert quota.platform_remaining_tokens() == limit - 350
    # User quota remains untouched (never double-decremented or mischarged).
    user_after = quota.registered_status("user-unknown-cost")
    assert (user_after.used_tokens, user_after.reserved_tokens, user_after.remaining_tokens) == (0, 0, limit)
    # Reconciling again is idempotent.
    assert quota.reconcile_unknown_cost(hold.id, actual_tokens=0).status == "succeeded"
    assert quota.platform_remaining_tokens() == limit - 350


def test_not_sent_failure_refunds_both_user_and_platform_fully() -> None:
    limit = 60_000
    quota = QuotaService(
        InMemoryQuotaStore(),
        registered_daily_token_limit=limit,
        platform_daily_token_limit=limit,
    )
    executor = BoundedExecutor(name="not-sent-test", max_concurrency=1, max_waiting=0)

    def fail_connect(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("cannot connect", request=request)

    async def exercise() -> None:
        # 1. ConnectError before request reaches upstream -> full refund.
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(fail_connect),
            trust_env=False,
        ) as client:
            provider = DeepSeekProvider(
                api_key="synthetic",
                client=client,
                max_retries=0,
                platform_quota=quota,
            )
            with token_quota_scope(quota, "user-not-sent"):
                with pytest.raises(ProviderError):
                    await provider._request({"messages": [], "max_tokens": 128})

        # 2. Executor busy before send -> full refund.
        started = asyncio.Event()
        release = asyncio.Event()

        async def occupy() -> None:
            started.set()
            await release.wait()

        holder = asyncio.create_task(executor.run(occupy, total_timeout_seconds=5.0))
        await started.wait()
        try:
            provider = DeepSeekProvider(
                api_key="synthetic",
                executor=executor,
                max_retries=0,
                platform_quota=quota,
            )
            with token_quota_scope(quota, "user-not-sent"):
                with pytest.raises(ProviderError):
                    await provider.compose_grounded_answer(_sample_packet())
        finally:
            release.set()
            await holder

    run(exercise())
    assert quota.list_reconcile_pending() == []
    assert quota.platform_reconcile_pending_tokens() == 0
    assert quota.platform_remaining_tokens() == limit
    user_status = quota.registered_status("user-not-sent")
    assert (user_status.used_tokens, user_status.reserved_tokens, user_status.remaining_tokens) == (0, 0, limit)


def test_stale_recovery_holds_sent_token_reservations_on_platform_and_refunds_unsent() -> None:
    store = InMemoryQuotaStore()
    quota = QuotaService(
        store,
        registered_daily_token_limit=100_000,
        platform_daily_token_limit=100_000,
        now=lambda: NOW,
    )

    unsent = quota.reserve_tokens(user_id="user-a", tokens=10_000)
    sent = quota.reserve_tokens(user_id="user-b", tokens=25_000)
    quota.mark_request_sent(sent.id)

    assert quota.platform_remaining_tokens() == 65_000
    assert quota.registered_status("user-a").reserved_tokens == 10_000
    assert quota.registered_status("user-b").reserved_tokens == 25_000

    # Simulate process restart / CleanupJob after stale_after (5 minutes).
    recovered = quota.recover_stale(now=NOW + timedelta(minutes=10), limit=50)
    assert recovered == 2

    # Unsent reservation: fully refunded on both user and platform.
    assert store.get_reservation(unsent.id).status == "refunded"
    assert quota.registered_status("user-a").remaining_tokens == 100_000

    # Sent reservation: moved to reconcile_pending — platform keeps 25,000 held,
    # while user-b's reservation is released so user-b is not permanently locked out.
    sent_after = store.get_reservation(sent.id)
    assert sent_after.status == "reconcile_pending"
    assert sent_after.amount == 25_000
    user_b = quota.registered_status("user-b")
    assert (user_b.used_tokens, user_b.reserved_tokens, user_b.remaining_tokens) == (0, 0, 100_000)
    assert quota.platform_reconcile_pending_tokens() == 25_000
    assert quota.platform_remaining_tokens() == 75_000

    # Billing reconciliation with 0 actual tokens (confirmed unbilled) releases platform hold.
    closed = quota.reconcile_unknown_cost(sent.id, actual_tokens=0)
    assert closed.status == "refunded"
    assert quota.platform_reconcile_pending_tokens() == 0
    assert quota.platform_remaining_tokens() == 100_000


def test_postgres_quota_store_unknown_cost_hold_reconcile_and_stale_recovery_sql_contracts() -> None:
    res_id = str(uuid4())
    user_bucket_id = str(uuid4())
    platform_bucket_id = str(uuid4())
    state = {"status": "reserved", "amount": 12_000, "request_sent": True}

    def handler(sql: str, bound: dict[str, Any]) -> _SqlResult:
        del bound
        if "SELECT quota_reservations.id, quota_reservations.unit, quota_reservations.request_sent" in sql:
            return _SqlResult(
                rows=[{"id": res_id, "unit": "tokens", "request_sent": True}]
            )
        if "SELECT quota_reservations.id, quota_reservations.kind" in sql:
            return _SqlResult(
                rows=[
                    {
                        "id": res_id,
                        "kind": "registered",
                        "subject_id": "user-pg",
                        "logical_call_id": str(uuid4()),
                        "status": state["status"],
                        "unit": "tokens",
                        "amount": state["amount"],
                        "request_sent": state["request_sent"],
                        "created_at": NOW,
                        "updated_at": NOW,
                    }
                ]
            )
        if "FROM quota_buckets JOIN quota_reservation_buckets" in sql:
            return _SqlResult(
                rows=[
                    {
                        "id": user_bucket_id,
                        "bucket_type": "registered_token_day",
                        "subject_key": "user-pg",
                        "period_key": "2026-12-02",
                    },
                    {
                        "id": platform_bucket_id,
                        "bucket_type": "registered_token_day",
                        "subject_key": "platform",
                        "period_key": "2026-12-02",
                    },
                ]
            )
        if "coalesce(sum(quota_reservations.amount)" in sql:
            return _SqlResult(rows=[(12_000,)])
        return _SqlResult(rows=[])

    engine = _RecordingPgEngine(handler=handler)
    pg_quota = PostgresQuotaStore(engine)  # type: ignore[arg-type]

    # 1. Transition to reconcile_pending updates ONLY the non-platform bucket (user bucket).
    held = pg_quota.transition(res_id, target="reconcile_pending", now=NOW)
    assert held.status == "reconcile_pending"
    assert held.amount == 12_000
    bucket_updates = [
        (sql, bound)
        for sql, bound in engine.statements
        if sql.startswith("UPDATE quota_buckets")
    ]
    assert len(bucket_updates) == 1
    assert user_bucket_id in bucket_updates[0][1].values()
    assert platform_bucket_id not in bucket_updates[0][1].values()

    # 2. Reconcile updates ONLY the platform bucket (never double-subtracts user bucket).
    state["status"] = "reconcile_pending"
    engine.statements.clear()
    reconciled = pg_quota.reconcile(res_id, actual_tokens=400, now=NOW)
    assert reconciled.status == "succeeded"
    assert reconciled.amount == 400
    bucket_updates = [
        (sql, bound)
        for sql, bound in engine.statements
        if sql.startswith("UPDATE quota_buckets")
    ]
    assert len(bucket_updates) == 1
    assert platform_bucket_id in bucket_updates[0][1].values()
    assert user_bucket_id not in bucket_updates[0][1].values()

    # 3. Stale recovery selects request_sent and routes sent token reservations to reconcile_pending.
    state["status"] = "reserved"
    engine.statements.clear()
    recovered = pg_quota.recover_stale(
        cutoff=NOW + timedelta(minutes=10),
        now=NOW + timedelta(minutes=10),
        limit=10,
    )
    assert recovered == 1
    assert any("request_sent" in sql for sql, _ in engine.statements)
    assert any(
        sql.startswith("UPDATE quota_reservations")
        and "reconcile_pending" in bound.values()
        for sql, bound in engine.statements
    )


# ---------------------------------------------------------------------------
# 4. Production Readiness Revision Guard & Multi-User Startup Recovery
# ---------------------------------------------------------------------------


def test_supported_database_revisions_matches_alembic_head_and_probe_database_passes(
    tmp_path: Path,
) -> None:
    from types import SimpleNamespace
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from app.api import health as health_api
    from app.db.engine import (
        MigrationVersionError,
        SUPPORTED_DATABASE_REVISIONS,
        probe_database,
    )

    project_root = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(project_root / "alembic.ini"))
    script = ScriptDirectory.from_config(alembic_cfg)
    heads = script.get_heads()
    assert heads == ["20261204_0017"]
    assert set(heads) == set(SUPPORTED_DATABASE_REVISIONS)

    def _make_probe_engine(version_num: str) -> _RecordingPgEngine:
        def handler(sql: str, bound: dict[str, Any]) -> _SqlResult:
            del bound
            if "alembic_version" in sql:
                return _SqlResult(rows=[(version_num,)])
            return _SqlResult(rows=[(1,)])

        return _RecordingPgEngine(handler=handler)

    # Current Alembic head passes probe_database and production readiness check.
    head_engine = _make_probe_engine("20261204_0017")
    assert (
        probe_database(
            head_engine,  # type: ignore[arg-type]
            supported_revisions=set(SUPPORTED_DATABASE_REVISIONS),
        )
        == "20261204_0017"
    )

    health_api.clear_readiness_cache()
    pipeline, _ = make_pipeline(tmp_path)
    prod_settings = pipeline.settings.model_copy(
        update={"deployment_mode": "production"}
    )
    prod_app = SimpleNamespace(state=SimpleNamespace(database_engine=head_engine))
    checks = health_api._readiness_checks(
        SimpleNamespace(app=prod_app),  # type: ignore[arg-type]
        prod_settings,
    )
    assert checks["session_database"] == "ok"

    # Stale or unknown future revisions fail closed with MigrationVersionError.
    for bad_revision in ("20261202_0013", "20261113_0012", "20990101_9999"):
        bad_engine = _make_probe_engine(bad_revision)
        with pytest.raises(MigrationVersionError):
            probe_database(
                bad_engine,  # type: ignore[arg-type]
                supported_revisions=set(SUPPORTED_DATABASE_REVISIONS),
            )
        bad_app = SimpleNamespace(state=SimpleNamespace(database_engine=bad_engine))
        bad_checks = health_api._readiness_checks(
            SimpleNamespace(app=bad_app),  # type: ignore[arg-type]
            prod_settings,
        )
        assert bad_checks["session_database"] == "unavailable"


def test_startup_service_recover_reclaims_multi_user_expired_reservations_and_preserves_single_owner_isolation(
    tmp_path: Path,
    project_attachment_temp_dir: Path,
) -> None:
    from app.attachments.errors import AttachmentNotFoundError

    clock = [NOW]
    sessions = SessionStore(tmp_path / "multi_user.db", now=lambda: clock[0])
    sessions.initialize()
    attachments = AttachmentStore(
        sessions,
        draft_ttl_seconds=3600,
        now=lambda: clock[0],
    )
    service = AttachmentService(
        attachments,
        temp_dir=project_attachment_temp_dir,
        max_file_bytes=10 * 1024 * 1024,
        max_pdf_pages=20,
        max_image_pixels=25_000_000,
        max_extracted_chars=200_000,
        low_confidence_threshold=0.75,
        extraction_timeout_seconds=5,
    )

    user_a = str(uuid4())
    user_b = str(uuid4())
    assert user_a != LOCAL_DEVELOPMENT_OWNER_ID
    assert user_b != LOCAL_DEVELOPMENT_OWNER_ID

    att_a_expired = _confirmed_attachment(
        attachments, owner_id=user_a, text="用户A过期预留", now=clock[0]
    )
    att_a_active = _confirmed_attachment(
        attachments, owner_id=user_a, text="用户A活跃预留", now=clock[0]
    )
    att_a_processing = attachments.create_processing(
        owner_id=user_a,
        original_name="a-processing.pdf",
        media_type="application/pdf",
        size_bytes=128,
        sha256="d" * 64,
        now=clock[0],
    )
    att_b_expired = _confirmed_attachment(
        attachments, owner_id=user_b, text="用户B过期预留", now=clock[0]
    )

    attachments.reserve(
        [att_a_expired.id],
        owner_id=user_a,
        reservation_owner="crash-worker-a",
        lease_seconds=60,
        now=clock[0],
    )
    res_a_active = attachments.reserve(
        [att_a_active.id],
        owner_id=user_a,
        reservation_owner="live-worker-a",
        lease_seconds=300,
        now=clock[0],
    )
    res_b_expired = attachments.reserve(
        [att_b_expired.id],
        owner_id=user_b,
        reservation_owner="crash-worker-b",
        lease_seconds=60,
        now=clock[0],
    )

    # Advance past 60s lease (active 300s lease still valid).
    clock[0] = NOW + timedelta(seconds=61)

    # 1. Explicit single-owner recovery strictly isolates to user_a and never touches user_b.
    scoped_recovered, _ = service.recover(owner_id=user_a, now=clock[0], limit=100)
    assert scoped_recovered == 2  # att_a_processing + att_a_expired
    assert attachments.get(att_a_processing.id, owner_id=user_a, now=clock[0]).status == "failed"
    assert attachments.get(att_a_expired.id, owner_id=user_a, now=clock[0]).reservation_id is None
    assert attachments.get(att_a_active.id, owner_id=user_a, now=clock[0]).reservation_id == res_a_active
    assert attachments.get(att_b_expired.id, owner_id=user_b, now=clock[0]).reservation_id == res_b_expired
    # Single-user delete strictly isolates by owner_id.
    with pytest.raises(AttachmentNotFoundError):
        service.delete(att_b_expired.id, owner_id=user_a, now=clock[0])

    # 2. Re-reserve att_a_expired with another short lease, then simulate process restart
    #    calling service.recover(limit=100) (default owner_id=None, matching app/main.py).
    attachments.reserve(
        [att_a_expired.id],
        owner_id=user_a,
        reservation_owner="crash-worker-a2",
        lease_seconds=30,
        now=clock[0],
    )
    clock[0] = clock[0] + timedelta(seconds=31)

    global_recovered, _ = service.recover(now=clock[0], limit=100)
    assert global_recovered == 2  # user_a + user_b expired reservations
    assert attachments.get(att_a_expired.id, owner_id=user_a, now=clock[0]).reservation_id is None
    assert attachments.get(att_b_expired.id, owner_id=user_b, now=clock[0]).reservation_id is None
    # Active unexpired reservation remains protected.
    assert attachments.get(att_a_active.id, owner_id=user_a, now=clock[0]).reservation_id == res_a_active

    # Both regular users can now delete their recovered attachments cleanly.
    service.delete(att_a_expired.id, owner_id=user_a, now=clock[0])
    service.delete(att_b_expired.id, owner_id=user_b, now=clock[0])
    assert attachments.get_optional(att_a_expired.id, owner_id=user_a, now=clock[0]) is None
    assert attachments.get_optional(att_b_expired.id, owner_id=user_b, now=clock[0]) is None

    # 3. PostgreSQL SQL contract: global startup recover(limit=100) omits owner_id filter;
    #    single-owner recover(owner_id=user_a) includes consultation_attachments.owner_id filter.
    pg_engine = _RecordingPgEngine()
    pg_store = PostgresApplicationStore(pg_engine, now=lambda: clock[0])  # type: ignore[arg-type]
    pg_service = AttachmentService(
        pg_store,
        temp_dir=project_attachment_temp_dir,
        max_file_bytes=10 * 1024 * 1024,
        max_pdf_pages=20,
        max_image_pixels=25_000_000,
        max_extracted_chars=200_000,
        low_confidence_threshold=0.75,
        extraction_timeout_seconds=5,
    )
    pg_service.recover(now=clock[0], limit=100)
    assert len(pg_engine.statements) == 2
    pg_fail_global, pg_release_global = pg_engine.statements
    assert "UPDATE consultation_attachments" in pg_fail_global[0]
    assert "owner_id =" not in pg_fail_global[0]
    assert "UPDATE consultation_attachments" in pg_release_global[0]
    assert "reserved_until" in pg_release_global[0]
    assert "owner_id =" not in pg_release_global[0]

    pg_engine.statements.clear()
    pg_service.recover(owner_id=user_a, now=clock[0], limit=100)
    assert len(pg_engine.statements) == 2
    pg_fail_scoped, pg_release_scoped = pg_engine.statements
    assert "owner_id =" in pg_fail_scoped[0]
    assert user_a in pg_fail_scoped[1].values()
    assert "owner_id =" in pg_release_scoped[0]
    assert user_a in pg_release_scoped[1].values()
