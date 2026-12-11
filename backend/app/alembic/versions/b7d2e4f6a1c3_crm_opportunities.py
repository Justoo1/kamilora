"""crm — opportunities, stages, teams (CRM rebuild, layer C, stage C1)

Revision ID: b7d2e4f6a1c3
Revises: a1c5e7f9b3d2
Create Date: 2026-10-13

The new ``crm`` module: pipeline stages (``crm_stages``), sales teams
(``crm_teams`` + members), opportunities (``crm_opportunities``), the tag
link onto ``sales``' ``sale_tags``, and ``crm_opportunity_quotations`` — the
"opportunity link on quotations", owned by crm and keyed by the quotation so
``sale_orders`` itself is untouched and ``sales`` stays unaware of ``crm``.

Hand-authored. Enum types are created with checkfirst so a rerun after a
partial failure is harmless. Seeding (five stages, one team per company)
happens at startup through ``crm/seed.py``, not here.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b7d2e4f6a1c3"
down_revision: str | Sequence[str] | None = "a1c5e7f9b3d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

stage_kind = postgresql.ENUM(
    "open", "won", "lost", name="crm_stage_kind_enum", create_type=False
)
opportunity_state = postgresql.ENUM(
    "open", "won", "lost", name="crm_opportunity_state_enum", create_type=False
)


def _uuid():
    return postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    bind = op.get_bind()
    sa.Enum("open", "won", "lost", name="crm_stage_kind_enum").create(
        bind, checkfirst=True
    )
    sa.Enum("open", "won", "lost", name="crm_opportunity_state_enum").create(
        bind, checkfirst=True
    )

    op.create_table(
        "crm_stages",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "company_id",
            _uuid(),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("kind", stage_kind, nullable=False, server_default="open"),
        sa.Column("probability", sa.Numeric(5, 2), nullable=False, server_default="10"),
        sa.Column(
            "fold", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("requirements", sa.Text(), nullable=True),
        sa.Column(
            "on_quotation_sent",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.UniqueConstraint("company_id", "name", name="uq_crm_stage_name_per_company"),
        sa.CheckConstraint(
            "probability >= 0 AND probability <= 100",
            name="ck_crm_stages_probability_range",
        ),
    )
    op.create_index("ix_crm_stages_id", "crm_stages", ["id"])
    op.create_index("ix_crm_stages_company_id", "crm_stages", ["company_id"])

    op.create_table(
        "crm_teams",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "company_id",
            _uuid(),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column(
            "leader_id",
            _uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.UniqueConstraint("company_id", "name", name="uq_crm_team_name_per_company"),
    )
    op.create_index("ix_crm_teams_id", "crm_teams", ["id"])
    op.create_index("ix_crm_teams_company_id", "crm_teams", ["company_id"])

    op.create_table(
        "crm_team_members",
        sa.Column(
            "team_id",
            _uuid(),
            sa.ForeignKey("crm_teams.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            _uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )

    op.create_table(
        "crm_opportunities",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "company_id",
            _uuid(),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("state", opportunity_state, nullable=False, server_default="open"),
        sa.Column(
            "stage_id",
            _uuid(),
            sa.ForeignKey("crm_stages.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("stage_entered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "partner_id",
            _uuid(),
            sa.ForeignKey("partners.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("contact_name", sa.String(128), nullable=True),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("phone", sa.String(32), nullable=True),
        sa.Column("job_title", sa.String(128), nullable=True),
        sa.Column(
            "expected_revenue", sa.Numeric(14, 2), nullable=False, server_default="0"
        ),
        sa.Column("probability", sa.Numeric(5, 2), nullable=False, server_default="10"),
        sa.Column("priority", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("expected_close_on", sa.Date(), nullable=True),
        sa.Column(
            "salesperson_id",
            _uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "team_id",
            _uuid(),
            sa.ForeignKey("crm_teams.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("won_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lost_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "lost_reason_id",
            _uuid(),
            sa.ForeignKey("sale_lost_reasons.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "lost_from_stage_id",
            _uuid(),
            sa.ForeignKey("crm_stages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("referred_by", sa.String(128), nullable=True),
        sa.Column("source", sa.String(64), nullable=True),
        sa.Column(
            "study_id",
            _uuid(),
            sa.ForeignKey("sr_study.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "probability >= 0 AND probability <= 100",
            name="ck_crm_opportunities_probability_range",
        ),
        sa.CheckConstraint(
            "priority >= 0 AND priority <= 3",
            name="ck_crm_opportunities_priority_range",
        ),
        sa.CheckConstraint(
            "expected_revenue >= 0", name="ck_crm_opportunities_revenue_nonneg"
        ),
    )
    op.create_index("ix_crm_opportunities_id", "crm_opportunities", ["id"])
    op.create_index(
        "ix_crm_opportunities_company_id", "crm_opportunities", ["company_id"]
    )
    op.create_index(
        "ix_crm_opportunities_company_state",
        "crm_opportunities",
        ["company_id", "state"],
    )
    op.create_index("ix_crm_opportunities_stage_id", "crm_opportunities", ["stage_id"])
    op.create_index(
        "ix_crm_opportunities_salesperson_id", "crm_opportunities", ["salesperson_id"]
    )
    op.create_index(
        "ix_crm_opportunities_partner_id", "crm_opportunities", ["partner_id"]
    )

    op.create_table(
        "crm_opportunity_tag_links",
        sa.Column(
            "opportunity_id",
            _uuid(),
            sa.ForeignKey("crm_opportunities.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tag_id",
            _uuid(),
            sa.ForeignKey("sale_tags.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )

    op.create_table(
        "crm_opportunity_quotations",
        sa.Column(
            "sale_order_id",
            _uuid(),
            sa.ForeignKey("sale_orders.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "opportunity_id",
            _uuid(),
            sa.ForeignKey("crm_opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_crm_opportunity_quotations_opportunity_id",
        "crm_opportunity_quotations",
        ["opportunity_id"],
    )


def downgrade() -> None:
    op.drop_table("crm_opportunity_quotations")
    op.drop_table("crm_opportunity_tag_links")
    op.drop_table("crm_opportunities")
    op.drop_table("crm_team_members")
    op.drop_table("crm_teams")
    op.drop_table("crm_stages")
    bind = op.get_bind()
    sa.Enum(name="crm_opportunity_state_enum").drop(bind, checkfirst=True)
    sa.Enum(name="crm_stage_kind_enum").drop(bind, checkfirst=True)
