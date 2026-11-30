"""create receipt prices

Revision ID: c4a8e2f61b37
Revises: b7e3d1f4a920
Create Date: 2026-11-30 03:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4a8e2f61b37'
down_revision: Union[str, Sequence[str], None] = 'b7e3d1f4a920'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('receipt_prices',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('scan_id', sa.Uuid(), nullable=False),
    sa.Column('store_key', sa.String(length=100), nullable=False),
    sa.Column('name_key', sa.String(length=100), nullable=False),
    sa.Column('price_key', sa.String(length=64), nullable=True),
    sa.Column('package_grams', sa.Integer(), nullable=False),
    sa.Column('price_cents', sa.Integer(), nullable=False),
    sa.Column('label', sa.String(length=32), nullable=False),
    sa.Column('bought_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['scan_id'], ['inventory_scans.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_receipt_prices_bought_at'), 'receipt_prices', ['bought_at'], unique=False)
    op.create_index(op.f('ix_receipt_prices_scan_id'), 'receipt_prices', ['scan_id'], unique=False)
    op.create_index('ix_receipt_prices_user_store_bought', 'receipt_prices', ['user_id', 'store_key', 'bought_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_receipt_prices_user_store_bought', table_name='receipt_prices')
    op.drop_index(op.f('ix_receipt_prices_scan_id'), table_name='receipt_prices')
    op.drop_index(op.f('ix_receipt_prices_bought_at'), table_name='receipt_prices')
    op.drop_table('receipt_prices')
