"""Separate QR closure obligations from financial reconciliation evidence."""
from alembic import op
import sqlalchemy as sa

from app.billing.schema import PRESERVE_PRIOR_REVIEW, SPLIT_CHECKOUT_RECONCILIATION


revision = "20261204_0017"
down_revision = "20261204_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("case_entitlement_orders", sa.Column("close_required", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("case_entitlement_orders", sa.Column("payment_evidence", sa.Text()))
    op.execute(SPLIT_CHECKOUT_RECONCILIATION)
    op.execute(PRESERVE_PRIOR_REVIEW)


def downgrade() -> None:
    op.execute("""
        UPDATE case_entitlement_orders SET payment_reconciliation = 'closing'
        WHERE close_required AND payment_reconciliation IS NULL
    """)
    op.drop_column("case_entitlement_orders", "payment_evidence")
    op.drop_column("case_entitlement_orders", "close_required")
