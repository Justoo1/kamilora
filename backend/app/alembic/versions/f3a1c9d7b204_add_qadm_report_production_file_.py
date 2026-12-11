"""add qadm report production file location and task assignment

Revision ID: f3a1c9d7b204
Revises: d9b4e7c0f123
Create Date: 2026-10-05 00:00:00.000001

Closes a gap found while comparing Report Production against the legacy
``study.document.format`` form: it had a "File Location" field (a plain
network-share path, e.g. ``O:\\Studies\\...\\Report.docx`` — not an upload,
just a recorded path string) which the rebuild had no column for at all.
``ReportFormatTask.assignee_id`` already existed on this table from Phase 3
but was never reachable from the API — no code path ever set it. Nothing to
add there; the fix is wiring the column up in the service/controller layer.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f3a1c9d7b204'
down_revision: Union[str, Sequence[str], None] = 'd9b4e7c0f123'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'qadm_report_production',
        sa.Column('file_location', sa.String(length=1024), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('qadm_report_production', 'file_location')
