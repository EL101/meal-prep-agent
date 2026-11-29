"""add recipe draft

Revision ID: 5e2a9c4d7f81
Revises: 8d4e6a1b2c3f
Create Date: 2026-11-29 03:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5e2a9c4d7f81'
down_revision: Union[str, Sequence[str], None] = '8d4e6a1b2c3f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('recipes', sa.Column('draft', sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('recipes', 'draft')
