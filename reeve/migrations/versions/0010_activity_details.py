"""Record which app made a call and what the change was, in words."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("audit", sa.Column("client", sa.String(100)))
    op.add_column("audit", sa.Column("title", sa.String(300)))


def downgrade():
    op.drop_column("audit", "title")
    op.drop_column("audit", "client")
