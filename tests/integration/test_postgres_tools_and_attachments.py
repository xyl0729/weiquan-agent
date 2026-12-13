from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from argon2.low_level import Type
from fastapi.testclient import TestClient

from app.agent.models import UsageInfo
from app.attachments.models import ExtractionBlock, ExtractionResult
from app.attachments.service import AttachmentService
from app.auth.dependencies import get_auth_service, require_read_principal, require_write_principal
from app.auth.errors import AuthenticationFailedError, AuthRateLimitError, VerificationCodeInvalidError
from app.auth.passwords import PasswordManager
from app.auth.principal import RegisteredPrincipal
from app.auth.service import AuthService
from app.auth.store import PostgresAuthStore
from app.db.contracts import (
    AttachmentBindingCommand,
    ConsultationCommitCommand,
    SessionUpdateCommand,
    TurnWriteCommand,
)
from app.db.postgres import PostgresApplicationStore
from pydantic import SecretStr
from app.config import Settings
from app.deps import (
    get_attachment_service,
    get_consultation_pipeline,
    get_quota_service,
    get_session_history_service,
    get_session_store,
)
from app.history.service import SessionHistoryService
from app.limits.rate_limit import hash_client_identifier
from app.limits.reservations import PostgresQuotaStore, QuotaService
from app.main import create_app
from app.playbooks.registry import PlaybookRegistry
from app.privacy.policy import PrivacyPolicy
from app.providers.document_drafting import DocumentComposition
from app.providers.fake import FakeProvider
from app.providers.material_analysis import (
    AnalysisFinding,
    MaterialAnalysisComposition,
    SourceDescription,
)
from app.providers.material_crosscheck import CrossCheckComposition, CrossCheckIssue, SourceReference
from app.providers.practical_skills import SkillComposition, TimelineItem, TimelineProse
from tests.test_pipeline import make_pipeline


pytestmark = pytest.mark.integration
PROJECT_ROOT = Path(__file__).resolve().parents[2]
NOW = datetime.now(UTC).replace(microsecond=0)


class _AllToolsStubProvider(FakeProvider):
    name = "qwen"
    model = "qwen-postgres-test"

    async def generate_document(self, packet, **kwargs):
        del kwargs
        return DocumentComposition(
            facts=packet.facts,
            request=packet.request or "请按约定退还押金。",
            usage=UsageInfo(input_tokens=11, output_tokens=13),
        )

    async def analyze_materials(self, packet, **kwargs):
        del kwargs
        source = packet.sources[0]
        return MaterialAnalysisComposition(
            summary="已梳理所提交材料的核心日期与金额线索。",
            sources=[
                SourceDescription(
                    source_id=source.source_id,
                    title=source.name,
                    purpose="用于核对双方约定与履约记录。",
                    paragraphs=[p.index for p in source.paragraphs],
                )
            ],
            findings=[
                AnalysisFinding(
                    source_id=source.source_id,
                    paragraph=1,
                    kind="fact",
                    title="付款与退费线索",
                    explanation="材料记载了双方交易及待核对的履约约定。",
                    question="是否有补充沟通记录？",
                    suggestion="保留原始凭证并按时间顺序整理。",
                    statute_refs=[],
                )
            ],
            next_steps=["整理原件并核对关键日期。"],
            usage=UsageInfo(input_tokens=15, output_tokens=17),
        )

    async def crosscheck_materials(self, packet, **kwargs):
        del kwargs
        first, second = packet.sources[0], packet.sources[1]
        return CrossCheckComposition(
            summary="两份材料均围绕同一交易履约过程，可相互印证。",
            issues=[
                CrossCheckIssue(
                    kind="support",
                    title="交易背景一致",
                    explanation="两份材料共同反映双方存在约定与付款记录。",
                    question="是否存在后续书面变更？",
                    suggestion="核对两份材料的落款时间。",
                    references=[
                        SourceReference(source_id=first.source_id, paragraph=1),
                        SourceReference(source_id=second.source_id, paragraph=1),
                    ],
                )
            ],
            next_steps=["保留两份材料原件以便比对。"],
            usage=UsageInfo(input_tokens=19, output_tokens=21),
        )

    async def analyze_skill(self, packet, **kwargs):
        del kwargs
        source = packet.sources[0]
        return SkillComposition(
            analysis=TimelineProse(
                skill_id="timeline",
                summary="已按材料记载整理事件时间线。",
                items=[
                    TimelineItem(
                        date_text="2026年5月1日",
                        event="双方签订协议并支付款项。",
                        certainty="材料记载",
                        references=[
                            SourceReference(
                                source_id=source.source_id,
                                paragraph=1,
                            )
                        ],
                    )
                ],
                next_steps=["补充后续沟通时间点。"],
            ),
            usage=UsageInfo(input_tokens=23, output_tokens=25),
        )


def _upgrade_and_engine(database_url: str):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    return create_engine(database_url, pool_pre_ping=True)


def _create_confirmed_pg_attachment(
    store: PostgresApplicationStore,
    service: AttachmentService,
    *,
    owner_id: str,
    name: str,
    text: str,
) -> str:
    processing = store.create_processing(
        owner_id=owner_id,
        original_name=name,
        media_type="application/pdf",
        size_bytes=128,
        sha256="a" * 64,
    )
    extraction = ExtractionResult(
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
        warnings=(),
    )
    service.drafts.save(processing.id, extraction, owner_id=owner_id)
    store.save_extraction(processing.id, extraction, owner_id=owner_id)
    confirmed = service.confirm(processing.id, text, owner_id=owner_id)
    assert confirmed.status == "confirmed"
    return confirmed.id


def test_postgres_five_ai_tools_and_confirmed_bound_attachments_all_succeed(
    tmp_path: Path,
    project_attachment_temp_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = os.getenv("TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("TEST_POSTGRES_URL is not configured")

    import shutil
    from sqlalchemy import delete
    from app.db.tables import security_rate_limits, users

    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda path: shutil._ntuple_diskusage(
            total=100 * 1024**3,
            used=40 * 1024**3,
            free=60 * 1024**3,
        ),
    )

    engine = _upgrade_and_engine(database_url)
    pg_store = PostgresApplicationStore(engine, now=lambda: NOW)
    quota_service = QuotaService(PostgresQuotaStore(engine))
    owner_id = str(uuid4())
    session_token_id = str(uuid4())

    pipeline, _ = make_pipeline(tmp_path)
    pipeline.store = pg_store  # type: ignore[assignment]
    pipeline.attachments = pg_store  # type: ignore[assignment]
    pipeline.evidence_context.store = pg_store  # type: ignore[assignment]
    pipeline.provider = _AllToolsStubProvider()
    pipeline.usage_controls = {}

    attachment_service = AttachmentService(
        pg_store,
        temp_dir=project_attachment_temp_dir,
        max_file_bytes=10 * 1024 * 1024,
        max_pdf_pages=20,
        max_image_pixels=25_000_000,
        max_extracted_chars=200_000,
        low_confidence_threshold=0.75,
        extraction_timeout_seconds=15,
    )
    registry = PlaybookRegistry.from_directory(pipeline.settings.playbooks_path)
    history_service = SessionHistoryService(pg_store, registry)

    settings = Settings(
        _env_file=None,
        deployment_mode="production",
        database_url=SecretStr(database_url),
        public_base_url="https://weiquan.example.com",
        cors_origins="https://weiquan.example.com",
        cookie_secure=True,
        llm_provider="qwen",
        key_mode="server",
        qwen_api_key=SecretStr("fixture-qwen-key"),
        session_secret=SecretStr("s" * 40),
        ip_hmac_secret=SecretStr("i" * 40),
        aliyun_access_key_id=SecretStr("fixture-ak-id"),
        aliyun_access_key_secret=SecretStr("fixture-ak-secret"),
        directmail_account_name="notice@example.com",
        oss_endpoint="https://oss-cn-hangzhou.aliyuncs.com",
        oss_bucket="weiquan-private-fixture",
        deletion_manifest_recipient="age1productionfixture",
        privacy_policy_version="2026-11-24",
        statutes_db_path=pipeline.settings.statutes_db_path,
        attachment_temp_dir=project_attachment_temp_dir,
        log_dir=tmp_path / "prod-logs",
        backup_staging_dir=tmp_path / "prod-backup-staging",
        document_generation_attempt_limit_per_day=4,
    )
    app = create_app(settings, pipeline=pipeline)
    app.state.database_engine = engine
    app.state.application_store = pg_store
    app.state.session_store = pg_store
    app.state.attachment_store = pg_store
    app.state.attachment_service = attachment_service
    principal = RegisteredPrincipal(owner_id, session_token_id, "user")
    app.dependency_overrides[require_read_principal] = lambda: principal
    app.dependency_overrides[require_write_principal] = lambda: principal
    app.dependency_overrides[get_auth_service] = lambda: SimpleNamespace(
        requires_privacy_acceptance=lambda **kw: False
    )
    app.dependency_overrides[get_consultation_pipeline] = lambda: pipeline
    app.dependency_overrides[get_quota_service] = lambda: quota_service
    app.dependency_overrides[get_attachment_service] = lambda: attachment_service
    app.dependency_overrides[get_session_store] = lambda: pg_store
    app.dependency_overrides[get_session_history_service] = (
        lambda: history_service
    )

    try:
        with engine.begin() as connection:
            connection.execute(
                users.insert().values(id=owner_id, created_at=NOW)
            )
            connection.execute(
                delete(security_rate_limits).where(
                    security_rate_limits.c.window_started_at
                    == datetime(NOW.year, NOW.month, NOW.day, tzinfo=UTC)
                )
            )

        att_one = _create_confirmed_pg_attachment(
            pg_store,
            attachment_service,
            owner_id=owner_id,
            name="lease-v1.pdf",
            text="2026年5月1日签订房屋租赁合同，押金3000元，租期一年。",
        )
        att_two = _create_confirmed_pg_attachment(
            pg_store,
            attachment_service,
            owner_id=owner_id,
            name="lease-v2.pdf",
            text="2026年5月1日签订补充协议，押金3000元应在退房后七日内退还。",
        )
        att_bound = _create_confirmed_pg_attachment(
            pg_store,
            attachment_service,
            owner_id=owner_id,
            name="receipt.pdf",
            text="2026年5月1日转账凭证：已向房东支付押金3000元。",
        )

        # Verify OCR sidecar drafts were deleted on confirm and PG stores empty blocks.
        assert list(project_attachment_temp_dir.glob("*.ocr.json")) == []
        assert pg_store.get(att_one, owner_id=owner_id).extracted_blocks == ()

        # Bind att_bound through the real consultation pipeline in Postgres.
        consulted = asyncio.run(
            pipeline.consult(
                message="我退房了，房东扣了我3000元押金，租期一年，没有损坏房屋。",
                owner_id=owner_id,
                attachment_ids=[att_bound],
            )
        )
        session_id = consulted.session_id
        turn_id = consulted.turn_id
        assert pg_store.get(att_bound, owner_id=owner_id).status == "bound"

        with TestClient(app) as client:
            # B-P0-2: GET + re-PATCH confirmed attachment, GET bound attachment.
            get_confirmed = client.get(f"/api/attachments/{att_one}")
            assert get_confirmed.status_code == 200, get_confirmed.text
            assert get_confirmed.json()["status"] == "confirmed"
            assert get_confirmed.json()["blocks"] == []

            repatch = client.patch(
                f"/api/attachments/{att_one}",
                json={
                    "confirmed_text": (
                        "2026年5月1日签订房屋租赁合同，押金3000元，退房时无损坏应退还。"
                    )
                },
            )
            assert repatch.status_code == 200, repatch.text
            assert repatch.json()["status"] == "confirmed"
            assert repatch.json()["blocks"] == []

            get_bound = client.get(f"/api/attachments/{att_bound}")
            assert get_bound.status_code == 200, get_bound.text
            assert get_bound.json()["status"] == "bound"
            assert get_bound.json()["blocks"] == []

            # B-P0-2: Non-AI attachment-backed tools (review, contracts, compare, workbench).
            r_review = client.post(
                "/api/tools/materials/review",
                json={"attachment_ids": [att_one]},
            )
            assert r_review.status_code == 200, r_review.text

            r_contract_review = client.post(
                "/api/tools/contracts/review",
                json={"attachment_ids": [att_one]},
            )
            assert r_contract_review.status_code == 200, r_contract_review.text

            r_compare = client.post(
                "/api/tools/documents/compare",
                json={
                    "before": {"name": "初版", "attachment_id": att_one},
                    "after": {"name": "补充版", "attachment_id": att_two},
                },
            )
            assert r_compare.status_code == 200, r_compare.text

            r_workbench = client.put(
                f"/api/sessions/{session_id}/workbench",
                json={
                    "expected_latest_turn_id": turn_id,
                    "expected_revision": 0,
                    "evidence": [
                        {
                            "id": str(uuid4()),
                            "name": "押金转账凭证",
                            "status": "collected",
                            "purpose": "证明已支付押金3000元",
                            "notes": "已保存原件",
                            "attachment_id": att_bound,
                        }
                    ],
                    "reminders": [],
                    "timeline": [],
                    "claims": [],
                },
            )
            assert r_workbench.status_code == 200, r_workbench.text

            # B-P0-1 + B-P0-2: ALL 5 AI tool endpoints in PostgreSQL mode!
            r_doc = client.post(
                "/api/tools/documents/generate",
                json={
                    "kind": "refund_request",
                    "facts": "2026年5月1日支付押金3000元，已按期退房但对方未退还。",
                    "request": "请退还押金3000元。",
                },
            )
            assert r_doc.status_code == 200, r_doc.text

            r_mat = client.post(
                "/api/tools/materials/analyze",
                json={"attachment_ids": [att_one]},
            )
            assert r_mat.status_code == 200, r_mat.text

            r_con = client.post(
                "/api/tools/contracts/analyze",
                json={"attachment_ids": [att_two]},
            )
            assert r_con.status_code == 200, r_con.text

            r_cross = client.post(
                "/api/tools/materials/crosscheck",
                json={"attachment_ids": [att_one, att_two]},
            )
            assert r_cross.status_code == 200, r_cross.text

            r_skill = client.post(
                "/api/skills/analyze",
                json={
                    "skill_id": "timeline",
                    "attachment_ids": [att_one],
                },
            )
            assert r_skill.status_code == 200, r_skill.text

            # 5th material-analysis family call exceeds limit=4 -> durable Postgres HTTP 429.
            r_limited = client.post(
                "/api/tools/materials/analyze",
                json={"attachment_ids": [att_one]},
            )
            assert r_limited.status_code == 429, r_limited.text

        # Verify durable Postgres usage & daily rate limit counters.
        usage = pg_store.get_usage(
            day=NOW.date(),
            client_hash=hash_client_identifier("0.0.0.0"),
            provider="qwen",
        )
        assert usage is not None
        assert usage.request_count == 5
        assert usage.total_tokens == (11 + 13) + (15 + 17) + (15 + 17) + (19 + 21) + (23 + 25)
        assert usage.estimated_cost_usd is None

        doc_rate = pg_store.get_rate_limit(
            day=NOW.date(),
            client_hash=hash_client_identifier(f"document-generation:{owner_id}"),
        )
        mat_rate = pg_store.get_rate_limit(
            day=NOW.date(),
            client_hash=hash_client_identifier(f"material-analysis:{owner_id}"),
        )
        assert doc_rate is not None and doc_rate.request_count == 1
        assert mat_rate is not None and mat_rate.request_count == 5
    finally:
        with engine.begin() as connection:
            connection.execute(delete(users).where(users.c.id == owner_id))
            connection.execute(
                delete(security_rate_limits).where(
                    security_rate_limits.c.window_started_at
                    == datetime(NOW.year, NOW.month, NOW.day, tzinfo=UTC)
                )
            )
        engine.dispose()


def test_postgres_auth_takeover_and_otp_lockout_enforced_durably() -> None:
    database_url = os.getenv("TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("TEST_POSTGRES_URL is not configured")

    from sqlalchemy import delete, select
    from app.db.tables import auth_tokens, security_rate_limits, users

    engine = _upgrade_and_engine(database_url)
    store = PostgresAuthStore(engine)
    clock_state = {"now": NOW}

    class _Mailer:
        def __init__(self) -> None:
            self.codes: list[str] = []

        def send_verification(self, *, to_email: str, verification_code: str) -> None:
            del to_email
            self.codes.append(verification_code)

        def send_password_reset(self, *, to_email: str, reset_url: str) -> None:
            del to_email, reset_url

    class _Captcha:
        def verify(self, *, token: str, remote_ip: str) -> bool:
            del remote_ip
            return token == "captcha-ok"

    mailer = _Mailer()
    service = AuthService(
        store=store,
        passwords=PasswordManager(
            PasswordHasher(
                time_cost=1,
                memory_cost=8192,
                parallelism=1,
                hash_len=16,
                salt_len=16,
                type=Type.ID,
            )
        ),
        mailer=mailer,  # type: ignore[arg-type]
        captcha=_Captcha(),  # type: ignore[arg-type]
        policy=PrivacyPolicy(version="2026-11-24", text="测试隐私政策"),
        public_base_url="https://weiquan.example.test",
        rate_limit_secret=b"p" * 32,
        now=lambda: clock_state["now"],
    )
    takeover_email = f"takeover-{uuid4().hex[:8]}@example.com"
    otp_email = f"otp-{uuid4().hex[:8]}@example.com"

    try:
        # B-P1-6: Duplicate pending_verification registration replaces password & invalidates old code.
        service.register(
            email=takeover_email,
            password="AttackerPassword123!",
            captcha_token="captcha-ok",
            privacy_version="2026-11-24",
            privacy_accepted=True,
            client_key="198.51.100.1",
        )
        attacker_code = mailer.codes[-1]

        clock_state["now"] += timedelta(minutes=1)
        service.register(
            email=takeover_email,
            password="VictimPassword456!",
            captcha_token="captcha-ok",
            privacy_version="2026-11-24",
            privacy_accepted=True,
            client_key="198.51.100.2",
        )
        victim_code = mailer.codes[-1]

        with pytest.raises(VerificationCodeInvalidError):
            service.verify_email(
                email=takeover_email,
                code=attacker_code,
                client_key="198.51.100.2",
            )
        verified = service.verify_email(
            email=takeover_email,
            code=victim_code,
            client_key="198.51.100.2",
        )
        assert verified.status == "active"

        with pytest.raises(AuthenticationFailedError):
            service.login(
                email=takeover_email,
                password="AttackerPassword123!",
                client_key="198.51.100.1",
            )
        assert (
            service.login(
                email=takeover_email,
                password="VictimPassword456!",
                client_key="198.51.100.2",
            ).user.id
            == verified.id
        )

        # B-P1-7: 5 failed OTP attempts across distinct IPs lock/invalidate token in Postgres.
        service.register(
            email=otp_email,
            password="VictimPassword456!",
            captcha_token="captcha-ok",
            privacy_version="2026-11-24",
            privacy_accepted=True,
            client_key="203.0.113.1",
        )
        real_code = mailer.codes[-1]
        for offset in range(1, 6):
            wrong = f"{(int(real_code) + offset) % 1_000_000:06d}"
            with pytest.raises(VerificationCodeInvalidError):
                service.verify_email(
                    email=otp_email,
                    code=wrong,
                    client_key=f"203.0.113.{10 + offset}",
                )

        # Confirm token row is marked invalidated in Postgres auth_tokens.
        pending = store.get_user_by_email(otp_email)
        assert pending is not None
        with engine.connect() as connection:
            active_count = connection.execute(
                select(auth_tokens.c.id).where(
                    auth_tokens.c.user_id == pending.id,
                    auth_tokens.c.purpose == "email_verification",
                    auth_tokens.c.consumed_at.is_(None),
                    auth_tokens.c.invalidated_at.is_(None),
                )
            ).all()
        assert active_count == []

        with pytest.raises(VerificationCodeInvalidError):
            service.verify_email(
                email=otp_email,
                code=real_code,
                client_key="203.0.113.50",
            )

        # Resend issues fresh code, cooldown blocks immediate duplicate resend.
        service.resend_verification(
            email=otp_email,
            client_key="203.0.113.51",
        )
        fresh_code = mailer.codes[-1]
        with pytest.raises(AuthRateLimitError):
            service.resend_verification(
                email=otp_email,
                client_key="203.0.113.52",
            )
        assert (
            service.verify_email(
                email=otp_email,
                code=fresh_code,
                client_key="203.0.113.53",
            ).status
            == "active"
        )
    finally:
        with engine.begin() as connection:
            connection.execute(
                delete(users).where(
                    users.c.email_normalized.in_([takeover_email, otp_email])
                )
            )
            connection.execute(
                delete(security_rate_limits).where(
                    security_rate_limits.c.window_started_at >= NOW - timedelta(hours=1)
                )
            )
        engine.dispose()
