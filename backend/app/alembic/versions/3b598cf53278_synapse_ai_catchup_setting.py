"""synapse: company switch for AI catch-up

Revision ID: 3b598cf53278
Revises: dfab233a4817
Create Date: 2026-11-06

ADR 0001 D12: companies.synapse_ai_catchup_enabled, off by default.
"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "3b598cf53278"
down_revision: Union[str, Sequence[str], None] = "dfab233a4817"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "companies",
        sa.Column(
            "synapse_ai_catchup_enabled",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )


def downgrade() -> None:
    op.drop_column("companies", "synapse_ai_catchup_enabled")
