"""Rules, approvals for every client, alerts, and the facts rules need from Activity."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

AUDIT_COLUMNS = (
    ("tool", sa.String(128), {}),
    ("changes", sa.Boolean(), {"nullable": False, "server_default": sa.false()}),
    ("amount", sa.Numeric(20, 6), {}),
    ("currency", sa.String(3), {}),
    ("percent", sa.Numeric(14, 4), {}),
    ("rule", sa.String(300), {}),
    ("approval_id", sa.String(36), {}),
    ("approved_by", sa.String(100), {}),
)


def upgrade():
    op.create_table(
        "settings",
        sa.Column("name", sa.String(50), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=False),
    )
    op.create_table(
        "rules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("rule", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "approvals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("same_request", sa.String(64), unique=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("user_name", sa.String(100), nullable=False),
        sa.Column("key_id", sa.String(36)),
        sa.Column("client", sa.String(100), nullable=False),
        sa.Column("server_id", sa.String(36), nullable=False),
        sa.Column("server_name", sa.String(100), nullable=False),
        sa.Column("tool", sa.String(128), nullable=False),
        sa.Column("public_name", sa.String(150), nullable=False),
        sa.Column("target_hash", sa.String(64), nullable=False),
        sa.Column("arguments", sa.JSON()),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("changes", sa.JSON(), nullable=False),
        sa.Column("notes", sa.JSON(), nullable=False),
        sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("second_person", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("decided_at", sa.DateTime()),
        sa.Column("decided_by", sa.String(36)),
        sa.Column("decided_by_name", sa.String(100)),
        sa.Column("reason", sa.Text()),
        sa.Column("result", sa.JSON()),
    )
    op.create_index("ix_approvals_user_id", "approvals", ["user_id"])
    op.create_index("ix_approvals_status", "approvals", ["status"])
    op.create_index("ix_approvals_created_at", "approvals", ["created_at"])
    op.create_table(
        "alert_channels",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_sent_at", sa.DateTime()),
        sa.Column("last_error", sa.Text()),
    )
    op.create_table(
        "alerts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "channel_id",
            sa.String(36),
            sa.ForeignKey("alert_channels.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "approval_id",
            sa.String(36),
            sa.ForeignKey("approvals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_alerts_due_at", "alerts", ["due_at"])
    for name, kind, options in AUDIT_COLUMNS:
        op.add_column("audit", sa.Column(name, kind, **options))
    # These waited five minutes at most, for the built-in chat only.
    op.drop_table("confirmations")


def downgrade():
    op.create_table(
        "confirmations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("session_id", sa.String(36), sa.ForeignKey("login_sessions.id"), nullable=False),
        sa.Column("tool_name", sa.String(150), nullable=False),
        sa.Column("target_hash", sa.String(64)),
        sa.Column("arguments", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime()),
    )
    for name, _, _ in reversed(AUDIT_COLUMNS):
        op.drop_column("audit", name)
    for table in ("alerts", "alert_channels", "approvals", "rules", "settings"):
        op.drop_table(table)
