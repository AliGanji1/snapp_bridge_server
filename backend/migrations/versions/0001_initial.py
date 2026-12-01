"""Create admins and account sessions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    utc_datetime = sa.DateTime().with_variant(DATETIME(fsp=6), "mysql")
    op.create_table(
        "admins",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("username", sa.String(80), nullable=False),
        sa.Column("hashed_password", sa.Text(), nullable=False),
        sa.Column("created_at", utc_datetime, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username"),
    )
    op.create_table(
        "account_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_by_admin_id", sa.Uuid(), nullable=False),
        sa.Column("source_login_id", sa.Uuid(), nullable=False),
        sa.Column("phone_number", sa.String(11), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "inactive",
                name="session_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("encrypted_access_token", sa.Text(), nullable=False),
        sa.Column("encrypted_refresh_token", sa.Text(), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("encrypted_code", sa.Text(), nullable=False),
        sa.Column("code_expires_at", utc_datetime, nullable=False),
        sa.Column("access_version", sa.Uuid(), nullable=False),
        sa.Column("failed_attempt_count", sa.Integer(), nullable=False),
        sa.Column("failed_attempt_expires_at", utc_datetime, nullable=True),
        sa.Column("created_at", utc_datetime, nullable=False),
        sa.Column("updated_at", utc_datetime, nullable=False),
        sa.Column("last_validated_at", utc_datetime, nullable=True),
        sa.ForeignKeyConstraint(["created_by_admin_id"], ["admins.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_login_id", name="uq_account_sessions_source_login_id"),
        sa.UniqueConstraint("code_hash", name="uq_account_sessions_code_hash"),
    )
    op.create_index("ix_account_sessions_created_at", "account_sessions", ["created_at"])
    op.create_index(
        "ix_account_sessions_created_by_admin_id", "account_sessions", ["created_by_admin_id"]
    )


def downgrade() -> None:
    op.drop_table("account_sessions")
    op.drop_table("admins")
