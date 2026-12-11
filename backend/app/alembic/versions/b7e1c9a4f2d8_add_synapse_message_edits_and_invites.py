"""add synapse message edit/delete fields + channel invites

Revision ID: b7e1c9a4f2d8
Revises: 28a569c3c529
Create Date: 2026-06-03

Adds:
- synapse_channel_messages.edited_at / .deleted_at (message edit + soft delete)
- synapse_channel_invites table + synapse_invite_status enum (invite-to-join flow)

Hand-authored (chained onto the chatter head) because the branch currently has a
second, unrelated migration head from the develop merge, which blocks autogenerate.
"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7e1c9a4f2d8"
down_revision: Union[str, Sequence[str], None] = "28a569c3c529"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "synapse_channel_messages",
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "synapse_channel_messages",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "synapse_channel_invites",
        sa.Column("channel_id", sa.UUID(), nullable=False),
        sa.Column("invited_user_id", sa.UUID(), nullable=False),
        sa.Column("invited_by", sa.UUID(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("pending", "accepted", "declined", name="synapse_invite_status"),
            nullable=False,
        ),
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
        sa.ForeignKeyConstraint(["channel_id"], ["synapse_channels.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["invited_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["invited_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("channel_id", "invited_user_id", name="uq_synapse_invite"),
    )
    op.create_index(
        op.f("ix_synapse_channel_invites_channel_id"),
        "synapse_channel_invites",
        ["channel_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_synapse_channel_invites_company_id"),
        "synapse_channel_invites",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_synapse_channel_invites_id"),
        "synapse_channel_invites",
        ["id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_synapse_channel_invites_invited_user_id"),
        "synapse_channel_invites",
        ["invited_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_synapse_invites_invitee",
        "synapse_channel_invites",
        ["invited_user_id", "status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_synapse_invites_invitee", table_name="synapse_channel_invites")
    op.drop_index(
        op.f("ix_synapse_channel_invites_invited_user_id"),
        table_name="synapse_channel_invites",
    )
    op.drop_index(
        op.f("ix_synapse_channel_invites_id"), table_name="synapse_channel_invites"
    )
    op.drop_index(
        op.f("ix_synapse_channel_invites_company_id"),
        table_name="synapse_channel_invites",
    )
    op.drop_index(
        op.f("ix_synapse_channel_invites_channel_id"),
        table_name="synapse_channel_invites",
    )
    op.drop_table("synapse_channel_invites")
    sa.Enum(name="synapse_invite_status").drop(op.get_bind(), checkfirst=True)

    op.drop_column("synapse_channel_messages", "deleted_at")
    op.drop_column("synapse_channel_messages", "edited_at")
