"""add auth_events table

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-04-07 10:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.dialects.postgresql import ENUM as pg_ENUM


# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# create_type=False tells SQLAlchemy not to auto-emit CREATE TYPE inside
# op.create_table — we handle type creation explicitly below.
_event_type_enum = pg_ENUM(
    'login_success', 'login_failure', 'logout',
    'password_changed', 'password_reset', 'account_activated',
    'token_refreshed', 'account_locked', 'group_changed',
    'admin_bypass',
    name='eventtype',
    create_type=False,
)


def upgrade() -> None:
    """Upgrade schema."""
    # Use a PL/pgSQL DO block so the CREATE TYPE is idempotent — safe whether
    # the type was never created or whether a previous partial migration run
    # already created it before failing on the table step.
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE eventtype AS ENUM (
                'login_success', 'login_failure', 'logout',
                'password_changed', 'password_reset', 'account_activated',
                'token_refreshed', 'account_locked', 'group_changed',
                'admin_bypass'
            );
        EXCEPTION
            WHEN duplicate_object THEN NULL;
        END $$;
    """)
    op.create_table(
        'auth_events',
        sa.Column('id', sa.UUID(), primary_key=True),
        sa.Column('user_id', sa.UUID(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True),
        sa.Column('event_type', _event_type_enum, nullable=False, index=True),
        sa.Column('ip_address', sa.String(45), nullable=True),
        sa.Column('user_agent', sa.Text(), nullable=True),
        sa.Column('detail', JSON, nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('auth_events')
    _event_type_enum.drop(op.get_bind(), checkfirst=True)
