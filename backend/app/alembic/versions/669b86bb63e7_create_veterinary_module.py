"""create veterinary module

Revision ID: 669b86bb63e7
Revises: 028fe99dd19d
Create Date: 2026-10-16 00:00:00.000000

Veterinary Care (see docs/VETERINARY_PORT_SPEC.md): the port of Odoo's
`veterinary.care.task` (`vet_cases`, `vet_case_animals`, `vet_care_types`) plus
the clinical record it never had — SOAP exam notes, treatment plans and their
dose administration record, cage-side observations, humane-endpoint scores,
daily health rounds — and the module's settings / notification de-dupe log.

Hand-stripped from autogenerate down to the `vet_*` tables only; the enums are
created explicitly (checkfirst) before the tables that use them, per this
repo's enum convention, because two of them are shared by two tables each.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "669b86bb63e7"
down_revision: str | Sequence[str] | None = "028fe99dd19d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENUMS = {
    "vet_case_outcome_enum": postgresql.ENUM(
        "resolved",
        "ongoing",
        "euthanized",
        "died",
        "transferred",
        name="vet_case_outcome_enum",
        create_type=False,
    ),
    "vet_case_priority_enum": postgresql.ENUM(
        "low",
        "medium",
        "high",
        "urgent",
        name="vet_case_priority_enum",
        create_type=False,
    ),
    "vet_case_source_enum": postgresql.ENUM(
        "manual",
        "observation",
        "round",
        "endpoint_alert",
        name="vet_case_source_enum",
        create_type=False,
    ),
    "vet_case_state_enum": postgresql.ENUM(
        "draft",
        "submitted",
        "in_progress",
        "completed",
        "cancelled",
        name="vet_case_state_enum",
        create_type=False,
    ),
    "vet_check_status_enum": postgresql.ENUM(
        "pending",
        "normal",
        "abnormal",
        "not_seen",
        name="vet_check_status_enum",
        create_type=False,
    ),
    "vet_dose_status_enum": postgresql.ENUM(
        "due",
        "given",
        "missed",
        "skipped",
        "refused",
        name="vet_dose_status_enum",
        create_type=False,
    ),
    "vet_endpoint_level_enum": postgresql.ENUM(
        "normal",
        "warn",
        "critical",
        name="vet_endpoint_level_enum",
        create_type=False,
    ),
    "vet_frequency_enum": postgresql.ENUM(
        "once",
        "sid",
        "bid",
        "tid",
        "qid",
        "q_hours",
        "prn",
        name="vet_frequency_enum",
        create_type=False,
    ),
    "vet_observation_status_enum": postgresql.ENUM(
        "open",
        "no_action",
        "escalated",
        name="vet_observation_status_enum",
        create_type=False,
    ),
    "vet_plan_status_enum": postgresql.ENUM(
        "active",
        "completed",
        "discontinued",
        name="vet_plan_status_enum",
        create_type=False,
    ),
    "vet_round_status_enum": postgresql.ENUM(
        "open",
        "completed",
        "missed",
        name="vet_round_status_enum",
        create_type=False,
    ),
    "vet_route_enum": postgresql.ENUM(
        "po",
        "sc",
        "im",
        "iv",
        "ip",
        "topical",
        "ophthalmic",
        "other",
        name="vet_route_enum",
        create_type=False,
    ),
    "vet_severity_enum": postgresql.ENUM(
        "mild",
        "moderate",
        "severe",
        name="vet_severity_enum",
        create_type=False,
    ),
}


def upgrade() -> None:
    bind = op.get_bind()
    for enum in ENUMS.values():
        enum.create(bind, checkfirst=True)

    op.create_table(
        "vet_care_types",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("icon", sa.String(length=40), nullable=True),
        sa.Column("color", sa.String(length=20), nullable=True),
        sa.Column("default_priority", ENUMS["vet_case_priority_enum"], nullable=False),
        sa.Column("sla_hours", sa.Integer(), nullable=True),
        sa.Column("is_clinical", sa.Boolean(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "sla_hours IS NULL OR sla_hours > 0", name="ck_vet_care_type_sla"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "code", name="uq_vet_care_type_code"),
    )
    op.create_index(
        op.f("ix_vet_care_types_company_id"),
        "vet_care_types",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_care_types_id"), "vet_care_types", ["id"], unique=False
    )
    op.create_table(
        "vet_clinical_signs",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("default_severity", ENUMS["vet_severity_enum"], nullable=False),
        sa.Column("is_critical", sa.Boolean(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "name", name="uq_vet_clinical_sign_name"),
    )
    op.create_index(
        op.f("ix_vet_clinical_signs_company_id"),
        "vet_clinical_signs",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_clinical_signs_id"), "vet_clinical_signs", ["id"], unique=False
    )
    op.create_table(
        "vet_notification_log",
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("res_id", sa.UUID(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("sent_on", sa.Date(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id", "kind", "res_id", "key", name="uq_vet_notification_log"
        ),
    )
    op.create_index(
        op.f("ix_vet_notification_log_company_id"),
        "vet_notification_log",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_notification_log_id"), "vet_notification_log", ["id"], unique=False
    )
    op.create_table(
        "vet_settings",
        sa.Column("endpoint_warn_score", sa.Integer(), nullable=False),
        sa.Column("endpoint_critical_score", sa.Integer(), nullable=False),
        sa.Column(
            "weight_loss_warn_pct", sa.Numeric(precision=5, scale=2), nullable=False
        ),
        sa.Column(
            "weight_loss_critical_pct", sa.Numeric(precision=5, scale=2), nullable=False
        ),
        sa.Column("round_due_time", sa.Time(), nullable=True),
        sa.Column("notify_study_director", sa.Boolean(), nullable=False),
        sa.Column("default_assignee_id", sa.UUID(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "endpoint_critical_score > endpoint_warn_score",
            name="ck_vet_settings_endpoint_order",
        ),
        sa.CheckConstraint(
            "weight_loss_critical_pct > weight_loss_warn_pct",
            name="ck_vet_settings_weight_order",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["default_assignee_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", name="uq_vet_settings_company"),
    )
    op.create_index(
        op.f("ix_vet_settings_company_id"), "vet_settings", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_vet_settings_id"), "vet_settings", ["id"], unique=False)
    op.create_table(
        "vet_health_rounds",
        sa.Column("room_id", sa.UUID(), nullable=False),
        sa.Column("round_date", sa.Date(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", ENUMS["vet_round_status_enum"], nullable=False),
        sa.Column("completed_by_id", sa.UUID(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["completed_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["room_id"], ["facility_rooms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id", "room_id", "round_date", name="uq_vet_round_room_day"
        ),
    )
    op.create_index(
        op.f("ix_vet_health_rounds_company_id"),
        "vet_health_rounds",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_health_rounds_id"), "vet_health_rounds", ["id"], unique=False
    )
    op.create_table(
        "vet_round_rooms",
        sa.Column("room_id", sa.UUID(), nullable=False),
        sa.Column("due_time", sa.Time(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["room_id"], ["facility_rooms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "room_id", name="uq_vet_round_room"),
    )
    op.create_index(
        op.f("ix_vet_round_rooms_company_id"),
        "vet_round_rooms",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_round_rooms_id"), "vet_round_rooms", ["id"], unique=False
    )
    op.create_table(
        "vet_cases",
        sa.Column("number", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("care_type_id", sa.UUID(), nullable=False),
        sa.Column("priority", ENUMS["vet_case_priority_enum"], nullable=False),
        sa.Column("state", ENUMS["vet_case_state_enum"], nullable=False),
        sa.Column("source", ENUMS["vet_case_source_enum"], nullable=False),
        sa.Column("requested_by_id", sa.UUID(), nullable=True),
        sa.Column("request_date", sa.Date(), nullable=False),
        sa.Column("assigned_to_id", sa.UUID(), nullable=True),
        sa.Column(
            "expected_duration_hours", sa.Numeric(precision=8, scale=2), nullable=True
        ),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("progress_notes", sa.Text(), nullable=True),
        sa.Column("diagnosis", sa.Text(), nullable=True),
        sa.Column("completion_notes", sa.Text(), nullable=True),
        sa.Column("outcome", ENUMS["vet_case_outcome_enum"], nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by_id", sa.UUID(), nullable=True),
        sa.Column("room_id", sa.UUID(), nullable=True),
        sa.Column("study_id", sa.UUID(), nullable=True),
        sa.Column("calendar_event_id", sa.UUID(), nullable=True),
        sa.Column("activity_id", sa.UUID(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "expected_duration_hours IS NULL OR expected_duration_hours >= 0",
            name="ck_vet_case_duration",
        ),
        sa.ForeignKeyConstraint(
            ["activity_id"], ["chatter_activities.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["assigned_to_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["calendar_event_id"], ["calendar_events.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["care_type_id"], ["vet_care_types.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["completed_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["requested_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["room_id"], ["facility_rooms.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["study_id"], ["sr_study.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "number", name="uq_vet_case_number"),
    )
    op.create_index(
        op.f("ix_vet_cases_assigned_to_id"),
        "vet_cases",
        ["assigned_to_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_cases_company_id"), "vet_cases", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_vet_cases_id"), "vet_cases", ["id"], unique=False)
    op.create_index(
        "ix_vet_cases_queue",
        "vet_cases",
        ["company_id", "state", "priority"],
        unique=False,
    )
    op.create_index(op.f("ix_vet_cases_state"), "vet_cases", ["state"], unique=False)
    op.create_index(
        op.f("ix_vet_cases_study_id"), "vet_cases", ["study_id"], unique=False
    )
    op.create_table(
        "vet_case_animals",
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("test_system_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["case_id"], ["vet_cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["test_system_id"], ["tms_test_systems.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("case_id", "test_system_id", name="uq_vet_case_animal"),
    )
    op.create_index(
        op.f("ix_vet_case_animals_case_id"),
        "vet_case_animals",
        ["case_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_case_animals_company_id"),
        "vet_case_animals",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_case_animals_id"), "vet_case_animals", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_vet_case_animals_test_system_id"),
        "vet_case_animals",
        ["test_system_id"],
        unique=False,
    )
    op.create_table(
        "vet_endpoint_scores",
        sa.Column("test_system_id", sa.UUID(), nullable=False),
        sa.Column("case_id", sa.UUID(), nullable=True),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scored_by_id", sa.UUID(), nullable=True),
        sa.Column("appearance", sa.SmallInteger(), nullable=False),
        sa.Column("behaviour", sa.SmallInteger(), nullable=False),
        sa.Column("hydration", sa.SmallInteger(), nullable=False),
        sa.Column("respiration", sa.SmallInteger(), nullable=False),
        sa.Column("body_condition", sa.SmallInteger(), nullable=False),
        sa.Column("weight_loss", sa.SmallInteger(), nullable=False),
        sa.Column(
            "baseline_weight_grams", sa.Numeric(precision=14, scale=4), nullable=True
        ),
        sa.Column(
            "current_weight_grams", sa.Numeric(precision=14, scale=4), nullable=True
        ),
        sa.Column("weight_loss_pct", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("moribund", sa.Boolean(), nullable=False),
        sa.Column("cannot_reach_food_water", sa.Boolean(), nullable=False),
        sa.Column("total", sa.SmallInteger(), nullable=False),
        sa.Column("level", ENUMS["vet_endpoint_level_enum"], nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "appearance BETWEEN 0 AND 3", name="ck_vet_endpoint_appearance"
        ),
        sa.CheckConstraint(
            "behaviour BETWEEN 0 AND 3", name="ck_vet_endpoint_behaviour"
        ),
        sa.CheckConstraint(
            "body_condition BETWEEN 0 AND 3", name="ck_vet_endpoint_body_condition"
        ),
        sa.CheckConstraint(
            "hydration BETWEEN 0 AND 3", name="ck_vet_endpoint_hydration"
        ),
        sa.CheckConstraint(
            "respiration BETWEEN 0 AND 3", name="ck_vet_endpoint_respiration"
        ),
        sa.CheckConstraint(
            "weight_loss BETWEEN 0 AND 3", name="ck_vet_endpoint_weight_loss"
        ),
        sa.ForeignKeyConstraint(["case_id"], ["vet_cases.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["scored_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["test_system_id"], ["tms_test_systems.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_vet_endpoint_scores_case_id"),
        "vet_endpoint_scores",
        ["case_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_endpoint_scores_company_id"),
        "vet_endpoint_scores",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_endpoint_scores_id"), "vet_endpoint_scores", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_vet_endpoint_scores_test_system_id"),
        "vet_endpoint_scores",
        ["test_system_id"],
        unique=False,
    )
    op.create_table(
        "vet_exam_notes",
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("test_system_id", sa.UUID(), nullable=True),
        sa.Column("exam_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("subjective", sa.Text(), nullable=True),
        sa.Column("objective", sa.Text(), nullable=True),
        sa.Column("assessment", sa.Text(), nullable=True),
        sa.Column("plan", sa.Text(), nullable=True),
        sa.Column("temperature_c", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("heart_rate", sa.Integer(), nullable=True),
        sa.Column("respiratory_rate", sa.Integer(), nullable=True),
        sa.Column("weight_grams", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("bcs_score", sa.Numeric(precision=2, scale=1), nullable=True),
        sa.Column("weight_id", sa.UUID(), nullable=True),
        sa.Column("author_id", sa.UUID(), nullable=True),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("signed_by_id", sa.UUID(), nullable=True),
        sa.Column("amends_id", sa.UUID(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "bcs_score IS NULL OR (bcs_score >= 1 AND bcs_score <= 5 AND (bcs_score * 2) = floor(bcs_score * 2))",
            name="ck_vet_exam_bcs_half_steps",
        ),
        sa.CheckConstraint(
            "weight_grams IS NULL OR weight_grams > 0", name="ck_vet_exam_weight"
        ),
        sa.ForeignKeyConstraint(
            ["amends_id"], ["vet_exam_notes.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["case_id"], ["vet_cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["signed_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["test_system_id"], ["tms_test_systems.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["weight_id"], ["tms_weights.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_vet_exam_notes_case_id"), "vet_exam_notes", ["case_id"], unique=False
    )
    op.create_index(
        op.f("ix_vet_exam_notes_company_id"),
        "vet_exam_notes",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_exam_notes_id"), "vet_exam_notes", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_vet_exam_notes_test_system_id"),
        "vet_exam_notes",
        ["test_system_id"],
        unique=False,
    )
    op.create_table(
        "vet_observations",
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reported_by_id", sa.UUID(), nullable=True),
        sa.Column("location_id", sa.UUID(), nullable=True),
        sa.Column("room_id", sa.UUID(), nullable=True),
        sa.Column("severity", ENUMS["vet_severity_enum"], nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", ENUMS["vet_observation_status_enum"], nullable=False),
        sa.Column("case_id", sa.UUID(), nullable=True),
        sa.Column("resolved_by_id", sa.UUID(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["case_id"], ["vet_cases.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["location_id"], ["tms_locations.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["reported_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["resolved_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["room_id"], ["facility_rooms.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_vet_observations_company_id"),
        "vet_observations",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_observations_id"), "vet_observations", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_vet_observations_status"), "vet_observations", ["status"], unique=False
    )
    op.create_table(
        "vet_treatment_plans",
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("test_system_id", sa.UUID(), nullable=False),
        sa.Column("drug_name", sa.String(length=255), nullable=False),
        sa.Column("substance_id", sa.UUID(), nullable=True),
        sa.Column("dose", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("dose_unit", sa.String(length=20), nullable=True),
        sa.Column("route", ENUMS["vet_route_enum"], nullable=False),
        sa.Column("frequency", ENUMS["vet_frequency_enum"], nullable=False),
        sa.Column("interval_hours", sa.Integer(), nullable=True),
        sa.Column("dose_times", sa.String(length=120), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("instructions", sa.Text(), nullable=True),
        sa.Column("prescribed_by_id", sa.UUID(), nullable=True),
        sa.Column("status", ENUMS["vet_plan_status_enum"], nullable=False),
        sa.Column("discontinued_reason", sa.Text(), nullable=True),
        sa.Column("discontinued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mirror_treatment_id", sa.UUID(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "frequency <> 'q_hours' OR (interval_hours IS NOT NULL AND interval_hours BETWEEN 1 AND 72)",
            name="ck_vet_plan_interval",
        ),
        sa.CheckConstraint("dose IS NULL OR dose > 0", name="ck_vet_plan_dose"),
        sa.CheckConstraint(
            "end_date IS NULL OR end_date >= start_date", name="ck_vet_plan_dates"
        ),
        sa.ForeignKeyConstraint(["case_id"], ["vet_cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["mirror_treatment_id"],
            ["tms_veterinary_treatments.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["prescribed_by_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["substance_id"], ["st_substance.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["test_system_id"], ["tms_test_systems.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_vet_treatment_plans_case_id"),
        "vet_treatment_plans",
        ["case_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_treatment_plans_company_id"),
        "vet_treatment_plans",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_treatment_plans_id"), "vet_treatment_plans", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_vet_treatment_plans_test_system_id"),
        "vet_treatment_plans",
        ["test_system_id"],
        unique=False,
    )
    op.create_table(
        "vet_observation_animals",
        sa.Column("observation_id", sa.UUID(), nullable=False),
        sa.Column("test_system_id", sa.UUID(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["observation_id"], ["vet_observations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["test_system_id"], ["tms_test_systems.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "observation_id", "test_system_id", name="uq_vet_observation_animal"
        ),
    )
    op.create_index(
        op.f("ix_vet_observation_animals_company_id"),
        "vet_observation_animals",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_observation_animals_id"),
        "vet_observation_animals",
        ["id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_observation_animals_observation_id"),
        "vet_observation_animals",
        ["observation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_observation_animals_test_system_id"),
        "vet_observation_animals",
        ["test_system_id"],
        unique=False,
    )
    op.create_table(
        "vet_observation_signs",
        sa.Column("observation_id", sa.UUID(), nullable=False),
        sa.Column("sign_id", sa.UUID(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["observation_id"], ["vet_observations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["sign_id"], ["vet_clinical_signs.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "observation_id", "sign_id", name="uq_vet_observation_sign"
        ),
    )
    op.create_index(
        op.f("ix_vet_observation_signs_company_id"),
        "vet_observation_signs",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_observation_signs_id"),
        "vet_observation_signs",
        ["id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_observation_signs_observation_id"),
        "vet_observation_signs",
        ["observation_id"],
        unique=False,
    )
    op.create_table(
        "vet_round_checks",
        sa.Column("round_id", sa.UUID(), nullable=False),
        sa.Column("test_system_id", sa.UUID(), nullable=False),
        sa.Column("location_id", sa.UUID(), nullable=True),
        sa.Column("status", ENUMS["vet_check_status_enum"], nullable=False),
        sa.Column("checked_by_id", sa.UUID(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("observation_id", sa.UUID(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["checked_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["location_id"], ["tms_locations.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["observation_id"], ["vet_observations.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["round_id"], ["vet_health_rounds.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["test_system_id"], ["tms_test_systems.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("round_id", "test_system_id", name="uq_vet_round_check"),
    )
    op.create_index(
        op.f("ix_vet_round_checks_company_id"),
        "vet_round_checks",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_round_checks_id"), "vet_round_checks", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_vet_round_checks_round_id"),
        "vet_round_checks",
        ["round_id"],
        unique=False,
    )
    op.create_table(
        "vet_treatment_doses",
        sa.Column("plan_id", sa.UUID(), nullable=False),
        sa.Column("test_system_id", sa.UUID(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", ENUMS["vet_dose_status_enum"], nullable=False),
        sa.Column("given_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("given_by_id", sa.UUID(), nullable=True),
        sa.Column("actual_dose", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["given_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["vet_treatment_plans.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["test_system_id"], ["tms_test_systems.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "due_at", name="uq_vet_dose_slot"),
    )
    op.create_index(
        "ix_vet_doses_board",
        "vet_treatment_doses",
        ["company_id", "due_at", "status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_treatment_doses_company_id"),
        "vet_treatment_doses",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vet_treatment_doses_id"), "vet_treatment_doses", ["id"], unique=False
    )

    # Backfill: every existing company gets the `vet_case` sequence and the
    # seeded care types / clinical signs, the same way
    # `company/services.py::get_or_create` gives them to one born later.
    from sqlalchemy.orm import Session

    from api.v1.veterinary.seed import seed_veterinary_for_company

    # The `vet_case` sequence is NOT seeded here: the ORM `Sequence` model
    # carries columns added by later migrations (e.g. `restart_number`), so
    # inserting through it on a fresh database fails. Startup seeding
    # (`seed_sequences_for_company`) creates it for every company instead.
    session = Session(bind=bind)
    company_ids = [
        row[0] for row in session.execute(sa.text("SELECT id FROM companies"))
    ]
    for company_id in company_ids:
        seed_veterinary_for_company(session, company_id)
    session.commit()


def downgrade() -> None:
    op.drop_index(op.f("ix_vet_treatment_doses_id"), table_name="vet_treatment_doses")
    op.drop_index(
        op.f("ix_vet_treatment_doses_company_id"), table_name="vet_treatment_doses"
    )
    op.drop_index("ix_vet_doses_board", table_name="vet_treatment_doses")
    op.drop_table("vet_treatment_doses")
    op.drop_index(op.f("ix_vet_round_checks_round_id"), table_name="vet_round_checks")
    op.drop_index(op.f("ix_vet_round_checks_id"), table_name="vet_round_checks")
    op.drop_index(op.f("ix_vet_round_checks_company_id"), table_name="vet_round_checks")
    op.drop_table("vet_round_checks")
    op.drop_index(
        op.f("ix_vet_observation_signs_observation_id"),
        table_name="vet_observation_signs",
    )
    op.drop_index(
        op.f("ix_vet_observation_signs_id"), table_name="vet_observation_signs"
    )
    op.drop_index(
        op.f("ix_vet_observation_signs_company_id"), table_name="vet_observation_signs"
    )
    op.drop_table("vet_observation_signs")
    op.drop_index(
        op.f("ix_vet_observation_animals_test_system_id"),
        table_name="vet_observation_animals",
    )
    op.drop_index(
        op.f("ix_vet_observation_animals_observation_id"),
        table_name="vet_observation_animals",
    )
    op.drop_index(
        op.f("ix_vet_observation_animals_id"), table_name="vet_observation_animals"
    )
    op.drop_index(
        op.f("ix_vet_observation_animals_company_id"),
        table_name="vet_observation_animals",
    )
    op.drop_table("vet_observation_animals")
    op.drop_index(
        op.f("ix_vet_treatment_plans_test_system_id"), table_name="vet_treatment_plans"
    )
    op.drop_index(op.f("ix_vet_treatment_plans_id"), table_name="vet_treatment_plans")
    op.drop_index(
        op.f("ix_vet_treatment_plans_company_id"), table_name="vet_treatment_plans"
    )
    op.drop_index(
        op.f("ix_vet_treatment_plans_case_id"), table_name="vet_treatment_plans"
    )
    op.drop_table("vet_treatment_plans")
    op.drop_index(op.f("ix_vet_observations_status"), table_name="vet_observations")
    op.drop_index(op.f("ix_vet_observations_id"), table_name="vet_observations")
    op.drop_index(op.f("ix_vet_observations_company_id"), table_name="vet_observations")
    op.drop_table("vet_observations")
    op.drop_index(op.f("ix_vet_exam_notes_test_system_id"), table_name="vet_exam_notes")
    op.drop_index(op.f("ix_vet_exam_notes_id"), table_name="vet_exam_notes")
    op.drop_index(op.f("ix_vet_exam_notes_company_id"), table_name="vet_exam_notes")
    op.drop_index(op.f("ix_vet_exam_notes_case_id"), table_name="vet_exam_notes")
    op.drop_table("vet_exam_notes")
    op.drop_index(
        op.f("ix_vet_endpoint_scores_test_system_id"), table_name="vet_endpoint_scores"
    )
    op.drop_index(op.f("ix_vet_endpoint_scores_id"), table_name="vet_endpoint_scores")
    op.drop_index(
        op.f("ix_vet_endpoint_scores_company_id"), table_name="vet_endpoint_scores"
    )
    op.drop_index(
        op.f("ix_vet_endpoint_scores_case_id"), table_name="vet_endpoint_scores"
    )
    op.drop_table("vet_endpoint_scores")
    op.drop_index(
        op.f("ix_vet_case_animals_test_system_id"), table_name="vet_case_animals"
    )
    op.drop_index(op.f("ix_vet_case_animals_id"), table_name="vet_case_animals")
    op.drop_index(op.f("ix_vet_case_animals_company_id"), table_name="vet_case_animals")
    op.drop_index(op.f("ix_vet_case_animals_case_id"), table_name="vet_case_animals")
    op.drop_table("vet_case_animals")
    op.drop_index(op.f("ix_vet_cases_study_id"), table_name="vet_cases")
    op.drop_index(op.f("ix_vet_cases_state"), table_name="vet_cases")
    op.drop_index("ix_vet_cases_queue", table_name="vet_cases")
    op.drop_index(op.f("ix_vet_cases_id"), table_name="vet_cases")
    op.drop_index(op.f("ix_vet_cases_company_id"), table_name="vet_cases")
    op.drop_index(op.f("ix_vet_cases_assigned_to_id"), table_name="vet_cases")
    op.drop_table("vet_cases")
    op.drop_index(op.f("ix_vet_round_rooms_id"), table_name="vet_round_rooms")
    op.drop_index(op.f("ix_vet_round_rooms_company_id"), table_name="vet_round_rooms")
    op.drop_table("vet_round_rooms")
    op.drop_index(op.f("ix_vet_health_rounds_id"), table_name="vet_health_rounds")
    op.drop_index(
        op.f("ix_vet_health_rounds_company_id"), table_name="vet_health_rounds"
    )
    op.drop_table("vet_health_rounds")
    op.drop_index(op.f("ix_vet_settings_id"), table_name="vet_settings")
    op.drop_index(op.f("ix_vet_settings_company_id"), table_name="vet_settings")
    op.drop_table("vet_settings")
    op.drop_index(op.f("ix_vet_notification_log_id"), table_name="vet_notification_log")
    op.drop_index(
        op.f("ix_vet_notification_log_company_id"), table_name="vet_notification_log"
    )
    op.drop_table("vet_notification_log")
    op.drop_index(op.f("ix_vet_clinical_signs_id"), table_name="vet_clinical_signs")
    op.drop_index(
        op.f("ix_vet_clinical_signs_company_id"), table_name="vet_clinical_signs"
    )
    op.drop_table("vet_clinical_signs")
    op.drop_index(op.f("ix_vet_care_types_id"), table_name="vet_care_types")
    op.drop_index(op.f("ix_vet_care_types_company_id"), table_name="vet_care_types")
    op.drop_table("vet_care_types")
    op.execute("DELETE FROM sequences WHERE code = 'vet_case'")

    bind = op.get_bind()
    for enum in reversed(list(ENUMS.values())):
        enum.drop(bind, checkfirst=True)
