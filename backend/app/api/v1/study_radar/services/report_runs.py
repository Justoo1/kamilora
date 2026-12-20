"""Queueing, executing and serving report runs (spec 7, 9.6).

A run is a row first and an artifact second. Queueing writes the row; the worker
picks it up, builds the data, renders it, stores it, and writes back what
happened. A failure therefore leaves a ``failed`` row with an error message
rather than a blank screen — which is what the legacy in-request reports gave
you when the Master Study Schedule timed out.

**Reproducibility** (spec 9.6) is enforced here at the gate: a run without
``as_of_date`` is refused, because a builder that had to default it would be
reading the clock, and the same report run twice would then disagree.

The execution path is deliberately usable synchronously as well as through
Celery. ``execute`` takes a session and does the work; the task is a thin
wrapper. That is what lets the tests run a report end to end without a broker,
and what lets a small report be run inline if the queue is down.
"""

from __future__ import annotations

import logging
import traceback
from datetime import UTC, datetime
from datetime import date as date_type
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.delete_guard import assert_not_referenced
from core.storage import open_stored, store_bytes

from ..models import (
    ReportFormat,
    ReportRun,
    ReportStatus,
    ReportType,
)
from ._scope import get_or_404, scoped
from .reports import builder_for
from .reports.base import render_csv, render_xlsx
from .reports.registry import SNAPSHOT_WRITERS

logger = logging.getLogger(__name__)

ENTITY = "sr_report_run"
STORAGE_SUBDIR = "study_radar/reports"

MIME_TYPES = {
    ReportFormat.xlsx: (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    ),
    ReportFormat.csv: "text/csv",
    ReportFormat.pdf: "application/pdf",
}

#: Reports whose point is the delta sheets. CSV holds one table, so offering it
#: for these would silently drop most of the answer.
MULTI_SHEET_ONLY = frozenset(
    {
        ReportType.not_on_prior_run,
        ReportType.study_financial,
        ReportType.wip_deferred_revenue,
    }
)


def list_runs(
    db: Session,
    *,
    company_id: UUID,
    report_type: ReportType | None = None,
    status: ReportStatus | None = None,
    limit: int = 50,
) -> list[ReportRun]:
    query = scoped(db, ReportRun, company_id)
    if report_type is not None:
        query = query.filter(ReportRun.report_type == report_type)
    if status is not None:
        query = query.filter(ReportRun.status == status)
    return query.order_by(ReportRun.requested_at.desc()).limit(limit).all()


def get_run(db: Session, run_id: UUID, *, company_id: UUID) -> ReportRun:
    return get_or_404(db, ReportRun, run_id, company_id, label="Report run")


def _previous_run(
    db: Session, *, company_id: UUID, report_type: ReportType
) -> ReportRun | None:
    """The last successful run of the same report.

    Recorded on the new run so the delta sheets have a fixed comparison point,
    rather than working out "the previous one" at build time — by which point
    another run may have landed.
    """
    return (
        scoped(db, ReportRun, company_id)
        .filter(
            ReportRun.report_type == report_type,
            ReportRun.status == ReportStatus.succeeded,
        )
        .order_by(ReportRun.requested_at.desc())
        .first()
    )


def queue_run(
    db: Session, data, *, company_id: UUID, actor_id: UUID | None
) -> ReportRun:
    """Record a request to run a report.

    Refuses without ``as_of_date``. That looks pedantic next to defaulting it to
    today, and is the single rule that makes every report in this module
    reproducible: a builder cannot read the clock, so the caller has to say what
    "now" means and it is recorded alongside the answer.
    """
    params = dict(data.params or {})
    if not params.get("as_of_date"):
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "report.as_of_date_required",
                "message": (
                    "Every report needs an as-of date. Defaulting it to today "
                    "would make the same report disagree with itself when run "
                    "twice across a period end."
                ),
            },
        )
    try:
        date_type.fromisoformat(str(params["as_of_date"]))
    except ValueError as exc:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "report.as_of_date_invalid",
                "message": f"as_of_date must be YYYY-MM-DD, got {params['as_of_date']!r}.",
            },
        ) from exc

    output_format = data.output_format or ReportFormat.xlsx
    if output_format is ReportFormat.csv and data.report_type in MULTI_SHEET_ONLY:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "report.format_loses_data",
                "message": (
                    "This report's answer spans several sheets, and CSV holds "
                    "one. Choose XLSX."
                ),
            },
        )

    previous = _previous_run(db, company_id=company_id, report_type=data.report_type)

    run = ReportRun(
        company_id=company_id,
        report_type=data.report_type,
        params=params,
        status=ReportStatus.pending,
        requested_by_id=actor_id,
        output_format=output_format,
        previous_run_id=previous.id if previous else None,
    )
    db.add(run)
    safe_flush(db)

    # A report run is tenant-wide -- it belongs to no one study -- and the
    # `sr_report_run` row already carries who asked, when it started and
    # finished, its row count and any error. It is its own record.
    safe_commit(db)
    db.refresh(run)
    return run


def execute(db: Session, run_id: UUID, *, company_id: UUID) -> ReportRun:
    """Build, render and store one run.

    Callable from the Celery task or directly. Everything that can go wrong is
    caught and written onto the run: a report that fails silently is worse than
    one that fails loudly, because somebody files the missing number as zero.
    """
    run = get_run(db, run_id, company_id=company_id)

    if run.status not in (ReportStatus.pending, ReportStatus.failed):
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "report.already_run",
                "message": (
                    f"This run is already {run.status.value}. Queue a new one "
                    "rather than re-running a filed result."
                ),
            },
        )

    run.status = ReportStatus.running
    run.started_at = datetime.now(UTC)
    # Cleared, not merely left: a re-run of a failed run would otherwise be
    # `running` with a finish time already on it, which `ck_sr_report_run_
    # finished_consistent` refuses -- correctly, since it would be nonsense.
    run.finished_at = None
    run.error_message = None
    safe_commit(db)

    try:
        data = builder_for(run.report_type)(
            db, company_id=company_id, params=dict(run.params or {})
        )

        # Snapshots are filed before the artifact is stored. If storage fails,
        # the run fails and the transaction takes the snapshots with it --
        # a filed figure with no artifact behind it would be worse than neither.
        snapshot_writer = SNAPSHOT_WRITERS.get(run.report_type)
        if snapshot_writer is not None:
            snapshot_writer(
                db, run, company_id=company_id, params=dict(run.params or {})
            )

        output_format = run.output_format or ReportFormat.xlsx
        if output_format is ReportFormat.csv:
            payload = render_csv(data)
        else:
            payload = render_xlsx(data)
            output_format = ReportFormat.xlsx

        filename = (
            f"{run.report_type.value}_{run.params.get('as_of_date')}_"
            f"{str(run.id)[:8]}.{output_format.value}"
        )
        backend, key = store_bytes(
            payload,
            subdir=STORAGE_SUBDIR,
            filename=filename,
            mime_type=MIME_TYPES[output_format],
            company_id=run.company_id,
        )

        run.status = ReportStatus.succeeded
        run.output_backend = backend
        run.output_key = key
        run.output_format = output_format
        run.output_filename = filename
        run.row_count = data.row_count
        run.finished_at = datetime.now(UTC)

        safe_commit(db)

    except Exception as exc:  # noqa: BLE001 -- the run records every failure
        db.rollback()
        # Re-read: the rollback detached the in-memory changes, and the row has
        # to end up `failed` whatever went wrong inside the builder.
        run = get_run(db, run_id, company_id=company_id)
        run.status = ReportStatus.failed
        run.finished_at = datetime.now(UTC)
        run.error_message = f"{type(exc).__name__}: {exc}"[:4000]
        logger.exception(
            "study_radar report run %s (%s) failed", run.id, run.report_type
        )
        safe_commit(db)
        # Not re-raised: the caller asked to execute a run, and "the run
        # failed, here is why" is a complete answer. Celery retrying a report
        # that failed on bad data would just fail again.
        logger.debug("report failure detail:\n%s", traceback.format_exc())

    db.refresh(run)
    return run


def open_artifact(db: Session, run_id: UUID, *, company_id: UUID):
    """The stored file, for download.

    Behind the same permission as running reports, and scoped to the tenant like
    every other read -- an artifact is a filed financial document.
    """
    run = get_run(db, run_id, company_id=company_id)
    if run.status is not ReportStatus.succeeded or not run.output_key:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "report.no_artifact",
                "message": (
                    f"This run is {run.status.value}; there is nothing to download."
                ),
            },
        )
    return run, open_stored(run.output_backend, run.output_key)


def delete_run(
    db: Session, run_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    """Remove a run and its snapshots.

    Held behind ``manage_report_runs`` rather than ``delete``: filed snapshots
    are what the delta reports read, and dropping a run silently changes what
    the next comparison says.
    """
    run = get_run(db, run_id, company_id=company_id)

    # RecognitionSnapshot cascades intentionally (this run's own filed
    # output). previous_run_id is SET NULL though -- a later run may point
    # back at this one as its comparison baseline.
    assert_not_referenced(db, "sr_report_run", run.id, label="This report run")

    db.delete(run)
    safe_commit(db)
