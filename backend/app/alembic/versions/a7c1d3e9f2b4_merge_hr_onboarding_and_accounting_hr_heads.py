"""merge hr onboarding and accounting+hr heads

Revision ID: a7c1d3e9f2b4
Revises: e3f4a5b6c7d8, f0f5aa3a78b8
Create Date: 2026-05-15 00:00:00.000000

"""
from typing import Sequence, Union

revision: str = 'a7c1d3e9f2b4'
down_revision: Union[str, Sequence[str], None] = ('e3f4a5b6c7d8', 'f0f5aa3a78b8')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
