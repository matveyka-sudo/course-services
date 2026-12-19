import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "outbox_events",
        sa.Column("deliveries", sa.Integer(), nullable=False, server_default="0"),
    )
    op.execute("UPDATE outbox_events SET deliveries = attempts")


def downgrade() -> None:
    op.drop_column("outbox_events", "deliveries")
