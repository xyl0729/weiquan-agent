"""Add case professional pass orders, entitlements, and append-only ledger."""
from alembic import op

from app.billing.schema import initial_metadata as metadata


revision = "20261202_0014"
down_revision = "20261202_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    metadata.create_all(op.get_bind(), checkfirst=False)
    op.execute("""
        CREATE FUNCTION reject_case_ledger_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'case billing ledger is append-only';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER case_ledger_no_change BEFORE UPDATE OR DELETE ON case_billing_ledger
        FOR EACH ROW EXECUTE FUNCTION reject_case_ledger_change()
    """)
    op.execute("""
        CREATE TRIGGER case_ledger_no_truncate BEFORE TRUNCATE ON case_billing_ledger
        FOR EACH STATEMENT EXECUTE FUNCTION reject_case_ledger_change()
    """)


def downgrade() -> None:
    metadata.drop_all(op.get_bind(), checkfirst=False)
    op.execute("DROP FUNCTION reject_case_ledger_change()")
