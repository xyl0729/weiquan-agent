"""Persist owner-scoped personal action records separately from generated advice."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = '20261024_0009'
down_revision = '20261023_0008'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('case_action_progress',
        sa.Column('owner_id',UUID(as_uuid=False),primary_key=True),
        sa.Column('session_id',UUID(as_uuid=False),primary_key=True),
        sa.Column('plan_turn_id',UUID(as_uuid=False),primary_key=True),
        sa.Column('action_order',sa.Integer(),primary_key=True),
        sa.Column('status',sa.String(20),nullable=False),
        sa.Column('notes',sa.Text(),nullable=False,server_default=sa.text("''")),
        sa.Column('revision',sa.Integer(),nullable=False),
        sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('completed_at',sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(['owner_id','session_id'],
            ['consultation_sessions.owner_id','consultation_sessions.id'],ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['owner_id','session_id','plan_turn_id'],
            ['consultation_turns.owner_id','consultation_turns.session_id','consultation_turns.id'],ondelete='CASCADE'),
        sa.CheckConstraint('action_order BETWEEN 1 AND 100',name='order_range'),
        sa.CheckConstraint("status IN ('pending','in_progress','done')",name='status_allowed'),
        sa.CheckConstraint('char_length(notes) <= 1000',name='notes_length'),
        sa.CheckConstraint('revision >= 1',name='revision_positive'),
        sa.CheckConstraint("(status = 'done') = (completed_at IS NOT NULL)",name='completion_consistent'),
    )


def downgrade():
    op.drop_table('case_action_progress')
