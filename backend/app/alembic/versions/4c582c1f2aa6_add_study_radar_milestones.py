"""Add Study Radar milestones, dependencies and date-change requests (Phase 2).

Milestones drive a study's status (spec 5.1) and through it its recognised
revenue, so the constraints here are at the database rather than in a service
that an import could bypass.

Three the legacy schema lacked:

* ``uq_sr_study_milestone_activity`` — nothing stopped a study being given its
  default milestones twice.
* the two date-ordering CHECKs (spec 9.7) — a window that ends before it starts
  is not a schedule, and the Gantt cannot draw it.
* ``ck_sr_change_request_decision_consistent`` — the legacy approve action
  copied the requested dates across and blanked the fields, so a decision had
  no decider and a refusal left no trace at all.

Revision ID: 4c582c1f2aa6
Revises: 012b713ab420
Create Date: 2026-09-17
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "4c582c1f2aa6"
down_revision = "012b713ab420"
branch_labels = None
depends_on = None

MILESTONE_RELATIONS = ("fs", "ss", "ff", "sf")
CHANGE_REQUEST_STATUSES = ("pending", "approved", "rejected")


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


def upgrade() -> None:
    op.execute(_enum("sr_milestone_relation_enum", MILESTONE_RELATIONS))
    op.execute(_enum("sr_change_request_status_enum", CHANGE_REQUEST_STATUSES))

    # ── sr_study_milestone ────────────────────────────────────────────────────
    op.create_table(
        "sr_study_milestone",
        *_base_columns(),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "activity_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_activity.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        # Denormalised from the activity so status derivation can order and
        # group without a join on every row.
        sa.Column(
            "status_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_status.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="10"),
        sa.Column(
            "is_core_milestone",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("date_estimated_start", sa.Date(), nullable=True),
        sa.Column("date_estimated_completion", sa.Date(), nullable=True),
        sa.Column("date_actual_start", sa.Date(), nullable=True),
        # The single field status derivation reads: a milestone is incomplete
        # iff this is NULL.
        sa.Column("date_actual_completion", sa.Date(), nullable=True),
        sa.Column(
            "related_milestone_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_milestone.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "is_enforce_related_timeline",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "user_responsible_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "bill_milestone",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.UniqueConstraint(
            "study_id", "activity_id", name="uq_sr_study_milestone_activity"
        ),
        sa.CheckConstraint(
            "date_estimated_start IS NULL OR date_estimated_completion IS NULL "
            "OR date_estimated_start <= date_estimated_completion",
            name="ck_sr_study_milestone_estimated_order",
        ),
        sa.CheckConstraint(
            "date_actual_start IS NULL OR date_actual_completion IS NULL "
            "OR date_actual_start <= date_actual_completion",
            name="ck_sr_study_milestone_actual_order",
        ),
        sa.CheckConstraint(
            "related_milestone_id IS NULL OR related_milestone_id <> id",
            name="ck_sr_study_milestone_no_self_relation",
        ),
    )
    op.create_index(
        "ix_sr_study_milestone_company_id", "sr_study_milestone", ["company_id"]
    )
    op.create_index(
        "ix_sr_study_milestone_study", "sr_study_milestone", ["study_id", "sequence"]
    )
    # Status derivation reads exactly these three columns for every milestone on
    # a study, on every recompute.
    op.create_index(
        "ix_sr_study_milestone_derivation",
        "sr_study_milestone",
        ["study_id", "sequence", "date_actual_completion"],
    )
    op.create_index(
        "ix_sr_study_milestone_status",
        "sr_study_milestone",
        ["company_id", "status_id"],
    )

    # ── sr_milestone_dependency ───────────────────────────────────────────────
    op.create_table(
        "sr_milestone_dependency",
        *_base_columns(),
        sa.Column(
            "predecessor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_milestone.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "successor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_milestone.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "relation_type",
            postgresql.ENUM(name="sr_milestone_relation_enum", create_type=False),
            nullable=False,
            server_default="fs",
        ),
        # May be negative: an activity can legitimately overlap the one before.
        sa.Column("lag_days", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint(
            "predecessor_id", "successor_id", name="uq_sr_milestone_dependency_pair"
        ),
        # A one-step cycle. Longer ones need the whole graph and are caught in
        # services/milestones.py.
        sa.CheckConstraint(
            "predecessor_id <> successor_id",
            name="ck_sr_milestone_dependency_not_self",
        ),
    )
    op.create_index(
        "ix_sr_milestone_dependency_company_id",
        "sr_milestone_dependency",
        ["company_id"],
    )
    op.create_index(
        "ix_sr_milestone_dependency_successor",
        "sr_milestone_dependency",
        ["successor_id"],
    )

    # ── sr_milestone_date_change_request ──────────────────────────────────────
    op.create_table(
        "sr_milestone_date_change_request",
        *_base_columns(),
        sa.Column(
            "milestone_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_milestone.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "requested_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("requested_estimated_start", sa.Date(), nullable=True),
        sa.Column("requested_estimated_completion", sa.Date(), nullable=True),
        # Not nullable: a date change with no stated reason is the thing this
        # table exists to prevent.
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "status",
            postgresql.ENUM(name="sr_change_request_status_enum", create_type=False),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "decided_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "requested_estimated_start IS NULL "
            "OR requested_estimated_completion IS NULL "
            "OR requested_estimated_start <= requested_estimated_completion",
            name="ck_sr_change_request_date_order",
        ),
        # Asking for nothing is not a request.
        sa.CheckConstraint(
            "requested_estimated_start IS NOT NULL "
            "OR requested_estimated_completion IS NOT NULL",
            name="ck_sr_change_request_has_a_date",
        ),
        # A decision needs a decider; a pending request has neither.
        sa.CheckConstraint(
            "(status = 'pending' AND decided_by_id IS NULL AND decided_at IS NULL) "
            "OR (status <> 'pending' AND decided_at IS NOT NULL)",
            name="ck_sr_change_request_decision_consistent",
        ),
    )
    op.create_index(
        "ix_sr_change_request_company_id",
        "sr_milestone_date_change_request",
        ["company_id"],
    )
    op.create_index(
        "ix_sr_change_request_milestone_status",
        "sr_milestone_date_change_request",
        ["milestone_id", "status"],
    )
    op.create_index(
        "ix_sr_change_request_company_status",
        "sr_milestone_date_change_request",
        ["company_id", "status"],
    )


def downgrade() -> None:
    op.drop_table("sr_milestone_date_change_request")
    op.drop_table("sr_milestone_dependency")
    op.drop_table("sr_study_milestone")

    op.execute("DROP TYPE IF EXISTS sr_change_request_status_enum")
    op.execute("DROP TYPE IF EXISTS sr_milestone_relation_enum")
