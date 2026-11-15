"""Keep existing call quotas and add per-request token amounts."""
from alembic import op
import sqlalchemy as sa

revision = '20261113_0012'
down_revision = '20261025_0011'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('quota_reservations', sa.Column('unit', sa.String(10), nullable=False, server_default='calls'))
    op.add_column('quota_reservations', sa.Column('amount', sa.Integer(), nullable=False, server_default='1'))
    op.drop_constraint(op.f('ck_quota_buckets_used_not_above_limit'), 'quota_buckets', type_='check')
    op.create_check_constraint('used_not_above_limit', 'quota_buckets',
        "bucket_type = 'registered_token_day' OR used_count <= limit_count")


def downgrade():
    # Token accounting has no lossless conversion to request counts.
    raise RuntimeError('Token quota migration requires an explicit data-preserving rollback plan')
