"""Let AI clients sign people in, and limit a key or app to looking things up."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    # An app someone signed in to is a key without a secret of its own.
    op.add_column(
        "api_keys", sa.Column("kind", sa.String(8), nullable=False, server_default="key")
    )
    op.add_column("api_keys", sa.Column("client_id", sa.String(2048)))
    op.add_column("api_keys", sa.Column("audience", sa.String(2048)))
    op.add_column(
        "api_keys", sa.Column("read_only", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.create_table(
        "oauth_clients",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("secret", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_used_at", sa.DateTime()),
    )
    op.create_table(
        "oauth_requests",
        sa.Column("id", sa.String(43), primary_key=True),
        sa.Column("client_id", sa.String(2048), nullable=False),
        sa.Column("client_name", sa.String(100), nullable=False),
        sa.Column("verified_host", sa.String(255)),
        sa.Column("redirect_uri", sa.Text(), nullable=False),
        sa.Column("redirect_given", sa.Boolean(), nullable=False),
        sa.Column("code_challenge", sa.String(128), nullable=False),
        sa.Column("state", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("read_only", sa.Boolean(), nullable=False),
        sa.Column("decided_at", sa.DateTime()),
        sa.Column("code_hash", sa.String(64), unique=True),
        sa.Column("key_id", sa.String(36), sa.ForeignKey("api_keys.id")),
    )
    op.create_index("ix_oauth_requests_created_at", "oauth_requests", ["created_at"])
    op.create_table(
        "oauth_tokens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("key_id", sa.String(36), sa.ForeignKey("api_keys.id"), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("replaced_at", sa.DateTime()),
    )
    op.create_index("ix_oauth_tokens_key_id", "oauth_tokens", ["key_id"])
    op.create_index("ix_oauth_tokens_expires_at", "oauth_tokens", ["expires_at"])


def downgrade():
    for table in ("oauth_tokens", "oauth_requests", "oauth_clients"):
        op.drop_table(table)
    # Without the tables above these keys have no way to be used.
    op.execute("DELETE FROM api_keys WHERE kind = 'app'")
    for column in ("read_only", "audience", "client_id", "kind"):
        op.drop_column("api_keys", column)
