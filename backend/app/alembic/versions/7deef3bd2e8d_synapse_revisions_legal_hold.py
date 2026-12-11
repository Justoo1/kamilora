"""synapse: message revisions + channel legal hold

Revision ID: 7deef3bd2e8d
Revises: 1e4bde8c8d0f
Create Date: 2026-11-05

ADR 0001 D1 (docs/decisions/0001-synapse-teams-parity.md):
- synapse_message_revisions — append-only prior text of edited/deleted messages
- synapse_channels.legal_hold_at / legal_hold_by / legal_hold_reason
- synapse_channel_hold_events — log of every hold placed / released

Hand-authored and limited to Synapse tables (autogenerate also picks up other
modules' unrelated drift).
"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7deef3bd2e8d"
down_revision: Union[str, Sequence[str], None] = "1e4bde8c8d0f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _base_columns() -> list[sa.Column]:
    return [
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
    ]


def _base_indexes(table: str) -> None:
    op.create_index(op.f(f"ix_{table}_company_id"), table, ["company_id"])
    op.create_index(op.f(f"ix_{table}_id"), table, ["id"])


def upgrade() -> None:
    bind = op.get_bind()
    sa.Enum("original", "edit", "delete", name="synapse_revision_kind").create(
        bind, checkfirst=True
    )
    sa.Enum("placed", "released", name="synapse_hold_action").create(
        bind, checkfirst=True
    )

    op.add_column(
        "synapse_channels",
        sa.Column("legal_hold_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "synapse_channels", sa.Column("legal_hold_by", sa.UUID(), nullable=True)
    )
    op.add_column(
        "synapse_channels",
        sa.Column("legal_hold_reason", sa.String(length=1000), nullable=True),
    )
    op.create_foreign_key(
        "fk_synapse_channels_legal_hold_by_users",
        "synapse_channels",
        "users",
        ["legal_hold_by"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "synapse_message_revisions",
        sa.Column("message_id", sa.UUID(), nullable=False),
        sa.Column(
            "kind",
            postgresql.ENUM(name="synapse_revision_kind", create_type=False),
            nullable=False,
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["message_id"], ["synapse_channel_messages.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    _base_indexes("synapse_message_revisions")
    op.create_index(
        "ix_synapse_revisions_message_created",
        "synapse_message_revisions",
        ["message_id", "created_at"],
    )

    op.create_table(
        "synapse_channel_hold_events",
        sa.Column("channel_id", sa.UUID(), nullable=False),
        sa.Column(
            "action",
            postgresql.ENUM(name="synapse_hold_action", create_type=False),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=1000), nullable=False),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["channel_id"], ["synapse_channels.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    _base_indexes("synapse_channel_hold_events")
    op.create_index(
        "ix_synapse_hold_events_channel_created",
        "synapse_channel_hold_events",
        ["channel_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_synapse_hold_events_channel_created",
        table_name="synapse_channel_hold_events",
    )
    op.drop_index(
        op.f("ix_synapse_channel_hold_events_id"),
        table_name="synapse_channel_hold_events",
    )
    op.drop_index(
        op.f("ix_synapse_channel_hold_events_company_id"),
        table_name="synapse_channel_hold_events",
    )
    op.drop_table("synapse_channel_hold_events")

    op.drop_index(
        "ix_synapse_revisions_message_created", table_name="synapse_message_revisions"
    )
    op.drop_index(
        op.f("ix_synapse_message_revisions_id"), table_name="synapse_message_revisions"
    )
    op.drop_index(
        op.f("ix_synapse_message_revisions_company_id"),
        table_name="synapse_message_revisions",
    )
    op.drop_table("synapse_message_revisions")

    op.drop_constraint(
        "fk_synapse_channels_legal_hold_by_users",
        "synapse_channels",
        type_="foreignkey",
    )
    op.drop_column("synapse_channels", "legal_hold_reason")
    op.drop_column("synapse_channels", "legal_hold_by")
    op.drop_column("synapse_channels", "legal_hold_at")

    bind = op.get_bind()
    sa.Enum(name="synapse_hold_action").drop(bind, checkfirst=True)
    sa.Enum(name="synapse_revision_kind").drop(bind, checkfirst=True)
