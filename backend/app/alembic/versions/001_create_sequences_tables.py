"""Create sequences and sequence_date_ranges tables

Revision ID: 2a3b4c5d6e7f
Revises: f3abc2b7bcb1
Create Date: 2026-09-11 00:00:00.000000

"""
from collections.abc import Sequence as AlembicSequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "2a3b4c5d6e7f"
down_revision: str | AlembicSequence[str] | None = "f3abc2b7bcb1"
branch_labels: str | AlembicSequence[str] | None = None
depends_on: str | AlembicSequence[str] | None = None


def upgrade() -> None:
    """Create sequence tables."""
    # Create sequences table (enum will be auto-created by sa.Enum)
    op.create_table(
        'sequences',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=True),
        sa.Column('name', sa.String(200), nullable=False),
        sa.Column('code', sa.String(50), nullable=True),
        sa.Column('implementation', sa.Enum('standard', 'no_gap', name='sequence_implementation_enum', native_enum=True), nullable=False, server_default='standard'),
        sa.Column('active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('prefix', sa.String(100), nullable=False, server_default=''),
        sa.Column('suffix', sa.String(100), nullable=False, server_default=''),
        sa.Column('number_next', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('number_increment', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('padding', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('company_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('use_date_range', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('db_sequence_name', sa.String(63), nullable=True),
        sa.CheckConstraint('number_increment != 0', name='ck_sequences_number_increment_nonzero'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.Index('ix_sequences_code', 'code'),
        sa.Index('ix_sequences_company_id', 'company_id'),
        sa.Index('ix_sequences_code_company', 'code', 'company_id'),
        sa.PrimaryKeyConstraint('id'),
    )

    # Create sequence_date_ranges table
    op.create_table(
        'sequence_date_ranges',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=True),
        sa.Column('date_from', sa.Date(), nullable=False),
        sa.Column('date_to', sa.Date(), nullable=False),
        sa.Column('sequence_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('number_next', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('db_sequence_name', sa.String(63), nullable=True),
        sa.CheckConstraint('date_from <= date_to', name='ck_sequence_date_ranges_order'),
        sa.ForeignKeyConstraint(['sequence_id'], ['sequences.id'], ondelete='CASCADE'),
        sa.Index('ix_sequence_date_ranges_sequence_id', 'sequence_id'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('sequence_id', 'date_from', 'date_to', name='uq_sequence_date_ranges_range'),
    )


def downgrade() -> None:
    """Drop sequence tables."""
    op.drop_table('sequence_date_ranges')
    op.drop_table('sequences')
    # Enum type will be auto-cleaned if not referenced elsewhere
