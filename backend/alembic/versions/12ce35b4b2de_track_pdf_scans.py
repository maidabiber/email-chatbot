"""Track completed PDF discovery for each immutable Gmail message."""

from alembic import op
import sqlalchemy as sa

revision = "12ce35b4b2de"
down_revision = "7a42fc89ad30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("email_messages", sa.Column(
        "pdfs_scanned", sa.Boolean(), nullable=False, server_default=sa.false()
    ))


def downgrade() -> None:
    op.drop_column("email_messages", "pdfs_scanned")
