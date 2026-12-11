"""WIP & Deferred Revenue, and the snapshots it files (spec 7, 9.2).

The report finance actually runs at a period end: for every active study, what
has been earned, what has been billed, and the gap between them — WIP where the
work is ahead of the billing, deferred where the billing is ahead of the work.

Two things make this different from the legacy version beyond the corrected
arithmetic:

* **It files snapshots.** Every row is also written to
  ``sr_recognition_snapshot`` and never updated again, so "what did the March
  report say" has an answer that survives the studies moving on. The legacy
  report produced a spreadsheet and nothing else, so reconciling one month
  against the next meant finding last month's file.
* **The unapplied advance balance sits beside the deferred figure.** They are
  different facts — one is inferred from the variance, the other is money
  actually held (spec 9.3) — and showing them together is how a reviewer sees
  when they disagree.
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session, selectinload

from ...domain.revenue import compute_revenue
from ...models import ReportRun, Study, StudyState, StudyStatus
from .base import ReportData, Sheet

ZERO = Decimal("0.00")

#: A study is on this report when it has money in play -- an agreed value, or
#: something recognised or invoiced against it.
#:
#: Deliberately NOT a lifecycle-state filter. Excluding `new` and `negotiation`
#: reads sensibly (an enquiry has earned nothing) right up until a study is
#: sitting in the wrong state with real work recorded against it, at which point
#: a state filter silently drops a live number from a finance report. That is
#: the class of defect this rewrite exists to remove, so the test is on the
#: money rather than on the label.
#:
#: `cancelled` studies stay in: the work stopped, but anything already invoiced
#: still has to be credited, and a row showing that is the point.

HEADERS = [
    "Study Number",
    "Title",
    "Status",
    "Currency",
    "Study Value",
    "Base Value",
    "% Complete",
    "Recognised",
    "Recognised (base only)",
    "Invoiced",
    "Variance",
    "WIP",
    "Deferred",
    "Unapplied Advances",
]


def _rows_for(
    db: Session, *, company_id: UUID, as_of: date_type, include_archived: bool
):
    """Compute every study's position as of a date.

    Goes through ``services/financials.py`` rather than reimplementing the
    arithmetic: a report that computed revenue its own way is how the legacy
    numbers came to disagree with the study screen's.
    """
    from .. import advances as advances_service
    from .. import financials as financials_service

    query = (
        db.query(Study)
        .options(selectinload(Study.financials))
        .filter(Study.company_id == company_id, Study.is_active.is_(True))
    )
    if not include_archived:
        # An archived study has stopped moving; its figures are already filed on
        # the run that covered its last active period.
        query = query.filter(Study.state != StudyState.completed)

    studies = query.order_by(Study.study_number, Study.title).all()
    if not studies:
        return []

    status_codes = {
        status_id: code
        for status_id, code in db.query(StudyStatus.id, StudyStatus.code).filter(
            StudyStatus.company_id == company_id
        )
    }
    balances = advances_service.unapplied_balances_for(
        db, [s.id for s in studies], company_id=company_id
    )

    results = []
    for study in studies:
        revenue = financials_service.get_study_revenue(
            db, study.id, company_id=company_id, as_of=as_of
        )
        base_value = (
            Decimal(study.financials.base_study_value or 0)
            if study.financials
            else ZERO
        )
        # What the base value alone would have earned at the same percentage --
        # the figure the legacy report showed beside the total, so change-order
        # revenue can be told apart from the original award.
        base_only = compute_revenue(
            study_value=base_value,
            percent_complete=revenue.percent_complete,
            invoiced_total=ZERO,
        ).revenue_recognized

        # Nothing agreed, nothing earned, nothing billed: an enquiry, and a row
        # of zeroes finance would have to scroll past.
        if (
            revenue.study_value == ZERO
            and revenue.revenue_recognized == ZERO
            and revenue.revenue_invoiced == ZERO
        ):
            continue

        results.append(
            {
                "study": study,
                "status_code": status_codes.get(study.status_id),
                "currency": study.financials.currency if study.financials else "USD",
                "base_study_value": base_value,
                "base_revenue_recognized": base_only,
                "revenue": revenue,
                "unapplied": balances.get(study.id, ZERO),
            }
        )
    return results


def build(db: Session, *, company_id: UUID, params: dict) -> ReportData:
    """The report, as data.

    ``as_of_date`` is required and comes from ``params`` -- nothing here reads
    the clock, which is what makes the same run twice produce identical bytes
    (spec 9.6).
    """
    as_of = date_type.fromisoformat(params["as_of_date"])
    include_archived = bool(params.get("include_archived", False))

    computed = _rows_for(
        db, company_id=company_id, as_of=as_of, include_archived=include_archived
    )

    rows = []
    totals = dict.fromkeys(
        ("value", "recognised", "invoiced", "wip", "deferred", "advances"), ZERO
    )
    for item in computed:
        study = item["study"]
        revenue = item["revenue"]
        rows.append(
            [
                study.study_number,
                study.title,
                item["status_code"],
                item["currency"],
                revenue.study_value,
                item["base_study_value"],
                revenue.percent_complete,
                revenue.revenue_recognized,
                item["base_revenue_recognized"],
                revenue.revenue_invoiced,
                revenue.revenue_variance,
                revenue.wip,
                revenue.deferred,
                item["unapplied"],
            ]
        )
        totals["value"] += revenue.study_value
        totals["recognised"] += revenue.revenue_recognized
        totals["invoiced"] += revenue.revenue_invoiced
        totals["wip"] += revenue.wip
        totals["deferred"] += revenue.deferred
        totals["advances"] += item["unapplied"]

    summary = Sheet(
        name="Summary",
        headers=["Measure", "Amount"],
        preamble=[f"WIP & Deferred Revenue as of {as_of.isoformat()}"],
        rows=[
            ["Studies", len(rows)],
            ["Total study value", totals["value"]],
            ["Revenue recognised", totals["recognised"]],
            ["Revenue invoiced", totals["invoiced"]],
            ["WIP (earned, unbilled)", totals["wip"]],
            ["Deferred (billed, unearned)", totals["deferred"]],
            # Beside the inferred figure on purpose: the two answer different
            # questions, and a gap between them is worth a look.
            ["Unapplied advances (money held)", totals["advances"]],
        ],
    )
    detail = Sheet(
        name="Detail",
        headers=HEADERS,
        preamble=[
            f"WIP & Deferred Revenue as of {as_of.isoformat()}",
            "Archived studies included" if include_archived else "Active studies only",
        ],
        rows=rows,
    )

    return ReportData(
        title=f"WIP & Deferred Revenue — {as_of.isoformat()}",
        sheets=[detail, summary],
        row_count=len(rows),
    )


def file_snapshots(
    db: Session, run: ReportRun, *, company_id: UUID, params: dict
) -> int:
    """Freeze this run's figures into ``sr_recognition_snapshot`` (spec 9.2).

    Written once and never updated. ``compute`` runs a second time rather than
    being threaded through from ``build`` -- the two are deliberately
    independent, so a snapshot cannot be corrupted by a formatting change in the
    report, and the reproducibility test can compare them against each other.
    """
    from ...models import RecognitionSnapshot

    as_of = date_type.fromisoformat(params["as_of_date"])
    computed = _rows_for(
        db,
        company_id=company_id,
        as_of=as_of,
        include_archived=bool(params.get("include_archived", False)),
    )

    for item in computed:
        study = item["study"]
        revenue = item["revenue"]
        db.add(
            RecognitionSnapshot(
                company_id=company_id,
                report_run_id=run.id,
                study_id=study.id,
                as_of_date=as_of,
                # Copied rather than joined: the point of a snapshot is that it
                # still reads correctly after the study is renamed or renumbered.
                study_number=study.study_number,
                study_title=study.title,
                status_code=item["status_code"],
                currency=item["currency"],
                study_value=revenue.study_value,
                base_study_value=item["base_study_value"],
                percent_complete=revenue.percent_complete,
                revenue_recognized=revenue.revenue_recognized,
                base_revenue_recognized=item["base_revenue_recognized"],
                revenue_invoiced=revenue.revenue_invoiced,
                revenue_variance=revenue.revenue_variance,
                unapplied_advance_balance=item["unapplied"],
            )
        )
    return len(computed)
