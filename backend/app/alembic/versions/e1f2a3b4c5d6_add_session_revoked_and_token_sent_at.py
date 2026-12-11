"""add session_revoked event type and activation_token_sent_at column

Revision ID: e1f2a3b4c5d6
Revises: d1e2f3a4b5c6
Create Date: 2026-04-17 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e1f2a3b4c5d6'
down_revision: Union[str, Sequence[str], None] = 'd1e2f3a4b5c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # B1: add session_revoked to the eventtype Postgres ENUM (idempotent)
    op.execute("ALTER TYPE eventtype ADD VALUE IF NOT EXISTS 'session_revoked'")

    # B2: record when the last activation email was sent so we can detect
    # whether a still-valid token exists before resetting the password.
    op.add_column(
        'users',
        sa.Column('activation_token_sent_at', sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('users', 'activation_token_sent_at')
    # Postgres does not support removing values from an ENUM; the session_revoked
    # value is left in the type on downgrade (it will never be written after this
    # migration is rolled back).
