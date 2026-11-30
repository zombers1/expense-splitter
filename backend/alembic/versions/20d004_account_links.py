"""Add single-use password reset and guest invitation links."""
from alembic import op
import sqlalchemy as sa

revision = "20d004"
down_revision = "19c003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("session_version", sa.Integer(), nullable=False, server_default="0"))
    for table, prefix in (("users", "reset"), ("members", "invite")):
        op.add_column(table, sa.Column(prefix + "_digest", sa.String(64)))
        op.add_column(table, sa.Column(prefix + "_expires", sa.BigInteger()))
        op.create_index("ix_" + table + "_" + prefix, table, [prefix + "_digest"], unique=True)


def downgrade():
    for table, prefix in (("members", "invite"), ("users", "reset")):
        op.drop_index("ix_" + table + "_" + prefix, table_name=table)
        op.drop_column(table, prefix + "_expires")
        op.drop_column(table, prefix + "_digest")
    op.drop_column("users", "session_version")
