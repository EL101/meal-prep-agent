"""create inventory scans

Revision ID: b7e3d1f4a920
Revises: 5e2a9c4d7f81
Create Date: 2026-11-29 05:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7e3d1f4a920'
down_revision: Union[str, Sequence[str], None] = '5e2a9c4d7f81'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('inventory_scans',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('photos', sa.JSON(), nullable=False),
    sa.Column('items', sa.JSON(), server_default='[]', nullable=False),
    sa.Column('store_name', sa.String(length=200), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('claude_input_tokens', sa.Integer(), nullable=True),
    sa.Column('claude_output_tokens', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_inventory_scans_user_id'), 'inventory_scans', ['user_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_inventory_scans_user_id'), table_name='inventory_scans')
    op.drop_table('inventory_scans')
