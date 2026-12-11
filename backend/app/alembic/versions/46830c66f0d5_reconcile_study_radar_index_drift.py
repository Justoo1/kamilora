"""Reconcile the indexes Study Radar's migrations and models disagreed about.

Not a feature. Every ``study_radar`` table inherits ``core.model.BaseModel``,
whose ``id`` and ``company_id`` columns are both declared ``index=True``, so
SQLAlchemy expects ``ix_<table>_id`` and ``ix_<table>_company_id`` on each of
them. The migrations that created these tables spelled some of those names
differently and omitted the rest, which left three problems:

* **A permanent autogenerate diff.** ``alembic revision --autogenerate`` would
  propose these indexes forever, and a real change hiding among that noise is
  how migrations get missed.
* **Tests and production on different schemas.** The test database is built
  with ``Base.metadata.create_all``, which does emit them, so a constraint or
  index could pass in CI and be absent in production.
* **Seven tables with no ``company_id`` index at all** -- the Phase 3 and 4
  ones. Every query in the module filters on that column (spec 3.7 scopes at
  the repository layer), so these are the indexes that matter most.

``ix_<table>_id`` is redundant with the primary key's own unique index and
costs a little write time for nothing, but it is what the platform does
everywhere else and matching it is cheaper than carrying a permanent diff.

Revision ID: 46830c66f0d5
Revises: c40eedcfe652
Create Date: 2026-09-17
"""

from alembic import op

revision = "46830c66f0d5"
down_revision = "c40eedcfe652"
branch_labels = None
depends_on = None

#: Every table the module owns. Both indexes are created for each, so a table
#: added later cannot quietly inherit the same gap.
SR_TABLES = (
    "sr_advance_application",
    "sr_animal_group",
    "sr_audit_event",
    "sr_customer_advance",
    "sr_invoice_schedule_template",
    "sr_invoice_schedule_template_study_type",
    "sr_milestone_date_change_request",
    "sr_milestone_dependency",
    "sr_milestone_template",
    "sr_milestone_template_line",
    "sr_reference_value",
    "sr_signature",
    "sr_species_strain",
    "sr_study",
    "sr_study_activity",
    "sr_study_assumption",
    "sr_study_change_order",
    "sr_study_change_order_line",
    "sr_study_contributor",
    "sr_study_design",
    "sr_study_financials",
    "sr_study_integration",
    "sr_study_invoice_schedule",
    "sr_study_milestone",
    "sr_study_schedule",
    "sr_study_status",
)

#: Hand-named indexes that duplicate what the models already expect under the
#: conventional name. Dropped rather than left: two indexes on one column is
#: write cost for no read benefit.
REDUNDANT = (
    ("sr_study_change_order", "ix_sr_change_order_company_id"),
    ("sr_study_change_order_line", "ix_sr_change_order_line_company_id"),
    ("sr_milestone_date_change_request", "ix_sr_change_request_company_id"),
    (
        "sr_invoice_schedule_template_study_type",
        "ix_sr_invoice_template_type_company_id",
    ),
)


def upgrade() -> None:
    # IF NOT EXISTS throughout: some of these are already present on databases
    # built by `create_all`, and the point of the revision is to make every
    # environment agree rather than to fail on the ones that were already right.
    for table in SR_TABLES:
        op.execute(f'CREATE INDEX IF NOT EXISTS "ix_{table}_id" ON "{table}" (id)')
        op.execute(
            f'CREATE INDEX IF NOT EXISTS "ix_{table}_company_id" '
            f'ON "{table}" (company_id)'
        )

    for _table, index_name in REDUNDANT:
        op.execute(f'DROP INDEX IF EXISTS "{index_name}"')


def downgrade() -> None:
    for table, index_name in REDUNDANT:
        op.execute(
            f'CREATE INDEX IF NOT EXISTS "{index_name}" ON "{table}" (company_id)'
        )

    for table in SR_TABLES:
        op.execute(f'DROP INDEX IF EXISTS "ix_{table}_id"')
        op.execute(f'DROP INDEX IF EXISTS "ix_{table}_company_id"')
