"""Add Google identity and encrypted Gmail refresh token

Revision ID: be57de60a567
Revises: 0d5b9fa8f16b
Create Date: 2026-12-22 00:37:17.407773

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'be57de60a567'
down_revision: Union[str, Sequence[str], None] = '0d5b9fa8f16b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('email_accounts', sa.Column('encrypted_refresh_token', sa.LargeBinary(), nullable=True))
    op.add_column('users', sa.Column('google_sub', sa.String(length=255), nullable=True))
    op.create_unique_constraint('users_google_sub_key', 'users', ['google_sub'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('users_google_sub_key', 'users', type_='unique')
    op.drop_column('users', 'google_sub')
    op.drop_column('email_accounts', 'encrypted_refresh_token')
