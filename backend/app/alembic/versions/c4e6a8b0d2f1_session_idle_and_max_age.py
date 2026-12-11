"""refresh_tokens session stamps + session limit audit events

Revision ID: c4e6a8b0d2f1
Revises: b7d2e4f6a8c0
Create Date: 2026-11-03 18:00:00.000000

Idle timeout and maximum session length (SESSION_IDLE_TIMEOUT_MINUTES,
SESSION_MAX_HOURS in core/config.py):

- ``refresh_tokens.session_started_at`` / ``last_activity_at``, carried
  across rotations. Live sessions at deploy time are stamped "now" for both,
  so the deploy itself signs nobody out: they get a full idle window and a
  full maximum from the moment the release lands.
- ``eventtype`` gains ``session_idle_timeout`` and ``session_max_age``.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "c4e6a8b0d2f1"
down_revision: Union[str, Sequence[str], None] = "b7d2e4f6a8c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for value in ("session_idle_timeout", "session_max_age"):
        op.execute(f"ALTER TYPE eventtype ADD VALUE IF NOT EXISTS '{value}'")

    op.add_column(
        "refresh_tokens",
        sa.Column("session_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "refresh_tokens",
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        """
        UPDATE refresh_tokens
        SET session_started_at = now(), last_activity_at = now()
        WHERE NOT coalesce(revoked, false)
        """
    )


def downgrade() -> None:
    op.drop_column("refresh_tokens", "last_activity_at")
    op.drop_column("refresh_tokens", "session_started_at")
    # Postgres can't drop ENUM values; the two event types stay in `eventtype`
    # (same as f4a7c2e9d1b3).
