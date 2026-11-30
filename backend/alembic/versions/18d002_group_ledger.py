"""Add groups, members, expenses, split allocations and repayments."""
from alembic import op
import sqlalchemy as sa

revision = "18d002"
down_revision = "a39cbbe9ab8d"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("groups",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("owner_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False))
    op.create_table("members",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=False),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("name", sa.String(120), nullable=False),
        sa.UniqueConstraint("group_id", "user_id"), sa.UniqueConstraint("group_id", "name"))
    op.create_table("expenses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=False),
        sa.Column("description", sa.String(120), nullable=False),
        sa.Column("date", sa.Date, nullable=False),
        sa.Column("amount_cents", sa.Integer, nullable=False),
        sa.Column("payer_id", sa.Integer, sa.ForeignKey("members.id"), nullable=False),
        sa.Column("split_mode", sa.String(8), nullable=False))
    op.create_table("shares",
        sa.Column("expense_id", sa.Integer, sa.ForeignKey("expenses.id"), primary_key=True),
        sa.Column("member_id", sa.Integer, sa.ForeignKey("members.id"), primary_key=True),
        sa.Column("cents", sa.Integer, nullable=False))
    op.create_table("payments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=False),
        sa.Column("sender_id", sa.Integer, sa.ForeignKey("members.id"), nullable=False),
        sa.Column("recipient_id", sa.Integer, sa.ForeignKey("members.id"), nullable=False),
        sa.Column("amount_cents", sa.Integer, nullable=False),
        sa.Column("date", sa.Date, nullable=False))
    for table in ("members", "expenses", "payments"):
        op.create_index(f"ix_{table}_group_id", table, ["group_id"])


def downgrade():
    for table in ("payments", "shares", "expenses", "members", "groups"):
        op.drop_table(table)
