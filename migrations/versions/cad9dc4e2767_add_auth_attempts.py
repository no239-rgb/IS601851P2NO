"""add auth attempts

The auth_attempts table for the login and registration rate limits (#43;
app/models/auth_attempt.py, app/auth/rate_limit.py). A new table only: existing data is
untouched. Downgrading drops it (the counts are short-lived anyway).

Revision ID: cad9dc4e2767
Revises: c17cf018d747
Create Date: 2026-12-16 07:39:12.082783

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'cad9dc4e2767'
down_revision: Union[str, Sequence[str], None] = 'c17cf018d747'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create auth_attempts and its two indexes."""
    op.create_table('auth_attempts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('bucket', sa.String(length=100), nullable=False),
        sa.Column('attempted_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_auth_attempts_attempted_at', 'auth_attempts', ['attempted_at'], unique=False)
    op.create_index('ix_auth_attempts_bucket_attempted_at', 'auth_attempts', ['bucket', 'attempted_at'], unique=False)


def downgrade() -> None:
    """Drop auth_attempts."""
    op.drop_index('ix_auth_attempts_bucket_attempted_at', table_name='auth_attempts')
    op.drop_index('ix_auth_attempts_attempted_at', table_name='auth_attempts')
    op.drop_table('auth_attempts')
