"""Celery beat tasks for the SOP Tracker module.

Single daily task in Sprint 3: `sop_daily_reconciliation` flips
is_effective=True for approved versions whose date_effective has passed.

Sprint 7 will extend this same task with review-cycle notifications and
reading reminder emails — no second beat task needed.
"""

from datetime import UTC, datetime
from uuid import UUID

from celery import shared_task
from sqlalchemy.orm import Session

from core.db import SessionLocal

from .models import SopVersion, SopVersionState
from .services.sop_index_snapshots import prune_expired_sop_index_snapshots


@shared_task(name="sop_tracker.sop_daily_reconciliation")
def sop_daily_reconciliation() -> dict:
    """Flip is_effective=True for approved versions past their date_effective.

    Idempotent — running twice flips zero rows on the second invocation.
    Returns a small audit dict for logging / monitoring.
    """
    db: Session = SessionLocal()
    try:
        # ── existing is_effective flip pass ──────────────────────────────
        updated = (
            db.query(SopVersion)
            .filter(
                SopVersion.state == SopVersionState.approved,
                SopVersion.is_effective.is_(False),
                SopVersion.date_effective.is_not(None),
                SopVersion.date_effective <= datetime.now(UTC),
            )
            .update({SopVersion.is_effective: True}, synchronize_session=False)
        )
        db.flush()

        # ── NEW: review-cycle notifications (SOP-603) ────────────────────
        review_notifications_created = _emit_review_cycle_notifications(db)

        # ── NEW: reading-reminder emails (SOP-604) ───────────────────────
        email_summary = _dispatch_reading_reminders(db)

        # ── NEW: prune expired SOP index snapshots ───────────────────────
        snapshots_pruned = prune_expired_sop_index_snapshots(db)

        db.commit()
        return {
            "versions_flipped": updated,
            "review_notifications_created": review_notifications_created,
            "reading_reminder_emails_sent": (
                email_summary["employee_emails_sent"]
                + email_summary["manager_emails_sent"]
            ),
            "index_snapshots_pruned": snapshots_pruned,
        }
    finally:
        db.close()


def _emit_review_cycle_notifications(db: Session) -> int:
    """Walk every approved+effective SopVersion and emit review-cycle
    notifications (sop.review.due_90d / due_30d / overdue) for the document
    owner + every Document Admin in the tenant when today is 90 or 30 days
    before `compute_next_review_date(version)` (the review due date,
    effective + 2 years), or that date has passed.

    Idempotent within a review cycle: dedupes against the Notification table
    by (kind, related_id, created_at >= version.date_effective).
    """
    from api.v1.chatter.models import Message
    from core.validators import company_zone

    from .models import Document
    from .services.reports import compute_next_review_date, days_until_review
    from .services.rights import users_with_sop_right
    from .services.sop_chatter import sop_notify

    zones: dict = {}

    effective_versions = (
        db.query(SopVersion)
        .filter(
            SopVersion.state == SopVersionState.approved,
            SopVersion.is_effective.is_(True),
        )
        .all()
    )

    # Reduce to one per document (the highest rev_number).
    latest_by_doc: dict = {}
    for v in effective_versions:
        existing = latest_by_doc.get(v.document_id)
        if existing is None or v.rev_number > existing.rev_number:
            latest_by_doc[v.document_id] = v

    created = 0

    for doc_id, version in latest_by_doc.items():
        # Count in the company's time zone: today's date there, and the
        # effective date as every screen prints it.
        zone = zones.get(version.company_id)
        if zone is None:
            zone = zones[version.company_id] = company_zone(db, version.company_id)
        days = days_until_review(version, today=datetime.now(zone).date(), tz=zone)
        if days is None:
            continue

        if days < 0:
            phase = "overdue"
        elif days == 30:
            phase = "due in 30 days"
        elif days == 90:
            phase = "due in 90 days"
        else:
            continue

        doc = db.query(Document).filter(Document.id == doc_id).first()
        if doc is None:
            continue
        subject = f"SOP review {phase}: {doc.name}"

        # Dedupe inside the current review cycle: skip if this exact notice was
        # already posted to the document's chatter thread on/after the version's
        # effective date (chatter post bodies start with the subject line).
        already_sent = (
            db.query(Message.id)
            .filter(
                Message.res_model == "sop_documents",
                Message.res_id == doc_id,
                Message.body.like(f"{subject}%"),
                Message.created_at >= version.date_effective,
            )
            .first()
        )
        if already_sent is not None:
            continue

        recipients: set = {doc.owner_id}
        # Notify the Document Admin tier in the tenant — they own the SOP
        # corpus and are the natural recipients of review-cycle reminders.
        recipients.update(
            users_with_sop_right(db, company_id=doc.company_id, right="delete")
        )

        due_display = compute_next_review_date(version, zone)
        body = (
            f"Document '{doc.name}' is due for review. "
            f"Review due date: {due_display} (2 years after the effective date)."
        )

        sop_notify(
            db,
            res_model="sop_documents",
            res_id=doc_id,
            company_id=doc.company_id,
            subject=subject,
            body=body,
            mention=recipients,
        )
        created += 1

    return created


def _dispatch_reading_reminders(db: Session) -> dict:
    """Send 3-day employee + manager-batch reminders and 1-day manager-last reminders
    for every active Reading whose version is approaching effectiveness.

    Idempotent within a day via Reading.last_reminder_sent_at.

    Returns {employee_emails_sent, manager_emails_sent}.
    """
    from datetime import datetime, timedelta

    from api.v1.hr.models import Employee
    from api.v1.users.models import User

    from .models import (
        Document,
        DocumentType,
        Reading,
        SopReadingStatus,
        SopVersion,
    )
    from .services.email import send_sop_reminder

    today = datetime.now(UTC).date()
    three_days_from_now = today + timedelta(days=3)
    one_day_from_now = today + timedelta(days=1)

    employee_sent = 0
    manager_sent = 0

    # ── Common dedupe check helper ───────────────────────────────────
    def _already_reminded_today(r: Reading) -> bool:
        if r.last_reminder_sent_at is None:
            return False
        return r.last_reminder_sent_at.date() >= today

    def _mark_reminded(r: Reading) -> None:
        r.last_reminder_sent_at = datetime.now(UTC)

    # ── Build the candidate set: active unread/updated readings ─────
    candidates = (
        db.query(Reading, SopVersion, Document, DocumentType)
        .join(SopVersion, SopVersion.id == Reading.version_id)
        .join(Document, Document.id == Reading.document_id)
        .outerjoin(DocumentType, DocumentType.id == Document.type_id)
        .filter(
            Reading.active.is_(True),
            Reading.read_status.in_(
                (SopReadingStatus.unread, SopReadingStatus.updated)
            ),
            SopVersion.date_effective.isnot(None),
        )
        .all()
    )

    three_day_readings: list[tuple[Reading, SopVersion, Document, DocumentType]] = []
    one_day_readings: list[tuple[Reading, SopVersion, Document, DocumentType]] = []

    for r, v, doc, dt in candidates:
        if _already_reminded_today(r):
            continue
        eff_date = (
            v.date_effective.date()
            if hasattr(v.date_effective, "date")
            else v.date_effective
        )
        if eff_date == three_days_from_now:
            three_day_readings.append((r, v, doc, dt))
        elif eff_date == one_day_from_now:
            one_day_readings.append((r, v, doc, dt))

    # ── 3-day employee emails ───────────────────────────────────────
    # Also build a manager → list[overdue_row] aggregation for the batched
    # manager-3d email.
    manager_batches: dict[
        UUID, dict
    ] = {}  # manager_user_id → {manager_name, rows: list}

    for r, v, doc, dt in three_day_readings:
        reader = db.query(User).filter(User.id == r.user_id).first()
        if reader is None or not reader.email:
            continue

        code_prefix = dt.code_prefix if dt else "SOP"
        doc_code = f"{code_prefix}:{doc.type_count:03d}:{v.rev_number:02d}"

        # Send employee email.
        employee_emp = db.query(Employee).filter(Employee.user_id == reader.id).first()
        emp_display = (
            employee_emp.preferred_name
            if (employee_emp and employee_emp.preferred_name)
            else (
                f"{employee_emp.first_name} {employee_emp.last_name}"
                if employee_emp
                else (reader.email.split("@")[0])
            )
        )
        send_sop_reminder(
            recipient_email=reader.email,
            company_id=doc.company_id,
            subject=f"SOP reminder: {doc.name}",
            template="sop_reminder_employee.html",
            context={
                "employee_name": emp_display,
                "document_name": doc.name,
                "document_code": doc_code,
                "days_left": 3,
                "reading_url": f"/sop_tracker/readings/{r.id}",
            },
        )
        _mark_reminded(r)
        employee_sent += 1

        # Aggregate per manager for the batched manager-3d email.
        if employee_emp is None or employee_emp.manager_id is None:
            continue
        manager_emp = (
            db.query(Employee).filter(Employee.id == employee_emp.manager_id).first()
        )
        if manager_emp is None or manager_emp.user_id is None:
            continue
        manager_user = db.query(User).filter(User.id == manager_emp.user_id).first()
        if manager_user is None or not manager_user.email:
            continue
        mgr_key = manager_user.id
        if mgr_key not in manager_batches:
            mgr_display = (
                manager_emp.preferred_name
                if manager_emp.preferred_name
                else f"{manager_emp.first_name} {manager_emp.last_name}"
            )
            manager_batches[mgr_key] = {
                "manager_email": manager_user.email,
                "company_id": doc.company_id,
                "manager_name": mgr_display,
                "rows": [],
            }
        manager_batches[mgr_key]["rows"].append(
            {
                "name": emp_display,
                "document_name": doc.name,
                "document_code": doc_code,
                "days_left": 3,
            }
        )

    # Send one batched email per manager.
    for batch in manager_batches.values():
        send_sop_reminder(
            recipient_email=batch["manager_email"],
            company_id=batch["company_id"],
            subject="SOP reminders for your team",
            template="sop_reminder_manager.html",
            context={
                "manager_name": batch["manager_name"],
                "employees": batch["rows"],
            },
        )
        manager_sent += 1

    # ── 1-day manager-last emails (per-reading, not batched) ────────
    for r, v, doc, dt in one_day_readings:
        reader = db.query(User).filter(User.id == r.user_id).first()
        if reader is None:
            continue
        code_prefix = dt.code_prefix if dt else "SOP"
        doc_code = f"{code_prefix}:{doc.type_count:03d}:{v.rev_number:02d}"

        employee_emp = db.query(Employee).filter(Employee.user_id == reader.id).first()
        emp_display = (
            employee_emp.preferred_name
            if (employee_emp and employee_emp.preferred_name)
            else (
                f"{employee_emp.first_name} {employee_emp.last_name}"
                if employee_emp
                else (reader.email.split("@")[0])
            )
        )
        if employee_emp is None or employee_emp.manager_id is None:
            _mark_reminded(r)
            continue
        manager_emp = (
            db.query(Employee).filter(Employee.id == employee_emp.manager_id).first()
        )
        if manager_emp is None or manager_emp.user_id is None:
            _mark_reminded(r)
            continue
        manager_user = db.query(User).filter(User.id == manager_emp.user_id).first()
        if manager_user is None or not manager_user.email:
            _mark_reminded(r)
            continue
        mgr_display = (
            manager_emp.preferred_name
            if manager_emp.preferred_name
            else f"{manager_emp.first_name} {manager_emp.last_name}"
        )
        send_sop_reminder(
            recipient_email=manager_user.email,
            company_id=doc.company_id,
            subject=f"Final SOP reminder: {doc.name}",
            template="sop_reminder_manager_last.html",
            context={
                "manager_name": mgr_display,
                "employee_name": emp_display,
                "document_name": doc.name,
                "document_code": doc_code,
            },
        )
        _mark_reminded(r)
        manager_sent += 1

    db.flush()
    return {
        "employee_emails_sent": employee_sent,
        "manager_emails_sent": manager_sent,
    }


@shared_task(name="sop_tracker.sop_reading_propagation")
def sop_reading_propagation() -> dict:
    """Defense-in-depth reconciliation between ReadingGroup membership and
    Reading rows.

    For each ReadingGroup in each tenant:
      - For each (employee, document) pair in the group's membership matrix,
        ensure a Reading row exists for (employee.user_id, latest-approved-
        version-of-document) if the employee has a linked user_id and the doc
        has an approved version.
      - Deactivate (active=False) any Reading rows whose (user, document)
        combination is no longer covered by any group's membership.

    Idempotent — running twice flips zero additional rows the second time.
    """
    from datetime import UTC, datetime
    from uuid import UUID  # noqa: F401 — used in type hints below

    db: Session = SessionLocal()
    try:
        # Imports kept local so Celery worker startup isn't blocked on the
        # full sop_tracker model graph if it's not in use.
        from api.v1.hr.models import Employee

        from .models import (
            Document,
            LatestDocumentReadStatus,
            Reading,
            ReadingGroup,
            SopReadingStatus,
            SopReadingStatusLabel,
            SopVersion,
            SopVersionState,
            sop_reading_group_employees,
        )
        from .services.readings import _upsert_latest_read_status

        created = 0
        deactivated = 0

        # Walk every reading group in every tenant. (Tenant scoping is
        # implicit because each group's company_id flows down to its Reading
        # rows.)
        groups = db.query(ReadingGroup).all()

        # Cache latest-approved-version-per-document across the run.
        latest_cache: dict[UUID, SopVersion | None] = {}

        def _latest_for(doc_id: UUID) -> SopVersion | None:
            if doc_id in latest_cache:
                return latest_cache[doc_id]
            now = datetime.now(UTC)
            v = (
                db.query(SopVersion)
                .filter(
                    SopVersion.document_id == doc_id,
                    SopVersion.state == SopVersionState.approved,
                    SopVersion.date_effective.isnot(None),
                    SopVersion.date_effective <= now,
                )
                .order_by(SopVersion.rev_number.desc())
                .first()
            )
            if v is None:
                # No version has taken effect yet (e.g. a brand-new
                # document's first approval, still in its own grace period)
                # — nothing earlier to fall back to, so surface the pending
                # one.
                v = (
                    db.query(SopVersion)
                    .filter(
                        SopVersion.document_id == doc_id,
                        SopVersion.state == SopVersionState.approved,
                    )
                    .order_by(SopVersion.rev_number.desc())
                    .first()
                )
            latest_cache[doc_id] = v
            return v

        # ── INSERT MISSING READINGS ───────────────────────────────────────
        # (user_id, version_id) pairs already queued by this run. The session
        # does not autoflush, so the exists-query below cannot see a Reading
        # queued for an earlier group: an employee in two groups that share a
        # document would be queued twice, and the batch insert would break
        # uq_sop_reading_user_version and roll back the whole run.
        queued: set[tuple[UUID, UUID]] = set()
        new_readings: list[Reading] = []
        for group in groups:
            for doc in group.documents:
                latest = _latest_for(doc.id)
                if latest is None:
                    continue
                for emp in group.employees:
                    if emp.user_id is None:
                        continue
                    if (emp.user_id, latest.id) in queued:
                        continue
                    exists_row = (
                        db.query(Reading.id)
                        .filter(
                            Reading.user_id == emp.user_id,
                            Reading.version_id == latest.id,
                        )
                        .first()
                    )
                    if exists_row is not None:
                        # Already present — ensure it's active. Reactivation
                        # of previously-deactivated rows happens here.
                        db.query(Reading).filter(
                            Reading.user_id == emp.user_id,
                            Reading.version_id == latest.id,
                            Reading.active.is_(False),
                        ).update({Reading.active: True})
                        continue

                    is_first = latest.rev_number <= 1
                    prefix = doc.type.code_prefix if doc.type else "SOP"
                    reading = Reading(
                        company_id=group.company_id,
                        user_id=emp.user_id,
                        version_id=latest.id,
                        document_id=doc.id,
                        version_code=f"{prefix}:{doc.type_count:03d}:{latest.rev_number:02d}",
                        status=SopReadingStatusLabel.new
                        if is_first
                        else SopReadingStatusLabel.update,
                        read_status=SopReadingStatus.unread
                        if is_first
                        else SopReadingStatus.updated,
                        active=True,
                    )
                    db.add(reading)
                    new_readings.append(reading)
                    queued.add((emp.user_id, latest.id))
                    created += 1

        # Flush so the inserts land before the deactivation scan.
        db.flush()

        # The document's Readers tab lists LatestDocumentReadStatus, not
        # Reading, so a reading created here must get a snapshot row too
        # (TS4-7). Only where the reader has none: this run may pick an older,
        # already-effective revision, and must not move a snapshot that the
        # approval or a signature already pointed at a newer one.
        for r in new_readings:
            has_snapshot = (
                db.query(LatestDocumentReadStatus.id)
                .filter(
                    LatestDocumentReadStatus.document_id == r.document_id,
                    LatestDocumentReadStatus.user_id == r.user_id,
                )
                .first()
            )
            if has_snapshot is None:
                _upsert_latest_read_status(db, reading=r, company_id=r.company_id)
                db.flush()

        # ── DEACTIVATE ORPHANED READINGS ─────────────────────────────────
        # A reading is "orphaned" if its (user, document) pair is no longer
        # covered by ANY group whose membership includes the user's employee
        # AND whose documents include the doc.
        active_readings = db.query(Reading).filter(Reading.active.is_(True)).all()
        for r in active_readings:
            # Does any group still cover (this user, this document)?
            # Need to map user_id → employee.id (one-to-one via Employee.user_id).
            emp_row = (
                db.query(Employee.id).filter(Employee.user_id == r.user_id).first()
            )
            if emp_row is None:
                # User has no Employee row — defensive deactivate.
                r.active = False
                deactivated += 1
                continue
            emp_id = emp_row[0]

            coverage = (
                db.query(ReadingGroup.id)
                .join(
                    sop_reading_group_employees,
                    sop_reading_group_employees.c.reading_group_id == ReadingGroup.id,
                )
                .filter(
                    sop_reading_group_employees.c.employee_id == emp_id,
                    ReadingGroup.documents.any(Document.id == r.document_id),
                    ReadingGroup.company_id == r.company_id,
                )
                .first()
            )
            if coverage is None:
                r.active = False
                deactivated += 1

        db.commit()
        return {
            "readings_created": created,
            "readings_deactivated": deactivated,
        }
    finally:
        db.close()
