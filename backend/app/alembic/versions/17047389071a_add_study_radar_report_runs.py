"""Add Study Radar report runs, recognition snapshots and saved views (Phase 5).

Spec 7, 9.2 and 9.6. The legacy reports built entire workbooks inside the
request: the Master Study Schedule timed out often enough that people stopped
running it, which is also why nobody noticed it had been broken for months (it
called a method that was commented out). A run is now a row first and an
artifact second, so a failure leaves evidence rather than a blank screen.

``sr_recognition_snapshot`` is the **only** place recognised revenue is ever
persisted (spec 9.2). Written once per run and never updated: an inspector
asking what the March report said must get March's answer, not a recomputation
against today's milestone dates. This does not reintroduce spec 5.3's third
defect -- nothing reads a snapshot to answer "what is this study's revenue now",
and the live path never consults one.

Revision ID: 17047389071a
Revises: 46830c66f0d5
Create Date: 2026-09-17
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "17047389071a"
down_revision = "46830c66f0d5"
branch_labels = None
depends_on = None

REPORT_TYPES = (
    "wip_deferred_revenue",
    "not_on_prior_run",
    "predicted_revenue",
    "predicted_quotation_sent",
    "master_study_schedule",
    "study_financial",
)
REPORT_STATUSES = ("pending", "running", "succeeded", "failed")
REPORT_FORMATS = ("xlsx", "pdf", "csv")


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
    """The two every table in this module carries.

    Spelled out because a migration creates only what it says -- omitting them
    is what left the module's schema disagreeing with its models until
    revision 46830c66f0d5.
    """
    op.create_index(f"ix_{table}_id", table, ["id"])
    op.create_index(f"ix_{table}_company_id", table, ["company_id"])


def upgrade() -> None:
    op.execute(_enum("sr_report_type_enum", REPORT_TYPES))
    op.execute(_enum("sr_report_status_enum", REPORT_STATUSES))
    op.execute(_enum("sr_report_format_enum", REPORT_FORMATS))

    # ── sr_report_run ─────────────────────────────────────────────────────────
    op.create_table(
        "sr_report_run",
        *_base_columns(),
        sa.Column(
            "report_type",
            postgresql.ENUM(name="sr_report_type_enum", create_type=False),
            nullable=False,
        ),
        # Must carry `as_of_date`. Checked in the service, not here: the rest of
        # the shape differs per report.
        sa.Column(
            "params", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
        sa.Column(
            "status",
            postgresql.ENUM(name="sr_report_status_enum", create_type=False),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "requested_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("output_backend", sa.String(length=16), nullable=True),
        sa.Column("output_key", sa.String(length=512), nullable=True),
        sa.Column(
            "output_format",
            postgresql.ENUM(name="sr_report_format_enum", create_type=False),
            nullable=True,
        ),
        sa.Column("output_filename", sa.String(length=255), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=True),
        sa.Column(
            "previous_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_report_run.id", ondelete="SET NULL"),
            nullable=True,
        ),
        # A finished run has to say when, and a failed one has to say why.
        sa.CheckConstraint(
            "(status IN ('pending', 'running') AND finished_at IS NULL) "
            "OR (status IN ('succeeded', 'failed') AND finished_at IS NOT NULL)",
            name="ck_sr_report_run_finished_consistent",
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR error_message IS NOT NULL",
            name="ck_sr_report_run_failure_has_a_reason",
        ),
        # An artifact is two halves of one fact.
        sa.CheckConstraint(
            "(output_backend IS NULL AND output_key IS NULL) "
            "OR (output_backend IS NOT NULL AND output_key IS NOT NULL)",
            name="ck_sr_report_run_artifact_complete",
        ),
    )
    _standard_indexes("sr_report_run")
    op.create_index(
        "ix_sr_report_run_company_type",
        "sr_report_run",
        ["company_id", "report_type", "status"],
    )
    op.create_index(
        "ix_sr_report_run_requested", "sr_report_run", ["company_id", "requested_at"]
    )

    # ── sr_recognition_snapshot ───────────────────────────────────────────────
    op.create_table(
        "sr_recognition_snapshot",
        *_base_columns(),
        sa.Column(
            "report_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_report_run.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # RESTRICT: a study cannot be deleted out from under a filed snapshot.
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        # Identity as it read at the time. Denormalised deliberately: the point
        # of a snapshot is that it still means something once the study has
        # moved on.
        sa.Column("study_number", sa.String(length=32), nullable=True),
        sa.Column("study_title", sa.String(length=500), nullable=True),
        sa.Column("status_code", sa.String(length=64), nullable=True),
        sa.Column(
            "currency", sa.String(length=3), nullable=False, server_default="USD"
        ),
        sa.Column("study_value", sa.Numeric(16, 2), nullable=False),
        sa.Column("base_study_value", sa.Numeric(16, 2), nullable=False),
        sa.Column("percent_complete", sa.Numeric(5, 2), nullable=False),
        sa.Column("revenue_recognized", sa.Numeric(16, 2), nullable=False),
        sa.Column("base_revenue_recognized", sa.Numeric(16, 2), nullable=False),
        sa.Column("revenue_invoiced", sa.Numeric(16, 2), nullable=False),
        sa.Column("revenue_variance", sa.Numeric(16, 2), nullable=False),
        sa.Column(
            "unapplied_advance_balance",
            sa.Numeric(16, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "frozen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "report_run_id", "study_id", name="uq_sr_recognition_snapshot_run_study"
        ),
    )
    _standard_indexes("sr_recognition_snapshot")
    op.create_index(
        "ix_sr_recognition_snapshot_study",
        "sr_recognition_snapshot",
        ["study_id", "as_of_date"],
    )
    op.create_index(
        "ix_sr_recognition_snapshot_run", "sr_recognition_snapshot", ["report_run_id"]
    )

    # ── sr_saved_view ─────────────────────────────────────────────────────────
    op.create_table(
        "sr_saved_view",
        *_base_columns(),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("screen_key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column(
            "params", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
        sa.Column(
            "is_shared", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.UniqueConstraint(
            "user_id", "screen_key", "name", name="uq_sr_saved_view_name"
        ),
    )
    _standard_indexes("sr_saved_view")
    op.create_index(
        "ix_sr_saved_view_lookup",
        "sr_saved_view",
        ["company_id", "screen_key", "user_id"],
    )


def downgrade() -> None:
    op.drop_table("sr_saved_view")
    op.drop_table("sr_recognition_snapshot")
    op.drop_table("sr_report_run")

    op.execute("DROP TYPE IF EXISTS sr_report_format_enum")
    op.execute("DROP TYPE IF EXISTS sr_report_status_enum")
    op.execute("DROP TYPE IF EXISTS sr_report_type_enum")
