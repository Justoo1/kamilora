"""synapse: attachments, reactions, threads

Revision ID: bb2387598f4c
Revises: 7deef3bd2e8d
Create Date: 2026-11-05

ADR 0001 D2–D4 (docs/decisions/0001-synapse-teams-parity.md):
- synapse_message_attachments — files shared in a channel (staged until posted)
- synapse_message_reactions — one user's emoji on one message
- synapse_channel_messages.thread_root_id / thread_reply_count / thread_last_reply_at
- synapse_thread_follows — who follows a thread + their read cursor in it

Hand-authored and limited to Synapse tables.
"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "bb2387598f4c"
down_revision: Union[str, Sequence[str], None] = "7deef3bd2e8d"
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
    op.add_column(
        "synapse_channel_messages",
        sa.Column("thread_root_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "synapse_channel_messages",
        sa.Column(
            "thread_reply_count", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "synapse_channel_messages",
        sa.Column("thread_last_reply_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_synapse_messages_thread_root",
        "synapse_channel_messages",
        "synapse_channel_messages",
        ["thread_root_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_synapse_messages_thread_created",
        "synapse_channel_messages",
        ["thread_root_id", "created_at"],
    )

    op.create_table(
        "synapse_message_attachments",
        sa.Column("channel_id", sa.UUID(), nullable=False),
        sa.Column("message_id", sa.UUID(), nullable=True),
        sa.Column("uploaded_by", sa.UUID(), nullable=True),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=127), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("storage_backend", sa.String(length=16), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["channel_id"], ["synapse_channels.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["message_id"], ["synapse_channel_messages.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], ondelete="SET NULL"),
    )
    _base_indexes("synapse_message_attachments")
    op.create_index(
        "ix_synapse_attachments_channel_created",
        "synapse_message_attachments",
        ["channel_id", "created_at"],
    )
    op.create_index(
        "ix_synapse_attachments_message", "synapse_message_attachments", ["message_id"]
    )

    op.create_table(
        "synapse_message_reactions",
        sa.Column("message_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("emoji", sa.String(length=16), nullable=False),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["message_id"], ["synapse_channel_messages.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "message_id", "user_id", "emoji", name="uq_synapse_message_reaction"
        ),
    )
    _base_indexes("synapse_message_reactions")
    op.create_index(
        "ix_synapse_reactions_message", "synapse_message_reactions", ["message_id"]
    )

    op.create_table(
        "synapse_thread_follows",
        sa.Column("root_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("last_read_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["root_id"], ["synapse_channel_messages.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("root_id", "user_id", name="uq_synapse_thread_follow"),
    )
    _base_indexes("synapse_thread_follows")
    op.create_index(
        "ix_synapse_thread_follows_user", "synapse_thread_follows", ["user_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_synapse_thread_follows_user", table_name="synapse_thread_follows")
    _drop_base_indexes("synapse_thread_follows")
    op.drop_table("synapse_thread_follows")

    op.drop_index(
        "ix_synapse_reactions_message", table_name="synapse_message_reactions"
    )
    _drop_base_indexes("synapse_message_reactions")
    op.drop_table("synapse_message_reactions")

    op.drop_index(
        "ix_synapse_attachments_message", table_name="synapse_message_attachments"
    )
    op.drop_index(
        "ix_synapse_attachments_channel_created",
        table_name="synapse_message_attachments",
    )
    _drop_base_indexes("synapse_message_attachments")
    op.drop_table("synapse_message_attachments")

    op.drop_index(
        "ix_synapse_messages_thread_created", table_name="synapse_channel_messages"
    )
    op.drop_constraint(
        "fk_synapse_messages_thread_root",
        "synapse_channel_messages",
        type_="foreignkey",
    )
    op.drop_column("synapse_channel_messages", "thread_last_reply_at")
    op.drop_column("synapse_channel_messages", "thread_reply_count")
    op.drop_column("synapse_channel_messages", "thread_root_id")
