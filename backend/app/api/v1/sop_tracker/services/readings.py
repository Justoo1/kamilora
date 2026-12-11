import logging
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from api.v1.hr.models import Employee
from core.db import safe_commit
from core.search import ilike_any

from ..models import (
    Document,
    LatestDocumentReadStatus,
    Reading,
    SopReadingStatus,
    SopReadingStatusLabel,
    SopVersion,
    sop_reading_group_documents,
    sop_reading_group_employees,
)
from ..schemas import ReadingFilter
from .pin import verify_user_pin
from .sop_chatter import sop_notify


# Sort: unread/updated FIRST (need-action), then read (already-done).
# Within bucket, sort by version_code ascending so the inbox is stable.
# We model this with a small CASE expression.
def _read_status_sort_priority():
    from sqlalchemy import case

    return case(
        (Reading.read_status == SopReadingStatus.unread, 0),
        (Reading.read_status == SopReadingStatus.updated, 1),
        (Reading.read_status == SopReadingStatus.read, 2),
        else_=3,
    )


logger = logging.getLogger(__name__)


def list_readings_for_me(
    db: Session,
    *,
    user_id: UUID,
    company_id: UUID,
    filter: ReadingFilter,
) -> list[Reading]:
    q = db.query(Reading).filter(
        Reading.user_id == user_id,
        Reading.company_id == company_id,
    )
    if filter.read_status is not None:
        q = q.filter(Reading.read_status == filter.read_status)
    if filter.document_id is not None:
        q = q.filter(Reading.document_id == filter.document_id)
    if filter.active is None:
        q = q.filter(Reading.active.is_(True))
    else:
        q = q.filter(Reading.active.is_(filter.active))
    if filter.q or filter.type_id is not None:
        q = q.join(Document, Document.id == Reading.document_id)
        if filter.type_id is not None:
            q = q.filter(Document.type_id == filter.type_id)
        if filter.q:
            match = ilike_any(filter.q, Reading.version_code, Document.name)
            if match is not None:
                q = q.filter(match)
    rows = q.order_by(
        _read_status_sort_priority().asc(),
        Reading.version_code.asc().nulls_last(),
    ).all()

    # Belt to the reconciliation's braces. Readings are withdrawn eagerly when a
    # role or a document type changes, but any cause we have not hooked would
    # otherwise surface here as a row that cannot be opened — which is exactly
    # the "Document / document cannot be found" pair QA reported. Filtering on
    # read keeps that impossible regardless of how the row got stale.
    if rows:
        from .documents import doc_in_role_scope

        docs = {
            d.id: d
            for d in db.query(Document)
            .options(joinedload(Document.type))
            .filter(Document.id.in_({r.document_id for r in rows}))
            .all()
        }
        rows = [
            r
            for r in rows
            if r.document_id in docs
            and doc_in_role_scope(db, doc=docs[r.document_id], user_id=user_id)
        ]

    # Label each row with its document's name, in one query rather than one per
    # row from the client. Set as a transient attribute so ReadingListItem
    # (from_attributes) picks it up without touching the model.
    if rows:
        names = dict(
            db.query(Document.id, Document.name)
            .filter(Document.id.in_({r.document_id for r in rows}))
            .all()
        )
        from .attachments import attachment_counts

        counts = attachment_counts(db, {r.version_id for r in rows})
        for r in rows:
            r.document_name = names.get(r.document_id)
            r.attachment_count = counts.get(r.version_id, 0)
    return rows


def get_reading(db: Session, *, reading_id: UUID, company_id: UUID) -> Reading:
    row = (
        db.query(Reading)
        .filter(Reading.id == reading_id, Reading.company_id == company_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Reading not found")
    return row


def mark_printed(
    db: Session, *, reading_id: UUID, user_id: UUID, company_id: UUID
) -> Reading:
    row = get_reading(db, reading_id=reading_id, company_id=company_id)
    if row.user_id != user_id:
        raise HTTPException(
            status_code=403,
            detail="Only the assigned reader can mark a reading as printed",
        )
    row.is_printed = True
    safe_commit(db)
    db.refresh(row)
    return row


def mark_viewed(
    db: Session, *, reading_id: UUID, user_id: UUID, company_id: UUID
) -> Reading:
    row = get_reading(db, reading_id=reading_id, company_id=company_id)
    if row.user_id != user_id:
        raise HTTPException(
            status_code=403,
            detail="Only the assigned reader can mark a reading as viewed",
        )
    if not row.has_viewed:
        row.has_viewed = True
        row.viewed_at = datetime.now(UTC)
        safe_commit(db)
        db.refresh(row)
    return row


def _upsert_latest_read_status(
    db: Session,
    *,
    reading: Reading,
    company_id: UUID,
) -> None:
    """Insert or update the LatestDocumentReadStatus row for this user x document.

    Always reflects the latest reading the user has touched. Sprint 8 reports
    use this snapshot for the compliance dashboard.
    """
    existing = (
        db.query(LatestDocumentReadStatus)
        .filter(
            LatestDocumentReadStatus.document_id == reading.document_id,
            LatestDocumentReadStatus.user_id == reading.user_id,
        )
        .first()
    )
    if existing is None:
        db.add(
            LatestDocumentReadStatus(
                company_id=company_id,
                document_id=reading.document_id,
                user_id=reading.user_id,
                version_id=reading.version_id,
                reading_id=reading.id,
                date_read=reading.date_read,
                read_status=reading.read_status,
            )
        )
    else:
        existing.version_id = reading.version_id
        existing.reading_id = reading.id
        existing.date_read = reading.date_read
        existing.read_status = reading.read_status


def mark_read(
    db: Session,
    *,
    reading_id: UUID,
    payload,
    user_id: UUID,
    company_id: UUID,
) -> Reading:
    row = get_reading(db, reading_id=reading_id, company_id=company_id)

    if row.user_id != user_id:
        raise HTTPException(
            status_code=403,
            detail="Only the assigned reader can mark a reading as read",
        )

    # Idempotent: already-read returns the row unchanged.
    if row.read_status == SopReadingStatus.read:
        return row

    if not row.has_viewed:
        raise HTTPException(
            status_code=409,
            detail="Open and view the document before signing.",
        )

    verify_user_pin(db, user_id, payload.pin)

    row.date_read = datetime.now(UTC)
    row.read_status = SopReadingStatus.read
    row.status = SopReadingStatusLabel.old

    _upsert_latest_read_status(db, reading=row, company_id=company_id)

    safe_commit(db)
    db.refresh(row)
    return row


def _has_user_ever_read_document(
    db: Session, *, user_id: UUID, document_id: UUID
) -> bool:
    """Has this user completed (read_status=read) any prior version of this
    document? Drives new-reading bucketing: never-read → unread, else → updated."""
    return (
        db.query(Reading.id)
        .filter(
            Reading.user_id == user_id,
            Reading.document_id == document_id,
            Reading.read_status == SopReadingStatus.read,
        )
        .first()
        is not None
    )


def _deactivate_superseded_pending_readings(
    db: Session, *, user_id: UUID, document_id: UUID, keep_version_id: UUID
) -> None:
    """Hide any not-yet-read Reading rows for older versions of this document —
    the newly-created version's row replaces them in the inbox rather than
    sitting alongside them."""
    db.query(Reading).filter(
        Reading.user_id == user_id,
        Reading.document_id == document_id,
        Reading.version_id != keep_version_id,
        Reading.read_status != SopReadingStatus.read,
    ).update({Reading.active: False}, synchronize_session=False)


def _compute_version_code(doc: Document, version: SopVersion) -> str:
    """Snapshot doc.code at reading-creation time. Mirrors the helper in
    services/reading_groups.py."""
    prefix = doc.type.code_prefix if doc.type else "SOP"
    return f"{prefix}:{doc.type_count:03d}:{version.rev_number:02d}"


def create_readings_for_approved_version(db: Session, *, version: SopVersion) -> dict:
    """Synchronously fan out Reading rows for a newly-approved version.

    Walks every ReadingGroup attached to `version.document`. Unions all member
    employees. For each employee with a linked user_id:
      - INSERT a Reading row if (user_id, version_id) doesn't already exist
      - UPSERT the LatestDocumentReadStatus snapshot

    Returns a small audit dict: {readings_created: int, readers_notified: int}.

    Caller (approve_version) handles safe_commit. This helper only flushes.
    """
    company_id = version.company_id
    doc = (
        db.query(Document)
        .options(joinedload(Document.type))
        .filter(Document.id == version.document_id)
        .first()
    )
    if doc is None:
        return {"readings_created": 0, "readers_notified": 0}

    # Readers come from two places, and neither may short-circuit the other.
    user_ids: set[UUID] = set()

    # 1. Employees in the reading groups this document belongs to.
    group_ids = [
        row[0]
        for row in db.query(sop_reading_group_documents.c.reading_group_id)
        .filter(sop_reading_group_documents.c.document_id == doc.id)
        .all()
    ]
    if group_ids:
        employee_rows = (
            db.query(Employee)
            .join(
                sop_reading_group_employees,
                sop_reading_group_employees.c.employee_id == Employee.id,
            )
            .filter(
                sop_reading_group_employees.c.reading_group_id.in_(group_ids),
                Employee.company_id == company_id,
            )
            .distinct()
            .all()
        )
        # Deduplicate by user_id (multiple employees could in theory link to
        # the same user — unlikely but be defensive). Skip unlinked employees.
        for emp in employee_rows:
            if emp.user_id is not None:
                user_ids.add(emp.user_id)

    # 2. Users externally invited to the document itself. They are Users, not
    # Employees, so they never arrive through the reading-group join above —
    # which is why an external reviewer used to have nothing to acknowledge and
    # a permanently empty My Readings page. Reading.user_id FKs to users.id, so
    # they need no Employee row to get one.
    #
    # Only on external-facing documents: the row rule hides internal-type docs
    # from a Document Reader External, so a reading there would be one they
    # could never open.
    if doc.type is not None and doc.type.is_internal is False:
        user_ids.update(u.id for u in doc.external_users)

    # Reading groups are employee-based and do not consult SOP roles, so this
    # set can contain members who could never open the document. Assigning them
    # anyway produces a false audit finding: the compliance report counts active
    # unread rows, and theirs would never be dischargeable.
    if user_ids:
        from .reading_scope import users_in_scope_for

        in_scope = users_in_scope_for(db, pairs={(uid, doc.id) for uid in user_ids})
        skipped = {uid for uid in user_ids if (uid, doc.id) not in in_scope}
        if skipped:
            logger.info(
                "Approval of %s: skipped %d reading(s) for members whose SOP "
                "role does not cover the document",
                doc.id,
                len(skipped),
            )
        user_ids -= skipped

    if not user_ids:
        return {"readings_created": 0, "readers_notified": 0}

    # Find any pre-existing Reading rows for this version (defensive against
    # double-approve — the unique constraint on (user_id, version_id) would
    # also catch it, but we want to skip cleanly without IntegrityErrors).
    existing_user_ids = {
        row[0]
        for row in db.query(Reading.user_id)
        .filter(Reading.version_id == version.id, Reading.user_id.in_(user_ids))
        .all()
    }
    to_create = user_ids - existing_user_ids

    # Used only for the batch notification's wording below — whether this is
    # the document's first-ever revision, not any individual reader's history.
    is_first_revision = version.rev_number <= 1
    code_snapshot = _compute_version_code(doc, version)

    created_readings: list[Reading] = []
    for user_id in to_create:
        # Per-reader: unread only if they've never actually read a prior
        # version of this document — not based on the version's rev_number.
        has_read_before = _has_user_ever_read_document(
            db, user_id=user_id, document_id=doc.id
        )
        status_label = (
            SopReadingStatusLabel.update
            if has_read_before
            else SopReadingStatusLabel.new
        )
        read_status = (
            SopReadingStatus.updated if has_read_before else SopReadingStatus.unread
        )
        _deactivate_superseded_pending_readings(
            db, user_id=user_id, document_id=doc.id, keep_version_id=version.id
        )
        r = Reading(
            company_id=company_id,
            user_id=user_id,
            version_id=version.id,
            document_id=doc.id,
            version_code=code_snapshot,
            status=status_label,
            read_status=read_status,
            active=True,
        )
        db.add(r)
        created_readings.append(r)

    # Flush so the rows have ids before we upsert latest status.
    db.flush()

    # Upsert LatestDocumentReadStatus for each user — points at the new version.
    for r in created_readings:
        _upsert_latest_read_status(db, reading=r, company_id=company_id)

    # Notify each reader. Notification table writes do not commit; safe_commit
    # in the caller atomically persists readings + notifications + version
    # transition.
    # Must stay system-authored (author_id=None): the approver may themselves
    # belong to a reading group on this document, and chatter excludes the
    # author from fan-out — authoring by the approver would silently suppress
    # their own mandatory-reading notification while the Reading row (and the
    # read-by-effective-date obligation) still exists.
    doc_name = doc.name
    reader_ids = [r.user_id for r in created_readings]
    sop_notify(
        db,
        res_model="sop_documents",
        res_id=doc.id,
        company_id=company_id,
        subject=f"New SOP to read: {doc_name}",
        body=(
            "An updated revision of an SOP you read has been approved."
            if not is_first_revision
            else "A new SOP has been published for your reading group."
        ),
        mention=reader_ids,
    )
    notified = len(reader_ids)

    return {
        "readings_created": len(created_readings),
        "readers_notified": notified,
    }


def _user_can_see_any_reading(db: Session, user_id: UUID) -> bool:
    """Who may read a Reading row that isn't their own — `manage_readings`
    (Document Admin tier or the Reading Admin add-on) plus platform admins."""
    from .rights import has_sop_right

    return has_sop_right(db, user_id, "manage_readings")
