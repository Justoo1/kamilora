"""The CRM dashboard — Odoo's ``crm_dashboard`` cards and charts, done right.

The Cybrosys dashboard fed its cards from raw SQL that ignored record rules
and multi-company, hardcoded "Won" as ``stage_id = 4``, and inverted its
win/loss ratio. Here every figure comes from one scoped query set: the
caller's company, narrowed to their own opportunities unless they hold
``read_all`` (and further to "mine" on request), with won and lost read
from the opportunity's *state* and dates, never from a stage id.

Kept (decision 9): the period cards, the funnel by stage, won vs lost by
month, lost by reason, top deals, revenue by salesperson, target vs won.
Dropped: country heat-maps and campaign / medium / source pies (the UTM
fields were never used), and the activity widgets until Chatter's
activities land.
"""

from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.sales.models import SaleLostReason
from api.v1.users.models import User

from .models import (
    CrmOpportunity,
    CrmOpportunityState,
    CrmStage,
    CrmStageKind,
    CrmTarget,
)
from .schemas import (
    CrmDashboardDeal,
    CrmDashboardMonth,
    CrmDashboardReason,
    CrmDashboardResponse,
    CrmDashboardSalesperson,
    CrmDashboardStage,
    CrmUserSummary,
)
from .scope import scope_to_user

MONTHS_OF_HISTORY = 12


def month_start(d: date) -> date:
    return d.replace(day=1)


def month_end(d: date) -> date:
    return d.replace(day=monthrange(d.year, d.month)[1])


def _window_bounds(date_from: date, date_to: date) -> tuple[datetime, datetime]:
    """Dates → the half-open timestamp range they cover, in UTC."""
    start = datetime.combine(date_from, datetime.min.time(), tzinfo=UTC)
    end = datetime.combine(date_to + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    return start, end


def _dec(v) -> Decimal:
    return Decimal(v or 0).quantize(Decimal("0.01"))


def _user_summary(user: User | None) -> CrmUserSummary | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    full_name = getattr(profile, "full_name", None) if profile else None
    return CrmUserSummary(
        id=user.id, full_name=full_name or user.email, email=user.email
    )


def dashboard(
    db: Session,
    company_id: UUID,
    *,
    user_id: UUID | None,
    read_all: bool,
    date_from: date,
    date_to: date,
    mine: bool,
) -> CrmDashboardResponse:
    if date_to < date_from:
        date_from, date_to = date_to, date_from
    start, end = _window_bounds(date_from, date_to)

    def scoped(q):
        q = scope_to_user(
            q.filter(CrmOpportunity.company_id == company_id), user_id, read_all
        )
        if mine:
            q = q.filter(CrmOpportunity.salesperson_id == user_id)
        return q

    open_q = scoped(db.query(CrmOpportunity)).filter(
        CrmOpportunity.state == CrmOpportunityState.open
    )
    won_q = scoped(db.query(CrmOpportunity)).filter(
        CrmOpportunity.state == CrmOpportunityState.won,
        CrmOpportunity.won_at >= start,
        CrmOpportunity.won_at < end,
    )
    lost_q = scoped(db.query(CrmOpportunity)).filter(
        CrmOpportunity.state == CrmOpportunityState.lost,
        CrmOpportunity.lost_at >= start,
        CrmOpportunity.lost_at < end,
    )

    # ── Cards ────────────────────────────────────────────────────────────
    open_count, open_expected, open_weighted = (
        scoped(
            db.query(
                func.count(CrmOpportunity.id),
                func.coalesce(func.sum(CrmOpportunity.expected_revenue), 0),
                func.coalesce(
                    func.sum(
                        CrmOpportunity.expected_revenue
                        * CrmOpportunity.probability
                        / 100
                    ),
                    0,
                ),
            )
        )
        .filter(CrmOpportunity.state == CrmOpportunityState.open)
        .one()
    )
    unassigned_count = (
        open_q.filter(CrmOpportunity.salesperson_id.is_(None))
        .with_entities(func.count())
        .scalar()
        or 0
    )
    won_count, won_revenue, avg_seconds = won_q.with_entities(
        func.count(CrmOpportunity.id),
        func.coalesce(func.sum(CrmOpportunity.expected_revenue), 0),
        func.avg(
            func.extract("epoch", CrmOpportunity.won_at)
            - func.extract("epoch", CrmOpportunity.created_at)
        ),
    ).one()
    lost_count, lost_revenue = lost_q.with_entities(
        func.count(CrmOpportunity.id),
        func.coalesce(func.sum(CrmOpportunity.expected_revenue), 0),
    ).one()
    closed = (won_count or 0) + (lost_count or 0)
    win_ratio = (
        (Decimal(won_count or 0) * 100 / Decimal(closed)).quantize(Decimal("0.1"))
        if closed
        else None
    )
    avg_days = (
        (Decimal(avg_seconds) / Decimal(86400)).quantize(Decimal("0.1"))
        if avg_seconds is not None
        else None
    )

    # ── Target ───────────────────────────────────────────────────────────
    target_q = db.query(
        func.coalesce(func.sum(CrmTarget.amount), 0), func.count(CrmTarget.id)
    ).filter(
        CrmTarget.company_id == company_id,
        CrmTarget.month >= month_start(date_from),
        CrmTarget.month <= month_start(date_to),
    )
    if mine or not read_all:
        target_q = target_q.filter(CrmTarget.user_id == user_id)
    target_sum, target_n = target_q.one()
    target_amount = _dec(target_sum) if target_n else None

    # ── Funnel: open opportunities per open stage ────────────────────────
    stages = (
        db.query(CrmStage)
        .filter(
            CrmStage.company_id == company_id,
            CrmStage.is_active.is_(True),
            CrmStage.kind == CrmStageKind.open,
        )
        .order_by(CrmStage.sequence, CrmStage.name)
        .all()
    )
    per_stage = {
        stage_id: (count, expected)
        for stage_id, count, expected in open_q.with_entities(
            CrmOpportunity.stage_id,
            func.count(CrmOpportunity.id),
            func.coalesce(func.sum(CrmOpportunity.expected_revenue), 0),
        )
        .group_by(CrmOpportunity.stage_id)
        .all()
    }
    funnel = [
        CrmDashboardStage(
            stage_id=s.id,
            name=s.name,
            count=per_stage.get(s.id, (0, 0))[0],
            expected_revenue=_dec(per_stage.get(s.id, (0, 0))[1]),
        )
        for s in stages
    ]

    # ── Won vs lost, the last twelve months up to the window's end ──────
    first_month = month_start(date_to)
    for _ in range(MONTHS_OF_HISTORY - 1):
        first_month = month_start(first_month - timedelta(days=1))
    hist_start, hist_end = _window_bounds(first_month, month_end(date_to))

    def by_month(state: CrmOpportunityState, column):
        # One expression object for SELECT and GROUP BY: two calls would bind
        # the unit twice and Postgres would see two different expressions.
        month_bucket = func.date_trunc("month", column)
        rows = (
            scoped(db.query(CrmOpportunity))
            .filter(
                CrmOpportunity.state == state, column >= hist_start, column < hist_end
            )
            .with_entities(
                month_bucket,
                func.count(CrmOpportunity.id),
                func.coalesce(func.sum(CrmOpportunity.expected_revenue), 0),
            )
            .group_by(month_bucket)
            .all()
        )
        return {month_start(m.date()): (c, r) for m, c, r in rows}

    won_by_month = by_month(CrmOpportunityState.won, CrmOpportunity.won_at)
    lost_by_month = by_month(CrmOpportunityState.lost, CrmOpportunity.lost_at)
    months: list[CrmDashboardMonth] = []
    cursor = first_month
    while cursor <= month_start(date_to):
        w = won_by_month.get(cursor, (0, 0))
        lo = lost_by_month.get(cursor, (0, 0))
        months.append(
            CrmDashboardMonth(
                month=cursor,
                won_count=w[0],
                won_revenue=_dec(w[1]),
                lost_count=lo[0],
                lost_revenue=_dec(lo[1]),
            )
        )
        cursor = month_start(month_end(cursor) + timedelta(days=1))

    # ── Lost by reason (window) ──────────────────────────────────────────
    reason_rows = (
        lost_q.outerjoin(
            SaleLostReason, SaleLostReason.id == CrmOpportunity.lost_reason_id
        )
        .with_entities(
            SaleLostReason.name,
            func.count(CrmOpportunity.id),
            func.coalesce(func.sum(CrmOpportunity.expected_revenue), 0),
        )
        .group_by(SaleLostReason.name)
        .order_by(func.count(CrmOpportunity.id).desc())
        .all()
    )
    lost_by_reason = [
        CrmDashboardReason(reason=name or "Unspecified", count=c, revenue=_dec(r))
        for name, c, r in reason_rows
    ]

    # ── Top open deals ───────────────────────────────────────────────────
    top = (
        open_q.order_by(
            CrmOpportunity.expected_revenue.desc(), CrmOpportunity.created_at.desc()
        )
        .limit(5)
        .all()
    )
    top_deals = [
        CrmDashboardDeal(
            id=o.id,
            name=o.name,
            partner_name=o.partner.name if o.partner else None,
            stage_name=o.stage.name if o.stage else "",
            salesperson_name=(
                _user_summary(o.salesperson).full_name if o.salesperson else None
            ),
            expected_revenue=_dec(o.expected_revenue),
            probability=o.probability,
        )
        for o in top
    ]

    # ── By salesperson: open pipeline and the window's outcomes ─────────
    people: dict[UUID | None, dict] = {}

    def person(uid):
        return people.setdefault(
            uid,
            {
                "open_count": 0,
                "open_expected": Decimal(0),
                "won_count": 0,
                "won_revenue": Decimal(0),
                "lost_count": 0,
            },
        )

    for uid, c, r in (
        open_q.with_entities(
            CrmOpportunity.salesperson_id,
            func.count(CrmOpportunity.id),
            func.coalesce(func.sum(CrmOpportunity.expected_revenue), 0),
        )
        .group_by(CrmOpportunity.salesperson_id)
        .all()
    ):
        b = person(uid)
        b["open_count"] = c
        b["open_expected"] = _dec(r)
    for uid, c, r in (
        won_q.with_entities(
            CrmOpportunity.salesperson_id,
            func.count(CrmOpportunity.id),
            func.coalesce(func.sum(CrmOpportunity.expected_revenue), 0),
        )
        .group_by(CrmOpportunity.salesperson_id)
        .all()
    ):
        b = person(uid)
        b["won_count"] = c
        b["won_revenue"] = _dec(r)
    for uid, c in (
        lost_q.with_entities(
            CrmOpportunity.salesperson_id, func.count(CrmOpportunity.id)
        )
        .group_by(CrmOpportunity.salesperson_id)
        .all()
    ):
        person(uid)["lost_count"] = c
    user_ids = [u for u in people if u is not None]
    users = (
        {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()}
        if user_ids
        else {}
    )
    by_salesperson = sorted(
        (
            CrmDashboardSalesperson(
                user=_user_summary(users.get(uid)) if uid else None,
                open_count=b["open_count"],
                open_expected_revenue=b["open_expected"],
                won_count=b["won_count"],
                won_revenue=b["won_revenue"],
                lost_count=b["lost_count"],
            )
            for uid, b in people.items()
        ),
        key=lambda p: (p.won_revenue, p.open_expected_revenue),
        reverse=True,
    )[:10]

    return CrmDashboardResponse(
        date_from=date_from,
        date_to=date_to,
        mine=mine,
        read_all=read_all,
        open_count=open_count or 0,
        open_expected_revenue=_dec(open_expected),
        open_weighted_revenue=_dec(open_weighted),
        unassigned_count=unassigned_count,
        won_count=won_count or 0,
        won_revenue=_dec(won_revenue),
        lost_count=lost_count or 0,
        lost_revenue=_dec(lost_revenue),
        win_ratio=win_ratio,
        avg_days_to_close=avg_days,
        target_amount=target_amount,
        funnel=funnel,
        won_lost_by_month=months,
        lost_by_reason=lost_by_reason,
        top_deals=top_deals,
        by_salesperson=by_salesperson,
    )
