"""Synapse: saved copies and an open/save log for attachments edited live

``synapse_attachment_versions``: one row per editing session of a Word or
Excel attachment opened in the live editor. The upload itself stays untouched
as the original; the newest row is what the channel opens.

``synapse_attachment_events``: who opened or saved such a file, and when.

Revision ID: b7d2f4a6c8e1
Revises: e4b6d8f0a2c3
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b7d2f4a6c8e1"
down_revision: str | Sequence[str] | None = "e4b6d8f0a2c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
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
    ]


def upgrade() -> None:
    op.create_table(
        "synapse_attachment_versions",
        sa.Column("attachment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("saved_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "editor_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_backend", sa.String(length=16), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["attachment_id"], ["synapse_message_attachments.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["saved_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "attachment_id", "version_no", name="uq_synapse_attachment_version_no"
        ),
    )
    op.create_index(
        op.f("ix_synapse_attachment_versions_id"),
        "synapse_attachment_versions",
        ["id"],
    )
    op.create_index(
        op.f("ix_synapse_attachment_versions_company_id"),
        "synapse_attachment_versions",
        ["company_id"],
    )

    op.create_table(
        "synapse_attachment_events",
        sa.Column("attachment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["attachment_id"], ["synapse_message_attachments.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_synapse_attachment_events_id"), "synapse_attachment_events", ["id"]
    )
    op.create_index(
        op.f("ix_synapse_attachment_events_company_id"),
        "synapse_attachment_events",
        ["company_id"],
    )
    op.create_index(
        "ix_synapse_attachment_events_attachment",
        "synapse_attachment_events",
        ["attachment_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("synapse_attachment_events")
    op.drop_table("synapse_attachment_versions")
