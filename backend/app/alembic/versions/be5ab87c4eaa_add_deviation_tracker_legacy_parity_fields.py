"""add deviation tracker legacy parity fields

Revision ID: be5ab87c4eaa
Revises: 79c7c0d67e97
Create Date: 2026-10-06 00:00:00.000000

Closes a field-parity gap found by comparing the live frontend against the
legacy Odoo module (kept at the repo root, ``deviation_tracker/``, as
reference material — see ``docs/JIRA_DEVIATION_TRACKER_SPRINTS.md``'s
"Source material" section): a real chunk of the legacy ``deviation.tracker``
model's fields were never ported during Sprints 1-6. All plain scalar/FK
columns — no new enum types needed.

``is_active`` also closes a confirmed dead verb: ``permissions.py``'s
``archive`` verb for "Deviation Admin" had no backing column/endpoint before
this migration (documented in ``test_permission_matrix.py``'s
``KNOWN_UNENFORCED_VERBS`` allowlist, now removed from it).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'be5ab87c4eaa'
down_revision: Union[str, Sequence[str], None] = '79c7c0d67e97'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('dvt_deviation', sa.Column('date_of_occurrence', sa.Date(), nullable=True))
    op.add_column('dvt_deviation', sa.Column('date_initiated', sa.Date(), nullable=True))
    op.add_column('dvt_deviation', sa.Column('directive', sa.Text(), nullable=True))
    op.add_column('dvt_deviation', sa.Column('impact_note', sa.Text(), nullable=True))
    op.add_column('dvt_deviation', sa.Column('additional_information', sa.Text(), nullable=True))
    op.add_column('dvt_deviation', sa.Column('affected_animal', sa.String(length=255), nullable=True))
    op.add_column('dvt_deviation', sa.Column('study_day', sa.String(length=32), nullable=True))
    op.add_column('dvt_deviation', sa.Column('sop_section_title', sa.String(length=255), nullable=True))
    op.add_column('dvt_deviation', sa.Column('protocol_section_title', sa.String(length=255), nullable=True))
    op.add_column('dvt_deviation', sa.Column('method_section_title', sa.String(length=255), nullable=True))
    op.add_column('dvt_deviation', sa.Column('method_sequence', sa.String(length=64), nullable=True))
    op.add_column('dvt_deviation', sa.Column('external_study_director', sa.String(length=255), nullable=True))
    op.add_column('dvt_deviation', sa.Column('study_contributor_id', sa.UUID(), nullable=True))
    op.add_column(
        'dvt_deviation',
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
    )
    op.add_column(
        'dvt_deviation',
        sa.Column('notify_on_overdue', sa.Boolean(), nullable=False, server_default='true'),
    )
    op.create_foreign_key(
        'dvt_deviation_study_contributor_id_fkey',
        'dvt_deviation',
        'users',
        ['study_contributor_id'],
        ['id'],
        ondelete='SET NULL',
    )


def downgrade() -> None:
    op.drop_constraint(
        'dvt_deviation_study_contributor_id_fkey', 'dvt_deviation', type_='foreignkey'
    )
    op.drop_column('dvt_deviation', 'notify_on_overdue')
    op.drop_column('dvt_deviation', 'is_active')
    op.drop_column('dvt_deviation', 'study_contributor_id')
    op.drop_column('dvt_deviation', 'external_study_director')
    op.drop_column('dvt_deviation', 'method_sequence')
    op.drop_column('dvt_deviation', 'method_section_title')
    op.drop_column('dvt_deviation', 'protocol_section_title')
    op.drop_column('dvt_deviation', 'sop_section_title')
    op.drop_column('dvt_deviation', 'study_day')
    op.drop_column('dvt_deviation', 'affected_animal')
    op.drop_column('dvt_deviation', 'additional_information')
    op.drop_column('dvt_deviation', 'impact_note')
    op.drop_column('dvt_deviation', 'directive')
    op.drop_column('dvt_deviation', 'date_initiated')
    op.drop_column('dvt_deviation', 'date_of_occurrence')
