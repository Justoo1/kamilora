"""create maintenance module

Revision ID: b4e1c9a7d203
Revises: 3915577ff612
Create Date: 2026-10-13 00:00:00.000000

Maintenance & Equipment Register (see maintenance_port_spec.md): equipment
grouped by category, asset numbers issued per category via a row-locked
counter, corrective/preventive maintenance requests moving through stages.

Hand-written: eight new tables (`mt_stages`, `mt_equipment_categories`,
`mt_teams`, `mt_team_members`, `mt_category_counters`, `mt_equipment`,
`mt_requests`, `mt_notification_log`, `mt_settings`) plus the two enums
`mt_maintenance_type_enum` / `mt_kanban_state_enum`, created explicitly before
their owning tables per this repo's own enum convention.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b4e1c9a7d203"
down_revision: Union[str, Sequence[str], None] = "3915577ff612"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

#: `create_type=False` on both -- `upgrade()` creates the type explicitly
#: (checkfirst=True) before `create_table`, which would otherwise try to
#: create it again itself and fail with "already exists".
MAINTENANCE_TYPE_ENUM = postgresql.ENUM(
    "corrective", "preventive", name="mt_maintenance_type_enum", create_type=False
)
KANBAN_STATE_ENUM = postgresql.ENUM(
    "normal", "blocked", "done", name="mt_kanban_state_enum", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()
    MAINTENANCE_TYPE_ENUM.create(bind, checkfirst=True)
    KANBAN_STATE_ENUM.create(bind, checkfirst=True)

    op.create_table(
        "mt_stages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("fold", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("done", sa.Boolean(), nullable=False, server_default="false"),
    )

    op.create_table(
        "mt_equipment_categories",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("code_variable", sa.String(20), nullable=False),
        sa.Column("usage_key", sa.String(50), nullable=True),
        sa.Column(
            "technician_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("color", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint(
            "company_id", "code_variable", name="uq_mt_equipment_categories_code"
        ),
    )
    op.create_index(
        "ix_mt_equipment_categories_usage_key", "mt_equipment_categories", ["usage_key"]
    )

    op.create_table(
        "mt_teams",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("color", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "mt_team_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column(
            "team_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mt_teams.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint("team_id", "user_id", name="uq_mt_team_members_team_user"),
    )

    op.create_table(
        "mt_category_counters",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column(
            "category_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mt_equipment_categories.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("last_value", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "mt_equipment",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("asset_number", sa.String(50), nullable=True),
        sa.Column(
            "category_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mt_equipment_categories.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "owner_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "technician_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "maintenance_team_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mt_teams.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "partner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("partners.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("partner_ref", sa.String(120), nullable=True),
        sa.Column("location", sa.String(200), nullable=True),
        sa.Column("model", sa.String(120), nullable=True),
        sa.Column("serial_no", sa.String(120), nullable=True),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("assign_date", sa.Date(), nullable=True),
        sa.Column("scrap_date", sa.Date(), nullable=True),
        sa.Column("warranty_date", sa.Date(), nullable=True),
        sa.Column("cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("period", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("maintenance_duration", sa.Numeric(8, 2), nullable=True),
        sa.Column("date_of_calibration", sa.Date(), nullable=True),
        sa.Column("use_in_pharmacy", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("color", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_action_date", sa.Date(), nullable=True),
    )
    op.create_index(
        "uq_mt_equipment_asset_number",
        "mt_equipment",
        ["company_id", "asset_number"],
        unique=True,
        postgresql_where=sa.text("asset_number IS NOT NULL"),
    )
    op.create_index(
        "uq_mt_equipment_serial_no",
        "mt_equipment",
        ["company_id", "serial_no"],
        unique=True,
        postgresql_where=sa.text("serial_no IS NOT NULL"),
    )

    op.create_table(
        "mt_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column(
            "equipment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mt_equipment.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "category_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mt_equipment_categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "maintenance_type",
            MAINTENANCE_TYPE_ENUM,
            nullable=False,
            server_default="corrective",
        ),
        sa.Column(
            "stage_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mt_stages.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "kanban_state", KANBAN_STATE_ENUM, nullable=False, server_default="normal"
        ),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("request_date", sa.Date(), nullable=False),
        sa.Column("schedule_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("close_date", sa.Date(), nullable=True),
        sa.Column("duration", sa.Numeric(8, 2), nullable=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "owner_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "maintenance_team_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mt_teams.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("archive", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("email_cc", sa.String(255), nullable=True),
        sa.Column(
            "calendar_event_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("calendar_events.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "priority >= 0 AND priority <= 3", name="ck_mt_requests_priority"
        ),
    )

    op.create_table(
        "mt_notification_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column(
            "equipment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mt_equipment.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("threshold_days", sa.Integer(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("sent_on", sa.Date(), nullable=False),
        sa.UniqueConstraint(
            "equipment_id",
            "kind",
            "threshold_days",
            "due_date",
            name="uq_mt_notification_log_dedupe",
        ),
    )

    op.create_table(
        "mt_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("notification_thresholds", sa.String(100), nullable=True),
        sa.UniqueConstraint("company_id", name="uq_mt_settings_company"),
    )

    # Backfill: every company that exists already gets its four stages and
    # default team, the same way `company/services.py::get_or_create` gives
    # them to one born after this migration. Without this, every existing
    # tenant's Maintenance screen has no stage to put a request in at all.
    from sqlalchemy.orm import Session

    from api.v1.maintenance.seed import seed_maintenance_for_company

    session = Session(bind=bind)
    company_ids = [row[0] for row in session.execute(sa.text("SELECT id FROM companies"))]
    for company_id in company_ids:
        seed_maintenance_for_company(session, company_id)
    session.commit()


def downgrade() -> None:
    op.drop_table("mt_settings")
    op.drop_table("mt_notification_log")
    op.drop_table("mt_requests")
    op.drop_index("uq_mt_equipment_serial_no", table_name="mt_equipment")
    op.drop_index("uq_mt_equipment_asset_number", table_name="mt_equipment")
    op.drop_table("mt_equipment")
    op.drop_table("mt_category_counters")
    op.drop_table("mt_team_members")
    op.drop_table("mt_teams")
    op.drop_index(
        "ix_mt_equipment_categories_usage_key", table_name="mt_equipment_categories"
    )
    op.drop_table("mt_equipment_categories")
    op.drop_table("mt_stages")

    bind = op.get_bind()
    KANBAN_STATE_ENUM.drop(bind, checkfirst=True)
    MAINTENANCE_TYPE_ENUM.drop(bind, checkfirst=True)
