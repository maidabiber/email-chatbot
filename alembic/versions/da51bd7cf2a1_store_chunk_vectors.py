"""Store local E5 vectors with their source positions."""

from alembic import op
from pgvector.sqlalchemy import Vector
import sqlalchemy as sa

revision = "da51bd7cf2a1"
down_revision = "c076db6ba021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "chunk_vectors",
        sa.Column("email_id", sa.Integer(), sa.ForeignKey("email_messages.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("source_key", sa.Text(), primary_key=True),
        sa.Column("chunk_index", sa.Integer(), primary_key=True),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("embedding", Vector(384), nullable=False),
    )


def downgrade() -> None:
    # Other tables may use the same PostgreSQL extension.
    op.drop_table("chunk_vectors")
