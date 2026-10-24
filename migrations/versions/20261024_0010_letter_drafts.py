"""Keep saved negotiation drafts separate from generated plans."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision='20261024_0010'
down_revision='20261024_0009'
branch_labels=None
depends_on=None


def upgrade():
    op.create_table('case_letter_drafts',
        sa.Column('owner_id',UUID(as_uuid=False),primary_key=True),
        sa.Column('session_id',UUID(as_uuid=False),primary_key=True),
        sa.Column('plan_turn_id',UUID(as_uuid=False),primary_key=True),
        sa.Column('title',sa.Text(),nullable=False),sa.Column('body',sa.Text(),nullable=False),
        sa.Column('revision',sa.Integer(),nullable=False),sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False),
        sa.ForeignKeyConstraint(['owner_id','session_id'],['consultation_sessions.owner_id','consultation_sessions.id'],ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['owner_id','session_id','plan_turn_id'],['consultation_turns.owner_id','consultation_turns.session_id','consultation_turns.id'],ondelete='CASCADE'),
        sa.CheckConstraint('char_length(title) BETWEEN 1 AND 80',name='title_length'),
        sa.CheckConstraint('char_length(body) BETWEEN 1 AND 12000',name='body_length'),
        sa.CheckConstraint('revision >= 1',name='revision_positive'))


def downgrade():op.drop_table('case_letter_drafts')
