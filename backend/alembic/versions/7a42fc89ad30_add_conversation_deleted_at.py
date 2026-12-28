"""Track soft deletion of conversations."""

from alembic import op
import sqlalchemy as sa

revision = "7a42fc89ad30"
down_revision = "c2aa952c8785"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("conversations", "deleted_at")
