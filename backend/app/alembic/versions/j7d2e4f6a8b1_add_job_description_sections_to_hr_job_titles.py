"""add job description sections to hr_job_titles

Revision ID: j7d2e4f6a8b1
Revises: 272a40b465a9
Create Date: 2026-10-26 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "j7d2e4f6a8b1"
down_revision: Union[str, Sequence[str], None] = "272a40b465a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = (
    "job_summary",
    "key_responsibilities",
    "supervision",
    "education_experience",
)


def upgrade() -> None:
    """Upgrade schema."""
    for name in _COLUMNS:
        op.add_column("hr_job_titles", sa.Column(name, sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    for name in reversed(_COLUMNS):
        op.drop_column("hr_job_titles", name)
