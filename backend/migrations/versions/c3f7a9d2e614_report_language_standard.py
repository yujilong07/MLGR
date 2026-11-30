"""document language (uk / en / it) and formatting standard (dstu / it / intl) of a report

Revision ID: c3f7a9d2e614
Revises: b8e4c2a7d951
Create Date: 2026-11-30 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3f7a9d2e614'
down_revision: Union[str, Sequence[str], None] = 'b8e4c2a7d951'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # every existing report is Ukrainian and formatted by ДСТУ
    op.add_column('report', sa.Column('language', sa.String(length=2), nullable=False, server_default='uk'))
    op.add_column('report', sa.Column('standard', sa.String(length=8), nullable=False, server_default='dstu'))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('report', 'standard')
    op.drop_column('report', 'language')
