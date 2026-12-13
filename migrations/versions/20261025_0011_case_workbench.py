"""Bounded personal evidence, reminders and document snapshots."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = '20261025_0011'
down_revision = '20261024_0010'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('case_workbench',
        sa.Column('owner_id', UUID(as_uuid=False), primary_key=True),
        sa.Column('session_id', UUID(as_uuid=False), primary_key=True),
        sa.Column('data_json', sa.Text(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['owner_id','session_id'], ['consultation_sessions.owner_id','consultation_sessions.id'], ondelete='CASCADE'),
        sa.CheckConstraint('char_length(data_json) <= 400000', name='data_length'),
        sa.CheckConstraint('revision >= 1', name='revision_positive'))


def downgrade():
    op.drop_table('case_workbench')
