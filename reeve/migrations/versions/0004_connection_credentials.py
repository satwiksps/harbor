"""Keep each connection's encrypted credential in its own row."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    # Earlier builds kept credentials in a Kubernetes Secret, which this process
    # cannot read. Those connections ask for their credential again.
    with op.batch_alter_table("upstreams") as table:
        table.add_column(sa.Column("credential", sa.Text(), nullable=True))
        table.drop_column("credential_key")


def downgrade():
    with op.batch_alter_table("upstreams") as table:
        table.add_column(sa.Column("credential_key", sa.String(100), nullable=True))
        table.drop_column("credential")
