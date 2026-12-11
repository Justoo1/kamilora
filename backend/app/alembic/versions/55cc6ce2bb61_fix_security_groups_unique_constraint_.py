"""fix security_groups unique constraint to (name, app_name)

Revision ID: 55cc6ce2bb61
Revises: d5e6f7a8b9c0
Create Date: 2026-08-26 18:55:51.060768

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '55cc6ce2bb61'
down_revision: Union[str, Sequence[str], None] = 'd5e6f7a8b9c0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Drop the old unique constraint on name only
    op.drop_constraint("security_groups_name_key", "security_groups", type_="unique")
    # Create the new composite unique constraint on (name, app_name)
    op.create_unique_constraint("uq_security_group_name_app", "security_groups", ["name", "app_name"])


def downgrade() -> None:
    """Downgrade schema."""
    # Revert to unique constraint on name only
    op.drop_constraint("uq_security_group_name_app", "security_groups", type_="unique")
    op.create_unique_constraint("security_groups_name_key", "security_groups", ["name"])
