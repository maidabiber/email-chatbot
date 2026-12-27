"""Add an opt-in schedule per email account."""

from alembic import op
import sqlalchemy as sa

revision = "98a94eda1127"
down_revision = "da51bd7cf2a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("email_accounts", sa.Column("next_sync_at", sa.DateTime(timezone=True)))
    op.add_column("email_accounts", sa.Column("last_sync_job_id", sa.Uuid()))


def downgrade() -> None:
    op.drop_column("email_accounts", "last_sync_job_id")
    op.drop_column("email_accounts", "next_sync_at")
