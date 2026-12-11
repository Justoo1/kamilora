"""Add the Study Radar study aggregate, audit trail and signatures (Phase 1).

The five tables spec 9.4 splits the legacy ~110-column ``study`` into, plus the
two regulated-record tables from spec 9.1.

The piece worth reading is ``_AUDIT_IMMUTABILITY`` at the bottom: audit rows are
made immutable by a database trigger that raises, not by the service layer
simply never issuing an UPDATE. A rule doing ``INSTEAD NOTHING`` was considered
and rejected — silently swallowing a tampering attempt is worse than refusing
it loudly.

Revision ID: 4c195fca3e25
Revises: 957b1d72873f
Create Date: 2026-09-16
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "4c195fca3e25"
down_revision = "957b1d72873f"
branch_labels = None
depends_on = None


STUDY_STATES = (
    "new",
    "negotiation",
    "blue_sky",
    "won",
    "uninitiated",
    "protocol_issued",
    "experimental",
    "report_typing",
    "unaudited_draft_report_delivered",
    "draft_report_delivered",
    "final_report_delivered",
    "completed",
    "cancelled",
)

AUDIT_EVENT_TYPES = (
    "creation",
    "field_change",
    "transition",
    "signature",
    "bulk_operation",
    "deletion",
)

SIGNATURE_MEANINGS = (
    "study_director_assignment",
    "protocol_issue",
    "report_approval",
    "pps_sc_confirmation",
    "pps_sd_confirmation",
)


# Audit rows are evidence. Refusing the write loudly is the point: a trigger
# that silently discarded an UPDATE would leave an operator believing they had
# edited the log, and leave no trace that they tried.
_AUDIT_IMMUTABILITY = """
CREATE OR REPLACE FUNCTION sr_audit_event_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION
        'sr_audit_event is append-only: % on audit event % was refused',
        TG_OP, OLD.id
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER sr_audit_event_no_update_or_delete
    BEFORE UPDATE OR DELETE ON sr_audit_event
    FOR EACH ROW EXECUTE FUNCTION sr_audit_event_immutable();
"""


def _enum(name: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{v}'" for v in values)
    return (
        f"DO $$ BEGIN CREATE TYPE {name} AS ENUM ({joined}); "
        "EXCEPTION WHEN duplicate_object THEN null; END $$;"
    )


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
            nullable=True,
        ),
    ]


def _satellite_columns(table: str) -> list[sa.Column]:
    """The study_id column every 1:1 satellite carries.

    UNIQUE, not merely indexed: "one design row per study" is the whole reason
    these are satellites rather than child collections, and a duplicate would
    make ``study.design`` non-deterministic.
    """
    return [
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
    ]


def _ref_fk(name: str, ondelete: str = "SET NULL") -> sa.Column:
    return sa.Column(
        name,
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("sr_reference_value.id", ondelete=ondelete),
        nullable=True,
    )


def _user_fk(name: str, ondelete: str = "SET NULL", nullable: bool = True) -> sa.Column:
    return sa.Column(
        name,
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete=ondelete),
        nullable=nullable,
    )


def upgrade() -> None:
    op.execute(_enum("sr_study_state_enum", STUDY_STATES))
    op.execute(_enum("sr_audit_event_type_enum", AUDIT_EVENT_TYPES))
    op.execute(_enum("sr_signature_meaning_enum", SIGNATURE_MEANINGS))

    # ── sr_study ──────────────────────────────────────────────────────────────
    op.create_table(
        "sr_study",
        *_base_columns(),
        sa.Column("study_number", sa.String(32), nullable=True),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column(
            "sale_order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sale_orders.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "sponsor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("partners.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "client_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("partners.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        _user_fk("salesperson_id"),
        _user_fk("study_director_id"),
        _user_fk("study_coordinator_id"),
        _user_fk("lead_technician_id"),
        _ref_fk("agency_id"),
        sa.Column(
            "state",
            postgresql.ENUM(name="sr_study_state_enum", create_type=False),
            nullable=False,
            server_default="new",
        ),
        sa.Column(
            "status_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_status.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "wip_status_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_status.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "is_glp", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("cancelled_reason", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint("version >= 1", name="ck_sr_study_version_positive"),
    )
    op.create_index("ix_sr_study_company_id", "sr_study", ["company_id"])
    # Spec 5.2. Partial, because a study has no number until it is won -- and
    # without the partial clause every unnumbered study would collide on NULL.
    op.create_index(
        "uq_sr_study_number",
        "sr_study",
        ["company_id", "study_number"],
        unique=True,
        postgresql_where=sa.text("study_number IS NOT NULL"),
    )
    op.create_index("ix_sr_study_company_state", "sr_study", ["company_id", "state"])
    op.create_index(
        "ix_sr_study_company_status", "sr_study", ["company_id", "status_id"]
    )
    op.create_index(
        "ix_sr_study_company_director", "sr_study", ["company_id", "study_director_id"]
    )

    # ── sr_study_design ───────────────────────────────────────────────────────
    op.create_table(
        "sr_study_design",
        *_base_columns(),
        *_satellite_columns("sr_study_design"),
        # RESTRICT on the three a study number is built from: deleting the
        # species a numbered study was named after would make its number a lie.
        _ref_fk("study_code_id", ondelete="RESTRICT"),
        _ref_fk("site_id", ondelete="RESTRICT"),
        _ref_fk("species_id", ondelete="RESTRICT"),
        sa.Column(
            "species_strain_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_species_strain.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("species_count", sa.Integer(), nullable=True),
        _ref_fk("category_id"),
        _ref_fk("type_id"),
        _ref_fk("subtype_id"),
        _ref_fk("functional_endpoint_id"),
        _ref_fk("length_id"),
        _ref_fk("dose_route_id"),
        _ref_fk("duration_id"),
        _ref_fk("recovery_id"),
        _ref_fk("frequency_of_administration_id"),
        _ref_fk("guideline_id"),
        _ref_fk("post_in_life_duration_id"),
        _ref_fk("design_template_id"),
        sa.Column(
            "is_pk_data_analysis",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_ecg_screening",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_tk_data_analysis",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("drf_vs_main", sa.String(32), nullable=True),
        sa.Column("sponsor_study_number", sa.String(64), nullable=True),
        sa.Column("enquiry_number", sa.String(64), nullable=True),
        sa.Column("reference_number", sa.String(64), nullable=True),
        sa.Column("legacy_index_number", sa.String(64), nullable=True),
    )
    op.create_index("ix_sr_study_design_company_id", "sr_study_design", ["company_id"])

    # ── sr_study_schedule ─────────────────────────────────────────────────────
    op.create_table(
        "sr_study_schedule",
        *_base_columns(),
        *_satellite_columns("sr_study_schedule"),
        sa.Column(
            "milestone_template_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_milestone_template.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("date_estimated_initiated", sa.Date(), nullable=True),
        sa.Column("date_initiated", sa.Date(), nullable=True),
        sa.Column("date_completed", sa.Date(), nullable=True),
        sa.Column("date_in_life_end", sa.Date(), nullable=True),
        sa.Column("date_costing_requested", sa.Date(), nullable=True),
        sa.Column("date_costing_provided", sa.Date(), nullable=True),
        sa.Column("date_scheduling_requested", sa.Date(), nullable=True),
        sa.Column("date_scheduling_provided", sa.Date(), nullable=True),
        sa.Column("date_study_director_requested", sa.Date(), nullable=True),
        sa.Column("date_study_director_assigned", sa.Date(), nullable=True),
        sa.Column("draft_report_due_date", sa.Date(), nullable=True),
        sa.Column("draft_report_send_date_estimated", sa.Date(), nullable=True),
        sa.Column("draft_report_send_date_actual", sa.Date(), nullable=True),
        sa.Column(
            "is_pps_sc_confirmed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_pps_sd_confirmed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_exclude_from_mss",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        # Spec 9.7 asks for real date-ordering constraints. These are the pairs
        # where an inversion is unambiguously wrong.
        sa.CheckConstraint(
            "date_costing_requested IS NULL OR date_costing_provided IS NULL "
            "OR date_costing_requested <= date_costing_provided",
            name="ck_sr_study_schedule_costing_order",
        ),
        sa.CheckConstraint(
            "date_scheduling_requested IS NULL OR date_scheduling_provided IS NULL "
            "OR date_scheduling_requested <= date_scheduling_provided",
            name="ck_sr_study_schedule_scheduling_order",
        ),
        sa.CheckConstraint(
            "date_study_director_requested IS NULL "
            "OR date_study_director_assigned IS NULL "
            "OR date_study_director_requested <= date_study_director_assigned",
            name="ck_sr_study_schedule_director_order",
        ),
        sa.CheckConstraint(
            "date_initiated IS NULL OR date_completed IS NULL "
            "OR date_initiated <= date_completed",
            name="ck_sr_study_schedule_initiated_before_completed",
        ),
    )
    op.create_index(
        "ix_sr_study_schedule_company_id", "sr_study_schedule", ["company_id"]
    )

    # ── sr_study_financials ───────────────────────────────────────────────────
    #
    # No revenue_recognized / revenue_invoiced / revenue_variance columns. The
    # legacy system stored them and their declared dependencies omitted the
    # dates that bucket them, so editing a date left the totals wrong (spec 5.3,
    # defect 3). They are computed on read; the only persistence is the
    # recognition snapshot written per report run.
    op.create_table(
        "sr_study_financials",
        *_base_columns(),
        *_satellite_columns("sr_study_financials"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="USD"),
        sa.Column(
            "base_study_value", sa.Numeric(16, 2), nullable=False, server_default="0"
        ),
        sa.Column(
            "change_order_value", sa.Numeric(16, 2), nullable=False, server_default="0"
        ),
        sa.Column("study_value", sa.Numeric(16, 2), nullable=False, server_default="0"),
        sa.Column(
            "deferred_revenue_balance",
            sa.Numeric(16, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "is_accounting_information_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.CheckConstraint(
            "study_value = base_study_value + change_order_value",
            name="ck_sr_study_financials_value_sums",
        ),
        sa.CheckConstraint(
            "base_study_value >= 0 AND deferred_revenue_balance >= 0",
            name="ck_sr_study_financials_non_negative",
        ),
    )
    op.create_index(
        "ix_sr_study_financials_company_id", "sr_study_financials", ["company_id"]
    )

    # ── sr_study_integration ──────────────────────────────────────────────────
    op.create_table(
        "sr_study_integration",
        *_base_columns(),
        *_satellite_columns("sr_study_integration"),
        sa.Column("external_system", sa.String(32), nullable=True),
        sa.Column("external_id", sa.String(64), nullable=True),
        sa.Column("salesforce_id", sa.String(64), nullable=True),
        sa.Column("salesforce_opportunity_number", sa.String(64), nullable=True),
        sa.Column("salesforce_mapping_state", sa.String(32), nullable=True),
        sa.Column("date_created_in_salesforce", sa.Date(), nullable=True),
        sa.Column("date_last_modified_in_salesforce", sa.Date(), nullable=True),
        sa.Column(
            "sync_status", sa.String(32), nullable=False, server_default="not_synced"
        ),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_sr_study_integration_company_id", "sr_study_integration", ["company_id"]
    )
    # The natural key a future ETL re-runs against, so a second run updates
    # rather than duplicates.
    op.create_index(
        "uq_sr_study_integration_external",
        "sr_study_integration",
        ["external_system", "external_id"],
        unique=True,
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )

    # ── sr_study_contributor ──────────────────────────────────────────────────
    op.create_table(
        "sr_study_contributor",
        *_base_columns(),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _user_fk("user_id", ondelete="CASCADE", nullable=False),
        sa.Column("contribution", sa.String(255), nullable=True),
        _ref_fk("contributor_type_id"),
        sa.Column(
            "show_on_mss", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.UniqueConstraint(
            "study_id",
            "user_id",
            "contributor_type_id",
            name="uq_sr_study_contributor_role",
        ),
    )
    op.create_index(
        "ix_sr_study_contributor_company_id", "sr_study_contributor", ["company_id"]
    )
    op.create_index(
        "ix_sr_study_contributor_study", "sr_study_contributor", ["study_id"]
    )

    # ── sr_audit_event ────────────────────────────────────────────────────────
    #
    # entity_type/entity_id are a polymorphic reference, not a foreign key: an
    # audit row must outlive the record it describes, and a real FK would either
    # block the delete or cascade the evidence away with it.
    op.create_table(
        "sr_audit_event",
        *_base_columns(),
        # Position in the company's hash chain. Ordering by occurred_at would
        # not work: Postgres's now() is transaction start time, so every event
        # written in one transaction shares it.
        sa.Column("chain_index", sa.BigInteger(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        _user_fk("actor_id"),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "event_type",
            postgresql.ENUM(name="sr_audit_event_type_enum", create_type=False),
            nullable=False,
        ),
        sa.Column("field_name", sa.String(128), nullable=True),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("batch_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("correlation_id", sa.String(64), nullable=True),
        sa.Column("prev_hash", sa.String(64), nullable=True),
        sa.Column("hash", sa.String(64), nullable=False),
        # A duplicate position means two events claiming the same link -- a
        # forked chain, which verification would then reject.
        sa.UniqueConstraint(
            "company_id", "chain_index", name="uq_sr_audit_event_chain_index"
        ),
    )
    op.create_index("ix_sr_audit_event_company_id", "sr_audit_event", ["company_id"])
    op.create_index(
        "ix_sr_audit_event_entity",
        "sr_audit_event",
        ["entity_type", "entity_id", "chain_index"],
    )
    op.create_index(
        "ix_sr_audit_event_company_chain",
        "sr_audit_event",
        ["company_id", "chain_index"],
    )
    op.create_index("ix_sr_audit_event_batch", "sr_audit_event", ["batch_id"])
    op.execute(_AUDIT_IMMUTABILITY)

    # ── sr_signature ──────────────────────────────────────────────────────────
    op.create_table(
        "sr_signature",
        *_base_columns(),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "meaning",
            postgresql.ENUM(name="sr_signature_meaning_enum", create_type=False),
            nullable=False,
        ),
        sa.Column("signed_meaning", sa.Text(), nullable=False),
        # RESTRICT: a signature must always name a real, resolvable signer.
        # Deleting the user would leave an unattributable regulated record.
        _user_fk("signer_id", ondelete="RESTRICT", nullable=False),
        sa.Column(
            "signed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "reauth_method", sa.String(32), nullable=False, server_default="password"
        ),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=True),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("user_agent", sa.String(512), nullable=True),
    )
    op.create_index("ix_sr_signature_company_id", "sr_signature", ["company_id"])
    op.create_index(
        "ix_sr_signature_entity",
        "sr_signature",
        ["entity_type", "entity_id", "signed_at"],
    )
    op.create_index(
        "ix_sr_signature_company_time", "sr_signature", ["company_id", "signed_at"]
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS sr_audit_event_no_update_or_delete ON sr_audit_event"
    )
    op.execute("DROP FUNCTION IF EXISTS sr_audit_event_immutable()")

    op.drop_table("sr_signature")
    op.drop_table("sr_audit_event")
    op.drop_table("sr_study_contributor")
    op.drop_table("sr_study_integration")
    op.drop_table("sr_study_financials")
    op.drop_table("sr_study_schedule")
    op.drop_table("sr_study_design")
    op.drop_table("sr_study")

    # Enum types are dropped only here, where nothing else in the schema uses
    # them. Compare the SOP migration, which deliberately leaves its enum alone
    # because a second table still owns it.
    op.execute("DROP TYPE IF EXISTS sr_signature_meaning_enum")
    op.execute("DROP TYPE IF EXISTS sr_audit_event_type_enum")
    op.execute("DROP TYPE IF EXISTS sr_study_state_enum")
