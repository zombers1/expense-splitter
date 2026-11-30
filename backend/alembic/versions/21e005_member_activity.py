"""Preserve a member's ledger history after removal from a group."""
from alembic import op
import sqlalchemy as sa

revision = "21e005"
down_revision = "20d004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("members", sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade():
    op.drop_column("members", "active")
