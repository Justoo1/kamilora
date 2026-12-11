"""merge synapse teams-parity and chem balance equipment heads

Revision ID: 2024971989fa
Revises: 3b598cf53278, c2f6a4e8d917
Create Date: 2026-11-06 13:00:25.827105

Joins the Synapse Teams-parity chain (7deef3bd2e8d → … → 3b598cf53278) and
chem_inventory's balance_used_equipment_id (c2f6a4e8d917), which both branched
from 1e4bde8c8d0f. They touch unrelated tables, so order doesn't matter; a
merge (not re-parenting) lets each database apply whichever side it lacks.
"""

from collections.abc import Sequence
from typing import Union

revision: str = "2024971989fa"
down_revision: Union[str, Sequence[str], None] = ("3b598cf53278", "c2f6a4e8d917")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
