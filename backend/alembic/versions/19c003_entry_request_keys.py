"""Remember client request keys to make retrying a ledger entry safe."""
from alembic import op
import sqlalchemy as sa

revision = "19c003"
down_revision = "18d002"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("expenses", "payments"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("request_key", sa.String(36)))
            batch.create_unique_constraint(f"uq_{table}_request", ["group_id", "request_key"])


def downgrade():
    for table in ("expenses", "payments"):
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(f"uq_{table}_request", type_="unique")
            batch.drop_column("request_key")
