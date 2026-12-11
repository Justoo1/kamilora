"""Celery tasks for Study Radar (spec 7, 9.6).

Reports run out of the request. The legacy module built entire workbooks
inline, which is why the Master Study Schedule timed out often enough that
people stopped running it — and why nobody noticed it had been broken for
months.

The task is deliberately thin: all the work is in
``services/report_runs.execute``, which takes a session and records its own
outcome. That keeps the report path testable without a broker, and means a run
that fails does so the same way whether it was executed by a worker or inline.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from celery import shared_task
from sqlalchemy.orm import Session

from core.db import SessionLocal

from .models import ReportFormat, ReportRun, ReportStatus, ReportType
from .services import report_runs

logger = logging.getLogger(__name__)


@shared_task(name="study_radar.run_report")
def run_report(run_id: str, company_id: str) -> dict:
    """Execute one queued report run.

    Never retries. ``execute`` catches its own failures and writes them onto the
    run, so a retry would repeat work that already failed deterministically —
    a report fails on its data, not on transient luck.
    """
    db: Session = SessionLocal()
    try:
        run = report_runs.execute(db, UUID(run_id), company_id=UUID(company_id))
        return {
            "run_id": run_id,
            "status": run.status.value,
            "row_count": run.row_count,
            "error": run.error_message,
        }
    finally:
        db.close()


@shared_task(name="study_radar.nightly_wip_snapshot")
def nightly_wip_snapshot() -> dict:
    """File a WIP & Deferred Revenue run for every company, as of yesterday.

    The delta sheets only mean something if there is a prior run to compare
    against, and asking somebody to remember to run one every night is how the
    comparison ends up spanning three weeks.

    **As of yesterday, not today.** A snapshot taken at 02:00 that claimed to be
    "as of today" would freeze a day that has not happened yet, and tomorrow's
    run would disagree with it for reasons nobody could explain.
    """
    from api.v1.company.models import Company

    db: Session = SessionLocal()
    filed: list[dict] = []
    try:
        as_of = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
        for company in db.query(Company).all():
            try:
                run = ReportRun(
                    company_id=company.id,
                    report_type=ReportType.wip_deferred_revenue,
                    params={"as_of_date": as_of},
                    status=ReportStatus.pending,
                    requested_by_id=None,  # system
                    output_format=ReportFormat.xlsx,
                    previous_run_id=getattr(
                        report_runs._previous_run(
                            db,
                            company_id=company.id,
                            report_type=ReportType.wip_deferred_revenue,
                        ),
                        "id",
                        None,
                    ),
                )
                db.add(run)
                db.commit()
                db.refresh(run)

                executed = report_runs.execute(db, run.id, company_id=company.id)
                filed.append(
                    {
                        "company_id": str(company.id),
                        "run_id": str(executed.id),
                        "status": executed.status.value,
                    }
                )
            except Exception:
                # One company's bad data must not stop the rest being filed.
                db.rollback()
                logger.exception(
                    "study_radar nightly WIP snapshot failed for company %s",
                    company.id,
                )
        return {"as_of": as_of, "runs": filed}
    finally:
        db.close()


@shared_task(name="study_radar.nightly_wip_posting")
def nightly_wip_posting() -> dict:
    """Rebalance WIP & deferred-revenue postings for every company, as of
    yesterday — same "as of yesterday, not today" discipline as
    ``nightly_wip_snapshot`` above, and run a few minutes after it so the
    snapshot and the posting for the same night agree on which day they're
    describing.

    A company with `sr_wip_settings` left unconfigured is not an error here:
    ``rebalance_all`` already reports it as "skipped" per study rather than
    raising, so this task's own try/except is only for something genuinely
    unexpected.
    """
    from api.v1.company.models import Company

    from .services import wip_posting

    db: Session = SessionLocal()
    results: list[dict] = []
    try:
        as_of = datetime.now(UTC).date() - timedelta(days=1)
        for company in db.query(Company).all():
            try:
                outcomes = wip_posting.rebalance_all(
                    db, company_id=company.id, as_of=as_of
                )
                results.append(
                    {
                        "company_id": str(company.id),
                        "posted": sum(1 for o in outcomes if o["outcome"] == "posted"),
                        "no_change": sum(
                            1 for o in outcomes if o["outcome"] == "no_change"
                        ),
                        "skipped": sum(
                            1 for o in outcomes if o["outcome"] == "skipped"
                        ),
                    }
                )
            except Exception:
                # One company's bad data must not stop the rest being posted.
                db.rollback()
                logger.exception(
                    "study_radar nightly WIP posting failed for company %s", company.id
                )
        return {"as_of": as_of.isoformat(), "companies": results}
    finally:
        db.close()


def latest_snapshot_date(db: Session, *, company_id: UUID) -> date | None:
    """When this company last filed a WIP snapshot.

    Surfaced on the reports screen so a gap is visible: a delta report compared
    against a three-week-old run is not wrong, but it is not what the reader
    assumed either.
    """
    row = (
        db.query(ReportRun)
        .filter(
            ReportRun.company_id == company_id,
            ReportRun.report_type == ReportType.wip_deferred_revenue,
            ReportRun.status == ReportStatus.succeeded,
        )
        .order_by(ReportRun.requested_at.desc())
        .first()
    )
    if row is None:
        return None
    return date.fromisoformat(str(row.params.get("as_of_date")))


@shared_task(name="study_radar.sweep_notifications")
def sweep_notifications() -> dict:
    """Queue and send milestone notices for every company.

    Runs **hourly**. The legacy cron ran every minute and scanned every
    milestone in the database each time — 1440 unbounded table sweeps a day to
    send a handful of emails whose timing is measured in days.

    Safe to run as often as anyone likes: a delivery names its recipient and its
    occasion, so a second pass queues nothing new.
    """
    from api.v1.company.models import Company

    from .services import notifications

    db: Session = SessionLocal()
    summary: list[dict] = []
    try:
        as_of = datetime.now(UTC).date()
        for company in db.query(Company).all():
            try:
                queued = notifications.sweep_milestones(
                    db, company_id=company.id, as_of=as_of
                )
                delivered = notifications.send_pending(db, company_id=company.id)
                summary.append({"company_id": str(company.id), **queued, **delivered})
            except Exception:
                # One company's bad data must not stop the rest being notified.
                db.rollback()
                logger.exception(
                    "study_radar notification sweep failed for company %s",
                    company.id,
                )
        return {"as_of": as_of.isoformat(), "companies": summary}
    finally:
        db.close()
