"""Add Study Radar bulk operations and notifications (Phase 7).

Spec 5.6 and 9.8.

**Bulk operations.** The legacy module had no concept of one: mass edits were
done by hand or through a server action that wrote directly and left nothing
behind. A batch here is previewed first — the rows it would touch and the values
it would write are stored before anything changes — and every audit event the
apply writes carries one shared ``batch_id``, so "what did that bulk edit do" is
a query rather than a guess based on timestamps.

**Notifications.** The legacy cron ran **every minute**, did ``search([])`` over
every milestone in the database, and hardcoded ``default_buffer = 10`` — ignoring
the ``start_notification_buffer_days`` / ``completion_notification_buffer_days``
fields that exist on the activity for exactly that purpose. It stamped
``date_notified_*`` only when at least one recipient existed, so a milestone with
none was reconsidered 1440 times a day for the life of the record. Nothing
recorded whether a message was actually sent.

``uq_sr_delivery_occasion`` is the fix: a delivery names the person and the
occasion, so re-running the sweep cannot send the same message twice, and a
``no_recipients`` row is still a row — the sweep stops reconsidering it.

Revision ID: 7664cac3447f
Revises: bcf0dfb62a48
Create Date: 2026-09-18
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "7664cac3447f"
down_revision = "bcf0dfb62a48"
branch_labels = None
depends_on = None

BULK_KINDS = (
    "milestone_date_shift",
    "milestone_responsible",
    "study_field_update",
    "regenerate_invoice_schedule",
)
BULK_STATUSES = ("previewed", "applied", "cancelled", "failed")
NOTIFICATION_TYPES = (
    "milestone_start_due",
    "milestone_completion_due",
    "milestone_overdue",
    "date_change_requested",
    "date_change_decided",
    "invoice_ready",
)
DELIVERY_STATES = ("pending", "sent", "failed", "no_recipients")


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
    op.execute(_enum("sr_bulk_kind_enum", BULK_KINDS))
    op.execute(_enum("sr_bulk_status_enum", BULK_STATUSES))
    op.execute(_enum("sr_notification_type_enum", NOTIFICATION_TYPES))
    op.execute(_enum("sr_delivery_state_enum", DELIVERY_STATES))

    # ── sr_bulk_operation ─────────────────────────────────────────────────────
    op.create_table(
        "sr_bulk_operation",
        *_base_columns(),
        sa.Column(
            "kind",
            postgresql.ENUM(name="sr_bulk_kind_enum", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "status",
            postgresql.ENUM(name="sr_bulk_status_enum", create_type=False),
            nullable=False,
            server_default="previewed",
        ),
        sa.Column("params", postgresql.JSONB(), nullable=False, server_default="{}"),
        # The preview's plan. Applying replays it, so the result matches what
        # was shown rather than a re-derived answer that may have drifted.
        sa.Column("plan", postgresql.JSONB(), nullable=False, server_default="[]"),
        # Shared by every audit event the apply writes.
        sa.Column("batch_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "requested_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "previewed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "applied_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "affected_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(status = 'applied' AND applied_at IS NOT NULL) "
            "OR (status <> 'applied' AND applied_at IS NULL "
            "AND applied_by_id IS NULL)",
            name="ck_sr_bulk_applied_consistent",
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR error_message IS NOT NULL",
            name="ck_sr_bulk_failure_has_a_reason",
        ),
        sa.UniqueConstraint("batch_id", name="uq_sr_bulk_batch_id"),
    )
    _standard_indexes("sr_bulk_operation")
    op.create_index(
        "ix_sr_bulk_company_status", "sr_bulk_operation", ["company_id", "status"]
    )

    # ── sr_notification_subscription ──────────────────────────────────────────
    op.create_table(
        "sr_notification_subscription",
        *_base_columns(),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "notification_type",
            postgresql.ENUM(name="sr_notification_type_enum", create_type=False),
            nullable=False,
        ),
        # Null means every study.
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
    )
    _standard_indexes("sr_notification_subscription")
    # Postgres treats NULLs as distinct in a unique index, so the "every study"
    # subscription needs its own partial index to be unique at all.
    op.create_index(
        "uq_sr_subscription_scoped",
        "sr_notification_subscription",
        ["user_id", "notification_type", "study_id"],
        unique=True,
        postgresql_where=sa.text("study_id IS NOT NULL"),
    )
    op.create_index(
        "uq_sr_subscription_global",
        "sr_notification_subscription",
        ["user_id", "notification_type"],
        unique=True,
        postgresql_where=sa.text("study_id IS NULL"),
    )
    op.create_index(
        "ix_sr_subscription_lookup",
        "sr_notification_subscription",
        ["company_id", "notification_type", "is_active"],
    )

    # ── sr_notification_delivery ──────────────────────────────────────────────
    op.create_table(
        "sr_notification_delivery",
        *_base_columns(),
        sa.Column(
            "notification_type",
            postgresql.ENUM(name="sr_notification_type_enum", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "recipient_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=True,
        ),
        # Identifies the occasion, not the row.
        sa.Column("dedupe_key", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=500), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column(
            "state",
            postgresql.ENUM(name="sr_delivery_state_enum", create_type=False),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        # One message per person per occasion -- the idempotency the legacy
        # every-minute cron had no way to express.
        sa.UniqueConstraint(
            "company_id",
            "notification_type",
            "entity_id",
            "recipient_id",
            "dedupe_key",
            name="uq_sr_delivery_occasion",
        ),
        sa.CheckConstraint(
            "attempts >= 0", name="ck_sr_delivery_attempts_non_negative"
        ),
        sa.CheckConstraint(
            "state <> 'sent' OR sent_at IS NOT NULL",
            name="ck_sr_delivery_sent_has_a_time",
        ),
    )
    _standard_indexes("sr_notification_delivery")
    # The sweep's working set: what is still waiting to go out.
    op.create_index(
        "ix_sr_delivery_queue", "sr_notification_delivery", ["company_id", "state"]
    )
    op.create_index(
        "ix_sr_delivery_entity",
        "sr_notification_delivery",
        ["entity_type", "entity_id"],
    )
    op.create_index(
        "ix_sr_delivery_study", "sr_notification_delivery", ["study_id"]
    )


def downgrade() -> None:
    op.drop_table("sr_notification_delivery")
    op.drop_table("sr_notification_subscription")
    op.drop_table("sr_bulk_operation")

    op.execute("DROP TYPE IF EXISTS sr_delivery_state_enum")
    op.execute("DROP TYPE IF EXISTS sr_notification_type_enum")
    op.execute("DROP TYPE IF EXISTS sr_bulk_status_enum")
    op.execute("DROP TYPE IF EXISTS sr_bulk_kind_enum")
