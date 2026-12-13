"""Give new audit events a stable tie-breaker independent of random UUIDs.

Existing rows are retained and assigned identifiers by PostgreSQL. Historical
insertion order at equal timestamps cannot be reconstructed retroactively.
"""
from alembic import op
import sqlalchemy as sa

revision = '20261007_0007'
down_revision = '20260810_0006'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('content_audit_records',
                  sa.Column('event_sequence', sa.BigInteger(), sa.Identity(), nullable=False))


def downgrade():
    op.drop_column('content_audit_records', 'event_sequence')
