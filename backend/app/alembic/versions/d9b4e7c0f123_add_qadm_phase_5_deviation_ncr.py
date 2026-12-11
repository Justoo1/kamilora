"""add qadm phase 5 deviation ncr

Revision ID: d9b4e7c0f123
Revises: c482d4b6b768
Create Date: 2026-10-05 00:00:00.000000

QADM rebuild, Phase 5 (see the approved plan): Deviation/NCR — net-new, the
legacy module had no deviation/non-conformance concept at all. One table
with a ``record_type`` discriminator (deviation vs. non_conformance), not
two tables — identical workflow shape, same reasoning as Audit's
``audit_type`` discriminator. ``capa_id`` is a real FK (SET NULL) declared
inline since ``qadm_capa`` already exists by this phase — no deferred-FK
migration needed here, unlike ``qadm_finding.capa_id`` in Phase 4.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'd9b4e7c0f123'
down_revision: Union[str, Sequence[str], None] = 'c482d4b6b768'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'qadm_deviation',
        sa.Column('deviation_number', sa.String(length=32), nullable=False),
        sa.Column(
            'record_type',
            sa.Enum('deviation', 'non_conformance', name='qadm_deviation_record_type'),
            nullable=False,
        ),
        sa.Column('study_id', sa.UUID(), nullable=True),
        sa.Column('room_id', sa.UUID(), nullable=True),
        sa.Column('reported_by_id', sa.UUID(), nullable=True),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('immediate_containment_action', sa.Text(), nullable=True),
        sa.Column('investigation_summary', sa.Text(), nullable=True),
        sa.Column('root_cause_summary', sa.Text(), nullable=True),
        sa.Column(
            'disposition_outcome',
            sa.Enum(
                'capa_required', 'closed_no_capa', 'risk_accepted', 'rejected_not_a_deviation',
                name='qadm_deviation_disposition_outcome',
            ),
            nullable=True,
        ),
        sa.Column('disposition_reason', sa.Text(), nullable=True),
        sa.Column('recurrence_flag', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('recurrence_of_id', sa.UUID(), nullable=True),
        sa.Column('capa_id', sa.UUID(), nullable=True),
        sa.Column(
            'state',
            sa.Enum(
                'draft', 'investigation', 'disposition_pending', 'closed', 'cancelled',
                name='qadm_deviation_state',
            ),
            server_default='draft', nullable=False,
        ),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cancelled_reason', sa.Text(), nullable=True),
        sa.Column('company_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['capa_id'], ['qadm_capa.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['recurrence_of_id'], ['qadm_deviation.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['reported_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['room_id'], ['facility_rooms.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['study_id'], ['sr_study.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_qadm_deviation_company_id'), 'qadm_deviation', ['company_id'], unique=False)
    op.create_index('ix_qadm_deviation_company_state', 'qadm_deviation', ['company_id', 'state'], unique=False)
    op.create_index(op.f('ix_qadm_deviation_deviation_number'), 'qadm_deviation', ['deviation_number'], unique=False)
    op.create_index(op.f('ix_qadm_deviation_id'), 'qadm_deviation', ['id'], unique=False)
    op.create_index('ix_qadm_deviation_room', 'qadm_deviation', ['room_id'], unique=False)
    op.create_index('ix_qadm_deviation_study', 'qadm_deviation', ['study_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_qadm_deviation_study', table_name='qadm_deviation')
    op.drop_index('ix_qadm_deviation_room', table_name='qadm_deviation')
    op.drop_index(op.f('ix_qadm_deviation_id'), table_name='qadm_deviation')
    op.drop_index(op.f('ix_qadm_deviation_deviation_number'), table_name='qadm_deviation')
    op.drop_index('ix_qadm_deviation_company_state', table_name='qadm_deviation')
    op.drop_index(op.f('ix_qadm_deviation_company_id'), table_name='qadm_deviation')
    op.drop_table('qadm_deviation')

    sa.Enum(name='qadm_deviation_state').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='qadm_deviation_disposition_outcome').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='qadm_deviation_record_type').drop(op.get_bind(), checkfirst=True)
