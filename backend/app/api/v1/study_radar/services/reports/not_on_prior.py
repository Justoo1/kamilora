"""What changed since the last run (spec 7).

Two questions finance asks at every period end, and the legacy system could
answer neither without opening last month's spreadsheet:

* Which studies were on the prior run and are **not** on this one — completed,
  cancelled, or quietly dropped out of scope.
* Which are new since then.

Both read ``sr_recognition_snapshot`` rather than recomputing, which is the
reason snapshots are rows. A prior run's figures are what that run *said*, and
recomputing them against today's milestone dates would answer a different
question — one nobody asked.
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from ...models import RecognitionSnapshot, ReportRun, ReportStatus, ReportType
from .base import ReportData, Sheet

ZERO = Decimal("0.00")

HEADERS = [
    "Study Number",
    "Title",
    "Status (then)",
    "Currency",
    "Study Value",
    "Recognised",
    "Invoiced",
    "Variance",
]

MOVED_HEADERS = [
    "Study Number",
    "Title",
    "Recognised (prior)",
    "Recognised (now)",
    "Movement",
    "Invoiced (prior)",
    "Invoiced (now)",
]


def _latest_snapshot_run(
    db: Session, *, company_id: UUID, before_run_id: UUID | None
) -> ReportRun | None:
    """The most recent successful WIP run, optionally before a given one.

    Only WIP runs file snapshots, so only they can be compared against.
    """
    query = db.query(ReportRun).filter(
        ReportRun.company_id == company_id,
        ReportRun.report_type == ReportType.wip_deferred_revenue,
        ReportRun.status == ReportStatus.succeeded,
    )
    if before_run_id is not None:
        anchor = db.query(ReportRun).filter(ReportRun.id == before_run_id).first()
        if anchor is not None:
            query = query.filter(ReportRun.requested_at < anchor.requested_at)
    return query.order_by(ReportRun.requested_at.desc()).first()


def _snapshots(db: Session, run_id: UUID) -> dict[UUID, RecognitionSnapshot]:
    rows = (
        db.query(RecognitionSnapshot)
        .filter(RecognitionSnapshot.report_run_id == run_id)
        .all()
    )
    return {row.study_id: row for row in rows}


def _row(snapshot: RecognitionSnapshot) -> list:
    return [
        snapshot.study_number,
        snapshot.study_title,
        snapshot.status_code,
        snapshot.currency,
        snapshot.study_value,
        snapshot.revenue_recognized,
        snapshot.revenue_invoiced,
        snapshot.revenue_variance,
    ]


def build(db: Session, *, company_id: UUID, params: dict) -> ReportData:
    """Compare two filed runs.

    ``params`` takes ``current_run_id`` and optionally ``prior_run_id``; if the
    prior is omitted, the run immediately before the current one is used. Both
    are ids of runs that already exist, so nothing here recomputes anything and
    the output cannot drift.
    """
    as_of = date_type.fromisoformat(params["as_of_date"])
    current_run_id = params.get("current_run_id")

    current_run = (
        db.query(ReportRun)
        .filter(ReportRun.id == current_run_id, ReportRun.company_id == company_id)
        .first()
        if current_run_id
        else _latest_snapshot_run(db, company_id=company_id, before_run_id=None)
    )

    if current_run is None:
        return ReportData(
            title=f"Not on prior run — {as_of.isoformat()}",
            sheets=[
                Sheet(
                    name="Nothing to compare",
                    headers=["Message"],
                    rows=[
                        [
                            "No WIP & Deferred Revenue run has been filed yet, so "
                            "there is nothing to compare against."
                        ]
                    ],
                )
            ],
            row_count=0,
        )

    prior_run_id = params.get("prior_run_id") or (
        current_run.previous_run_id
        or getattr(
            _latest_snapshot_run(
                db, company_id=company_id, before_run_id=current_run.id
            ),
            "id",
            None,
        )
    )

    current = _snapshots(db, current_run.id)
    prior = _snapshots(db, prior_run_id) if prior_run_id else {}

    dropped = [prior[sid] for sid in prior.keys() - current.keys()]
    added = [current[sid] for sid in current.keys() - prior.keys()]
    both = current.keys() & prior.keys()

    moved = []
    for study_id in both:
        now, then = current[study_id], prior[study_id]
        movement = Decimal(now.revenue_recognized) - Decimal(then.revenue_recognized)
        if movement == ZERO:
            continue
        moved.append(
            [
                now.study_number,
                now.study_title,
                then.revenue_recognized,
                now.revenue_recognized,
                movement,
                then.revenue_invoiced,
                now.revenue_invoiced,
            ]
        )

    dropped.sort(key=lambda s: (s.study_number or "", s.study_title or ""))
    added.sort(key=lambda s: (s.study_number or "", s.study_title or ""))
    moved.sort(key=lambda r: (r[0] or "", r[1] or ""))

    prior_run = (
        db.query(ReportRun).filter(ReportRun.id == prior_run_id).first()
        if prior_run_id
        else None
    )
    preamble = [
        f"This run: {current_run.requested_at:%Y-%m-%d %H:%M} ({current_run.id})",
        (
            f"Prior run: {prior_run.requested_at:%Y-%m-%d %H:%M} ({prior_run.id})"
            if prior_run is not None
            else "Prior run: none — every study below is shown as new"
        ),
    ]

    return ReportData(
        title=f"Not on prior run — {as_of.isoformat()}",
        sheets=[
            Sheet(
                name="Dropped off",
                headers=HEADERS,
                preamble=preamble,
                rows=[_row(s) for s in dropped],
            ),
            Sheet(
                name="New this run",
                headers=HEADERS,
                rows=[_row(s) for s in added],
            ),
            Sheet(name="Moved", headers=MOVED_HEADERS, rows=moved),
        ],
        row_count=len(dropped),
    )
