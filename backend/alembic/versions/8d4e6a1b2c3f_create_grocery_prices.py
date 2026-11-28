"""create grocery prices

Revision ID: 8d4e6a1b2c3f
Revises: 3c1f2b7d9e10
Create Date: 2026-11-28 20:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8d4e6a1b2c3f'
down_revision: Union[str, Sequence[str], None] = '3c1f2b7d9e10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('grocery_prices',
    sa.Column('key', sa.String(length=64), nullable=False),
    sa.Column('series_id', sa.String(length=32), nullable=False),
    sa.Column('unit_price_cents', sa.Integer(), nullable=False),
    sa.Column('period', sa.String(length=7), nullable=False),
    sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('key')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('grocery_prices')
