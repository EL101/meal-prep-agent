"""add plan analysis

Revision ID: e5b1c7a93d24
Revises: c4a8e2f61b37
Create Date: 2026-12-02 01:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5b1c7a93d24'
down_revision: Union[str, Sequence[str], None] = 'c4a8e2f61b37'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('meal_plans', sa.Column('analysis', sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('meal_plans', 'analysis')
