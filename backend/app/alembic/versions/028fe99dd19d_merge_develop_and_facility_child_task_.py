"""merge develop and facility child task non skilled heads

70429cc59236 (develop's expiration_duration/chatter-activities merge) and
a3c7e9d2f514 (facility_child_tasks.is_non_skilled, this branch) were written
independently on separate branches, leaving two heads once develop was merged
into feature/facility. This joins them. No schema change.

Revision ID: 028fe99dd19d
Revises: 70429cc59236, a3c7e9d2f514
Create Date: 2026-10-15 16:00:39.540730

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '028fe99dd19d'
down_revision: Union[str, Sequence[str], None] = ('70429cc59236', 'a3c7e9d2f514')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
