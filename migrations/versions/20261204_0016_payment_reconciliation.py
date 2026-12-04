"""Persist outstanding checkout closure and payment review."""
from alembic import op
import sqlalchemy as sa

from app.billing.schema import BACKFILL_CLOSING_ORDERS


revision = "20261204_0016"
down_revision = "20261204_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("case_entitlement_orders", sa.Column("payment_reconciliation", sa.String(8)))
    op.execute(BACKFILL_CLOSING_ORDERS)


def downgrade() -> None:
    op.drop_column("case_entitlement_orders", "payment_reconciliation")
