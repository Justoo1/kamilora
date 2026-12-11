"""Add Study Radar PPS programmes and study attachments (Phase 6).

Spec 4.4 and 4.5.

**PPS.** The legacy frequency values lived in one global table typed
``Float``, shared across every study, and what a value meant depended on the
line's ``frequency_type`` — a rule communicated only by a computed help string
("Day(s) of the Week (1-7 Only)"). Nothing enforced it, correcting a typo on one
record silently changed every study referencing it, and "day 2.5 of the week"
was expressible. Here a frequency is an integer owned by its line, and the rule
lives in ``domain/pps.py``.

The legacy model also carried both ``frequency_type`` (a selection) and
``frequency_type_id`` (a many2one) — two representations of one fact, free to
disagree. One enum here.

**Confirmations.** ``is_pps_sc_confirmed`` / ``is_pps_sd_confirmed`` were bare
booleans set by ``write({...: True})``. They gain a signer and a timestamp, and
the service additionally requires an electronic signature (21 CFR Part 11).

**Attachments.** Versioned rather than overwritten: in a GLP setting the
superseded copy is part of the record. The partial unique index is what makes
"which one is the current protocol" a question with one answer.

Revision ID: bcf0dfb62a48
Revises: 17047389071a
Create Date: 2026-09-17
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "bcf0dfb62a48"
down_revision = "17047389071a"
branch_labels = None
depends_on = None

FREQUENCY_MODES = ("daily", "weekly", "study_days")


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


def _standard_indexes(table: str) -> None:
    op.create_index(f"ix_{table}_id", table, ["id"])
    op.create_index(f"ix_{table}_company_id", table, ["company_id"])


def upgrade() -> None:
    op.execute(_enum("sr_pps_frequency_mode_enum", FREQUENCY_MODES))

    # ── sr_pps_program ────────────────────────────────────────────────────────
    op.create_table(
        "sr_pps_program",
        *_base_columns(),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.UniqueConstraint("company_id", "code", name="uq_sr_pps_program_code"),
    )
    _standard_indexes("sr_pps_program")
    op.create_index(
        "ix_sr_pps_program_company_active",
        "sr_pps_program",
        ["company_id", "is_active"],
    )

    op.create_table(
        "sr_pps_program_species_time",
        *_base_columns(),
        sa.Column(
            "program_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_pps_program.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "species_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_reference_value.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("minutes_per_animal", sa.Numeric(8, 2), nullable=False),
        sa.UniqueConstraint(
            "program_id", "species_id", name="uq_sr_pps_program_species"
        ),
        sa.CheckConstraint(
            "minutes_per_animal >= 0", name="ck_sr_pps_minutes_non_negative"
        ),
    )
    _standard_indexes("sr_pps_program_species_time")

    # ── sr_pps_line ───────────────────────────────────────────────────────────
    op.create_table(
        "sr_pps_line",
        *_base_columns(),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "program_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_pps_program.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        # One enum. The legacy model carried a selection AND a many2one lookup
        # for the same fact.
        sa.Column(
            "frequency_mode",
            postgresql.ENUM(name="sr_pps_frequency_mode_enum", create_type=False),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.UniqueConstraint(
            "study_id", "program_id", name="uq_sr_pps_line_study_program"
        ),
    )
    _standard_indexes("sr_pps_line")
    op.create_index("ix_sr_pps_line_study", "sr_pps_line", ["study_id", "sequence"])

    op.create_table(
        "sr_pps_line_frequency",
        *_base_columns(),
        sa.Column(
            "line_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_pps_line.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # An integer owned by its line, not a shared Float record name.
        sa.Column("value", sa.Integer(), nullable=False),
        sa.UniqueConstraint("line_id", "value", name="uq_sr_pps_line_frequency"),
        # The widest range any mode allows; the mode-specific rule is narrower
        # and lives in the domain layer, where it can say which mode and why.
        sa.CheckConstraint(
            "value >= 1 AND value <= 3650", name="ck_sr_pps_frequency_range"
        ),
    )
    _standard_indexes("sr_pps_line_frequency")

    op.create_table(
        "sr_pps_line_time_slot",
        *_base_columns(),
        sa.Column(
            "line_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_pps_line.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "time_slot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_reference_value.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.UniqueConstraint("line_id", "time_slot_id", name="uq_sr_pps_line_slot"),
    )
    _standard_indexes("sr_pps_line_time_slot")

    op.create_table(
        "sr_pps_line_animal_group",
        *_base_columns(),
        sa.Column(
            "line_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_pps_line.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # CASCADE: removing a group from a study removes it from the programmes
        # that referenced it, rather than leaving a resourcing estimate counting
        # animals that are not there.
        sa.Column(
            "animal_group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_animal_group.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "line_id", "animal_group_id", name="uq_sr_pps_line_group"
        ),
    )
    _standard_indexes("sr_pps_line_animal_group")

    # ── PPS confirmations gain a signer and a timestamp ───────────────────────
    for column in (
        sa.Column(
            "pps_sc_confirmed_by_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column("pps_sc_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "pps_sd_confirmed_by_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column("pps_sd_confirmed_at", sa.DateTime(timezone=True), nullable=True),
    ):
        op.add_column("sr_study_schedule", column)

    for role in ("sc", "sd"):
        op.create_foreign_key(
            f"fk_sr_schedule_pps_{role}_confirmed_by",
            "sr_study_schedule",
            "users",
            [f"pps_{role}_confirmed_by_id"],
            ["id"],
            ondelete="SET NULL",
        )

    # ── sr_study_attachment ───────────────────────────────────────────────────
    op.create_table(
        "sr_study_attachment",
        *_base_columns(),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("document_type_code", sa.String(length=64), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "supersedes_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_attachment.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "is_current", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("backend", sa.String(length=16), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=255), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "uploaded_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "is_reviewed", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "reviewed_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("date_reviewed", sa.Date(), nullable=True),
        sa.Column("outcome_of_review", sa.Text(), nullable=True),
        sa.Column("costing_value", sa.Numeric(16, 2), nullable=True),
        sa.Column(
            "is_invoiced", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.CheckConstraint("version_no >= 1", name="ck_sr_attachment_version_positive"),
        sa.CheckConstraint(
            "size_bytes >= 0", name="ck_sr_attachment_size_non_negative"
        ),
        # A review needs a reviewer and a date; an unreviewed document carries
        # neither.
        sa.CheckConstraint(
            "(is_reviewed AND date_reviewed IS NOT NULL) "
            "OR (NOT is_reviewed AND reviewed_by_id IS NULL "
            "AND date_reviewed IS NULL)",
            name="ck_sr_attachment_review_consistent",
        ),
        sa.CheckConstraint(
            "supersedes_id IS NULL OR supersedes_id <> id",
            name="ck_sr_attachment_no_self_supersede",
        ),
    )
    _standard_indexes("sr_study_attachment")
    op.create_index(
        "ix_sr_attachment_study",
        "sr_study_attachment",
        ["study_id", "document_type_code"],
    )
    op.create_index(
        "ix_sr_attachment_current", "sr_study_attachment", ["study_id", "is_current"]
    )
    # "Which one is the current protocol" must have exactly one answer.
    op.create_index(
        "uq_sr_attachment_one_current",
        "sr_study_attachment",
        ["study_id", "document_type_code"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )


def downgrade() -> None:
    op.drop_table("sr_study_attachment")

    for role in ("sc", "sd"):
        op.drop_constraint(
            f"fk_sr_schedule_pps_{role}_confirmed_by",
            "sr_study_schedule",
            type_="foreignkey",
        )
    for column in (
        "pps_sc_confirmed_by_id",
        "pps_sc_confirmed_at",
        "pps_sd_confirmed_by_id",
        "pps_sd_confirmed_at",
    ):
        op.drop_column("sr_study_schedule", column)

    op.drop_table("sr_pps_line_animal_group")
    op.drop_table("sr_pps_line_time_slot")
    op.drop_table("sr_pps_line_frequency")
    op.drop_table("sr_pps_line")
    op.drop_table("sr_pps_program_species_time")
    op.drop_table("sr_pps_program")

    op.execute("DROP TYPE IF EXISTS sr_pps_frequency_mode_enum")
