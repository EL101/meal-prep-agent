"""add plan generation columns

Revision ID: 3c1f2b7d9e10
Revises: 074a388f6779
Create Date: 2026-11-28 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3c1f2b7d9e10'
down_revision: Union[str, Sequence[str], None] = '074a388f6779'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('meal_plans', sa.Column('notes', sa.JSON(), server_default='[]', nullable=False))
    op.add_column('meal_plans', sa.Column('claude_input_tokens', sa.Integer(), nullable=True))
    op.add_column('meal_plans', sa.Column('claude_output_tokens', sa.Integer(), nullable=True))
    op.add_column(
        'planned_meals', sa.Column('freeze', sa.Boolean(), server_default=sa.false(), nullable=False)
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('planned_meals', 'freeze')
    op.drop_column('meal_plans', 'claude_output_tokens')
    op.drop_column('meal_plans', 'claude_input_tokens')
    op.drop_column('meal_plans', 'notes')
