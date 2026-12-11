"""synapse: record references, system posts + feeds, @mentions

Revision ID: 0654be8d7549
Revises: 462b4b9cb57e
Create Date: 2026-11-06

ADR 0001 D9, D10, D15 (docs/decisions/0001-synapse-teams-parity.md):
- synapse_message_record_refs — ERP records a message links to
- synapse_channel_messages.kind / source_app — system posts from modules
- synapse_channel_feeds — channels subscribed to a module feed
- synapse_message_mentions — people @mentioned in a message

Hand-authored and limited to Synapse tables.
"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0654be8d7549"
down_revision: Union[str, Sequence[str], None] = "462b4b9cb57e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _base_columns() -> list:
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
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    ]


def _base_indexes(table: str) -> None:
    op.create_index(op.f(f"ix_{table}_company_id"), table, ["company_id"])
    op.create_index(op.f(f"ix_{table}_id"), table, ["id"])


def _drop_base_indexes(table: str) -> None:
    op.drop_index(op.f(f"ix_{table}_id"), table_name=table)
    op.drop_index(op.f(f"ix_{table}_company_id"), table_name=table)


def upgrade() -> None:
    sa.Enum("user", "system", name="synapse_message_kind").create(
        op.get_bind(), checkfirst=True
    )
    op.add_column(
        "synapse_channel_messages",
        sa.Column(
            "kind",
            postgresql.ENUM(name="synapse_message_kind", create_type=False),
            nullable=False,
            server_default="user",
        ),
    )
    op.add_column(
        "synapse_channel_messages",
        sa.Column("source_app", sa.String(length=64), nullable=True),
    )

    op.create_table(
        "synapse_message_record_refs",
        sa.Column("message_id", sa.UUID(), nullable=False),
        sa.Column("res_model", sa.String(length=64), nullable=False),
        sa.Column("res_id", sa.UUID(), nullable=False),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["message_id"], ["synapse_channel_messages.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "message_id", "res_model", "res_id", name="uq_synapse_message_record_ref"
        ),
    )
    _base_indexes("synapse_message_record_refs")
    op.create_index(
        "ix_synapse_record_refs_message", "synapse_message_record_refs", ["message_id"]
    )
    op.create_index(
        "ix_synapse_record_refs_record",
        "synapse_message_record_refs",
        ["res_model", "res_id"],
    )

    op.create_table(
        "synapse_message_mentions",
        sa.Column("message_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["message_id"], ["synapse_channel_messages.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("message_id", "user_id", name="uq_synapse_message_mention"),
    )
    _base_indexes("synapse_message_mentions")
    op.create_index("ix_synapse_mentions_user", "synapse_message_mentions", ["user_id"])

    op.create_table(
        "synapse_channel_feeds",
        sa.Column("channel_id", sa.UUID(), nullable=False),
        sa.Column("feed_key", sa.String(length=128), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["channel_id"], ["synapse_channels.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("channel_id", "feed_key", name="uq_synapse_channel_feed"),
    )
    _base_indexes("synapse_channel_feeds")
    op.create_index(
        "ix_synapse_channel_feeds_key", "synapse_channel_feeds", ["feed_key"]
    )


def downgrade() -> None:
    op.drop_index("ix_synapse_channel_feeds_key", table_name="synapse_channel_feeds")
    _drop_base_indexes("synapse_channel_feeds")
    op.drop_table("synapse_channel_feeds")

    op.drop_index("ix_synapse_mentions_user", table_name="synapse_message_mentions")
    _drop_base_indexes("synapse_message_mentions")
    op.drop_table("synapse_message_mentions")

    op.drop_index(
        "ix_synapse_record_refs_record", table_name="synapse_message_record_refs"
    )
    op.drop_index(
        "ix_synapse_record_refs_message", table_name="synapse_message_record_refs"
    )
    _drop_base_indexes("synapse_message_record_refs")
    op.drop_table("synapse_message_record_refs")

    op.drop_column("synapse_channel_messages", "source_app")
    op.drop_column("synapse_channel_messages", "kind")
    sa.Enum(name="synapse_message_kind").drop(op.get_bind(), checkfirst=True)
