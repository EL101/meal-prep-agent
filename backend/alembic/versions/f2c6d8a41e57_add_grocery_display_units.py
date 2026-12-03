"""add grocery display units

Revision ID: f2c6d8a41e57
Revises: e5b1c7a93d24
Create Date: 2026-12-03 05:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f2c6d8a41e57'
down_revision: Union[str, Sequence[str], None] = 'e5b1c7a93d24'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('grocery_items', sa.Column('display_unit', sa.String(length=32), nullable=True))
    op.add_column(
        'grocery_items', sa.Column('display_grams_per_unit', sa.Float(), nullable=True)
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('grocery_items', 'display_grams_per_unit')
    op.drop_column('grocery_items', 'display_unit')
