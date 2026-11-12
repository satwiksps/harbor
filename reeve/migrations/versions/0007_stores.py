"""Tell store connections apart from MCP servers and remember each store's details."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "upstreams", sa.Column("kind", sa.String(20), nullable=False, server_default="mcp")
    )
    op.add_column("upstreams", sa.Column("details", sa.JSON(), nullable=True))


def downgrade():
    # An older version would treat a store's address as an MCP endpoint.
    op.execute("DELETE FROM upstreams WHERE kind <> 'mcp'")
    op.drop_column("upstreams", "details")
    op.drop_column("upstreams", "kind")
