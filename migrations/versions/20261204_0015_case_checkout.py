"""Persist checkout key bindings and payment QR codes."""
from alembic import op
import sqlalchemy as sa

from app.billing.schema import BACKFILL_CHECKOUT_KEYS, checkout_keys


revision = "20261204_0015"
down_revision = "20261202_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("case_entitlement_orders", sa.Column("checkout_code_url", sa.Text()))
    op.add_column("case_entitlement_orders", sa.Column("checkout_code_expires_at", sa.String(32)))
    checkout_keys.create(op.get_bind(), checkfirst=False)
    op.execute(BACKFILL_CHECKOUT_KEYS)


def downgrade() -> None:
    checkout_keys.drop(op.get_bind(), checkfirst=False)
    op.drop_column("case_entitlement_orders", "checkout_code_expires_at")
    op.drop_column("case_entitlement_orders", "checkout_code_url")
