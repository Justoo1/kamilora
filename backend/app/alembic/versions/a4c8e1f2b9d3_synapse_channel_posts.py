"""synapse: post subjects, announcements, channel moderation and layout

Revision ID: a4c8e1f2b9d3
Revises: 9cac1cce1b37
Create Date: 2026-11-23

Teams' channel posts (ADR 0001 D4/D7 amendment, 2026-11-23):
- synapse_channel_messages.subject (trigram-indexed for search) / is_announcement
- synapse_message_revisions.subject — an edited subject keeps its old value
- synapse_channels.posting_policy (who starts new posts) and layout (chat/posts)

Hand-authored and limited to Synapse tables.
"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a4c8e1f2b9d3"
down_revision: Union[str, Sequence[str], None] = "9cac1cce1b37"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POSTING_POLICY = postgresql.ENUM(
    "everyone", "admins", name="synapse_posting_policy", create_type=False
)
CHANNEL_LAYOUT = postgresql.ENUM(
    "chat", "posts", name="synapse_channel_layout", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()
    POSTING_POLICY.create(bind, checkfirst=True)
    CHANNEL_LAYOUT.create(bind, checkfirst=True)
    op.add_column(
        "synapse_channels",
        sa.Column(
            "posting_policy",
            POSTING_POLICY,
            nullable=False,
            server_default="everyone",
        ),
    )
    op.add_column(
        "synapse_channels",
        sa.Column("layout", CHANNEL_LAYOUT, nullable=False, server_default="chat"),
    )
    op.add_column(
        "synapse_channel_messages",
        sa.Column("subject", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "synapse_channel_messages",
        sa.Column(
            "is_announcement", sa.Boolean(), nullable=False, server_default="false"
        ),
    )
    op.create_index(
        "ix_synapse_messages_subject_trgm",
        "synapse_channel_messages",
        ["subject"],
        postgresql_using="gin",
        postgresql_ops={"subject": "gin_trgm_ops"},
    )
    op.add_column(
        "synapse_message_revisions",
        sa.Column("subject", sa.String(length=200), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("synapse_message_revisions", "subject")
    op.drop_index(
        "ix_synapse_messages_subject_trgm", table_name="synapse_channel_messages"
    )
    op.drop_column("synapse_channel_messages", "is_announcement")
    op.drop_column("synapse_channel_messages", "subject")
    op.drop_column("synapse_channels", "layout")
    op.drop_column("synapse_channels", "posting_policy")
    bind = op.get_bind()
    CHANNEL_LAYOUT.drop(bind, checkfirst=True)
    POSTING_POLICY.drop(bind, checkfirst=True)
