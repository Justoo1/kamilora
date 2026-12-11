"""synapse: channels linked to ERP records (study channels)

Revision ID: dfab233a4817
Revises: 0654be8d7549
Create Date: 2026-11-06

ADR 0001 D11 + amendment (docs/decisions/0001-synapse-teams-parity.md):
- synapse_channels.linked_res_model / linked_res_id, unique per company+record
- synapse_channel_members.managed — kept in step with the record's team

Hand-authored and limited to Synapse tables.
"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "dfab233a4817"
down_revision: Union[str, Sequence[str], None] = "0654be8d7549"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "synapse_channels",
        sa.Column("linked_res_model", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "synapse_channels", sa.Column("linked_res_id", sa.UUID(), nullable=True)
    )
    op.create_index(
        "uq_synapse_channels_linked_record",
        "synapse_channels",
        ["company_id", "linked_res_model", "linked_res_id"],
        unique=True,
        postgresql_where=sa.text("linked_res_model IS NOT NULL"),
    )
    op.add_column(
        "synapse_channel_members",
        sa.Column("managed", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("synapse_channel_members", "managed")
    op.drop_index("uq_synapse_channels_linked_record", table_name="synapse_channels")
    op.drop_column("synapse_channels", "linked_res_id")
    op.drop_column("synapse_channels", "linked_res_model")
