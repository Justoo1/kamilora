"""merge develop and veterinary heads

21f45af85df0 (develop's document-management "one template per document per
record" migration) and 669b86bb63e7 (create veterinary module, this branch)
were written independently on separate branches, leaving two heads once
develop was merged into feature/veterinary. This joins them. No schema change.

Revision ID: 1ced3624941a
Revises: 21f45af85df0, 669b86bb63e7
Create Date: 2026-10-17 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1ced3624941a'
down_revision: Union[str, Sequence[str], None] = ('21f45af85df0', '669b86bb63e7')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
