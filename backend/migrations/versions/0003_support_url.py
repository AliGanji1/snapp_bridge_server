"""Store the application's support URL in administrator settings."""

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("admins", sa.Column("support_url", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("admins", "support_url")
