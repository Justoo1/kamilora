"""convert qadm audit type to configurable catalogs

Revision ID: d2f6a4b8e913
Revises: c3d8e9a2f561
Create Date: 2026-10-05 00:00:00.000004

Phase 1 shipped ``Audit.audit_type`` as a hardcoded Python enum (protocol,
draft_report, final_report, in_life_facility, in_life_procedure) — flagged at
the time as a gap to revisit if the user wanted it tenant-configurable (see
the approved QADM epic plan). This closes that gap, mirroring both the
legacy Odoo module's actual shape (a top-level ``study.audit.type`` catalog
with an ``is_in_life`` flag, plus a separate ``study.in.life.audit.type``
sub-catalog used only for in-life audits) and this rebuild's own Report
Format Type precedent (Phase 3): two new catalog tables, addressed by a
stable ``code`` the same way ``sequences/seed.py`` addresses sequence rows,
so renaming display text or resequencing never breaks an existing Audit's
reference.

Data-preserving: every existing company gets the four Audit Type defaults
(protocol/draft_report/final_report/in_life) and four In-Life Audit Type
defaults (facility_inspection/procedure_review/data_integrity_check/
training_verification) that the old enum's five values implied, and every
existing ``qadm_audit`` row is backfilled onto the matching catalog row —
an audit that was ``in_life_facility`` becomes ``audit_type=in_life`` +
``in_life_audit_type=facility_inspection``, and ``in_life_procedure``
becomes ``in_life`` + ``procedure_review``.

The old enum column's value has to be captured into a plain text column
*before* the enum type is dropped, and the enum type has to be dropped
*before* the new ``qadm_audit_type`` table is created — Postgres backs every
table with an implicit row type of the same name, and a type and a table
sharing one name collide (``type "qadm_audit_type" already exists``) the
instant both would exist at once, even transiently. Hence the unusual
ordering below: capture → drop column → drop enum type → create tables →
seed → backfill from the captured text.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'd2f6a4b8e913'
down_revision: Union[str, Sequence[str], None] = 'c3d8e9a2f561'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── Capture the old enum's value as plain text, then get rid of the enum
    # type entirely — it shares a name with the table this migration is
    # about to create, and Postgres cannot have both exist at once.
    op.add_column(
        'qadm_audit', sa.Column('audit_type_old_code', sa.String(length=32), nullable=True)
    )
    op.execute("UPDATE qadm_audit SET audit_type_old_code = audit_type::text")
    op.drop_column('qadm_audit', 'audit_type')
    sa.Enum(name='qadm_audit_type').drop(op.get_bind(), checkfirst=True)

    op.create_table(
        'qadm_audit_type',
        sa.Column('code', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=128), nullable=False),
        sa.Column('sequence', sa.Integer(), server_default='0', nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('is_in_life', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_qadm_audit_type_company_id'), 'qadm_audit_type', ['company_id'], unique=False)
    op.create_index(op.f('ix_qadm_audit_type_id'), 'qadm_audit_type', ['id'], unique=False)
    op.create_index('ix_qadm_audit_type_company_code', 'qadm_audit_type', ['company_id', 'code'], unique=True)

    op.create_table(
        'qadm_in_life_audit_type',
        sa.Column('code', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=128), nullable=False),
        sa.Column('sequence', sa.Integer(), server_default='0', nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_qadm_in_life_audit_type_company_id'), 'qadm_in_life_audit_type', ['company_id'], unique=False)
    op.create_index(op.f('ix_qadm_in_life_audit_type_id'), 'qadm_in_life_audit_type', ['id'], unique=False)
    op.create_index('ix_qadm_in_life_audit_type_company_code', 'qadm_in_life_audit_type', ['company_id', 'code'], unique=True)

    # Seed every existing company with the same catalog the old enum implied.
    # `WHERE NOT EXISTS` keeps this idempotent against a company a startup-time
    # seeder (`qadm/services/audit_types.py::seed_audit_type_defaults`) may
    # already have touched between deployments.
    op.execute(
        """
        INSERT INTO qadm_audit_type (id, company_id, code, name, sequence, is_in_life, is_active, created_at, updated_at)
        SELECT gen_random_uuid(), c.id, v.code, v.name, v.sequence, v.is_in_life, true, now(), now()
          FROM companies c
         CROSS JOIN (VALUES
                ('protocol', 'Protocol Audit', 10, false),
                ('draft_report', 'Draft Report Audit', 20, false),
                ('final_report', 'Final Report Audit', 30, false),
                ('in_life', 'In-Life Audit', 40, true)
              ) AS v(code, name, sequence, is_in_life)
         WHERE NOT EXISTS (
                   SELECT 1 FROM qadm_audit_type t
                    WHERE t.company_id = c.id AND t.code = v.code
               )
        """
    )
    op.execute(
        """
        INSERT INTO qadm_in_life_audit_type (id, company_id, code, name, sequence, is_active, created_at, updated_at)
        SELECT gen_random_uuid(), c.id, v.code, v.name, v.sequence, true, now(), now()
          FROM companies c
         CROSS JOIN (VALUES
                ('facility_inspection', 'Facility Inspection', 10),
                ('procedure_review', 'Procedure Review', 20),
                ('data_integrity_check', 'Data Integrity Check', 30),
                ('training_verification', 'Training Verification', 40)
              ) AS v(code, name, sequence)
         WHERE NOT EXISTS (
                   SELECT 1 FROM qadm_in_life_audit_type l
                    WHERE l.company_id = c.id AND l.code = v.code
               )
        """
    )

    # ── qadm_audit.audit_type_old_code (text) → audit_type_id / in_life_audit_type_id (FK) ──
    op.add_column('qadm_audit', sa.Column('audit_type_id', sa.UUID(), nullable=True))
    op.add_column('qadm_audit', sa.Column('in_life_audit_type_id', sa.UUID(), nullable=True))

    op.execute(
        """
        UPDATE qadm_audit a
           SET audit_type_id = t.id
          FROM qadm_audit_type t
         WHERE t.company_id = a.company_id
           AND t.code = CASE a.audit_type_old_code
                          WHEN 'in_life_facility' THEN 'in_life'
                          WHEN 'in_life_procedure' THEN 'in_life'
                          ELSE a.audit_type_old_code
                        END
        """
    )
    op.execute(
        """
        UPDATE qadm_audit a
           SET in_life_audit_type_id = l.id
          FROM qadm_in_life_audit_type l
         WHERE l.company_id = a.company_id
           AND a.audit_type_old_code = 'in_life_facility'
           AND l.code = 'facility_inspection'
        """
    )
    op.execute(
        """
        UPDATE qadm_audit a
           SET in_life_audit_type_id = l.id
          FROM qadm_in_life_audit_type l
         WHERE l.company_id = a.company_id
           AND a.audit_type_old_code = 'in_life_procedure'
           AND l.code = 'procedure_review'
        """
    )

    op.drop_column('qadm_audit', 'audit_type_old_code')

    op.alter_column('qadm_audit', 'audit_type_id', nullable=False)
    op.create_foreign_key(
        'qadm_audit_audit_type_id_fkey', 'qadm_audit', 'qadm_audit_type',
        ['audit_type_id'], ['id'], ondelete='RESTRICT',
    )
    op.create_foreign_key(
        'qadm_audit_in_life_audit_type_id_fkey', 'qadm_audit', 'qadm_in_life_audit_type',
        ['in_life_audit_type_id'], ['id'], ondelete='SET NULL',
    )
    op.create_index('ix_qadm_audit_audit_type', 'qadm_audit', ['audit_type_id'], unique=False)


def downgrade() -> None:
    # Capture the catalog's code (+ in-life sub-type) as plain text before the
    # catalog tables go away — same "name collision" reasoning as upgrade(),
    # in reverse: the enum type this recreates shares the table's name.
    op.add_column(
        'qadm_audit', sa.Column('audit_type_old_code', sa.String(length=32), nullable=True)
    )
    op.execute(
        """
        UPDATE qadm_audit a
           SET audit_type_old_code = CASE
                 WHEN t.code = 'in_life' AND l.code = 'procedure_review' THEN 'in_life_procedure'
                 WHEN t.code = 'in_life' THEN 'in_life_facility'
                 ELSE t.code
               END
          FROM qadm_audit_type t
          LEFT JOIN qadm_in_life_audit_type l ON l.id = a.in_life_audit_type_id
         WHERE t.id = a.audit_type_id
        """
    )

    op.drop_index('ix_qadm_audit_audit_type', table_name='qadm_audit')
    op.drop_constraint('qadm_audit_in_life_audit_type_id_fkey', 'qadm_audit', type_='foreignkey')
    op.drop_constraint('qadm_audit_audit_type_id_fkey', 'qadm_audit', type_='foreignkey')
    op.drop_column('qadm_audit', 'in_life_audit_type_id')
    op.drop_column('qadm_audit', 'audit_type_id')

    op.drop_index('ix_qadm_in_life_audit_type_company_code', table_name='qadm_in_life_audit_type')
    op.drop_index(op.f('ix_qadm_in_life_audit_type_id'), table_name='qadm_in_life_audit_type')
    op.drop_index(op.f('ix_qadm_in_life_audit_type_company_id'), table_name='qadm_in_life_audit_type')
    op.drop_table('qadm_in_life_audit_type')

    op.drop_index('ix_qadm_audit_type_company_code', table_name='qadm_audit_type')
    op.drop_index(op.f('ix_qadm_audit_type_id'), table_name='qadm_audit_type')
    op.drop_index(op.f('ix_qadm_audit_type_company_id'), table_name='qadm_audit_type')
    op.drop_table('qadm_audit_type')

    audit_type_enum = sa.Enum(
        'protocol', 'draft_report', 'final_report', 'in_life_facility', 'in_life_procedure',
        name='qadm_audit_type',
    )
    audit_type_enum.create(op.get_bind(), checkfirst=True)
    op.add_column('qadm_audit', sa.Column('audit_type', audit_type_enum, nullable=True))
    op.execute(
        "UPDATE qadm_audit SET audit_type = audit_type_old_code::qadm_audit_type"
    )
    op.alter_column('qadm_audit', 'audit_type', nullable=False)
    op.drop_column('qadm_audit', 'audit_type_old_code')
