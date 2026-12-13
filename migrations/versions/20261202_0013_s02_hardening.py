"""Add attachment reservation leases, consultation idempotency claims, and unknown-cost quota holds.

Revision ID: 20261202_0013
Revises: 20261113_0012
Create Date: 2026-12-02
"""

from typing import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261202_0013"
down_revision: str | None = "20261113_0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    uuid_type = postgresql.UUID(as_uuid=False)

    # 1. Attachment reservation lease owner & expiry columns.
    op.add_column(
        "consultation_attachments",
        sa.Column("reservation_owner", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "consultation_attachments",
        sa.Column("reserved_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.drop_constraint(
        op.f("ck_consultation_attachments_binding_state"),
        "consultation_attachments",
        type_="check",
    )
    op.create_check_constraint(
        "binding_state",
        "consultation_attachments",
        "(status = 'bound' AND session_id IS NOT NULL "
        "AND turn_id IS NOT NULL AND turn_position IS NOT NULL "
        "AND reservation_id IS NULL AND reservation_owner IS NULL "
        "AND reserved_at IS NULL AND reserved_until IS NULL "
        "AND expires_at IS NULL) OR "
        "(status <> 'bound' AND session_id IS NULL AND turn_id IS NULL "
        "AND expires_at IS NOT NULL)",
    )
    op.create_index(
        "ix_consultation_attachments_reserved_until",
        "consultation_attachments",
        ["reserved_until"],
        postgresql_where=sa.text("reservation_id IS NOT NULL"),
    )

    # 2. Persistent pre-call consultation idempotency claims.
    op.create_table(
        "consultation_idempotency_claims",
        sa.Column(
            "owner_id",
            uuid_type,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("idempotency_key", uuid_type, nullable=False),
        sa.Column("session_id", uuid_type, nullable=False),
        sa.Column("turn_id", uuid_type, nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("claim_token", sa.String(length=64), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('in_flight', 'completed', 'deleted')",
            name=op.f("ck_consultation_idempotency_claims_status_allowed"),
        ),
        sa.CheckConstraint(
            "(status = 'in_flight' AND lease_expires_at IS NOT NULL) OR "
            "(status IN ('completed', 'deleted') AND lease_expires_at IS NULL)",
            name=op.f("ck_consultation_idempotency_claims_lease_state"),
        ),
        sa.PrimaryKeyConstraint(
            "owner_id",
            "idempotency_key",
            name="pk_consultation_idempotency_claims",
        ),
    )
    op.create_index(
        "ix_consultation_idempotency_claims_session",
        "consultation_idempotency_claims",
        ["session_id"],
    )
    op.create_index(
        "ix_consultation_idempotency_claims_status_lease",
        "consultation_idempotency_claims",
        ["status", "lease_expires_at"],
    )

    # 3. Quota reservation upstream-sent flag & reconcile_pending status.
    op.add_column(
        "quota_reservations",
        sa.Column(
            "request_sent",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.drop_constraint(
        op.f("ck_quota_reservations_status_allowed"),
        "quota_reservations",
        type_="check",
    )
    op.create_check_constraint(
        "status_allowed",
        "quota_reservations",
        "status IN ('reserved', 'succeeded', 'refunded', 'reconcile_pending')",
    )


def downgrade() -> None:
    raise RuntimeError(
        "S0-2 hardening migration requires an explicit data-preserving rollback plan"
    )
