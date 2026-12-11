"""Add Study Radar change orders, invoice schedule and assumptions (Phase 3).

This is the commercial layer, and the point where Study Radar meets accounting.
The one join between the two is ``sr_study_invoice_schedule.invoice_id``: the
legacy study-to-document link was a generic "any accounting document" relation,
so payments, transfers and vendor bills all inflated ``revenue_invoiced``
(spec 5.3, defect 2). A single FK to ``invoices`` means there is no filtering
branch to get wrong.

Note what is NOT added here: no ``revenue_recognized``, ``revenue_invoiced`` or
``revenue_variance`` column anywhere. Those are computed on read
(spec 5.3, defect 3). The only place recognised revenue is ever persisted is
``sr_recognition_snapshot``, which arrives with the report runs in Phase 5.

Revision ID: 2c71764ff085
Revises: 4c582c1f2aa6
Create Date: 2026-09-17
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "2c71764ff085"
down_revision = "4c582c1f2aa6"
branch_labels = None
depends_on = None

CHANGE_ORDER_STATUSES = ("draft", "approved", "cancelled")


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
    op.execute(_enum("sr_change_order_status_enum", CHANGE_ORDER_STATUSES))

    # ── sr_study_change_order ─────────────────────────────────────────────────
    op.create_table(
        "sr_study_change_order",
        *_base_columns(),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column(
            "total_value", sa.Numeric(16, 2), nullable=False, server_default="0"
        ),
        sa.Column(
            "status",
            postgresql.ENUM(name="sr_change_order_status_enum", create_type=False),
            nullable=False,
            server_default="draft",
        ),
        sa.Column(
            "approved_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        # An approval needs an approver, and an unapproved order must carry no
        # trace of one.
        sa.CheckConstraint(
            "(status = 'approved' AND approved_at IS NOT NULL) "
            "OR (status <> 'approved' AND approved_by_id IS NULL "
            "AND approved_at IS NULL)",
            name="ck_sr_change_order_approval_consistent",
        ),
    )
    op.create_index(
        "ix_sr_change_order_company_id", "sr_study_change_order", ["company_id"]
    )
    op.create_index(
        "ix_sr_change_order_study", "sr_study_change_order", ["study_id", "status"]
    )

    # ── sr_study_change_order_line ────────────────────────────────────────────
    op.create_table(
        "sr_study_change_order_line",
        *_base_columns(),
        sa.Column(
            "change_order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_change_order.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("price", sa.Numeric(16, 2), nullable=False, server_default="0"),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="10"),
        # A negative line is a credit, and a credit against a study is a credit
        # note through accounting -- not a line that quietly reduces its value.
        sa.CheckConstraint(
            "price >= 0", name="ck_sr_change_order_line_price_non_negative"
        ),
    )
    op.create_index(
        "ix_sr_change_order_line_company_id",
        "sr_study_change_order_line",
        ["company_id"],
    )
    op.create_index(
        "ix_sr_change_order_line_order",
        "sr_study_change_order_line",
        ["change_order_id", "sequence"],
    )

    # ── sr_invoice_schedule_template ──────────────────────────────────────────
    op.create_table(
        "sr_invoice_schedule_template",
        *_base_columns(),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("percentage", sa.Numeric(5, 2), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="10"),
        sa.Column(
            "status_to_invoice_at_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_status.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.UniqueConstraint("company_id", "code", name="uq_sr_invoice_template_code"),
        sa.CheckConstraint(
            "percentage >= 0 AND percentage <= 100",
            name="ck_sr_invoice_template_percentage_range",
        ),
    )
    op.create_index(
        "ix_sr_invoice_template_company_active",
        "sr_invoice_schedule_template",
        ["company_id", "is_active"],
    )

    op.create_table(
        "sr_invoice_schedule_template_study_type",
        *_base_columns(),
        sa.Column(
            "template_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_invoice_schedule_template.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "study_type_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_reference_value.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "template_id", "study_type_id", name="uq_sr_invoice_template_type"
        ),
    )
    op.create_index(
        "ix_sr_invoice_template_type_company_id",
        "sr_invoice_schedule_template_study_type",
        ["company_id"],
    )

    # ── sr_study_invoice_schedule ─────────────────────────────────────────────
    op.create_table(
        "sr_study_invoice_schedule",
        *_base_columns(),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "template_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_invoice_schedule_template.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "change_order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_change_order.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("percentage", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column(
            "amount_to_invoice", sa.Numeric(16, 2), nullable=False, server_default="0"
        ),
        sa.Column(
            "status_to_invoice_at_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study_status.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "needs_invoicing",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        # The ONE join between a study and an accounting document.
        sa.Column(
            "invoice_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("invoices.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("estimated_date", sa.Date(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("completion_date", sa.Date(), nullable=True),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint(
            "percentage >= 0 AND percentage <= 100",
            name="ck_sr_invoice_schedule_percentage_range",
        ),
        sa.CheckConstraint(
            "amount_to_invoice >= 0",
            name="ck_sr_invoice_schedule_amount_non_negative",
        ),
        # An invoiced container is not waiting to be invoiced. At the database,
        # because the flag drives the finance work queue and a container that
        # appeared on it twice would be billed twice.
        sa.CheckConstraint(
            "NOT (needs_invoicing AND invoice_id IS NOT NULL)",
            name="ck_sr_invoice_schedule_not_both",
        ),
    )
    # Generating the schedule twice must not double it. Partial, because several
    # ad-hoc containers may legitimately carry no template.
    op.create_index(
        "uq_sr_invoice_schedule_generated",
        "sr_study_invoice_schedule",
        ["study_id", "template_id", "change_order_id"],
        unique=True,
        postgresql_where=sa.text("template_id IS NOT NULL"),
    )
    op.create_index(
        "ix_sr_invoice_schedule_study",
        "sr_study_invoice_schedule",
        ["study_id", "sequence"],
    )
    # The finance work queue reads exactly this.
    op.create_index(
        "ix_sr_invoice_schedule_queue",
        "sr_study_invoice_schedule",
        ["company_id", "needs_invoicing"],
    )
    # The revenue read path joins from here to `invoices` on every call.
    op.create_index(
        "ix_sr_invoice_schedule_invoice", "sr_study_invoice_schedule", ["invoice_id"]
    )

    # ── sr_study_assumption ───────────────────────────────────────────────────
    op.create_table(
        "sr_study_assumption",
        *_base_columns(),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "study_type_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("text_body", sa.Text(), nullable=False),
        sa.Column(
            "is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="10"),
        # A default belongs to a study type, not to a study.
        sa.CheckConstraint(
            "(is_default AND study_id IS NULL) "
            "OR (NOT is_default AND study_id IS NOT NULL)",
            name="ck_sr_assumption_default_has_no_study",
        ),
    )
    op.create_index(
        "ix_sr_assumption_study", "sr_study_assumption", ["study_id", "sequence"]
    )
    op.create_index(
        "ix_sr_assumption_defaults",
        "sr_study_assumption",
        ["company_id", "is_default", "study_type_id"],
    )


def downgrade() -> None:
    op.drop_table("sr_study_assumption")
    op.drop_table("sr_study_invoice_schedule")
    op.drop_table("sr_invoice_schedule_template_study_type")
    op.drop_table("sr_invoice_schedule_template")
    op.drop_table("sr_study_change_order_line")
    op.drop_table("sr_study_change_order")

    op.execute("DROP TYPE IF EXISTS sr_change_order_status_enum")
