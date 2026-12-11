"""synapse: chat mute/pin/draft, user settings, pinned messages, trigram search

Revision ID: 462b4b9cb57e
Revises: bb2387598f4c
Create Date: 2026-11-05

ADR 0001 D6–D8 (docs/decisions/0001-synapse-teams-parity.md):
- synapse_channel_members.is_muted / pinned_at / draft_body / draft_updated_at
- synapse_user_settings (enter_to_send)
- synapse_channel_messages.pinned_at / pinned_by
- pg_trgm + GIN trigram index on synapse_channel_messages.body

pg_trgm is a trusted extension (PostgreSQL 13+), so the database owner can
create it without superuser. Hand-authored and limited to Synapse tables.
"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "462b4b9cb57e"
down_revision: Union[str, Sequence[str], None] = "bb2387598f4c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "synapse_channel_members",
        sa.Column("is_muted", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "synapse_channel_members",
        sa.Column("pinned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "synapse_channel_members", sa.Column("draft_body", sa.Text(), nullable=True)
    )
    op.add_column(
        "synapse_channel_members",
        sa.Column("draft_updated_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column(
        "synapse_channel_messages",
        sa.Column("pinned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "synapse_channel_messages", sa.Column("pinned_by", sa.UUID(), nullable=True)
    )
    op.create_foreign_key(
        "fk_synapse_messages_pinned_by_users",
        "synapse_channel_messages",
        "users",
        ["pinned_by"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "synapse_user_settings",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("enter_to_send", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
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
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_synapse_user_settings"),
    )
    op.create_index(
        op.f("ix_synapse_user_settings_company_id"),
        "synapse_user_settings",
        ["company_id"],
    )
    op.create_index(
        op.f("ix_synapse_user_settings_id"), "synapse_user_settings", ["id"]
    )

    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_index(
        "ix_synapse_messages_body_trgm",
        "synapse_channel_messages",
        ["body"],
        postgresql_using="gin",
        postgresql_ops={"body": "gin_trgm_ops"},
    )


def downgrade() -> None:
    # pg_trgm stays: other objects may come to depend on it, and an unused
    # extension costs nothing.
    op.drop_index(
        "ix_synapse_messages_body_trgm", table_name="synapse_channel_messages"
    )
    op.drop_index(
        op.f("ix_synapse_user_settings_id"), table_name="synapse_user_settings"
    )
    op.drop_index(
        op.f("ix_synapse_user_settings_company_id"),
        table_name="synapse_user_settings",
    )
    op.drop_table("synapse_user_settings")
    op.drop_constraint(
        "fk_synapse_messages_pinned_by_users",
        "synapse_channel_messages",
        type_="foreignkey",
    )
    op.drop_column("synapse_channel_messages", "pinned_by")
    op.drop_column("synapse_channel_messages", "pinned_at")
    op.drop_column("synapse_channel_members", "draft_updated_at")
    op.drop_column("synapse_channel_members", "draft_body")
    op.drop_column("synapse_channel_members", "pinned_at")
    op.drop_column("synapse_channel_members", "is_muted")
