"""email_notification_settings: notification emails switched on Settings → Technical

Revision ID: e3b7c9d1f5a2
Revises: b9d4e6f8a1c3
Create Date: 2026-12-01 12:00:00.000000

Settings → Technical → Email Configuration lets an administrator switch each
kind of notification email on or off per company (core/email_settings.py). One
row per kind they have switched; no row follows EMAIL_NOTIFICATIONS_DEFAULT.
Sign-in emails have no row and always go.

``eventtype`` gains ``email_settings_changed`` (one per save, old → new).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e3b7c9d1f5a2"
down_revision: str | Sequence[str] | None = "b9d4e6f8a1c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE eventtype ADD VALUE IF NOT EXISTS 'email_settings_changed'")
    op.create_table(
        "email_notification_settings",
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
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "updated_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint(
            "company_id", "category", name="uq_email_notification_settings_kind"
        ),
    )
    op.create_index(
        "ix_email_notification_settings_id", "email_notification_settings", ["id"]
    )
    op.create_index(
        "ix_email_notification_settings_company_id",
        "email_notification_settings",
        ["company_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_email_notification_settings_company_id",
        table_name="email_notification_settings",
    )
    op.drop_index(
        "ix_email_notification_settings_id", table_name="email_notification_settings"
    )
    op.drop_table("email_notification_settings")
    # Postgres can't drop ENUM values; email_settings_changed stays in
    # `eventtype` (same as d8f1a3c5e7b9).
