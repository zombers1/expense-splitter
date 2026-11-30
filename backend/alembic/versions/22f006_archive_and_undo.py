"""Keep archived trips and recoverable expenses."""
from alembic import op
import sqlalchemy as sa

revision = "22f006"
down_revision = "21e005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("groups", sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("expenses", sa.Column("deleted", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("expenses", "deleted")
    op.drop_column("groups", "archived")
