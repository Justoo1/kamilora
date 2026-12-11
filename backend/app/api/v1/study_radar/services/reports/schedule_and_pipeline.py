"""The schedule and pipeline reports (spec 7).

Four reports that share a shape — a filtered list of studies with dates and
money on it — and therefore share a file:

* **Master Study Schedule** — what is running and when. The legacy PDF has been
  broken for months: it calls ``get_sorted_test_substances``, which is commented
  out. Nobody noticed, which says something about how often a report that times
  out gets run.
* **Predicted revenue** — what is expected to be recognised in a window, by
  study. Built from the same engine as the WIP report rather than its own
  arithmetic.
* **Predicted quotation sent** — the pipeline: studies quoted but not yet won,
  with the value at stake.
* **Study financial** — one study in full, for a sponsor conversation.

Every builder takes only ``(db, company_id, params)``. None reads the clock:
``as_of_date`` is the only "now" any of them has (spec 9.6).
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session, selectinload

from ...models import (
    ReferenceValue,
    Study,
    StudyMilestone,
    StudyState,
    StudyStatus,
)
from .base import ReportData, Sheet

ZERO = Decimal("0.00")

#: Quoted but not yet won. The pipeline, in the business's terms.
PIPELINE_STATES = (StudyState.negotiation, StudyState.blue_sky)


def _labels(db: Session, *, company_id: UUID) -> dict[UUID, str]:
    return {
        row_id: label
        for row_id, label in db.query(ReferenceValue.id, ReferenceValue.label).filter(
            ReferenceValue.company_id == company_id
        )
    }


def _status_names(db: Session, *, company_id: UUID) -> dict[UUID, str]:
    return {
        status_id: name
        for status_id, name in db.query(StudyStatus.id, StudyStatus.name).filter(
            StudyStatus.company_id == company_id
        )
    }


# ── Master Study Schedule ─────────────────────────────────────────────────────

MSS_HEADERS = [
    "Study Number",
    "Title",
    "Status",
    "Species",
    "Study Director",
    "GLP",
    "Estimated Initiation",
    "Initiated",
    "In-life End",
    "Draft Report Due",
    "Completed",
]


def build_master_study_schedule(
    db: Session, *, company_id: UUID, params: dict
) -> ReportData:
    """Every study that is running, with the dates that matter.

    ``archived_only`` is the spec's archived variant, carried as a params flag
    rather than as a separate report type: it is the same query with a different
    filter, and two report types would be two places to fix a column.
    """
    as_of = date_type.fromisoformat(params["as_of_date"])
    archived_only = bool(params.get("archived_only", False))

    query = (
        db.query(Study)
        .options(
            selectinload(Study.schedule),
            selectinload(Study.design),
        )
        .filter(Study.company_id == company_id)
    )
    if archived_only:
        query = query.filter(Study.state == StudyState.completed)
    else:
        query = query.filter(
            Study.is_active.is_(True),
            Study.state.notin_(
                [StudyState.completed, StudyState.cancelled, StudyState.new]
            ),
        )

    studies = query.order_by(Study.study_number, Study.title).all()
    labels = _labels(db, company_id=company_id)
    statuses = _status_names(db, company_id=company_id)

    rows = []
    for study in studies:
        # The legacy report excluded these but recomputed the flag on read, so a
        # study could vanish from the schedule between two runs of the same day.
        if study.schedule is not None and study.schedule.is_exclude_from_mss:
            continue
        design = study.design
        schedule = study.schedule
        rows.append(
            [
                study.study_number,
                study.title,
                statuses.get(study.status_id),
                labels.get(design.species_id) if design else None,
                str(study.study_director_id) if study.study_director_id else None,
                "GLP" if study.is_glp else "Non GLP",
                schedule.date_estimated_initiated if schedule else None,
                schedule.date_initiated if schedule else None,
                schedule.date_in_life_end if schedule else None,
                schedule.draft_report_due_date if schedule else None,
                schedule.date_completed if schedule else None,
            ]
        )

    return ReportData(
        title=f"Master Study Schedule — {as_of.isoformat()}",
        sheets=[
            Sheet(
                name="Schedule",
                headers=MSS_HEADERS,
                preamble=[
                    f"Master Study Schedule as of {as_of.isoformat()}",
                    "Archived studies only" if archived_only else "Active studies",
                ],
                rows=rows,
            )
        ],
        row_count=len(rows),
    )


# ── Predicted revenue ─────────────────────────────────────────────────────────

PREDICTED_HEADERS = [
    "Study Number",
    "Title",
    "Currency",
    "Study Value",
    "% Complete (start)",
    "% Complete (end)",
    "Recognised (start)",
    "Recognised (end)",
    "Predicted in window",
]


def build_predicted_revenue(
    db: Session, *, company_id: UUID, params: dict
) -> ReportData:
    """What a window is expected to earn, study by study.

    The difference between recognised at the start of the window and at the end,
    computed twice through the same engine the WIP report uses. Predicting with
    separate arithmetic is how the legacy predicted and actual figures came to
    disagree by amounts nobody could account for.
    """
    from .. import financials as financials_service

    window_start = date_type.fromisoformat(
        params.get("window_start") or params["as_of_date"]
    )
    window_end = date_type.fromisoformat(
        params.get("window_end") or params["as_of_date"]
    )

    studies = (
        db.query(Study)
        .options(selectinload(Study.financials))
        .filter(
            Study.company_id == company_id,
            Study.is_active.is_(True),
            Study.state.notin_(
                [StudyState.new, StudyState.negotiation, StudyState.cancelled]
            ),
        )
        .order_by(Study.study_number, Study.title)
        .all()
    )

    rows = []
    total = ZERO
    for study in studies:
        at_start = financials_service.get_study_revenue(
            db, study.id, company_id=company_id, as_of=window_start
        )
        at_end = financials_service.get_study_revenue(
            db, study.id, company_id=company_id, as_of=window_end
        )
        predicted = at_end.revenue_recognized - at_start.revenue_recognized
        if predicted == ZERO:
            continue
        rows.append(
            [
                study.study_number,
                study.title,
                study.financials.currency if study.financials else "USD",
                at_end.study_value,
                at_start.percent_complete,
                at_end.percent_complete,
                at_start.revenue_recognized,
                at_end.revenue_recognized,
                predicted,
            ]
        )
        total += predicted

    return ReportData(
        title=f"Predicted revenue — {window_start} to {window_end}",
        sheets=[
            Sheet(
                name="Predicted",
                headers=PREDICTED_HEADERS,
                preamble=[
                    f"Predicted revenue from {window_start} to {window_end}",
                    f"Total predicted: {total}",
                ],
                rows=rows,
            )
        ],
        row_count=len(rows),
    )


# ── Predicted quotation sent ──────────────────────────────────────────────────

PIPELINE_HEADERS = [
    "Study Number",
    "Title",
    "State",
    "Sponsor",
    "Currency",
    "Quoted Value",
    "Costing Requested",
    "Costing Provided",
    "Estimated Initiation",
]


def build_predicted_quotation_sent(
    db: Session, *, company_id: UUID, params: dict
) -> ReportData:
    """The pipeline: quoted but not yet won, with the value at stake."""
    as_of = date_type.fromisoformat(params["as_of_date"])

    studies = (
        db.query(Study)
        .options(selectinload(Study.financials), selectinload(Study.schedule))
        .filter(
            Study.company_id == company_id,
            Study.is_active.is_(True),
            Study.state.in_(PIPELINE_STATES),
        )
        .order_by(Study.study_number, Study.title)
        .all()
    )

    rows = []
    total = ZERO
    for study in studies:
        value = (
            Decimal(study.financials.base_study_value or 0)
            if study.financials
            else ZERO
        )
        schedule = study.schedule
        rows.append(
            [
                study.study_number,
                study.title,
                study.state.value,
                str(study.sponsor_id) if study.sponsor_id else None,
                study.financials.currency if study.financials else "USD",
                value,
                schedule.date_costing_requested if schedule else None,
                schedule.date_costing_provided if schedule else None,
                schedule.date_estimated_initiated if schedule else None,
            ]
        )
        total += value

    return ReportData(
        title=f"Predicted quotation sent — {as_of.isoformat()}",
        sheets=[
            Sheet(
                name="Pipeline",
                headers=PIPELINE_HEADERS,
                preamble=[
                    f"Pipeline as of {as_of.isoformat()}",
                    f"Total quoted value: {total}",
                ],
                rows=rows,
            )
        ],
        row_count=len(rows),
    )


# ── Study financial ───────────────────────────────────────────────────────────


def build_study_financial(db: Session, *, company_id: UUID, params: dict) -> ReportData:
    """One study in full: value, revenue, billing, advances and milestones.

    ``params["study_id"]`` names it. Built for a sponsor conversation, so every
    figure it shows is one the sponsor could reasonably ask about.
    """
    from .. import advances as advances_service
    from .. import financials as financials_service
    from .. import invoice_schedule as schedule_service

    as_of = date_type.fromisoformat(params["as_of_date"])
    study_id = UUID(str(params["study_id"]))

    study = (
        db.query(Study)
        .options(selectinload(Study.financials))
        .filter(Study.id == study_id, Study.company_id == company_id)
        .first()
    )
    if study is None:
        return ReportData(
            title="Study financial",
            sheets=[
                Sheet(
                    name="Not found",
                    headers=["Message"],
                    rows=[["That study is not in this company."]],
                )
            ],
            row_count=0,
        )

    revenue = financials_service.get_study_revenue(
        db, study.id, company_id=company_id, as_of=as_of
    )
    currency = study.financials.currency if study.financials else "USD"
    base_value = (
        Decimal(study.financials.base_study_value or 0) if study.financials else ZERO
    )
    unapplied = advances_service.unapplied_balance(db, study.id, company_id=company_id)

    summary = Sheet(
        name="Summary",
        headers=["Measure", "Amount"],
        preamble=[
            f"{study.study_number or 'Unnumbered'} — {study.title}",
            f"As of {as_of.isoformat()} ({currency})",
        ],
        rows=[
            ["Base study value", base_value],
            ["Change orders", revenue.study_value - base_value],
            ["Study value", revenue.study_value],
            ["Percent complete", revenue.percent_complete],
            ["Revenue recognised", revenue.revenue_recognized],
            ["Revenue invoiced", revenue.revenue_invoiced],
            ["Variance", revenue.revenue_variance],
            ["WIP (earned, unbilled)", revenue.wip],
            ["Deferred (billed, unearned)", revenue.deferred],
            ["Unapplied advances (money held)", unapplied],
        ],
    )

    containers = schedule_service.list_containers(
        db, company_id=company_id, study_id=study.id
    )
    billing = Sheet(
        name="Billing schedule",
        headers=["Stage", "%", "Amount", "Invoiced", "Period start", "Period end"],
        rows=[
            [
                c.name,
                c.percentage,
                c.amount_to_invoice,
                "Yes" if c.invoice_id else ("Ready" if c.needs_invoicing else "No"),
                c.start_date,
                c.completion_date,
            ]
            for c in containers
        ],
    )

    milestones = (
        db.query(StudyMilestone)
        .filter(
            StudyMilestone.study_id == study.id,
            StudyMilestone.company_id == company_id,
        )
        .order_by(StudyMilestone.sequence)
        .all()
    )
    statuses = _status_names(db, company_id=company_id)
    schedule_sheet = Sheet(
        name="Milestones",
        headers=[
            "Status",
            "Estimated start",
            "Estimated completion",
            "Actual start",
            "Actual completion",
        ],
        rows=[
            [
                statuses.get(m.status_id),
                m.date_estimated_start,
                m.date_estimated_completion,
                m.date_actual_start,
                m.date_actual_completion,
            ]
            for m in milestones
        ],
    )

    return ReportData(
        title=f"Study financial — {study.study_number or study.title}",
        sheets=[summary, billing, schedule_sheet],
        row_count=len(containers),
    )
