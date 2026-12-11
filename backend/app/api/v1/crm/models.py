"""CRM — opportunities, stages and sales teams (Odoo ``crm`` rebuilt, layer C).

What this is a port of, and what it deliberately is not
-------------------------------------------------------
Odoo's ``crm.lead`` carries ~100 fields. The 543 hand-made opportunities in
the ATTSMAIN export use a few dozen: a name, a customer with a contact
snapshot, expected revenue, a stage, a stage-driven probability, a priority,
a salesperson, one team ("Sales" — every row), tags, an expected closing
date, a lost reason and free notes. Those are the columns here.

Not carried over, on purpose:

- **Leads as a separate type.** The export has 0 of 1,459 rows ever converted;
  every hand-made row is already an opportunity (decision 2).
- **The ``crm_leads`` hook** that created a lead whenever a quotation was
  sent (916 noise rows). Reversed: a quotation is created *from* the
  opportunity and the link lives in ``crm_opportunity_quotations`` here —
  ``sales`` never learns about ``crm`` (decision 5).
- **UTM campaign / medium / source tables, predictive scoring, recurring
  revenue, email aliases, merge wizards, commission plans** — unused in the
  export (decisions 7, 8, 24).
- **Lost reasons and tags of its own.** Both tables are owned by ``sales``
  (``sale_lost_reasons``, ``sale_tags``) so the quotation and the
  opportunity pick from one list; the import direction ``crm → sales`` is
  the allowed one.

Lost is a *state*, as in Odoo (an archived lead with a reason), but this
team also kept a "Lost" column on their board, so a stage may be of kind
``lost``: Mark Lost moves the card there when such a stage exists, and
restoring puts it back where it came from (``lost_from_stage_id``).
"""

import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import Base, BaseModel

from .scope import opportunity_visible_to


class CrmStageKind(str, enum.Enum):
    """What landing in a stage means for the opportunity's outcome."""

    open = "open"
    won = "won"
    lost = "lost"


class CrmOpportunityState(str, enum.Enum):
    open = "open"
    won = "won"
    lost = "lost"


#: Priority as Odoo's stars: 0 normal · 1 low · 2 high · 3 very high.
PRIORITY_MIN, PRIORITY_MAX = 0, 3


crm_team_members = Table(
    "crm_team_members",
    Base.metadata,
    Column(
        "team_id",
        UUID(as_uuid=True),
        ForeignKey("crm_teams.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "user_id",
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

crm_opportunity_tag_links = Table(
    "crm_opportunity_tag_links",
    Base.metadata,
    Column(
        "opportunity_id",
        UUID(as_uuid=True),
        ForeignKey("crm_opportunities.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        UUID(as_uuid=True),
        ForeignKey("sale_tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

#: "The opportunity link on quotations is a column owned by crm" — realised
#: as a link table keyed by the quotation, so a quotation belongs to at most
#: one opportunity and ``sale_orders`` itself is untouched. ``sales`` keeps
#: no back-reference; CRM reads quotations through this table.
crm_opportunity_quotations = Table(
    "crm_opportunity_quotations",
    Base.metadata,
    Column(
        "sale_order_id",
        UUID(as_uuid=True),
        ForeignKey("sale_orders.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "opportunity_id",
        UUID(as_uuid=True),
        ForeignKey("crm_opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
)


class CrmStage(BaseModel):
    """A column on the pipeline board (Odoo's ``crm.stage``).

    Seeded per company with the five live names (``seed.py``); managers
    rename, reorder, fold and add under CRM → Configuration → Stages. The
    ``probability`` is what an opportunity takes on when it *enters* the
    stage — the sales team's Odoo gave New 10, Qualified 30, Quotation Sent
    70, Won 100 — and stays hand-editable until the next move.
    """

    __tablename__ = "crm_stages"

    name = Column(String(64), nullable=False)
    sequence = Column(Integer, nullable=False, default=0, server_default=text("0"))
    kind = Column(
        Enum(CrmStageKind, name="crm_stage_kind_enum", native_enum=True),
        nullable=False,
        default=CrmStageKind.open,
        server_default=CrmStageKind.open.value,
    )
    probability = Column(
        Numeric(5, 2), nullable=False, default=10, server_default=text("10")
    )
    #: A folded column shows as a narrow strip with a count — for Won and
    #: Lost, which would otherwise fill the board with closed cards.
    fold = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    #: Shown on the column header as the checklist for moving a card in.
    requirements = Column(Text, nullable=True)
    #: The stage a card moves to when one of its quotations is sent (Odoo's
    #: ``crm_leads`` hook put quotation leads straight into "Quotation
    #: Sent"). At most one per company; the seed flags one.
    on_quotation_sent = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_crm_stage_name_per_company"),
        CheckConstraint(
            "probability >= 0 AND probability <= 100",
            name="ck_crm_stages_probability_range",
        ),
    )


class CrmTeam(BaseModel):
    """A sales team (Odoo's ``crm.team``). The export has exactly one, "Sales",
    which the seed creates; the Teams page shows each team's open pipeline.
    """

    __tablename__ = "crm_teams"

    name = Column(String(64), nullable=False)
    leader_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    leader = relationship("User", foreign_keys=[leader_id], lazy="joined")
    members = relationship("User", secondary=crm_team_members, lazy="selectin")

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_crm_team_name_per_company"),
    )


class CrmOpportunity(Chattered, BaseModel):
    __tablename__ = "crm_opportunities"
    __chatter_model__ = "crm_opportunities"
    #: Field tracking the chatter listener posts on its own; stage moves and
    #: outcomes are posted by the services in words (the listener would show
    #: a stage's uuid).
    __chatter_track__ = {
        "expected_revenue": "Expected revenue",
        "probability": "Probability",
        "expected_close_on": "Expected closing",
        "priority": "Priority",
    }

    name = Column(String(255), nullable=False)
    state = Column(
        Enum(CrmOpportunityState, name="crm_opportunity_state_enum", native_enum=True),
        nullable=False,
        default=CrmOpportunityState.open,
        server_default=CrmOpportunityState.open.value,
    )
    stage_id = Column(
        UUID(as_uuid=True),
        ForeignKey("crm_stages.id", ondelete="RESTRICT"),
        nullable=False,
    )
    #: When the card entered its current stage — the "days in stage" figure.
    stage_entered_at = Column(DateTime(timezone=True), nullable=True)

    # ── Customer ─────────────────────────────────────────────────────────
    #: Optional until the quotation: a prospect often starts as a name and an
    #: email. "Create quotation", "Mark won" and the hand-over need one.
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: The person on the customer's side — a snapshot, as Odoo kept it, so a
    #: prospect needs no contact record yet.
    contact_name = Column(String(128), nullable=True)
    email = Column(String(254), nullable=True)
    phone = Column(String(32), nullable=True)
    job_title = Column(String(128), nullable=True)

    # ── Value ────────────────────────────────────────────────────────────
    expected_revenue = Column(
        Numeric(14, 2), nullable=False, default=0, server_default=text("0")
    )
    probability = Column(
        Numeric(5, 2), nullable=False, default=10, server_default=text("10")
    )
    priority = Column(SmallInteger, nullable=False, default=0, server_default=text("0"))
    expected_close_on = Column(Date, nullable=True)

    # ── People ───────────────────────────────────────────────────────────
    salesperson_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    team_id = Column(
        UUID(as_uuid=True),
        ForeignKey("crm_teams.id", ondelete="SET NULL"),
        nullable=True,
    )

    # ── Outcome ──────────────────────────────────────────────────────────
    won_at = Column(DateTime(timezone=True), nullable=True)
    lost_at = Column(DateTime(timezone=True), nullable=True)
    lost_reason_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sale_lost_reasons.id", ondelete="RESTRICT"),
        nullable=True,
    )
    #: Where the card sat before it was marked lost, so Restore puts it back.
    lost_from_stage_id = Column(
        UUID(as_uuid=True),
        ForeignKey("crm_stages.id", ondelete="SET NULL"),
        nullable=True,
    )

    # ── Notes and origin ─────────────────────────────────────────────────
    description = Column(Text, nullable=True)
    referred_by = Column(String(128), nullable=True)
    #: Free text in place of Odoo's UTM source table (unused in the export).
    source = Column(String(64), nullable=True)

    #: Set by the hand-over to Study Radar. One way: ``sr_study`` carries no
    #: back-reference, so ``study_radar`` stays unaware of ``crm``.
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
    )

    stage = relationship("CrmStage", foreign_keys=[stage_id], lazy="joined")
    lost_from_stage = relationship(
        "CrmStage", foreign_keys=[lost_from_stage_id], lazy="joined"
    )
    partner = relationship("Partner", foreign_keys=[partner_id], lazy="joined")
    salesperson = relationship("User", foreign_keys=[salesperson_id], lazy="joined")
    team = relationship("CrmTeam", foreign_keys=[team_id], lazy="joined")
    lost_reason = relationship(
        "SaleLostReason", foreign_keys=[lost_reason_id], lazy="joined"
    )
    tags = relationship("SaleTag", secondary=crm_opportunity_tag_links, lazy="selectin")
    quotations = relationship(
        "SaleOrder",
        secondary=crm_opportunity_quotations,
        lazy="selectin",
        order_by="SaleOrder.created_at",
    )
    study = relationship("Study", foreign_keys=[study_id], lazy="joined")

    __table_args__ = (
        CheckConstraint(
            "probability >= 0 AND probability <= 100",
            name="ck_crm_opportunities_probability_range",
        ),
        CheckConstraint(
            f"priority >= {PRIORITY_MIN} AND priority <= {PRIORITY_MAX}",
            name="ck_crm_opportunities_priority_range",
        ),
        CheckConstraint(
            "expected_revenue >= 0", name="ck_crm_opportunities_revenue_nonneg"
        ),
        Index("ix_crm_opportunities_company_state", "company_id", "state"),
        Index("ix_crm_opportunities_stage_id", "stage_id"),
        Index("ix_crm_opportunities_salesperson_id", "salesperson_id"),
        Index("ix_crm_opportunities_partner_id", "partner_id"),
    )


class CrmTarget(BaseModel):
    """A salesperson's won-revenue target for one month.

    Odoo carried four unrelated target notions (user targets, team invoiced
    target, the dashboard's own, commission plans) and ATTSMAIN had none of
    them filled in. One survives (decision 6): an amount per salesperson per
    month, which the dashboard compares with what they won. A team's target
    is the sum of its members'. Nothing is seeded — a target nobody set is
    absent, not zero.
    """

    __tablename__ = "crm_targets"

    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    #: First day of the month the target is for.
    month = Column(Date, nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)

    user = relationship("User", foreign_keys=[user_id], lazy="joined")

    __table_args__ = (
        UniqueConstraint(
            "company_id", "user_id", "month", name="uq_crm_target_user_month"
        ),
        CheckConstraint("amount >= 0", name="ck_crm_targets_amount_nonneg"),
    )


# The thread follows the record's own visibility: a Sales User who cannot see
# a colleague's opportunity cannot read its history either.
register_chatter_model(
    CrmOpportunity,
    app_name="crm",
    title_field="name",
    label="Opportunity",
    visible_to=opportunity_visible_to,
)
