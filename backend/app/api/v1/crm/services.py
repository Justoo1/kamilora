"""CRM business rules.

The opportunity's life is: created in the first open stage → moved stage by
stage (each move resets the probability to the stage's) → either **won**
(moved into a stage of kind ``won``, or a linked quotation confirmed) or
**lost** (a reason, a note on the thread, and the card parks in the stage of
kind ``lost`` if one exists). A manager can restore either back to where it
was.

``crm`` reaches *into* ``sales`` and ``study_radar`` — it raises quotations
through ``create_sale_order`` and enquiry studies through ``create_study`` —
and both stay unaware of it. Because of that one-way street the two Odoo
hooks ("quotation sent → stage Quotation Sent", "quotation confirmed → won")
cannot be fired by ``sales``; CRM instead *pulls* the quotations' states
whenever it reads an opportunity (``sync_from_quotations``). The board and
the page therefore always show the quotation's truth, a few milliseconds
late rather than a cron's five minutes.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.v1.chatter.models import MessageType
from api.v1.chatter.schemas import MessageCreate
from api.v1.chatter.services import post_message
from api.v1.partners.models import Partner
from api.v1.sales.models import SaleLostReason, SaleOrder, SaleOrderState, SaleTag
from api.v1.sales.schemas import SaleOrderCreate, SaleOrderResponse
from api.v1.sales.services import create_sale_order
from api.v1.users.models import User
from core.db import safe_commit

from .models import (
    CrmOpportunity,
    CrmOpportunityState,
    CrmStage,
    CrmStageKind,
    CrmTarget,
    CrmTeam,
    crm_opportunity_quotations,
)
from .schemas import (
    CrmBulkResult,
    CrmDuplicate,
    CrmHandOver,
    CrmOpportunityBulkAssign,
    CrmOpportunityBulkMarkLost,
    CrmOpportunityCreate,
    CrmOpportunityMarkLost,
    CrmOpportunityResponse,
    CrmOpportunityUpdate,
    CrmPartnerSummary,
    CrmPipelineColumn,
    CrmPipelineResponse,
    CrmQuotationCreate,
    CrmQuotationSummary,
    CrmStageCreate,
    CrmStageResponse,
    CrmStageSummary,
    CrmStageUpdate,
    CrmStudySummary,
    CrmTagSummary,
    CrmTargetCreate,
    CrmTargetResponse,
    CrmTargetUpdate,
    CrmTeamCreate,
    CrmTeamResponse,
    CrmTeamSummary,
    CrmTeamUpdate,
    CrmUserSummary,
)
from .scope import holds_permission, scope_to_user

STATE_LABELS: dict[CrmOpportunityState, str] = {
    CrmOpportunityState.open: "Open",
    CrmOpportunityState.won: "Won",
    CrmOpportunityState.lost: "Lost",
}

#: Opportunity columns a closed (won / lost) opportunity may still change.
#: Everything else waits for Restore — the figures of a closed deal are what
#: the reports count.
_EDITABLE_WHEN_CLOSED = {"description", "tag_ids", "priority", "referred_by", "source"}


def _now() -> datetime:
    return datetime.now(UTC)


def _not_found(label: str = "Opportunity"):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _unprocessable(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


# ── Lookups ───────────────────────────────────────────────────────────────────


def _opportunity_or_404(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    *,
    user_id: UUID | None,
    read_all: bool,
) -> CrmOpportunity:
    """Scoped by what the caller may see: a colleague's opportunity is a 404,
    not a 403, so the id itself leaks nothing."""
    q = db.query(CrmOpportunity).filter(
        CrmOpportunity.company_id == company_id, CrmOpportunity.id == opportunity_id
    )
    opp = scope_to_user(q, user_id, read_all).first()
    if opp is None:
        _not_found()
    return opp


def _stage_or_422(db: Session, company_id: UUID, stage_id: UUID) -> CrmStage:
    stage = (
        db.query(CrmStage)
        .filter(CrmStage.company_id == company_id, CrmStage.id == stage_id)
        .first()
    )
    if stage is None:
        _unprocessable("Stage not found")
    if not stage.is_active:
        _unprocessable(f"Stage '{stage.name}' has been retired — pick another.")
    return stage


def _active_stages(db: Session, company_id: UUID) -> list[CrmStage]:
    return (
        db.query(CrmStage)
        .filter(CrmStage.company_id == company_id, CrmStage.is_active.is_(True))
        .order_by(CrmStage.sequence, CrmStage.name)
        .all()
    )


def _first_stage_of_kind(
    db: Session, company_id: UUID, kind: CrmStageKind
) -> CrmStage | None:
    return next((s for s in _active_stages(db, company_id) if s.kind == kind), None)


def _default_stage(db: Session, company_id: UUID) -> CrmStage:
    stage = _first_stage_of_kind(db, company_id, CrmStageKind.open)
    if stage is None:
        _unprocessable(
            "No open pipeline stage is configured. A CRM Manager adds one under "
            "CRM → Configuration → Stages."
        )
    return stage


def _partner_or_422(db: Session, company_id: UUID, partner_id: UUID) -> Partner:
    partner = (
        db.query(Partner)
        .filter(Partner.company_id == company_id, Partner.id == partner_id)
        .first()
    )
    if partner is None:
        _unprocessable("Customer not found")
    return partner


def _user_or_422(db: Session, company_id: UUID, user_id: UUID, *, label: str) -> User:
    user = (
        db.query(User).filter(User.company_id == company_id, User.id == user_id).first()
    )
    if user is None:
        _unprocessable(f"{label} not found")
    return user


def _team_or_422(db: Session, company_id: UUID, team_id: UUID) -> CrmTeam:
    team = (
        db.query(CrmTeam)
        .filter(CrmTeam.company_id == company_id, CrmTeam.id == team_id)
        .first()
    )
    if team is None:
        _unprocessable("Sales team not found")
    return team


def _tags_or_422(db: Session, company_id: UUID, tag_ids: list[UUID]) -> list[SaleTag]:
    if not tag_ids:
        return []
    wanted = list(dict.fromkeys(tag_ids))
    tags = (
        db.query(SaleTag)
        .filter(SaleTag.company_id == company_id, SaleTag.id.in_(wanted))
        .all()
    )
    if len(tags) != len(wanted):
        _unprocessable("One or more tags were not found")
    return tags


def _lost_reason_or_422(
    db: Session, company_id: UUID, reason_id: UUID
) -> SaleLostReason:
    reason = (
        db.query(SaleLostReason)
        .filter(SaleLostReason.company_id == company_id, SaleLostReason.id == reason_id)
        .first()
    )
    if reason is None:
        _unprocessable("Lost reason not found")
    if not reason.is_active:
        _unprocessable(f"Lost reason '{reason.name}' has been retired — pick another.")
    return reason


# ── Thread notes ──────────────────────────────────────────────────────────────


def _post_note(
    db: Session, opp: CrmOpportunity, actor_id: UUID | None, body: str
) -> None:
    """An internal note on the opportunity's thread. ``post_message`` commits,
    so this doubles as the save of whatever change preceded it."""
    post_message(
        db,
        res_model=CrmOpportunity.__chatter_model__,
        res_id=opp.id,
        company_id=opp.company_id,
        author_id=actor_id,
        data=MessageCreate(body=body, is_internal=True, message_type=MessageType.note),
        auto_follow=False,
    )


# ── Responses ─────────────────────────────────────────────────────────────────


def _user_display_name(user) -> str | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    full_name = getattr(profile, "full_name", None) if profile else None
    return full_name or user.email


def _user_summary(user) -> CrmUserSummary | None:
    if user is None:
        return None
    return CrmUserSummary(
        id=user.id, full_name=_user_display_name(user), email=user.email
    )


def _stage_summary(stage: CrmStage | None) -> CrmStageSummary | None:
    if stage is None:
        return None
    return CrmStageSummary(
        id=stage.id,
        name=stage.name,
        kind=stage.kind,
        sequence=stage.sequence,
        fold=stage.fold,
    )


def _quotation_summary(order: SaleOrder) -> CrmQuotationSummary:
    return CrmQuotationSummary(
        id=order.id,
        name=order.name,
        state=order.state.value if hasattr(order.state, "value") else str(order.state),
        amount_total=order.amount_total,
        currency=order.currency,
        date_order=order.date_order,
        probability=order.probability,
    )


def _study_summary(study) -> CrmStudySummary | None:
    if study is None:
        return None
    state = study.state.value if hasattr(study.state, "value") else str(study.state)
    return CrmStudySummary(
        id=study.id, title=study.title, study_number=study.study_number, state=state
    )


def _weighted(opp: CrmOpportunity) -> Decimal:
    return (
        (Decimal(opp.expected_revenue or 0) * Decimal(opp.probability or 0)) / 100
    ).quantize(Decimal("0.01"))


def _days_in_stage(opp: CrmOpportunity) -> int:
    entered = opp.stage_entered_at or opp.created_at
    if entered is None:
        return 0
    if entered.tzinfo is None:
        entered = entered.replace(tzinfo=UTC)
    return max(0, (_now() - entered).days)


def build_opportunity_response(opp: CrmOpportunity) -> CrmOpportunityResponse:
    return CrmOpportunityResponse(
        id=opp.id,
        name=opp.name,
        state=opp.state,
        stage=_stage_summary(opp.stage),
        stage_entered_at=opp.stage_entered_at,
        days_in_stage=_days_in_stage(opp),
        partner=(
            CrmPartnerSummary(id=opp.partner.id, name=opp.partner.name)
            if opp.partner
            else None
        ),
        contact_name=opp.contact_name,
        email=opp.email,
        phone=opp.phone,
        job_title=opp.job_title,
        expected_revenue=opp.expected_revenue,
        probability=opp.probability,
        weighted_revenue=_weighted(opp),
        priority=opp.priority,
        salesperson=_user_summary(opp.salesperson),
        team=CrmTeamSummary(id=opp.team.id, name=opp.team.name) if opp.team else None,
        expected_close_on=opp.expected_close_on,
        won_at=opp.won_at,
        lost_at=opp.lost_at,
        lost_reason_id=opp.lost_reason_id,
        lost_reason_name=opp.lost_reason.name if opp.lost_reason else None,
        lost_from_stage=_stage_summary(opp.lost_from_stage),
        description=opp.description,
        referred_by=opp.referred_by,
        source=opp.source,
        tags=[CrmTagSummary(id=t.id, name=t.name, color=t.color) for t in opp.tags],
        quotations=[_quotation_summary(q) for q in opp.quotations],
        study=_study_summary(opp.study),
        created_at=opp.created_at,
        updated_at=opp.updated_at,
    )


# ── State transitions (the only places state / stage / probability change) ──


def _enter_stage(opp: CrmOpportunity, stage: CrmStage) -> None:
    opp.stage_id = stage.id
    opp.stage = stage
    opp.stage_entered_at = _now()
    opp.probability = Decimal(stage.probability)


def _set_won(opp: CrmOpportunity) -> None:
    opp.state = CrmOpportunityState.won
    opp.won_at = _now()
    opp.probability = Decimal(100)
    opp.lost_at = None
    opp.lost_reason_id = None
    opp.lost_reason = None
    opp.lost_from_stage_id = None
    opp.lost_from_stage = None


def _set_lost(opp: CrmOpportunity, reason: SaleLostReason) -> None:
    if opp.stage is not None and opp.stage.kind != CrmStageKind.lost:
        opp.lost_from_stage_id = opp.stage_id
        opp.lost_from_stage = opp.stage
    opp.state = CrmOpportunityState.lost
    opp.lost_at = _now()
    opp.lost_reason_id = reason.id
    opp.lost_reason = reason
    opp.probability = Decimal(0)
    opp.won_at = None


def _guard_open(opp: CrmOpportunity, action: str) -> None:
    if opp.state != CrmOpportunityState.open:
        _unprocessable(
            f"'{opp.name}' is {STATE_LABELS[opp.state].lower()} — restore it before "
            f"you {action}."
        )


def _guard_partner(opp: CrmOpportunity, action: str) -> None:
    if opp.partner_id is None:
        _unprocessable(f"Set the customer on '{opp.name}' before you {action}.")


def _move_to_stage(
    db: Session, opp: CrmOpportunity, stage: CrmStage, actor_id: UUID | None
) -> None:
    """A drag on the board, or ``stage_id`` in a PATCH. Landing in a ``won``
    stage is Mark Won; a ``lost`` stage needs a reason, so it is refused here
    and the client opens the Mark Lost dialog instead."""
    if stage.id == opp.stage_id:
        return
    if stage.kind == CrmStageKind.lost:
        _unprocessable(
            f"Moving to '{stage.name}' marks the opportunity lost — use Mark Lost "
            "so a reason is recorded."
        )
    _guard_open(opp, "move it")
    before = opp.stage.name if opp.stage else "—"
    if stage.kind == CrmStageKind.won:
        _guard_partner(opp, "mark it won")
        _enter_stage(opp, stage)
        _set_won(opp)
        _post_note(db, opp, actor_id, f"Marked won in stage {stage.name}.")
        return
    _enter_stage(opp, stage)
    _post_note(db, opp, actor_id, f"Stage: {before} → {stage.name}.")


# ── Quotation sync (the two Odoo hooks, pulled rather than pushed) ────────────


def sync_from_quotations(
    db: Session, opps: list[CrmOpportunity], *, company_id: UUID
) -> bool:
    """Apply what the linked quotations say to still-open opportunities:
    a confirmed quotation wins the deal; a sent one moves the card to the
    stage flagged ``on_quotation_sent`` if it is still earlier in the
    pipeline. Returns whether anything changed (and was committed).
    """
    candidates = [
        o for o in opps if o.state == CrmOpportunityState.open and o.quotations
    ]
    if not candidates:
        return False
    stages = _active_stages(db, company_id)
    won_stage = next((s for s in stages if s.kind == CrmStageKind.won), None)
    sent_stage = next((s for s in stages if s.on_quotation_sent), None)
    changed = False
    for opp in candidates:
        confirmed = next(
            (q for q in opp.quotations if q.state == SaleOrderState.sale), None
        )
        if confirmed is not None:
            if won_stage is not None:
                _enter_stage(opp, won_stage)
            _set_won(opp)
            _post_note(
                db,
                opp,
                None,
                f"Won — quotation {confirmed.name or ''} was confirmed.".replace(
                    "  ", " "
                ),
            )
            changed = True
            continue
        sent = next((q for q in opp.quotations if q.state == SaleOrderState.sent), None)
        if (
            sent is not None
            and sent_stage is not None
            and opp.stage is not None
            and opp.stage.kind == CrmStageKind.open
            and opp.stage.sequence < sent_stage.sequence
        ):
            before = opp.stage.name
            _enter_stage(opp, sent_stage)
            _post_note(
                db,
                opp,
                None,
                f"Stage: {before} → {sent_stage.name} — quotation "
                f"{sent.name or ''} was sent.".replace("  ", " "),
            )
            changed = True
    return changed


# ── Opportunities: read ───────────────────────────────────────────────────────


def _base_query(db: Session, company_id: UUID, *, user_id: UUID | None, read_all: bool):
    q = db.query(CrmOpportunity).filter(CrmOpportunity.company_id == company_id)
    return scope_to_user(q, user_id, read_all)


def _apply_filters(
    q,
    *,
    state: list[CrmOpportunityState] | None,
    stage_id: UUID | None,
    salesperson_id: UUID | None,
    unassigned: bool,
    team_id: UUID | None,
    partner_id: UUID | None,
    search: str | None,
    tag_id: UUID | None,
    priority_min: int | None,
):
    if state:
        q = q.filter(CrmOpportunity.state.in_(state))
    if stage_id:
        q = q.filter(CrmOpportunity.stage_id == stage_id)
    if salesperson_id:
        q = q.filter(CrmOpportunity.salesperson_id == salesperson_id)
    if unassigned:
        q = q.filter(CrmOpportunity.salesperson_id.is_(None))
    if team_id:
        q = q.filter(CrmOpportunity.team_id == team_id)
    if partner_id:
        q = q.filter(CrmOpportunity.partner_id == partner_id)
    if tag_id:
        q = q.filter(CrmOpportunity.tags.any(SaleTag.id == tag_id))
    if priority_min is not None:
        q = q.filter(CrmOpportunity.priority >= priority_min)
    if search:
        term = f"%{search.strip()}%"
        q = q.outerjoin(Partner, Partner.id == CrmOpportunity.partner_id).filter(
            or_(
                CrmOpportunity.name.ilike(term),
                CrmOpportunity.contact_name.ilike(term),
                CrmOpportunity.email.ilike(term),
                Partner.name.ilike(term),
            )
        )
    return q


_SORTS = {
    "newest": (CrmOpportunity.created_at.desc(),),
    "oldest": (CrmOpportunity.created_at.asc(),),
    "revenue": (
        CrmOpportunity.expected_revenue.desc(),
        CrmOpportunity.created_at.desc(),
    ),
    "closing": (
        CrmOpportunity.expected_close_on.asc().nulls_last(),
        CrmOpportunity.created_at.desc(),
    ),
    "priority": (CrmOpportunity.priority.desc(), CrmOpportunity.created_at.desc()),
    "name": (CrmOpportunity.name.asc(),),
}


def list_opportunities(
    db: Session,
    company_id: UUID,
    *,
    user_id: UUID | None,
    read_all: bool,
    state: list[CrmOpportunityState] | None = None,
    stage_id: UUID | None = None,
    salesperson_id: UUID | None = None,
    unassigned: bool = False,
    team_id: UUID | None = None,
    partner_id: UUID | None = None,
    search: str | None = None,
    tag_id: UUID | None = None,
    priority_min: int | None = None,
    sort: str = "newest",
) -> list[CrmOpportunityResponse]:
    q = _base_query(db, company_id, user_id=user_id, read_all=read_all)
    q = _apply_filters(
        q,
        state=state,
        stage_id=stage_id,
        salesperson_id=salesperson_id,
        unassigned=unassigned,
        team_id=team_id,
        partner_id=partner_id,
        search=search,
        tag_id=tag_id,
        priority_min=priority_min,
    )
    rows = q.order_by(*_SORTS.get(sort, _SORTS["newest"])).all()
    if sync_from_quotations(db, rows, company_id=company_id):
        for r in rows:
            db.refresh(r)
    return [build_opportunity_response(o) for o in rows]


def get_opportunity(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    *,
    user_id: UUID | None,
    read_all: bool,
) -> CrmOpportunityResponse:
    opp = _opportunity_or_404(
        db, company_id, opportunity_id, user_id=user_id, read_all=read_all
    )
    if sync_from_quotations(db, [opp], company_id=company_id):
        db.refresh(opp)
    return build_opportunity_response(opp)


def _stage_response(stage: CrmStage, counts: dict[UUID, int]) -> CrmStageResponse:
    return CrmStageResponse(
        id=stage.id,
        name=stage.name,
        sequence=stage.sequence,
        kind=stage.kind,
        probability=stage.probability,
        fold=stage.fold,
        requirements=stage.requirements,
        on_quotation_sent=stage.on_quotation_sent,
        is_active=stage.is_active,
        opportunity_count=counts.get(stage.id, 0),
    )


def pipeline(
    db: Session,
    company_id: UUID,
    *,
    user_id: UUID | None,
    read_all: bool,
    salesperson_id: UUID | None = None,
    unassigned: bool = False,
    team_id: UUID | None = None,
    search: str | None = None,
    tag_id: UUID | None = None,
    priority_min: int | None = None,
) -> CrmPipelineResponse:
    """The board: every active stage as a column. Open cards sit where they
    are; won and lost cards show only in a column of their own kind (the
    folded Won / Lost strips), so a deal lost before a Lost stage existed is
    found through the list's Lost filter, not on the board."""
    stages = _active_stages(db, company_id)
    q = _base_query(db, company_id, user_id=user_id, read_all=read_all)
    q = _apply_filters(
        q,
        state=None,
        stage_id=None,
        salesperson_id=salesperson_id,
        unassigned=unassigned,
        team_id=team_id,
        partner_id=None,
        search=search,
        tag_id=tag_id,
        priority_min=priority_min,
    )
    rows = q.order_by(
        CrmOpportunity.priority.desc(), CrmOpportunity.created_at.desc()
    ).all()
    if sync_from_quotations(db, rows, company_id=company_id):
        for r in rows:
            db.refresh(r)

    by_stage: dict[UUID, list[CrmOpportunity]] = {s.id: [] for s in stages}
    for opp in rows:
        stage = opp.stage
        if stage is None or stage.id not in by_stage:
            continue
        # The state and the stage kind share their values: an open card shows
        # in an open column, a won card only in a won column, and so on.
        if opp.state.value == stage.kind.value:
            by_stage[stage.id].append(opp)

    columns: list[CrmPipelineColumn] = []
    open_count = 0
    open_expected = Decimal(0)
    for stage in stages:
        opps = by_stage[stage.id]
        expected = sum((Decimal(o.expected_revenue or 0) for o in opps), Decimal(0))
        if stage.kind == CrmStageKind.open:
            open_count += len(opps)
            open_expected += expected
        columns.append(
            CrmPipelineColumn(
                stage=_stage_response(stage, {stage.id: len(opps)}),
                opportunities=[build_opportunity_response(o) for o in opps],
                count=len(opps),
                expected_revenue=expected,
            )
        )
    return CrmPipelineResponse(
        columns=columns,
        open_count=open_count,
        open_expected_revenue=open_expected,
        read_all=read_all,
    )


def find_duplicates(
    db: Session,
    company_id: UUID,
    *,
    user_id: UUID | None,
    read_all: bool,
    name: str | None,
    partner_id: UUID | None,
    email: str | None,
    exclude_id: UUID | None = None,
) -> list[CrmDuplicate]:
    """Decision 24: warn, never block. An *open* opportunity with the same
    customer and name, or the same contact email, is reported so the form can
    say so before the duplicate is saved."""
    clauses = []
    if partner_id and name and name.strip():
        clauses.append(
            (CrmOpportunity.partner_id == partner_id)
            & (func.lower(CrmOpportunity.name) == name.strip().lower())
        )
    if email and email.strip():
        clauses.append(func.lower(CrmOpportunity.email) == email.strip().lower())
    if not clauses:
        return []
    q = _base_query(db, company_id, user_id=user_id, read_all=read_all).filter(
        CrmOpportunity.state == CrmOpportunityState.open, or_(*clauses)
    )
    if exclude_id:
        q = q.filter(CrmOpportunity.id != exclude_id)
    out: list[CrmDuplicate] = []
    for opp in q.order_by(CrmOpportunity.created_at.desc()).limit(10).all():
        same_partner = (
            partner_id is not None
            and opp.partner_id == partner_id
            and name is not None
            and opp.name.lower() == name.strip().lower()
        )
        out.append(
            CrmDuplicate(
                id=opp.id,
                name=opp.name,
                partner_name=opp.partner.name if opp.partner else None,
                stage_name=opp.stage.name if opp.stage else "",
                salesperson_name=_user_display_name(opp.salesperson),
                match="partner_and_name" if same_partner else "email",
            )
        )
    return out


# ── Opportunities: write ──────────────────────────────────────────────────────


def create_opportunity(
    db: Session,
    company_id: UUID,
    data: CrmOpportunityCreate,
    *,
    actor_id: UUID | None,
) -> CrmOpportunityResponse:
    stage = (
        _stage_or_422(db, company_id, data.stage_id)
        if data.stage_id
        else _default_stage(db, company_id)
    )
    if stage.kind != CrmStageKind.open:
        _unprocessable(
            f"'{stage.name}' closes an opportunity — a new one starts in an open stage."
        )
    if data.partner_id:
        _partner_or_422(db, company_id, data.partner_id)
    if data.salesperson_id:
        _user_or_422(db, company_id, data.salesperson_id, label="Salesperson")
    if data.team_id:
        _team_or_422(db, company_id, data.team_id)
    tags = _tags_or_422(db, company_id, data.tag_ids)

    opp = CrmOpportunity(
        company_id=company_id,
        name=data.name,
        state=CrmOpportunityState.open,
        partner_id=data.partner_id,
        contact_name=data.contact_name,
        email=data.email,
        phone=data.phone,
        job_title=data.job_title,
        expected_revenue=data.expected_revenue,
        priority=data.priority,
        salesperson_id=data.salesperson_id or actor_id,
        # No team unless one is picked (QA round 1, Q3 — decision 29 amended):
        # Odoo's "the creator's team" default put deals on a team nobody chose.
        team_id=data.team_id,
        expected_close_on=data.expected_close_on,
        description=data.description,
        referred_by=data.referred_by,
        source=data.source,
    )
    _enter_stage(opp, stage)
    if data.probability is not None:
        opp.probability = data.probability
    opp.tags = tags
    db.add(opp)
    db.flush()
    # Creation is not field tracking, so the thread's first line is ours. The
    # date is spelled out in the body itself — the message's own timestamp is
    # only ever shown relative ("3 days ago") in the UI, and a printed or
    # exported audit trail would otherwise lose it entirely.
    _post_note(
        db,
        opp,
        actor_id,
        f"Opportunity created in stage {stage.name}.\nDate: {date.today().isoformat()}",
    )
    db.refresh(opp)
    return build_opportunity_response(opp)


def update_opportunity(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    data: CrmOpportunityUpdate,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> CrmOpportunityResponse:
    opp = _opportunity_or_404(
        db, company_id, opportunity_id, user_id=actor_id, read_all=read_all
    )
    fields = data.model_dump(exclude_unset=True)
    if opp.state != CrmOpportunityState.open:
        blocked = sorted(set(fields) - _EDITABLE_WHEN_CLOSED)
        if blocked:
            _unprocessable(
                f"'{opp.name}' is {STATE_LABELS[opp.state].lower()} — restore it to "
                f"change {', '.join(blocked)}."
            )

    stage_id = fields.pop("stage_id", None)
    tag_ids = fields.pop("tag_ids", None)
    if "partner_id" in fields and fields["partner_id"] is not None:
        _partner_or_422(db, company_id, fields["partner_id"])
    if "salesperson_id" in fields and fields["salesperson_id"] is not None:
        _user_or_422(db, company_id, fields["salesperson_id"], label="Salesperson")
    if "team_id" in fields and fields["team_id"] is not None:
        _team_or_422(db, company_id, fields["team_id"])

    # The stage move first: it resets the probability, and an explicit
    # probability in the same request is the user's last word.
    if stage_id is not None and stage_id != opp.stage_id:
        _move_to_stage(db, opp, _stage_or_422(db, company_id, stage_id), actor_id)

    for key, value in fields.items():
        setattr(opp, key, value)
    if tag_ids is not None:
        opp.tags = _tags_or_422(db, company_id, tag_ids)
    safe_commit(db)
    db.refresh(opp)
    return build_opportunity_response(opp)


def move_opportunity(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    stage_id: UUID,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> CrmOpportunityResponse:
    opp = _opportunity_or_404(
        db, company_id, opportunity_id, user_id=actor_id, read_all=read_all
    )
    stage = _stage_or_422(db, company_id, stage_id)
    _move_to_stage(db, opp, stage, actor_id)
    safe_commit(db)
    db.refresh(opp)
    return build_opportunity_response(opp)


def delete_opportunity(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> None:
    opp = _opportunity_or_404(
        db, company_id, opportunity_id, user_id=actor_id, read_all=read_all
    )
    db.delete(opp)
    safe_commit(db)


def bulk_delete_opportunities(
    db: Session,
    company_id: UUID,
    ids: list[UUID],
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> CrmBulkResult:
    rows = (
        _base_query(db, company_id, user_id=actor_id, read_all=read_all)
        .filter(CrmOpportunity.id.in_(ids))
        .all()
    )
    for opp in rows:
        db.delete(opp)
    safe_commit(db)
    return CrmBulkResult(affected=len(rows))


def mark_won(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> CrmOpportunityResponse:
    opp = _opportunity_or_404(
        db, company_id, opportunity_id, user_id=actor_id, read_all=read_all
    )
    _guard_open(opp, "mark it won")
    _guard_partner(opp, "mark it won")
    won_stage = _first_stage_of_kind(db, company_id, CrmStageKind.won)
    if won_stage is not None:
        _enter_stage(opp, won_stage)
    _set_won(opp)
    _post_note(db, opp, actor_id, "Marked won.")
    db.refresh(opp)
    return build_opportunity_response(opp)


def _lost_note(reason: SaleLostReason, note: str | None) -> str:
    body = f"Marked lost — {reason.name}."
    if note and note.strip():
        body += f"\n\n{note.strip()}"
    return body


def mark_lost(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    data: CrmOpportunityMarkLost,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> CrmOpportunityResponse:
    opp = _opportunity_or_404(
        db, company_id, opportunity_id, user_id=actor_id, read_all=read_all
    )
    _guard_open(opp, "mark it lost")
    reason = _lost_reason_or_422(db, company_id, data.lost_reason_id)
    lost_stage = _first_stage_of_kind(db, company_id, CrmStageKind.lost)
    _set_lost(opp, reason)
    if lost_stage is not None:
        opp.stage_id = lost_stage.id
        opp.stage = lost_stage
        opp.stage_entered_at = _now()
    _post_note(db, opp, actor_id, _lost_note(reason, data.note))
    db.refresh(opp)
    return build_opportunity_response(opp)


def bulk_mark_lost(
    db: Session,
    company_id: UUID,
    data: CrmOpportunityBulkMarkLost,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> CrmBulkResult:
    """All or nothing: one closed opportunity in the selection refuses the
    whole batch, naming it, rather than half-applying a bulk action."""
    reason = _lost_reason_or_422(db, company_id, data.lost_reason_id)
    rows = (
        _base_query(db, company_id, user_id=actor_id, read_all=read_all)
        .filter(CrmOpportunity.id.in_(data.ids))
        .all()
    )
    if len(rows) != len(set(data.ids)):
        _not_found("One or more opportunities")
    closed = [o for o in rows if o.state != CrmOpportunityState.open]
    if closed:
        _unprocessable(
            "Only open opportunities can be marked lost; already closed: "
            + ", ".join(o.name for o in closed[:5])
        )
    lost_stage = _first_stage_of_kind(db, company_id, CrmStageKind.lost)
    for opp in rows:
        _set_lost(opp, reason)
        if lost_stage is not None:
            opp.stage_id = lost_stage.id
            opp.stage = lost_stage
            opp.stage_entered_at = _now()
    db.flush()
    for opp in rows:
        _post_note(db, opp, actor_id, _lost_note(reason, data.note))
    return CrmBulkResult(affected=len(rows))


def restore_opportunity(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> CrmOpportunityResponse:
    """Back to open, in the stage it left (or the first open stage when that
    one is gone). Reopening a *won* deal is allowed too — a confirmed
    quotation that later falls through is reversed in Sales, and the
    opportunity follows by hand."""
    opp = _opportunity_or_404(
        db, company_id, opportunity_id, user_id=actor_id, read_all=read_all
    )
    if opp.state == CrmOpportunityState.open:
        _unprocessable(f"'{opp.name}' is already open.")
    was = STATE_LABELS[opp.state]
    back_to = opp.lost_from_stage
    if back_to is None or not back_to.is_active or back_to.kind != CrmStageKind.open:
        back_to = _default_stage(db, company_id)
    opp.state = CrmOpportunityState.open
    opp.won_at = None
    opp.lost_at = None
    opp.lost_reason_id = None
    opp.lost_reason = None
    opp.lost_from_stage_id = None
    opp.lost_from_stage = None
    _enter_stage(opp, back_to)
    _post_note(db, opp, actor_id, f"Restored from {was} to stage {back_to.name}.")
    db.refresh(opp)
    return build_opportunity_response(opp)


def bulk_assign(
    db: Session,
    company_id: UUID,
    data: CrmOpportunityBulkAssign,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> CrmBulkResult:
    if data.salesperson_id is not None:
        _user_or_422(db, company_id, data.salesperson_id, label="Salesperson")
    rows = (
        _base_query(db, company_id, user_id=actor_id, read_all=read_all)
        .filter(CrmOpportunity.id.in_(data.ids))
        .all()
    )
    if len(rows) != len(set(data.ids)):
        _not_found("One or more opportunities")
    for opp in rows:
        opp.salesperson_id = data.salesperson_id
    safe_commit(db)
    return CrmBulkResult(affected=len(rows))


# ── Quotations and hand-over ──────────────────────────────────────────────────


def create_quotation(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    data: CrmQuotationCreate,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> SaleOrderResponse:
    """Replaces Odoo's ``crm_leads`` hook the right way round: the quotation
    is raised *from* the opportunity, owned by its salesperson, for its
    customer, and linked here. The caller must hold ``sales: create`` —
    the Odoo addon widened every user's rights on ``sale.order`` to make
    its hook work; this does not."""
    opp = _opportunity_or_404(
        db, company_id, opportunity_id, user_id=actor_id, read_all=read_all
    )
    _guard_open(opp, "raise a quotation")
    _guard_partner(opp, "raise a quotation")
    if not holds_permission(db, actor_id, "create", app="sales"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Raising a quotation needs Sales create access — ask a Sales "
            "Manager, or have them raise it from the opportunity.",
        )
    order = create_sale_order(
        db,
        company_id,
        SaleOrderCreate(
            partner_id=opp.partner_id,
            date_order=data.date_order or date.today(),
            validity_date=data.validity_date,
            note=data.note,
            salesperson_id=opp.salesperson_id or actor_id,
        ),
        created_by=actor_id,
    )
    db.execute(
        crm_opportunity_quotations.insert().values(
            sale_order_id=order.id, opportunity_id=opp.id
        )
    )
    db.flush()
    db.expire(opp, ["quotations"])
    _post_note(
        db,
        opp,
        actor_id,
        f"Quotation {order.name} created.\nDate: {date.today().isoformat()}",
    )
    return order


def link_quotation(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    sale_order_id: UUID,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> CrmOpportunityResponse:
    """Attach a quotation raised elsewhere (Sales, pt_costing, the import)."""
    opp = _opportunity_or_404(
        db, company_id, opportunity_id, user_id=actor_id, read_all=read_all
    )
    order = (
        db.query(SaleOrder)
        .filter(SaleOrder.company_id == company_id, SaleOrder.id == sale_order_id)
        .first()
    )
    if order is None:
        _not_found("Quotation")
    taken = db.execute(
        crm_opportunity_quotations.select().where(
            crm_opportunity_quotations.c.sale_order_id == order.id
        )
    ).first()
    if taken is not None:
        if taken.opportunity_id == opp.id:
            return build_opportunity_response(opp)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Quotation {order.name} is already linked to another opportunity.",
        )
    db.execute(
        crm_opportunity_quotations.insert().values(
            sale_order_id=order.id, opportunity_id=opp.id
        )
    )
    db.flush()
    db.expire(opp, ["quotations"])
    _post_note(db, opp, actor_id, f"Quotation {order.name} linked.")
    db.refresh(opp)
    if sync_from_quotations(db, [opp], company_id=company_id):
        db.refresh(opp)
    return build_opportunity_response(opp)


def unlink_quotation(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    sale_order_id: UUID,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> CrmOpportunityResponse:
    opp = _opportunity_or_404(
        db, company_id, opportunity_id, user_id=actor_id, read_all=read_all
    )
    order = next((q for q in opp.quotations if q.id == sale_order_id), None)
    if order is None:
        _not_found("Linked quotation")
    db.execute(
        crm_opportunity_quotations.delete().where(
            crm_opportunity_quotations.c.sale_order_id == sale_order_id
        )
    )
    db.flush()
    db.expire(opp, ["quotations"])
    _post_note(db, opp, actor_id, f"Quotation {order.name} unlinked.")
    db.refresh(opp)
    return build_opportunity_response(opp)


def hand_over(
    db: Session,
    company_id: UUID,
    opportunity_id: UUID,
    data: CrmHandOver,
    *,
    actor_id: UUID | None,
    read_all: bool,
) -> CrmOpportunityResponse:
    """Decision 1(a): the opportunity sits upstream of Study Radar; "Create
    enquiry study" makes the study (state ``new``, no sale order yet — Study
    Radar attaches the confirmed quotation itself on its first transition)
    and remembers it here. Needs ``study_radar: create``, as the Study Radar
    screen would."""
    from api.v1.study_radar.schemas import StudyCreate, StudyDesignPayload
    from api.v1.study_radar.services.studies import create_study

    opp = _opportunity_or_404(
        db, company_id, opportunity_id, user_id=actor_id, read_all=read_all
    )
    if opp.state == CrmOpportunityState.lost:
        _unprocessable(f"'{opp.name}' is lost — restore it before handing it over.")
    _guard_partner(opp, "hand it over")
    if opp.study_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"'{opp.name}' already has an enquiry study.",
        )
    if not holds_permission(db, actor_id, "create", app="study_radar"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Creating an enquiry study needs Projects create access — "
            "ask a Study Coordinator or Study Admin.",
        )
    payload = StudyCreate(
        title=(data.title or opp.name)[:500],
        sponsor_id=opp.partner_id,
        client_id=opp.partner_id,
        salesperson_id=opp.salesperson_id,
        design=(
            StudyDesignPayload(enquiry_number=data.enquiry_number)
            if data.enquiry_number
            else None
        ),
    )
    study = create_study(db, payload, company_id=company_id, actor_id=actor_id)
    opp.study_id = study.id
    db.flush()
    _post_note(
        db, opp, actor_id, f"Enquiry study “{study.title}” created in Projects."
    )
    db.refresh(opp)
    return build_opportunity_response(opp)


# ── Stages ────────────────────────────────────────────────────────────────────


def _stage_counts(db: Session, company_id: UUID) -> dict[UUID, int]:
    rows = (
        db.query(CrmOpportunity.stage_id, func.count(CrmOpportunity.id))
        .filter(
            CrmOpportunity.company_id == company_id,
            CrmOpportunity.state == CrmOpportunityState.open,
        )
        .group_by(CrmOpportunity.stage_id)
        .all()
    )
    return {stage_id: count for stage_id, count in rows}


def list_stages(
    db: Session, company_id: UUID, *, include_inactive: bool = False
) -> list[CrmStageResponse]:
    q = db.query(CrmStage).filter(CrmStage.company_id == company_id)
    if not include_inactive:
        q = q.filter(CrmStage.is_active.is_(True))
    counts = _stage_counts(db, company_id)
    return [
        _stage_response(s, counts)
        for s in q.order_by(CrmStage.sequence, CrmStage.name).all()
    ]


def _guard_stage_name_free(
    db: Session, company_id: UUID, name: str, *, exclude_id: UUID | None = None
) -> None:
    q = db.query(CrmStage).filter(
        CrmStage.company_id == company_id, func.lower(CrmStage.name) == name.lower()
    )
    if exclude_id:
        q = q.filter(CrmStage.id != exclude_id)
    if q.first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A stage named '{name}' already exists.",
        )


def _clear_other_quotation_stage(db: Session, company_id: UUID, keep_id: UUID) -> None:
    for other in (
        db.query(CrmStage)
        .filter(
            CrmStage.company_id == company_id,
            CrmStage.on_quotation_sent.is_(True),
            CrmStage.id != keep_id,
        )
        .all()
    ):
        other.on_quotation_sent = False


def create_stage(
    db: Session, company_id: UUID, data: CrmStageCreate
) -> CrmStageResponse:
    _guard_stage_name_free(db, company_id, data.name)
    stage = CrmStage(company_id=company_id, **data.model_dump())
    db.add(stage)
    db.flush()
    if stage.on_quotation_sent:
        _clear_other_quotation_stage(db, company_id, stage.id)
    safe_commit(db)
    db.refresh(stage)
    return _stage_response(stage, {})


def update_stage(
    db: Session, company_id: UUID, stage_id: UUID, data: CrmStageUpdate
) -> CrmStageResponse:
    stage = (
        db.query(CrmStage)
        .filter(CrmStage.company_id == company_id, CrmStage.id == stage_id)
        .first()
    )
    if stage is None:
        _not_found("Stage")
    fields = data.model_dump(exclude_unset=True)
    if "name" in fields:
        fields["name"] = fields["name"].strip()
        _guard_stage_name_free(db, company_id, fields["name"], exclude_id=stage.id)
    if fields.get("is_active") is False:
        counts = _stage_counts(db, company_id)
        if counts.get(stage.id, 0):
            _unprocessable(
                f"{counts[stage.id]} open opportunit"
                f"{'y sits' if counts[stage.id] == 1 else 'ies sit'} in "
                f"'{stage.name}' — move them first."
            )
    for key, value in fields.items():
        setattr(stage, key, value)
    if fields.get("on_quotation_sent"):
        _clear_other_quotation_stage(db, company_id, stage.id)
    safe_commit(db)
    db.refresh(stage)
    return _stage_response(stage, _stage_counts(db, company_id))


def delete_stage(db: Session, company_id: UUID, stage_id: UUID) -> None:
    stage = (
        db.query(CrmStage)
        .filter(CrmStage.company_id == company_id, CrmStage.id == stage_id)
        .first()
    )
    if stage is None:
        _not_found("Stage")
    used = (
        db.query(func.count(CrmOpportunity.id))
        .filter(
            CrmOpportunity.company_id == company_id,
            or_(
                CrmOpportunity.stage_id == stage.id,
                CrmOpportunity.lost_from_stage_id == stage.id,
            ),
        )
        .scalar()
    )
    if used:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{used} opportunit{'y carries' if used == 1 else 'ies carry'} "
            f"'{stage.name}' — retire it instead.",
        )
    db.delete(stage)
    safe_commit(db)


def reorder_stages(
    db: Session, company_id: UUID, ids: list[UUID]
) -> list[CrmStageResponse]:
    stages = {
        s.id: s
        for s in db.query(CrmStage).filter(CrmStage.company_id == company_id).all()
    }
    unknown = [i for i in ids if i not in stages]
    if unknown:
        _unprocessable("One or more stages were not found")
    for position, stage_id in enumerate(ids):
        stages[stage_id].sequence = position
    # Stages left out of the list keep their relative order after the rest.
    rest = sorted(
        (s for s in stages.values() if s.id not in set(ids)), key=lambda s: s.sequence
    )
    for offset, stage in enumerate(rest, start=len(ids)):
        stage.sequence = offset
    safe_commit(db)
    return list_stages(db, company_id, include_inactive=True)


# ── Teams ─────────────────────────────────────────────────────────────────────


def _team_response(db: Session, team: CrmTeam) -> CrmTeamResponse:
    month_start = date.today().replace(day=1)
    open_count, open_expected = (
        db.query(
            func.count(CrmOpportunity.id),
            func.coalesce(func.sum(CrmOpportunity.expected_revenue), 0),
        )
        .filter(
            CrmOpportunity.company_id == team.company_id,
            CrmOpportunity.team_id == team.id,
            CrmOpportunity.state == CrmOpportunityState.open,
        )
        .one()
    )
    won_count, won_expected = (
        db.query(
            func.count(CrmOpportunity.id),
            func.coalesce(func.sum(CrmOpportunity.expected_revenue), 0),
        )
        .filter(
            CrmOpportunity.company_id == team.company_id,
            CrmOpportunity.team_id == team.id,
            CrmOpportunity.state == CrmOpportunityState.won,
            CrmOpportunity.won_at
            >= datetime.combine(month_start, datetime.min.time(), tzinfo=UTC),
        )
        .one()
    )
    return CrmTeamResponse(
        id=team.id,
        name=team.name,
        leader=_user_summary(team.leader),
        members=[_user_summary(m) for m in team.members],
        is_active=team.is_active,
        open_count=open_count or 0,
        open_expected_revenue=Decimal(open_expected or 0),
        won_this_month_count=won_count or 0,
        won_this_month_revenue=Decimal(won_expected or 0),
    )


def list_teams(
    db: Session, company_id: UUID, *, include_inactive: bool = False
) -> list[CrmTeamResponse]:
    q = db.query(CrmTeam).filter(CrmTeam.company_id == company_id)
    if not include_inactive:
        q = q.filter(CrmTeam.is_active.is_(True))
    return [_team_response(db, t) for t in q.order_by(CrmTeam.name).all()]


def _guard_team_name_free(
    db: Session, company_id: UUID, name: str, *, exclude_id: UUID | None = None
) -> None:
    q = db.query(CrmTeam).filter(
        CrmTeam.company_id == company_id, func.lower(CrmTeam.name) == name.lower()
    )
    if exclude_id:
        q = q.filter(CrmTeam.id != exclude_id)
    if q.first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A team named '{name}' already exists.",
        )


def _members_or_422(db: Session, company_id: UUID, ids: list[UUID]) -> list[User]:
    if not ids:
        return []
    wanted = list(dict.fromkeys(ids))
    users = (
        db.query(User).filter(User.company_id == company_id, User.id.in_(wanted)).all()
    )
    if len(users) != len(wanted):
        _unprocessable("One or more members were not found")
    return users


def create_team(db: Session, company_id: UUID, data: CrmTeamCreate) -> CrmTeamResponse:
    _guard_team_name_free(db, company_id, data.name)
    if data.leader_id:
        _user_or_422(db, company_id, data.leader_id, label="Team leader")
    team = CrmTeam(company_id=company_id, name=data.name, leader_id=data.leader_id)
    team.members = _members_or_422(db, company_id, data.member_ids)
    db.add(team)
    safe_commit(db)
    db.refresh(team)
    return _team_response(db, team)


def update_team(
    db: Session, company_id: UUID, team_id: UUID, data: CrmTeamUpdate
) -> CrmTeamResponse:
    team = _team_or_422(db, company_id, team_id)
    fields = data.model_dump(exclude_unset=True)
    if "name" in fields:
        fields["name"] = fields["name"].strip()
        _guard_team_name_free(db, company_id, fields["name"], exclude_id=team.id)
    if fields.get("leader_id"):
        _user_or_422(db, company_id, fields["leader_id"], label="Team leader")
    member_ids = fields.pop("member_ids", None)
    for key, value in fields.items():
        setattr(team, key, value)
    if member_ids is not None:
        team.members = _members_or_422(db, company_id, member_ids)
    safe_commit(db)
    db.refresh(team)
    return _team_response(db, team)


def delete_team(db: Session, company_id: UUID, team_id: UUID) -> None:
    team = _team_or_422(db, company_id, team_id)
    used = (
        db.query(func.count(CrmOpportunity.id))
        .filter(
            CrmOpportunity.company_id == company_id, CrmOpportunity.team_id == team.id
        )
        .scalar()
    )
    if used:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{used} opportunit{'y belongs' if used == 1 else 'ies belong'} to "
            f"'{team.name}' — retire it instead.",
        )
    db.delete(team)
    safe_commit(db)


# ── Targets ───────────────────────────────────────────────────────────────────


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _won_by_user_month(
    db: Session, company_id: UUID, pairs: list[tuple[UUID, date]]
) -> dict[tuple[UUID, date], Decimal]:
    """Won revenue per (salesperson, month) for the targets being shown."""
    if not pairs:
        return {}
    months = sorted({m for _, m in pairs})
    lo = datetime.combine(months[0], datetime.min.time(), tzinfo=UTC)
    last = months[-1]
    nxt = (last.replace(day=28) + timedelta(days=4)).replace(day=1)
    hi = datetime.combine(nxt, datetime.min.time(), tzinfo=UTC)
    bucket = func.date_trunc("month", CrmOpportunity.won_at)
    rows = (
        db.query(
            CrmOpportunity.salesperson_id,
            bucket,
            func.coalesce(func.sum(CrmOpportunity.expected_revenue), 0),
        )
        .filter(
            CrmOpportunity.company_id == company_id,
            CrmOpportunity.state == CrmOpportunityState.won,
            CrmOpportunity.won_at >= lo,
            CrmOpportunity.won_at < hi,
            CrmOpportunity.salesperson_id.in_([u for u, _ in pairs]),
        )
        .group_by(CrmOpportunity.salesperson_id, bucket)
        .all()
    )
    return {
        (uid, _month_start(m.date())): Decimal(total or 0) for uid, m, total in rows
    }


def _target_response(target: CrmTarget, won: Decimal) -> CrmTargetResponse:
    return CrmTargetResponse(
        id=target.id,
        user=_user_summary(target.user),
        month=target.month,
        amount=target.amount,
        won_revenue=won.quantize(Decimal("0.01")),
    )


def list_targets(
    db: Session,
    company_id: UUID,
    *,
    user_id: UUID | None,
    read_all: bool,
    month: date | None = None,
) -> list[CrmTargetResponse]:
    q = db.query(CrmTarget).filter(CrmTarget.company_id == company_id)
    if not read_all:
        q = q.filter(CrmTarget.user_id == user_id)
    if month is not None:
        q = q.filter(CrmTarget.month == _month_start(month))
    rows = q.order_by(CrmTarget.month.desc(), CrmTarget.user_id).all()
    won = _won_by_user_month(db, company_id, [(t.user_id, t.month) for t in rows])
    return [
        _target_response(t, won.get((t.user_id, t.month), Decimal(0))) for t in rows
    ]


def create_target(
    db: Session, company_id: UUID, data: CrmTargetCreate
) -> CrmTargetResponse:
    _user_or_422(db, company_id, data.user_id, label="Salesperson")
    month = _month_start(data.month)
    exists = (
        db.query(CrmTarget.id)
        .filter(
            CrmTarget.company_id == company_id,
            CrmTarget.user_id == data.user_id,
            CrmTarget.month == month,
        )
        .first()
    )
    if exists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"That salesperson already has a target for {month:%B %Y} — edit it instead.",
        )
    target = CrmTarget(
        company_id=company_id, user_id=data.user_id, month=month, amount=data.amount
    )
    db.add(target)
    safe_commit(db)
    db.refresh(target)
    won = _won_by_user_month(db, company_id, [(target.user_id, target.month)])
    return _target_response(target, won.get((target.user_id, target.month), Decimal(0)))


def update_target(
    db: Session, company_id: UUID, target_id: UUID, data: CrmTargetUpdate
) -> CrmTargetResponse:
    target = (
        db.query(CrmTarget)
        .filter(CrmTarget.company_id == company_id, CrmTarget.id == target_id)
        .first()
    )
    if target is None:
        _not_found("Target")
    target.amount = data.amount
    safe_commit(db)
    db.refresh(target)
    won = _won_by_user_month(db, company_id, [(target.user_id, target.month)])
    return _target_response(target, won.get((target.user_id, target.month), Decimal(0)))


def delete_target(db: Session, company_id: UUID, target_id: UUID) -> None:
    target = (
        db.query(CrmTarget)
        .filter(CrmTarget.company_id == company_id, CrmTarget.id == target_id)
        .first()
    )
    if target is None:
        _not_found("Target")
    db.delete(target)
    safe_commit(db)
