"""methodology imports: uploaded methodologies read by the model part by part

Revision ID: e7b2c9d4a1f6
Revises: d5a1e8c4b273
Create Date: 2026-12-08 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7b2c9d4a1f6'
down_revision: Union[str, Sequence[str], None] = 'd5a1e8c4b273'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'methodologyimport',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('text_hash', sa.String(length=64), nullable=False),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('pages', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('stage', sa.String(length=20), nullable=False),
        sa.Column('parts_total', sa.Integer(), nullable=False),
        sa.Column('parts_done', sa.Integer(), nullable=False),
        sa.Column('partial', sa.JSON(), nullable=True),
        sa.Column('profile', sa.JSON(), nullable=True),
        sa.Column('title', sa.String(length=400), nullable=False),
        sa.Column('error', sa.String(length=500), nullable=False),
        sa.Column('profile_id', sa.Integer(), nullable=True),
        sa.Column('dismissed', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['user.id']),
        sa.ForeignKeyConstraint(['profile_id'], ['formatprofile.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_methodologyimport_user_id', 'methodologyimport', ['user_id'])
    op.create_index('ix_methodologyimport_text_hash', 'methodologyimport', ['text_hash'])
    op.create_index('ix_methodologyimport_updated_at', 'methodologyimport', ['updated_at'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_methodologyimport_updated_at', table_name='methodologyimport')
    op.drop_index('ix_methodologyimport_text_hash', table_name='methodologyimport')
    op.drop_index('ix_methodologyimport_user_id', table_name='methodologyimport')
    op.drop_table('methodologyimport')
