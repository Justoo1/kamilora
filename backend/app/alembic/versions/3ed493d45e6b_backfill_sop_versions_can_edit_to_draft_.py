"""backfill sop_versions.can_edit to draft/edit states only

Revision ID: 3ed493d45e6b
Revises: b44c063becd1
Create Date: 2026-08-13 16:26:58.517698

e5f2a3b4c6d7 backfilled can_edit as `state <> 'approved'`, which marks
inqueue and rejected rows editable too — but submit_version, reject_version,
and resubmit_version never wrote can_edit, so it silently carried whatever
value a version had from an earlier state (True, from the model default,
for anything that started life as a draft). _CONTENT_EDITABLE_STATES has
only ever been {draft, edit}; align the stored flag with that.

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3ed493d45e6b'
down_revision: Union[str, Sequence[str], None] = 'b44c063becd1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        """
        UPDATE sop_versions
        SET can_edit = (state IN ('draft', 'edit'))
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Restore e5f2a3b4c6d7's original (incorrect) backfill logic.
    op.execute(
        """
        UPDATE sop_versions
        SET can_edit = (state <> 'approved')
        """
    )
