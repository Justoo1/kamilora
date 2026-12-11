"""CRM reports — Odoo's Reporting menu, on the Test Management pattern.

One `ReportSpec` per report: a key, a title, what it is for, and a `build`
that turns the filters into sheets of rows (`ReportData`). The controller
hands the same rows to the screen, the CSV, the Excel file and the PDF, so
what somebody checks on screen is what they print.

Odoo's Reporting menu had Leads, Pipeline and Activities analyses — pivot
views the user shaped by hand — and the Cybrosys dashboard's SQL ignored
who may see what. Here each report is a fixed, named question, and every
one is scoped exactly as the pipeline is: a salesperson's report covers
their own and the unassigned opportunities, a manager's the whole company.
The activity analysis waits for Chatter's scheduled activities.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.study_radar.services.reports.base import ReportData, Sheet
from api.v1.users.models import User

from .dashboard import month_end, month_start
from .models import (
    CrmOpportunity,
    CrmOpportunityState,
    CrmStage,
    CrmStageKind,
    CrmTarget,
    CrmTeam,
)
from .scope import scope_to_user

STATE_LABELS = {
    CrmOpportunityState.open: "Open",
    CrmOpportunityState.won: "Won",
    CrmOpportunityState.lost: "Lost",
}


@dataclass(frozen=True)
class ReportFilters:
    date_from: date | None = None
    date_to: date | None = None
    salesperson_id: UUID | None = None
    team_id: UUID | None = None
    #: Who is asking. A report shows exactly what the pipeline shows them.
    user_id: UUID | None = None
    read_all: bool = False

    def check(self) -> None:
        if (
            self.date_from is not None
            and self.date_to is not None
            and self.date_to < self.date_from
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="The end date is before the start date.",
            )

    def preamble(
        self, db: Session, company_id: UUID, *, dated: bool = True
    ) -> list[str]:
        lines: list[str] = []
        if self.salesperson_id:
            user = db.query(User).filter(User.id == self.salesperson_id).first()
            lines.append(f"Salesperson: {_user_name(user)}")
        else:
            lines.append("Salesperson: all")
        if self.team_id:
            team = (
                db.query(CrmTeam)
                .filter(CrmTeam.company_id == company_id, CrmTeam.id == self.team_id)
                .first()
            )
            lines.append(f"Team: {team.name if team else 'unknown'}")
        if dated:
            if self.date_from and self.date_to:
                lines.append(
                    f"Dates: {self.date_from.isoformat()} to {self.date_to.isoformat()}"
                )
            elif self.date_from:
                lines.append(f"Dates: from {self.date_from.isoformat()}")
            elif self.date_to:
                lines.append(f"Dates: up to {self.date_to.isoformat()}")
            else:
                lines.append("Dates: all")
        if not self.read_all:
            lines.append("Scope: my opportunities and unassigned ones")
        return lines


@dataclass(frozen=True)
class ReportSpec:
    key: str
    title: str
    description: str
    build: Callable[[Session, UUID, ReportFilters], ReportData]
    #: Whether the date range means anything: the pipeline is a snapshot of
    #: now, the outcomes are what happened in a period.
    dates: bool = True
    #: Where the Reports page files its card: "pipeline", "outcomes" or "data".
    section: str = "pipeline"
    permission: str = "read"


# ── Helpers ───────────────────────────────────────────────────────────────────


def _user_name(user: User | None) -> str:
    if user is None:
        return "Unassigned"
    profile = getattr(user, "profile", None)
    full_name = getattr(profile, "full_name", None) if profile else None
    return full_name or user.email or "Unknown"


def _money(value) -> Decimal:
    return Decimal(value or 0).quantize(Decimal("0.01"))


def _pct(part, whole) -> Decimal | None:
    if not whole:
        return None
    return (Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.1"))


def _weighted(opp: CrmOpportunity) -> Decimal:
    return _money(
        Decimal(opp.expected_revenue or 0) * Decimal(opp.probability or 0) / 100
    )


def _as_date(ts: datetime | None) -> date | None:
    return ts.date() if ts else None


def _days_since(ts: datetime | None) -> int | None:
    if ts is None:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return max(0, (datetime.now(UTC) - ts).days)


def _days_between(a: datetime | None, b: datetime | None) -> int | None:
    if a is None or b is None:
        return None
    if a.tzinfo is None:
        a = a.replace(tzinfo=UTC)
    if b.tzinfo is None:
        b = b.replace(tzinfo=UTC)
    return max(0, (b - a).days)


def _bounds(f: ReportFilters) -> tuple[datetime | None, datetime | None]:
    start = (
        datetime.combine(f.date_from, datetime.min.time(), tzinfo=UTC)
        if f.date_from
        else None
    )
    end = (
        datetime.combine(f.date_to + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
        if f.date_to
        else None
    )
    return start, end


def _scoped(db: Session, company_id: UUID, f: ReportFilters):
    q = db.query(CrmOpportunity).filter(CrmOpportunity.company_id == company_id)
    q = scope_to_user(q, f.user_id, f.read_all)
    if f.salesperson_id:
        q = q.filter(CrmOpportunity.salesperson_id == f.salesperson_id)
    if f.team_id:
        q = q.filter(CrmOpportunity.team_id == f.team_id)
    return q


def _in_window(q, column, f: ReportFilters):
    start, end = _bounds(f)
    if start is not None:
        q = q.filter(column >= start)
    if end is not None:
        q = q.filter(column < end)
    return q


def _opportunity_row(opp: CrmOpportunity) -> list[Any]:
    return [
        opp.name,
        opp.partner.name if opp.partner else None,
        opp.stage.name if opp.stage else None,
        _user_name(opp.salesperson),
        opp.team.name if opp.team else None,
        _money(opp.expected_revenue),
        Decimal(opp.probability or 0).quantize(Decimal("0.1")),
        _weighted(opp),
        opp.expected_close_on,
        _days_since(opp.stage_entered_at or opp.created_at),
        _as_date(opp.created_at),
    ]


OPPORTUNITY_HEADERS = [
    "Opportunity",
    "Customer",
    "Stage",
    "Salesperson",
    "Team",
    "Expected revenue",
    "Probability %",
    "Weighted revenue",
    "Expected closing",
    "Days in stage",
    "Created",
]


# ── Pipeline (snapshots of now) ───────────────────────────────────────────────


def pipeline_by_stage(db: Session, company_id: UUID, f: ReportFilters) -> ReportData:
    """Open opportunities per stage: how many, what they are worth, how long
    they have sat there. Then every one of them, for the pivot."""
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
    opps = (
        _scoped(db, company_id, f)
        .filter(CrmOpportunity.state == CrmOpportunityState.open)
        .order_by(CrmOpportunity.expected_revenue.desc())
        .all()
    )
    by_stage: dict[UUID, list[CrmOpportunity]] = {s.id: [] for s in stages}
    for o in opps:
        by_stage.setdefault(o.stage_id, []).append(o)
    total_expected = sum((Decimal(o.expected_revenue or 0) for o in opps), Decimal(0))
    rows: list[list[Any]] = []
    for s in stages:
        group = by_stage.get(s.id, [])
        expected = sum((Decimal(o.expected_revenue or 0) for o in group), Decimal(0))
        weighted = sum((_weighted(o) for o in group), Decimal(0))
        ages = [
            d
            for d in (_days_since(o.stage_entered_at or o.created_at) for o in group)
            if d is not None
        ]
        rows.append(
            [
                s.name,
                len(group),
                _money(expected),
                _money(weighted),
                _pct(expected, total_expected),
                round(sum(ages) / len(ages)) if ages else None,
            ]
        )
    all_ages = [
        d
        for d in (_days_since(o.stage_entered_at or o.created_at) for o in opps)
        if d is not None
    ]
    rows.append(
        [
            "All stages",
            len(opps),
            _money(total_expected),
            _money(sum((_weighted(o) for o in opps), Decimal(0))),
            Decimal(100) if opps else None,
            round(sum(all_ages) / len(all_ages)) if all_ages else None,
        ]
    )
    preamble = f.preamble(db, company_id, dated=False)
    return ReportData(
        title="Pipeline by Stage",
        sheets=[
            Sheet(
                name="By stage",
                headers=[
                    "Stage",
                    "Opportunities",
                    "Expected revenue",
                    "Weighted revenue",
                    "Share of pipeline %",
                    "Avg days in stage",
                ],
                rows=rows,
                preamble=preamble,
            ),
            Sheet(
                name="Opportunities",
                headers=OPPORTUNITY_HEADERS,
                rows=[_opportunity_row(o) for o in opps],
                preamble=preamble,
            ),
        ],
    )


def forecast(db: Session, company_id: UUID, f: ReportFilters) -> ReportData:
    """Open opportunities by the month they are expected to close — Odoo's
    forecast view. No closing date is its own row, last."""
    opps = (
        _scoped(db, company_id, f)
        .filter(CrmOpportunity.state == CrmOpportunityState.open)
        .order_by(
            CrmOpportunity.expected_close_on.asc().nulls_last(),
            CrmOpportunity.expected_revenue.desc(),
        )
        .all()
    )
    groups: dict[date | None, list[CrmOpportunity]] = {}
    for o in opps:
        key = month_start(o.expected_close_on) if o.expected_close_on else None
        groups.setdefault(key, []).append(o)
    rows: list[list[Any]] = []
    for month in sorted(k for k in groups if k is not None) + (
        [None] if None in groups else []
    ):
        group = groups[month]
        rows.append(
            [
                month if month is not None else "No closing date",
                len(group),
                _money(
                    sum((Decimal(o.expected_revenue or 0) for o in group), Decimal(0))
                ),
                _money(sum((_weighted(o) for o in group), Decimal(0))),
            ]
        )
    rows.append(
        [
            "All open",
            len(opps),
            _money(sum((Decimal(o.expected_revenue or 0) for o in opps), Decimal(0))),
            _money(sum((_weighted(o) for o in opps), Decimal(0))),
        ]
    )
    preamble = f.preamble(db, company_id, dated=False)
    return ReportData(
        title="Forecast by Closing Month",
        sheets=[
            Sheet(
                name="By month",
                headers=[
                    "Closing month",
                    "Opportunities",
                    "Expected revenue",
                    "Weighted revenue",
                ],
                rows=rows,
                preamble=preamble,
            ),
            Sheet(
                name="Opportunities",
                headers=OPPORTUNITY_HEADERS,
                rows=[_opportunity_row(o) for o in opps],
                preamble=preamble,
            ),
        ],
    )


def pipeline_by_salesperson(
    db: Session, company_id: UUID, f: ReportFilters
) -> ReportData:
    """Each salesperson's open pipeline now, and what they won and lost in
    the period."""
    f.check()
    open_opps = (
        _scoped(db, company_id, f)
        .filter(CrmOpportunity.state == CrmOpportunityState.open)
        .all()
    )
    won = _in_window(
        _scoped(db, company_id, f).filter(
            CrmOpportunity.state == CrmOpportunityState.won
        ),
        CrmOpportunity.won_at,
        f,
    ).all()
    lost = _in_window(
        _scoped(db, company_id, f).filter(
            CrmOpportunity.state == CrmOpportunityState.lost
        ),
        CrmOpportunity.lost_at,
        f,
    ).all()
    people: dict[UUID | None, dict[str, Any]] = {}

    def bucket(o: CrmOpportunity) -> dict[str, Any]:
        return people.setdefault(
            o.salesperson_id,
            {
                "name": _user_name(o.salesperson),
                "open": 0,
                "expected": Decimal(0),
                "weighted": Decimal(0),
                "won": 0,
                "won_revenue": Decimal(0),
                "lost": 0,
                "lost_revenue": Decimal(0),
            },
        )

    for o in open_opps:
        b = bucket(o)
        b["open"] += 1
        b["expected"] += Decimal(o.expected_revenue or 0)
        b["weighted"] += _weighted(o)
    for o in won:
        b = bucket(o)
        b["won"] += 1
        b["won_revenue"] += Decimal(o.expected_revenue or 0)
    for o in lost:
        b = bucket(o)
        b["lost"] += 1
        b["lost_revenue"] += Decimal(o.expected_revenue or 0)

    rows: list[list[Any]] = []
    for b in sorted(
        people.values(), key=lambda x: (x["won_revenue"], x["expected"]), reverse=True
    ):
        rows.append(
            [
                b["name"],
                b["open"],
                _money(b["expected"]),
                _money(b["weighted"]),
                b["won"],
                _money(b["won_revenue"]),
                b["lost"],
                _money(b["lost_revenue"]),
                _pct(b["won"], b["won"] + b["lost"]),
            ]
        )
    rows.append(
        [
            "Everyone",
            len(open_opps),
            _money(
                sum((Decimal(o.expected_revenue or 0) for o in open_opps), Decimal(0))
            ),
            _money(sum((_weighted(o) for o in open_opps), Decimal(0))),
            len(won),
            _money(sum((Decimal(o.expected_revenue or 0) for o in won), Decimal(0))),
            len(lost),
            _money(sum((Decimal(o.expected_revenue or 0) for o in lost), Decimal(0))),
            _pct(len(won), len(won) + len(lost)),
        ]
    )
    return ReportData(
        title="Pipeline by Salesperson",
        sheets=[
            Sheet(
                name="By salesperson",
                headers=[
                    "Salesperson",
                    "Open",
                    "Expected revenue",
                    "Weighted revenue",
                    "Won",
                    "Won revenue",
                    "Lost",
                    "Lost revenue",
                    "Win ratio %",
                ],
                rows=rows,
                preamble=f.preamble(db, company_id),
            )
        ],
    )


# ── Outcomes (what happened in a period) ──────────────────────────────────────


def won_lost_by_month(db: Session, company_id: UUID, f: ReportFilters) -> ReportData:
    """Won and lost per month in the period, with the win ratio and how long
    the won ones took. Odoo's dashboard had the ratio upside down."""
    f.check()
    won = _in_window(
        _scoped(db, company_id, f).filter(
            CrmOpportunity.state == CrmOpportunityState.won
        ),
        CrmOpportunity.won_at,
        f,
    ).all()
    lost = _in_window(
        _scoped(db, company_id, f).filter(
            CrmOpportunity.state == CrmOpportunityState.lost
        ),
        CrmOpportunity.lost_at,
        f,
    ).all()
    months: dict[date, dict[str, Any]] = {}

    def bucket(m: date) -> dict[str, Any]:
        return months.setdefault(
            m,
            {
                "won": 0,
                "won_revenue": Decimal(0),
                "lost": 0,
                "lost_revenue": Decimal(0),
                "days": [],
            },
        )

    for o in won:
        b = bucket(month_start(o.won_at.date()))
        b["won"] += 1
        b["won_revenue"] += Decimal(o.expected_revenue or 0)
        d = _days_between(o.created_at, o.won_at)
        if d is not None:
            b["days"].append(d)
    for o in lost:
        b = bucket(month_start(o.lost_at.date()))
        b["lost"] += 1
        b["lost_revenue"] += Decimal(o.expected_revenue or 0)
    # Every month of the period shows, including the quiet ones.
    if f.date_from and f.date_to:
        cursor = month_start(f.date_from)
        while cursor <= month_start(f.date_to):
            bucket(cursor)
            cursor = month_start(month_end(cursor) + timedelta(days=1))
    rows: list[list[Any]] = []
    for m in sorted(months):
        b = months[m]
        rows.append(
            [
                m,
                b["won"],
                _money(b["won_revenue"]),
                b["lost"],
                _money(b["lost_revenue"]),
                _pct(b["won"], b["won"] + b["lost"]),
                round(sum(b["days"]) / len(b["days"])) if b["days"] else None,
            ]
        )
    all_days = [
        d for d in (_days_between(o.created_at, o.won_at) for o in won) if d is not None
    ]
    rows.append(
        [
            "Period",
            len(won),
            _money(sum((Decimal(o.expected_revenue or 0) for o in won), Decimal(0))),
            len(lost),
            _money(sum((Decimal(o.expected_revenue or 0) for o in lost), Decimal(0))),
            _pct(len(won), len(won) + len(lost)),
            round(sum(all_days) / len(all_days)) if all_days else None,
        ]
    )
    return ReportData(
        title="Won and Lost by Month",
        sheets=[
            Sheet(
                name="By month",
                headers=[
                    "Month",
                    "Won",
                    "Won revenue",
                    "Lost",
                    "Lost revenue",
                    "Win ratio %",
                    "Avg days to close",
                ],
                rows=rows,
                preamble=f.preamble(db, company_id),
            )
        ],
    )


def lost_reasons(db: Session, company_id: UUID, f: ReportFilters) -> ReportData:
    """Why deals were lost in the period, then the deals themselves."""
    f.check()
    lost = (
        _in_window(
            _scoped(db, company_id, f).filter(
                CrmOpportunity.state == CrmOpportunityState.lost
            ),
            CrmOpportunity.lost_at,
            f,
        )
        .order_by(CrmOpportunity.lost_at.desc())
        .all()
    )
    reasons: dict[str, dict[str, Any]] = {}
    for o in lost:
        name = o.lost_reason.name if o.lost_reason else "Unspecified"
        b = reasons.setdefault(name, {"count": 0, "revenue": Decimal(0)})
        b["count"] += 1
        b["revenue"] += Decimal(o.expected_revenue or 0)
    total = len(lost)
    rows: list[list[Any]] = [
        [name, b["count"], _money(b["revenue"]), _pct(b["count"], total)]
        for name, b in sorted(
            reasons.items(), key=lambda kv: kv[1]["count"], reverse=True
        )
    ]
    rows.append(
        [
            "All reasons",
            total,
            _money(sum((Decimal(o.expected_revenue or 0) for o in lost), Decimal(0))),
            Decimal(100) if total else None,
        ]
    )
    preamble = f.preamble(db, company_id)
    return ReportData(
        title="Lost Reasons",
        sheets=[
            Sheet(
                name="By reason",
                headers=["Reason", "Lost", "Expected revenue lost", "Share %"],
                rows=rows,
                preamble=preamble,
            ),
            Sheet(
                name="Lost opportunities",
                headers=[
                    "Opportunity",
                    "Customer",
                    "Reason",
                    "Lost on",
                    "Stage left",
                    "Salesperson",
                    "Expected revenue",
                ],
                rows=[
                    [
                        o.name,
                        o.partner.name if o.partner else None,
                        o.lost_reason.name if o.lost_reason else "Unspecified",
                        _as_date(o.lost_at),
                        o.lost_from_stage.name
                        if o.lost_from_stage
                        else (o.stage.name if o.stage else None),
                        _user_name(o.salesperson),
                        _money(o.expected_revenue),
                    ]
                    for o in lost
                ],
                preamble=preamble,
            ),
        ],
    )


def targets_vs_won(db: Session, company_id: UUID, f: ReportFilters) -> ReportData:
    """Each salesperson's monthly target against what they won that month,
    for the months in the period (this month when none is given)."""
    f.check()
    date_from = f.date_from or month_start(date.today())
    date_to = f.date_to or month_end(date.today())
    q = db.query(CrmTarget).filter(
        CrmTarget.company_id == company_id,
        CrmTarget.month >= month_start(date_from),
        CrmTarget.month <= month_start(date_to),
    )
    if not f.read_all:
        q = q.filter(CrmTarget.user_id == f.user_id)
    if f.salesperson_id:
        q = q.filter(CrmTarget.user_id == f.salesperson_id)
    targets = q.order_by(CrmTarget.month, CrmTarget.user_id).all()
    won_rows = (
        _scoped(
            db,
            company_id,
            ReportFilters(
                user_id=f.user_id, read_all=f.read_all, salesperson_id=f.salesperson_id
            ),
        )
        .filter(
            CrmOpportunity.state == CrmOpportunityState.won,
            CrmOpportunity.won_at
            >= datetime.combine(
                month_start(date_from), datetime.min.time(), tzinfo=UTC
            ),
            CrmOpportunity.won_at
            < datetime.combine(
                month_end(date_to) + timedelta(days=1), datetime.min.time(), tzinfo=UTC
            ),
        )
        .all()
    )
    won: dict[tuple[UUID | None, date], Decimal] = {}
    for o in won_rows:
        key = (o.salesperson_id, month_start(o.won_at.date()))
        won[key] = won.get(key, Decimal(0)) + Decimal(o.expected_revenue or 0)
    rows: list[list[Any]] = []
    total_target = Decimal(0)
    total_won = Decimal(0)
    for t in targets:
        got = won.get((t.user_id, t.month), Decimal(0))
        total_target += Decimal(t.amount)
        total_won += got
        rows.append(
            [
                t.month,
                _user_name(t.user),
                _money(t.amount),
                _money(got),
                _pct(got, t.amount),
            ]
        )
    rows.append(
        [
            "All",
            "Everyone with a target",
            _money(total_target),
            _money(total_won),
            _pct(total_won, total_target),
        ]
    )
    return ReportData(
        title="Targets vs Won",
        sheets=[
            Sheet(
                name="Targets",
                headers=[
                    "Month",
                    "Salesperson",
                    "Target",
                    "Won revenue",
                    "Attainment %",
                ],
                rows=rows,
                preamble=ReportFilters(
                    date_from=month_start(date_from),
                    date_to=month_end(date_to),
                    salesperson_id=f.salesperson_id,
                    team_id=None,
                    user_id=f.user_id,
                    read_all=f.read_all,
                ).preamble(db, company_id),
            )
        ],
    )


# ── Data ──────────────────────────────────────────────────────────────────────


def opportunities_export(db: Session, company_id: UUID, f: ReportFilters) -> ReportData:
    """Every opportunity created in the period, every column — the sheet to
    pivot in Excel the way Odoo's analysis views were pivoted."""
    f.check()
    opps = (
        _in_window(_scoped(db, company_id, f), CrmOpportunity.created_at, f)
        .order_by(CrmOpportunity.created_at.desc())
        .all()
    )
    rows = [
        [
            o.name,
            STATE_LABELS[o.state],
            o.stage.name if o.stage else None,
            o.partner.name if o.partner else None,
            o.contact_name,
            o.email,
            o.phone,
            _user_name(o.salesperson),
            o.team.name if o.team else None,
            _money(o.expected_revenue),
            Decimal(o.probability or 0).quantize(Decimal("0.1")),
            _weighted(o),
            o.priority,
            o.expected_close_on,
            _as_date(o.created_at),
            _as_date(o.won_at),
            _as_date(o.lost_at),
            o.lost_reason.name if o.lost_reason else None,
            ", ".join(t.name for t in o.tags) or None,
            o.source,
            o.referred_by,
            ", ".join(q.name for q in o.quotations if q.name) or None,
        ]
        for o in opps
    ]
    return ReportData(
        title="Opportunities",
        sheets=[
            Sheet(
                name="Opportunities",
                headers=[
                    "Opportunity",
                    "Status",
                    "Stage",
                    "Customer",
                    "Contact",
                    "Email",
                    "Phone",
                    "Salesperson",
                    "Team",
                    "Expected revenue",
                    "Probability %",
                    "Weighted revenue",
                    "Priority",
                    "Expected closing",
                    "Created",
                    "Won on",
                    "Lost on",
                    "Lost reason",
                    "Tags",
                    "Source",
                    "Referred by",
                    "Quotations",
                ],
                rows=rows,
                preamble=f.preamble(db, company_id),
            )
        ],
    )


# ── Activities (Odoo's Activity Analysis, now that Chatter has them) ─────────


def activity_analysis(db: Session, company_id: UUID, f: ReportFilters) -> ReportData:
    """Activities on the pipeline's deals: per type, what was scheduled and
    finished in the period, and what is open and overdue now. Reads
    ``chatter``'s activities for the opportunities the caller may see — the
    allowed direction (``crm`` imports ``chatter``)."""
    from api.v1.chatter.models import ActivityStatus, ChatterActivity

    f.check()
    opps = {
        oid: name
        for oid, name in _scoped(db, company_id, f)
        .with_entities(CrmOpportunity.id, CrmOpportunity.name)
        .all()
    }
    acts = (
        db.query(ChatterActivity)
        .filter(
            ChatterActivity.company_id == company_id,
            ChatterActivity.res_model == "crm_opportunities",
            ChatterActivity.res_id.in_(list(opps)),
        )
        .all()
        if opps
        else []
    )
    start, end = _bounds(f)

    def in_window(ts: datetime | None) -> bool:
        if ts is None:
            return False
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        return (start is None or ts >= start) and (end is None or ts < end)

    today = date.today()
    per_type: dict[str, dict[str, int]] = {}
    listed: list[ChatterActivity] = []
    for a in acts:
        name = a.activity_type.name if a.activity_type else "Activity"
        b = per_type.setdefault(
            name, {"scheduled": 0, "done": 0, "cancelled": 0, "open": 0, "overdue": 0}
        )
        scheduled = in_window(a.created_at)
        if scheduled:
            b["scheduled"] += 1
        if a.status == ActivityStatus.done and in_window(a.done_at):
            b["done"] += 1
        if a.status == ActivityStatus.cancelled and in_window(a.cancelled_at):
            b["cancelled"] += 1
        if a.status == ActivityStatus.planned:
            b["open"] += 1
            if a.due_on < today:
                b["overdue"] += 1
        if scheduled or a.status == ActivityStatus.planned:
            listed.append(a)
    rows: list[list[Any]] = [
        [name, b["scheduled"], b["done"], b["cancelled"], b["open"], b["overdue"]]
        for name, b in sorted(per_type.items())
    ]
    rows.append(
        [
            "All types",
            sum(b["scheduled"] for b in per_type.values()),
            sum(b["done"] for b in per_type.values()),
            sum(b["cancelled"] for b in per_type.values()),
            sum(b["open"] for b in per_type.values()),
            sum(b["overdue"] for b in per_type.values()),
        ]
    )

    def state(a: ChatterActivity) -> str:
        if a.status == ActivityStatus.done:
            return "Done"
        if a.status == ActivityStatus.cancelled:
            return "Cancelled"
        return (
            "Overdue"
            if a.due_on < today
            else ("Today" if a.due_on == today else "Planned")
        )

    listed.sort(key=lambda a: (a.status != ActivityStatus.planned, a.due_on))
    preamble = f.preamble(db, company_id)
    return ReportData(
        title="Activity Analysis",
        sheets=[
            Sheet(
                name="By type",
                headers=[
                    "Type",
                    "Scheduled",
                    "Done",
                    "Cancelled",
                    "Open now",
                    "Overdue now",
                ],
                rows=rows,
                preamble=preamble,
            ),
            Sheet(
                name="Activities",
                headers=[
                    "Opportunity",
                    "Type",
                    "Summary",
                    "Assigned to",
                    "Due",
                    "State",
                    "Done on",
                    "Feedback",
                ],
                rows=[
                    [
                        opps.get(a.res_id),
                        a.activity_type.name if a.activity_type else None,
                        a.summary,
                        _user_name(a.assignee),
                        a.due_on,
                        state(a),
                        _as_date(a.done_at),
                        a.feedback,
                    ]
                    for a in listed
                ],
                preamble=preamble,
            ),
        ],
    )


# ── Registry ──────────────────────────────────────────────────────────────────

REPORTS: dict[str, ReportSpec] = {
    spec.key: spec
    for spec in (
        ReportSpec(
            key="pipeline-by-stage",
            title="Pipeline by Stage",
            description="What is open now in each stage: count, value, weighted value, days sitting there.",
            build=pipeline_by_stage,
            dates=False,
            section="pipeline",
        ),
        ReportSpec(
            key="forecast",
            title="Forecast by Closing Month",
            description="Open opportunities by the month they are expected to close.",
            build=forecast,
            dates=False,
            section="pipeline",
        ),
        ReportSpec(
            key="pipeline-by-salesperson",
            title="Pipeline by Salesperson",
            description="Each salesperson's open pipeline, and what they won and lost in the period.",
            build=pipeline_by_salesperson,
            section="pipeline",
        ),
        ReportSpec(
            key="won-lost-by-month",
            title="Won and Lost by Month",
            description="Deals won and lost each month, the win ratio and how long the won ones took.",
            build=won_lost_by_month,
            section="outcomes",
        ),
        ReportSpec(
            key="lost-reasons",
            title="Lost Reasons",
            description="Why deals were lost in the period, and the deals behind each reason.",
            build=lost_reasons,
            section="outcomes",
        ),
        ReportSpec(
            key="targets",
            title="Targets vs Won",
            description="Each salesperson's monthly target against what they won.",
            build=targets_vs_won,
            section="outcomes",
        ),
        ReportSpec(
            key="activities",
            title="Activity Analysis",
            description="Calls, emails, meetings and to-dos scheduled and finished on deals in the period, and what is open and overdue now.",
            build=activity_analysis,
            section="outcomes",
        ),
        ReportSpec(
            key="opportunities",
            title="Opportunities",
            description="Every opportunity created in the period, every column — for a pivot of your own.",
            build=opportunities_export,
            section="data",
        ),
    )
}


def spec_for(key: str) -> ReportSpec:
    spec = REPORTS.get(key)
    if spec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Report not found"
        )
    return spec


def json_cell(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


__all__ = ["REPORTS", "ReportFilters", "ReportSpec", "json_cell", "spec_for"]
