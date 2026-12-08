"""format profiles: a user's own formatting rules; reports keep a copy of theirs

Revision ID: d5a1e8c4b273
Revises: c3f7a9d2e614
Create Date: 2026-12-08 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd5a1e8c4b273'
down_revision: Union[str, Sequence[str], None] = 'c3f7a9d2e614'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'formatprofile',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('family', sa.String(length=8), nullable=False),
        sa.Column('data', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['user.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_formatprofile_user_id', 'formatprofile', ['user_id'])
    op.add_column('report', sa.Column('profile_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_report_profile_id', 'report', 'formatprofile', ['profile_id'], ['id'])
    op.add_column('report', sa.Column('format_profile', sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('report', 'format_profile')
    op.drop_constraint('fk_report_profile_id', 'report', type_='foreignkey')
    op.drop_column('report', 'profile_id')
    op.drop_index('ix_formatprofile_user_id', table_name='formatprofile')
    op.drop_table('formatprofile')
