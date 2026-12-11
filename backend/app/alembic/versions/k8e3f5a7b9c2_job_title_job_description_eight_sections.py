"""job title job description: eight sections

Revision ID: k8e3f5a7b9c2
Revises: j7d2e4f6a8b1
Create Date: 2026-10-27 09:00:00.000000

The People Manager's section list replaces the four from j7d2e4f6a8b1. The
two sections that carry over under a new heading are renamed, not dropped,
so text already entered stays put:

    supervision          -> supervisor_responsibilities
    key_responsibilities -> essential_functions

job_summary and education_experience keep their columns (the latter's
heading is now "Education and Experience Preferred").
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "k8e3f5a7b9c2"
down_revision: Union[str, Sequence[str], None] = "j7d2e4f6a8b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RENAMES = (
    ("supervision", "supervisor_responsibilities"),
    ("key_responsibilities", "essential_functions"),
)
_NEW_COLUMNS = (
    "required_skills",
    "physical_demands",
    "work_environment",
    "equal_opportunity_statement",
)


def upgrade() -> None:
    """Upgrade schema."""
    for old, new in _RENAMES:
        op.alter_column("hr_job_titles", old, new_column_name=new)
    for name in _NEW_COLUMNS:
        op.add_column("hr_job_titles", sa.Column(name, sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    for name in reversed(_NEW_COLUMNS):
        op.drop_column("hr_job_titles", name)
    for old, new in reversed(_RENAMES):
        op.alter_column("hr_job_titles", new, new_column_name=old)
