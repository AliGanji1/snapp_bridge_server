"""Use a single administrator and remove access code expiration."""

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None

admins = sa.table(
    "admins",
    sa.column("id", sa.Uuid()),
    sa.column("username", sa.String(80)),
    sa.column("created_at", sa.DateTime()),
)
code_expiry_type = sa.DateTime().with_variant(DATETIME(fsp=6), "mysql")
account_sessions = sa.table(
    "account_sessions",
    sa.column("created_by_admin_id", sa.Uuid()),
    sa.column("code_expires_at", code_expiry_type),
)
admin_naming = {"uq": "uq_%(table_name)s_%(column_0_name)s"}


def username_constraint() -> str:
    if op.get_context().dialect.name == "sqlite":
        return "uq_admins_username"
    return "username"


def upgrade() -> None:
    # The limited derived table also permits deleting from the same table on MySQL.
    first_admin = sa.select(admins.c.id).order_by(admins.c.created_at, admins.c.id).limit(1)
    retained_admin_id = sa.select(first_admin.subquery().c.id).scalar_subquery()
    op.execute(
        account_sessions.update()
        .where(account_sessions.c.created_by_admin_id != retained_admin_id)
        .values(created_by_admin_id=retained_admin_id)
    )
    op.execute(admins.delete().where(admins.c.id != retained_admin_id))

    with op.batch_alter_table("admins", naming_convention=admin_naming) as batch:
        batch.drop_constraint(username_constraint(), type_="unique")
        batch.drop_column("username")
        batch.add_column(
            sa.Column("singleton", sa.Boolean(), server_default=sa.true(), nullable=False)
        )
        batch.create_check_constraint("ck_admins_singleton", "singleton = 1")
        batch.create_unique_constraint("uq_admins_singleton", ["singleton"])
    with op.batch_alter_table("account_sessions") as batch:
        batch.drop_column("code_expires_at")


def downgrade() -> None:
    op.add_column("admins", sa.Column("username", sa.String(80), nullable=True))
    op.execute(admins.update().values(username=op.inline_literal("admin")))
    with op.batch_alter_table("admins", naming_convention=admin_naming) as batch:
        batch.drop_constraint("ck_admins_singleton", type_="check")
        batch.drop_constraint("uq_admins_singleton", type_="unique")
        batch.drop_column("singleton")
        batch.alter_column("username", existing_type=sa.String(80), nullable=False)
        batch.create_unique_constraint(username_constraint(), ["username"])

    op.add_column("account_sessions", sa.Column("code_expires_at", code_expiry_type, nullable=True))
    expiry = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    op.execute(account_sessions.update().values(code_expires_at=op.inline_literal(expiry)))
    with op.batch_alter_table("account_sessions") as batch:
        batch.alter_column("code_expires_at", existing_type=code_expiry_type, nullable=False)
