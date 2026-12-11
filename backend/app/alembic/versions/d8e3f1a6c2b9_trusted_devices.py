"""trusted devices (skip the sign-in code on a trusted browser)

Revision ID: d8e3f1a6c2b9
Revises: 3915577ff612
Create Date: 2026-10-13

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d8e3f1a6c2b9"
down_revision: str | Sequence[str] | None = "3915577ff612"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for value in (
        "trusted_device_added",
        "trusted_device_used",
        "trusted_device_revoked",
    ):
        op.execute(f"ALTER TYPE eventtype ADD VALUE IF NOT EXISTS '{value}'")

    op.create_table(
        "trusted_devices",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_ip", sa.String(length=45), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_trusted_devices_id"), "trusted_devices", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_trusted_devices_user_id"), "trusted_devices", ["user_id"], unique=False
    )
    op.create_index(
        op.f("ix_trusted_devices_token_hash"),
        "trusted_devices",
        ["token_hash"],
        unique=True,
    )
    op.create_index(
        op.f("ix_trusted_devices_expires_at"),
        "trusted_devices",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_trusted_devices_expires_at"), table_name="trusted_devices")
    op.drop_index(op.f("ix_trusted_devices_token_hash"), table_name="trusted_devices")
    op.drop_index(op.f("ix_trusted_devices_user_id"), table_name="trusted_devices")
    op.drop_index(op.f("ix_trusted_devices_id"), table_name="trusted_devices")
    op.drop_table("trusted_devices")
    # Postgres can't drop ENUM values; the three event types stay in `eventtype`.
