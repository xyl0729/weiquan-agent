"""Keep user case organization with the case retention and deletion boundary."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261023_0008"
down_revision = "20261007_0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("consultation_sessions", sa.Column("case_metadata", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")))


def downgrade():
    op.drop_column("consultation_sessions", "case_metadata")
