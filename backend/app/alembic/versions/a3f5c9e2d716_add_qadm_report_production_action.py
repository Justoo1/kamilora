"""add qadm report production action

Revision ID: a3f5c9e2d716
Revises: 8892c6df8d2d
Create Date: 2026-10-02 16:30:00.000000

QADM rebuild, Phase 3 follow-up (see the approved plan): an ad-hoc follow-up
item raised against a report production — mirrors the legacy's
``study.format.action``, the same lineage as the audit's
``study.audit.action`` (which the rebuild already upgraded into the
structured ``Finding``). This one stays plain CRUD, same reasoning as
``qadm_capa_action``.

Slotted in before the Phase 4 CAPA migration (``80618b8013e5``), which does
not reference this table.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a3f5c9e2d716'
down_revision: Union[str, Sequence[str], None] = '8892c6df8d2d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'qadm_report_production_action',
        sa.Column('production_id', sa.UUID(), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('assignee_id', sa.UUID(), nullable=True),
        sa.Column('due_date', sa.Date(), nullable=True),
        sa.Column(
            'state',
            sa.Enum(
                'draft', 'in_progress', 'completed', 'cancelled',
                name='qadm_report_production_action_state',
            ),
            server_default='draft', nullable=False,
        ),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('company_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['assignee_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['production_id'], ['qadm_report_production.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_qadm_report_production_action_company_id'), 'qadm_report_production_action', ['company_id'], unique=False)
    op.create_index(op.f('ix_qadm_report_production_action_id'), 'qadm_report_production_action', ['id'], unique=False)
    op.create_index('ix_qadm_report_production_action_production', 'qadm_report_production_action', ['production_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_qadm_report_production_action_production', table_name='qadm_report_production_action')
    op.drop_index(op.f('ix_qadm_report_production_action_id'), table_name='qadm_report_production_action')
    op.drop_index(op.f('ix_qadm_report_production_action_company_id'), table_name='qadm_report_production_action')
    op.drop_table('qadm_report_production_action')
