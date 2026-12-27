"""Add optional text for saved email bodies."""

from alembic import op
import sqlalchemy as sa

revision = "d69c80f1ae74"
down_revision = "0415cb7a6220"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("email_messages", sa.Column("body", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("email_messages", "body")
