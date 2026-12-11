"""report images: the explanatory data under a figure, pages of a PDF document in an appendix

Revision ID: a9c4e2f7b1d3
Revises: e7b2c9d4a1f6
Create Date: 2026-12-09 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a9c4e2f7b1d3'
down_revision: Union[str, Sequence[str], None] = 'e7b2c9d4a1f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('reportimage', sa.Column('legend', sa.String(length=2000), nullable=False, server_default=''))
    op.add_column('reportimage', sa.Column('full_page', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('reportimage', 'full_page')
    op.drop_column('reportimage', 'legend')
