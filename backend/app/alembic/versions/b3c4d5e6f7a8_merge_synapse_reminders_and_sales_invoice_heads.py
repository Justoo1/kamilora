"""merge synapse reminders and sales invoice heads

Revision ID: b3c4d5e6f7a8
Revises: 3edaea882edc, 7c9f1a2b4e8d
Create Date: 2026-07-24 00:00:00.000000

"""
from typing import Sequence, Union

revision: str = 'b3c4d5e6f7a8'
down_revision: Union[str, Sequence[str], None] = ('3edaea882edc', '7c9f1a2b4e8d')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
