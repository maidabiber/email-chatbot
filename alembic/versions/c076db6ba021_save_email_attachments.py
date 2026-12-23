"""Store attachment bytes and extracted PDF pages per email."""

from alembic import op
import sqlalchemy as sa

revision = "c076db6ba021"
down_revision = "d69c80f1ae74"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "email_attachments",
        sa.Column("email_id", sa.Integer(), sa.ForeignKey("email_messages.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("part_id", sa.Text(), primary_key=True),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("pages", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("email_attachments")
