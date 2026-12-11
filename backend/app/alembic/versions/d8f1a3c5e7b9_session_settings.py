"""session_settings: session limits set on Settings → Technical

Revision ID: d8f1a3c5e7b9
Revises: c4e6a8b0d2f1
Create Date: 2026-11-04 12:00:00.000000

Settings → Technical → Session Management lets an administrator set the idle
timeout, idle warning and maximum session per company instead of in the
environment. One row per company; a NULL column follows the environment value
(core/config.py SESSION_*), so no row (every stack after this migration) means
exactly the behaviour before it. The check constraints are the page's bounds.

``eventtype`` gains ``session_settings_changed`` (one per save, old → new).
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d8f1a3c5e7b9"
down_revision: Union[str, Sequence[str], None] = "c4e6a8b0d2f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE eventtype ADD VALUE IF NOT EXISTS 'session_settings_changed'")
    op.create_table(
        "session_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("idle_timeout_minutes", sa.Integer(), nullable=True),
        sa.Column("idle_warning_seconds", sa.Integer(), nullable=True),
        sa.Column("max_session_hours", sa.Integer(), nullable=True),
        sa.Column(
            "updated_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("company_id", name="uq_session_settings_company"),
        sa.CheckConstraint(
            "idle_timeout_minutes IS NULL OR idle_timeout_minutes = 0 "
            "OR idle_timeout_minutes BETWEEN 5 AND 1440",
            name="ck_session_settings_idle",
        ),
        sa.CheckConstraint(
            "idle_warning_seconds IS NULL OR idle_warning_seconds BETWEEN 10 AND 600",
            name="ck_session_settings_warning",
        ),
        sa.CheckConstraint(
            "max_session_hours IS NULL OR max_session_hours = 0 "
            "OR max_session_hours BETWEEN 1 AND 720",
            name="ck_session_settings_max",
        ),
    )
    op.create_index("ix_session_settings_id", "session_settings", ["id"])
    op.create_index("ix_session_settings_company_id", "session_settings", ["company_id"])


def downgrade() -> None:
    op.drop_index("ix_session_settings_company_id", table_name="session_settings")
    op.drop_index("ix_session_settings_id", table_name="session_settings")
    op.drop_table("session_settings")
    # Postgres can't drop ENUM values; session_settings_changed stays in
    # `eventtype` (same as c4e6a8b0d2f1).
