"""Share rate limits and background work between copies of Reeve."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "rate_limits",
        sa.Column("caller", sa.String(64), primary_key=True),
        sa.Column("spent_until", sa.Double(), nullable=False),
    )
    op.create_table(
        "leases",
        sa.Column("name", sa.String(50), primary_key=True),
        sa.Column("holder", sa.String(36), nullable=False),
        sa.Column("expires_at", sa.Double(), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        # Written on every request and worth nothing after a crash, so skip the write-ahead log.
        op.execute("ALTER TABLE rate_limits SET UNLOGGED")


def downgrade():
    op.drop_table("leases")
    op.drop_table("rate_limits")
