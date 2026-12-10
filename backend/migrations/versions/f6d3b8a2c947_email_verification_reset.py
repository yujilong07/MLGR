"""e-mail: verified addresses, password reset links, token versions

Revision ID: f6d3b8a2c947
Revises: a9c4e2f7b1d3
Create Date: 2026-12-10 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = 'f6d3b8a2c947'
down_revision: Union[str, Sequence[str], None] = 'a9c4e2f7b1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('user', sa.Column('email_verified_at', sa.DateTime(), nullable=True))
    op.add_column('user', sa.Column('token_version', sa.Integer(), nullable=False, server_default='0'))
    op.create_table(
        'emailtoken',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('purpose', sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column('token_hash', sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_emailtoken_user_id'), 'emailtoken', ['user_id'], unique=False)
    op.create_index(op.f('ix_emailtoken_token_hash'), 'emailtoken', ['token_hash'], unique=True)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_emailtoken_token_hash'), table_name='emailtoken')
    op.drop_index(op.f('ix_emailtoken_user_id'), table_name='emailtoken')
    op.drop_table('emailtoken')
    op.drop_column('user', 'token_version')
    op.drop_column('user', 'email_verified_at')
