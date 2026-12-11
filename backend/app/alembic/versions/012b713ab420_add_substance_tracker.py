"""Add the Substance Tracker module.

The legacy Odoo module this replaces was itself standalone — ``substance_tracker``
("Pharmacy") declared ``depends: ['base', 'study_tracker', 'maintenance', 'sale']``
— so the separation here matches the source. Its four structurally identical
entities (test substance, reagent, controlled substance, veterinary medicine)
become one table discriminated by ``kind``, and its eighteen abandoned
per-register pick lists become rows in ``st_reference_value``.

The only cross-module reference is ``study_id``, pointing at ``sr_study``. It
runs one way: nothing in Study Radar points back.

Four constraints here exist because the legacy schema lacked them:

* ``uq_st_substance_barcode`` — the legacy constraint was declared as
  ``_sql_contraints`` (sic) in all four models, so Odoo never created it.
* ``uq_st_substance_number`` — only the controlled-substance model had one.
* ``ck_st_substance_usage_weight_decreases`` — nothing stopped a container
  coming back heavier than it left.
* ``ck_st_substance_dea_schedule_matches_kind`` — there was no schedule field.

Revision ID: 012b713ab420
Revises: 620a40806c5e
Create Date: 2026-09-16
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "012b713ab420"
down_revision = "620a40806c5e"
branch_labels = None
depends_on = None

SUBSTANCE_KINDS = ("test_article", "reagent", "controlled", "veterinary")
DEA_SCHEDULES = ("i", "ii", "iii", "iv", "v")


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


def _ref_fk(name: str, ondelete: str = "SET NULL", nullable: bool = True) -> sa.Column:
    return sa.Column(
        name,
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("st_reference_value.id", ondelete=ondelete),
        nullable=nullable,
    )


def upgrade() -> None:
    op.execute(_enum("st_substance_kind_enum", SUBSTANCE_KINDS))
    op.execute(_enum("st_dea_schedule_enum", DEA_SCHEDULES))

    # ── st_reference_value ────────────────────────────────────────────────────
    #
    # This module's own pick lists. Study Radar has a table of the same shape
    # for study classification; they are separate because an app that cannot
    # configure its own units is not separable from the one that can.
    op.create_table(
        "st_reference_value",
        *_base_columns(),
        sa.Column("domain", sa.String(64), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="10"),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "extra",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("external_system", sa.String(32), nullable=True),
        sa.Column("external_id", sa.String(64), nullable=True),
        sa.UniqueConstraint(
            "company_id", "domain", "code", name="uq_st_reference_value_code"
        ),
    )
    op.create_index(
        "ix_st_reference_value_company_id", "st_reference_value", ["company_id"]
    )
    op.create_index(
        "ix_st_reference_value_domain",
        "st_reference_value",
        ["company_id", "domain", "is_active"],
    )
    op.create_index(
        "ix_st_reference_value_external",
        "st_reference_value",
        ["external_system", "external_id"],
        unique=True,
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )

    # ── st_substance ──────────────────────────────────────────────────────────
    op.create_table(
        "st_substance",
        *_base_columns(),
        sa.Column(
            "kind",
            postgresql.ENUM(name="st_substance_kind_enum", create_type=False),
            nullable=False,
        ),
        sa.Column("number", sa.String(32), nullable=False),
        sa.Column("barcode", sa.String(32), nullable=False),
        sa.Column("name", sa.String(255), nullable=True),
        # RESTRICT: the controlled-substance number is built from this value's
        # code, so deleting it would orphan the number's meaning.
        _ref_fk("name_ref_id", ondelete="RESTRICT"),
        sa.Column(
            "dea_schedule",
            postgresql.ENUM(name="st_dea_schedule_enum", create_type=False),
            nullable=True,
        ),
        sa.Column(
            "manufacturer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("partners.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "client_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("partners.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("batch_lot_number", sa.String(128), nullable=True),
        # Spelled correctly; the legacy column was `catlog_number`.
        sa.Column("catalog_number", sa.String(128), nullable=True),
        sa.Column("amount_received", sa.Numeric(16, 4), nullable=True),
        _ref_fk("amount_received_unit_id"),
        sa.Column("substance_and_container_weight", sa.Numeric(16, 4), nullable=True),
        _ref_fk("container_weight_unit_id"),
        _ref_fk("container_id"),
        sa.Column("container_description", sa.String(255), nullable=True),
        _ref_fk("receipt_condition_id"),
        _ref_fk("storage_condition_id"),
        _ref_fk("storage_location_id"),
        _ref_fk("fate_id"),
        sa.Column(
            "is_radiolabeled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("isotope", sa.String(64), nullable=True),
        sa.Column("specific_activity", sa.String(128), nullable=True),
        sa.Column("test_article_concentration", sa.String(128), nullable=True),
        sa.Column("physical_characterization", sa.Text(), nullable=True),
        sa.Column("date_received", sa.Date(), nullable=True),
        sa.Column("expiration_date", sa.Date(), nullable=True),
        sa.Column("expiration_based_on", sa.String(128), nullable=True),
        sa.Column("final_disposition", sa.Date(), nullable=True),
        sa.Column(
            "is_exclude_from_mss",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.UniqueConstraint("company_id", "number", name="uq_st_substance_number"),
        # The constraint the legacy `_sql_contraints` typo meant to create.
        sa.UniqueConstraint("company_id", "barcode", name="uq_st_substance_barcode"),
        sa.CheckConstraint(
            "amount_received IS NULL OR amount_received >= 0",
            name="ck_st_substance_amount_received_non_negative",
        ),
        sa.CheckConstraint(
            "expiration_date IS NULL OR date_received IS NULL "
            "OR date_received <= expiration_date",
            name="ck_st_substance_received_before_expiry",
        ),
        sa.CheckConstraint(
            "(kind = 'controlled' AND dea_schedule IS NOT NULL) "
            "OR (kind <> 'controlled' AND dea_schedule IS NULL)",
            name="ck_st_substance_dea_schedule_matches_kind",
        ),
        sa.CheckConstraint(
            "name IS NOT NULL OR name_ref_id IS NOT NULL",
            name="ck_st_substance_has_a_name",
        ),
    )
    op.create_index("ix_st_substance_company_id", "st_substance", ["company_id"])
    op.create_index(
        "ix_st_substance_company_kind",
        "st_substance",
        ["company_id", "kind", "is_active"],
    )
    op.create_index(
        "ix_st_substance_expiry", "st_substance", ["company_id", "expiration_date"]
    )

    # ── st_substance_usage ────────────────────────────────────────────────────
    #
    # `study_id` is nullable and ON DELETE SET NULL: material is drawn for
    # method development and qualification work belonging to no study, and a
    # custody record must outlive a deleted study rather than vanish with it.
    # This is the module's only reference into Study Radar.
    op.create_table(
        "st_substance_usage",
        *_base_columns(),
        sa.Column(
            "substance_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("st_substance.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("datetime_out", sa.DateTime(timezone=True), nullable=False),
        sa.Column("starting_weight", sa.Numeric(16, 4), nullable=False),
        # NULL means still out on the bench — a state the legacy log could not
        # distinguish from a completed return.
        sa.Column("ending_weight", sa.Numeric(16, 4), nullable=True),
        sa.Column("datetime_in", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "performed_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "witnessed_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("balance_equipment", sa.String(128), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "starting_weight >= 0 AND (ending_weight IS NULL OR ending_weight >= 0)",
            name="ck_st_substance_usage_weights_non_negative",
        ),
        sa.CheckConstraint(
            "ending_weight IS NULL OR ending_weight <= starting_weight",
            name="ck_st_substance_usage_weight_decreases",
        ),
        sa.CheckConstraint(
            "datetime_in IS NULL OR datetime_in >= datetime_out",
            name="ck_st_substance_usage_returned_after_removed",
        ),
        # A witness who is also the person withdrawing is not a witness.
        sa.CheckConstraint(
            "witnessed_by_user_id IS NULL "
            "OR witnessed_by_user_id <> performed_by_user_id",
            name="ck_st_substance_usage_witness_differs",
        ),
    )
    op.create_index(
        "ix_st_substance_usage_company_id", "st_substance_usage", ["company_id"]
    )
    op.create_index(
        "ix_st_substance_usage_substance",
        "st_substance_usage",
        ["substance_id", "datetime_out"],
    )
    op.create_index("ix_st_substance_usage_study", "st_substance_usage", ["study_id"])

    # ── st_substance_concentration ────────────────────────────────────────────
    op.create_table(
        "st_substance_concentration",
        *_base_columns(),
        sa.Column(
            "substance_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("st_substance.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("value", sa.Numeric(16, 6), nullable=False),
        _ref_fk("unit_id", ondelete="RESTRICT", nullable=False),
        sa.CheckConstraint("value >= 0", name="ck_st_substance_concentration_positive"),
    )
    op.create_index(
        "ix_st_substance_concentration_company_id",
        "st_substance_concentration",
        ["company_id"],
    )
    op.create_index(
        "ix_st_substance_concentration_substance",
        "st_substance_concentration",
        ["substance_id"],
    )

    # ── st_substance_storage_option ───────────────────────────────────────────
    op.create_table(
        "st_substance_storage_option",
        *_base_columns(),
        sa.Column(
            "substance_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("st_substance.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _ref_fk("option_id", ondelete="RESTRICT", nullable=False),
        sa.UniqueConstraint(
            "substance_id", "option_id", name="uq_st_substance_storage_option"
        ),
    )
    op.create_index(
        "ix_st_substance_storage_option_company_id",
        "st_substance_storage_option",
        ["company_id"],
    )

    # ── st_substance_study_link ───────────────────────────────────────────────
    op.create_table(
        "st_substance_study_link",
        *_base_columns(),
        sa.Column(
            "substance_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("st_substance.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "substance_id", "study_id", name="uq_st_substance_study_link"
        ),
    )
    op.create_index(
        "ix_st_substance_study_link_company_id",
        "st_substance_study_link",
        ["company_id"],
    )
    op.create_index(
        "ix_st_substance_study_link_study", "st_substance_study_link", ["study_id"]
    )


def downgrade() -> None:
    op.drop_table("st_substance_study_link")
    op.drop_table("st_substance_storage_option")
    op.drop_table("st_substance_concentration")
    op.drop_table("st_substance_usage")
    op.drop_table("st_substance")
    op.drop_table("st_reference_value")

    op.execute("DROP TYPE IF EXISTS st_dea_schedule_enum")
    op.execute("DROP TYPE IF EXISTS st_substance_kind_enum")
