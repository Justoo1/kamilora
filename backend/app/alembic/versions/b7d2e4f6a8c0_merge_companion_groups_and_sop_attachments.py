"""merge companion groups and sop version attachments heads

Revision ID: b7d2e4f6a8c0
Revises: a3f9c1e7b2d4, p6t8v0x2z4b6
Create Date: 2026-11-03 16:00:00.000000

Both branched from 7dc37d95d94f: user_groups.granted_via + companion opt-outs
(feat/module-companion-groups) and SOP version attachments (#389). Nothing to
do beyond joining them.
"""

from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = 'b7d2e4f6a8c0'
down_revision: Union[str, Sequence[str], None] = ('a3f9c1e7b2d4', 'p6t8v0x2z4b6')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
