"""Stateless report helpers and date math used by the daily reconciliation
task + the report endpoints (SOP-700..705).

The SOP "review cycle" date math lives in `documents.review_status_for`:

    next_review_date = version.date_effective + 2 years   (the review due date)

with the review window ("due soon") opening 3 months before it.
"""

from datetime import UTC, date, datetime, tzinfo
from uuid import UUID

from dateutil.relativedelta import relativedelta
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.v1.hr.models import Employee
from api.v1.users.models import User
from core.validators import company_zone

from ..models import (
    Document,
    DocumentType,
    Reading,
    SopReadingStatus,
    SopVersion,
    SopVersionState,
)
from .documents import review_status_for


def compute_next_review_date(
    version: SopVersion, tz: tzinfo | None = None
) -> date | None:
    """Return the date by which this version's parent document must be
    reviewed (effective + 2 years), or None if the version has no effective
    date yet. `tz` is the company's time zone (see `review_status_for`)."""
    return review_status_for(version.date_effective, date.today(), tz)[0]


def days_until_review(
    version: SopVersion, *, today: date | None = None, tz: tzinfo | None = None
) -> int | None:
    """Days from `today` (default: today in `tz`, else UTC) to next_review_date.

    Returns None if next_review_date is None. Negative = overdue.
    """
    nrd = compute_next_review_date(version, tz)
    if nrd is None:
        return None
    if today is None:
        today = datetime.now(tz or UTC).date()
    return (nrd - today).days


def reading_compliance_report(
    db: Session,
    *,
    company_id: UUID,
    include_updated: bool = False,
    user_id: UUID | None = None,
    include_business_procedures: bool = False,
) -> list[dict]:
    """Return overdue readings (date_effective in the past, not yet read).

    Default: only `read_status=unread`. Add `updated` when include_updated=True.
    Default: exclude documents whose type is_internal=True (business procedures).
    Use include_business_procedures=True to include them.
    """
    today = datetime.now(UTC).date()

    statuses = [SopReadingStatus.unread]
    if include_updated:
        statuses.append(SopReadingStatus.updated)

    q = (
        db.query(Reading, SopVersion, Document, DocumentType, User)
        .join(SopVersion, SopVersion.id == Reading.version_id)
        .join(Document, Document.id == Reading.document_id)
        .outerjoin(DocumentType, DocumentType.id == Document.type_id)
        .join(User, User.id == Reading.user_id)
        .filter(
            Reading.company_id == company_id,
            Reading.active.is_(True),
            Reading.read_status.in_(statuses),
            SopVersion.date_effective.isnot(None),
            SopVersion.date_effective < datetime.now(UTC),
        )
    )
    if user_id is not None:
        q = q.filter(Reading.user_id == user_id)
    if not include_business_procedures:
        # Exclude internal-type documents. NULL is_internal also excluded.
        q = q.filter(
            (DocumentType.is_internal.is_(False)) | (DocumentType.is_internal.is_(None))
        )

    rows = q.order_by(User.email.asc(), SopVersion.date_effective.asc()).all()

    # Drop rows the reader could never have read. A reading is withdrawn when a
    # role or a document type changes, and creation now refuses out-of-scope
    # members — but this report is the audit artefact, so it must not depend on
    # every upstream path having behaved. Counting an undischargeable row would
    # report someone as non-compliant with an SOP they were never permitted to
    # open, which is a worse failure than missing one.
    if rows:
        from .reading_scope import users_in_scope_for

        in_scope = users_in_scope_for(
            db, pairs={(r[0].user_id, r[0].document_id) for r in rows}
        )
        rows = [r for r in rows if (r[0].user_id, r[0].document_id) in in_scope]

    items: list[dict] = []
    for reading, version, doc, doc_type, user in rows:
        eff_date = (
            version.date_effective.date()
            if hasattr(version.date_effective, "date")
            else version.date_effective
        )
        days_overdue = (today - eff_date).days
        code_prefix = doc_type.code_prefix if doc_type else None
        document_code = (
            f"{code_prefix}:{doc.type_count:03d}:{version.rev_number:02d}"
            if code_prefix
            else None
        )
        items.append(
            {
                "user_id": user.id,
                "user_email": user.email,
                "document_id": doc.id,
                "document_name": doc.name,
                "document_code": document_code,
                "version_id": version.id,
                "version_code": reading.version_code,
                "datetime_approved": version.datetime_approved,
                "date_effective": version.date_effective,
                "days_overdue": days_overdue,
                "read_status": reading.read_status.value
                if hasattr(reading.read_status, "value")
                else reading.read_status,
            }
        )
    return items


def version_expiration_report(
    db: Session,
    *,
    company_id: UUID,
    month: int = 6,
    include_overdue: bool = False,
) -> list[dict]:
    """Return documents whose latest approved version's review due date
    (effective + 2 years) falls between today and `month` months from today.

    Set include_overdue=True to ALSO include rows whose due date has already
    passed. A review due today is not overdue yet, so it is always included.
    """
    zone = company_zone(db, company_id)
    today = datetime.now(zone).date()
    window_end = today + relativedelta(months=month)

    docs = (
        db.query(Document, DocumentType)
        .outerjoin(DocumentType, DocumentType.id == Document.type_id)
        .filter(
            Document.company_id == company_id,
            Document.active.is_(True),
        )
        .all()
    )

    if not docs:
        return []

    doc_ids = [d.id for d, _ in docs]
    row_number = (
        func.row_number()
        .over(
            partition_by=SopVersion.document_id,
            order_by=SopVersion.rev_number.desc(),
        )
        .label("rn")
    )
    sub = (
        select(
            SopVersion.id.label("version_id"),
            SopVersion.document_id.label("doc_id"),
            SopVersion.rev_number,
            SopVersion.date_effective,
            row_number,
        )
        .where(
            SopVersion.state == SopVersionState.approved,
            SopVersion.document_id.in_(doc_ids),
        )
        .subquery()
    )
    latest_rows = db.query(sub).filter(sub.c.rn == 1).all()
    latest_by_doc = {row.doc_id: row for row in latest_rows}

    items: list[dict] = []
    for doc, doc_type in docs:
        latest = latest_by_doc.get(doc.id)
        if latest is None or latest.date_effective is None:
            continue

        next_review, days, status_enum = review_status_for(
            latest.date_effective, today, zone
        )
        status = status_enum.value

        if days < 0 and not include_overdue:
            continue
        if next_review > window_end:
            continue

        prefix = doc_type.code_prefix if doc_type else None
        document_code = (
            f"{prefix}:{doc.type_count:03d}:{latest.rev_number:02d}" if prefix else None
        )

        items.append(
            {
                "document_id": doc.id,
                "document_name": doc.name,
                "document_code": document_code,
                "owner_id": doc.owner_id,
                "version_id": latest.version_id,
                "rev_number": latest.rev_number,
                "date_effective": latest.date_effective,
                "next_review_date": next_review,
                "days_until_due": days,
                "review_status": status,
            }
        )

    items.sort(key=lambda x: x["days_until_due"])
    return items


def latest_approved_report(db: Session, *, company_id: UUID) -> list[dict]:
    """Return one row per active document that has at least one approved
    version, with the LATEST approved version's metadata."""
    # Bulk-fetch latest approved version per active document.
    docs = (
        db.query(Document, DocumentType)
        .outerjoin(DocumentType, DocumentType.id == Document.type_id)
        .filter(
            Document.company_id == company_id,
            Document.active.is_(True),
        )
        .all()
    )
    if not docs:
        return []

    doc_ids = [d.id for d, _ in docs]
    row_number = (
        func.row_number()
        .over(
            partition_by=SopVersion.document_id,
            order_by=SopVersion.rev_number.desc(),
        )
        .label("rn")
    )
    sub = (
        select(
            SopVersion.id.label("version_id"),
            SopVersion.document_id.label("doc_id"),
            SopVersion.rev_number,
            SopVersion.datetime_approved,
            SopVersion.date_effective,
            SopVersion.is_effective,
            row_number,
        )
        .where(
            SopVersion.state == SopVersionState.approved,
            SopVersion.document_id.in_(doc_ids),
        )
        .subquery()
    )
    latest_rows = db.query(sub).filter(sub.c.rn == 1).all()
    latest_by_doc = {row.doc_id: row for row in latest_rows}

    # Bulk-fetch owners.
    owner_ids = {d.owner_id for d, _ in docs}
    owners = {u.id: u for u in db.query(User).filter(User.id.in_(owner_ids)).all()}

    items: list[dict] = []
    for doc, doc_type in docs:
        latest = latest_by_doc.get(doc.id)
        if latest is None:
            continue  # no approved version yet — skip
        owner = owners.get(doc.owner_id)
        prefix = doc_type.code_prefix if doc_type else None
        document_code = (
            f"{prefix}:{doc.type_count:03d}:{latest.rev_number:02d}" if prefix else None
        )
        items.append(
            {
                "document_id": doc.id,
                "document_name": doc.name,
                "document_code": document_code,
                "version_id": latest.version_id,
                "rev_number": latest.rev_number,
                "datetime_approved": latest.datetime_approved,
                "date_effective": latest.date_effective,
                "is_effective": latest.is_effective,
                "owner_id": doc.owner_id,
                "owner_email": owner.email if owner else "",
            }
        )

    items.sort(key=lambda x: x["document_name"])
    return items


def sop_index_report(
    db: Session,
    *,
    company_id: UUID,
    include_internal: bool = False,
) -> list[dict]:
    """Return categories (types) grouped with their active documents.

    Types flagged excluded_index are always omitted — the index is a controlled
    document list, and that flag is the admin's only way to keep a type off it.
    There is deliberately no override parameter: an escape hatch would let the
    report contradict the configuration it is meant to express.

    Default: only non-internal types. Set include_internal=True to also
    include types where is_internal=True.

    Categories without any active documents are omitted.
    """
    # Fetch active docs + their types + latest approved version (for code).
    docs = (
        db.query(Document, DocumentType)
        .join(DocumentType, DocumentType.id == Document.type_id)
        .filter(
            Document.company_id == company_id,
            Document.active.is_(True),
            DocumentType.excluded_index.is_(False),
        )
    )
    if not include_internal:
        docs = docs.filter(DocumentType.is_internal.is_(False))
    # Within a category, sort by the document's numeric code segment
    # (type_count) — the printed index reads e.g. AC:001, AC:002, AC:003 in
    # order, not alphabetically by title.
    rows = docs.order_by(DocumentType.name.asc(), Document.type_count.asc()).all()

    if not rows:
        return []

    # Bulk-fetch latest approved rev_number per doc for the code string.
    doc_ids = [d.id for d, _ in rows]
    row_number = (
        func.row_number()
        .over(
            partition_by=SopVersion.document_id,
            order_by=SopVersion.rev_number.desc(),
        )
        .label("rn")
    )
    sub = (
        select(
            SopVersion.document_id.label("doc_id"),
            SopVersion.rev_number,
            row_number,
        )
        .where(
            SopVersion.state == SopVersionState.approved,
            SopVersion.document_id.in_(doc_ids),
        )
        .subquery()
    )
    latest_rev_by_doc = {
        row.doc_id: row.rev_number for row in db.query(sub).filter(sub.c.rn == 1).all()
    }

    # Group by type.
    categories_by_type_id: dict[UUID, dict] = {}
    for doc, doc_type in rows:
        cat = categories_by_type_id.get(doc_type.id)
        if cat is None:
            cat = {
                "type_id": doc_type.id,
                "type_name": doc_type.name,
                "code_prefix": doc_type.code_prefix,
                "is_internal": doc_type.is_internal,
                "documents": [],
            }
            categories_by_type_id[doc_type.id] = cat
        rev = latest_rev_by_doc.get(doc.id, 0)
        code = f"{doc_type.code_prefix}:{doc.type_count:03d}:{rev:02d}"
        cat["documents"].append(
            {
                "id": doc.id,
                "name": doc.name,
                "code": code,
            }
        )

    return list(categories_by_type_id.values())


def _employee_readings_base_query(db: Session, *, employee: Employee, company_id: UUID):
    """Shared base query for SOP-704/705: every Reading row belonging to this
    employee's linked User, scoped to the tenant. Returns the query (caller
    adds filters + sort)."""
    return (
        db.query(Reading, SopVersion, Document, DocumentType)
        .join(SopVersion, SopVersion.id == Reading.version_id)
        .join(Document, Document.id == Reading.document_id)
        .outerjoin(DocumentType, DocumentType.id == Document.type_id)
        .filter(
            Reading.company_id == company_id,
            Reading.user_id == employee.user_id,
        )
    )


def employee_readings_report(
    db: Session, *, employee: Employee, company_id: UUID
) -> list[dict]:
    """SOP-704: the employee's current reading assignments that carry a read
    date — the Employee Record report's "READ SOPs" table (screen and PDF).

    A reading with no date_read is left out (2026-10-26): either not read yet
    (the "Not Read" view lists those), or marked read by Odoo's historical
    back-fill without a date, which the report can't vouch for."""
    if employee.user_id is None:
        return []

    q = _employee_readings_base_query(
        db, employee=employee, company_id=company_id
    ).filter(Reading.date_read.isnot(None))

    rows = q.order_by(Reading.date_read.desc().nulls_last()).all()

    items: list[dict] = []
    for reading, version, doc, doc_type in rows:
        prefix = doc_type.code_prefix if doc_type else None
        document_code = (
            f"{prefix}:{doc.type_count:03d}:{version.rev_number:02d}"
            if prefix
            else None
        )
        items.append(
            {
                "document_id": doc.id,
                "document_name": doc.name,
                "document_code": document_code,
                "version_id": version.id,
                "version_code": reading.version_code,
                "date_read": reading.date_read,
                "is_printed": reading.is_printed,
            }
        )
    return items


def employee_sop_read_report(
    db: Session, *, employee: Employee, company_id: UUID
) -> list[dict]:
    """Only readings the employee has actually completed (read_status ==
    'read') with a read date — source for the per-employee "SOPs Read"
    acknowledgment PDF. A read with no date (Odoo's historical back-fill)
    is left out (2026-10-26)."""
    if employee.user_id is None:
        return []

    q = _employee_readings_base_query(
        db, employee=employee, company_id=company_id
    ).filter(
        Reading.read_status == SopReadingStatus.read,
        Reading.date_read.isnot(None),
    )

    rows = q.order_by(Reading.date_read.desc().nulls_last()).all()

    items: list[dict] = []
    for reading, version, doc, doc_type in rows:
        prefix = doc_type.code_prefix if doc_type else None
        document_code = (
            f"{prefix}:{doc.type_count:03d}:{version.rev_number:02d}"
            if prefix
            else None
        )
        items.append(
            {
                "document_id": doc.id,
                "document_name": doc.name,
                "document_code": document_code,
                "version_id": version.id,
                "date_read": reading.date_read,
            }
        )
    return items


def employee_unread_report(
    db: Session, *, employee: Employee, company_id: UUID
) -> list[dict]:
    """Versions currently assigned to this employee that they have not yet
    acknowledged — the inverse of `employee_sop_read_report`.

    `active=True` is the scope guarantee here, same as `list_readings_for_me`:
    a reading is deactivated the moment a role/document-type change withdraws
    it, so an active, unread row is always something this employee currently
    owes a read on, never a stale assignment from before a scope change.
    """
    if employee.user_id is None:
        return []

    today = datetime.now(UTC).date()

    q = _employee_readings_base_query(
        db, employee=employee, company_id=company_id
    ).filter(
        Reading.active.is_(True),
        Reading.read_status != SopReadingStatus.read,
    )

    rows = q.order_by(SopVersion.date_effective.asc().nulls_last()).all()

    items: list[dict] = []
    for reading, version, doc, doc_type in rows:
        prefix = doc_type.code_prefix if doc_type else None
        document_code = (
            f"{prefix}:{doc.type_count:03d}:{version.rev_number:02d}"
            if prefix
            else None
        )
        eff_date = (
            version.date_effective.date()
            if hasattr(version.date_effective, "date")
            else version.date_effective
        )
        days_overdue = (today - eff_date).days if eff_date else None
        items.append(
            {
                "document_id": doc.id,
                "document_name": doc.name,
                "document_code": document_code,
                "version_id": version.id,
                "version_code": reading.version_code,
                "read_status": reading.read_status.value
                if hasattr(reading.read_status, "value")
                else reading.read_status,
                "date_effective": version.date_effective,
                "days_overdue": days_overdue,
            }
        )
    return items


def employee_history_report(
    db: Session, *, employee: Employee, company_id: UUID
) -> list[dict]:
    """SOP-705: all readings (including status='old' and inactive)."""
    if employee.user_id is None:
        return []

    q = _employee_readings_base_query(db, employee=employee, company_id=company_id)
    rows = q.order_by(
        SopVersion.datetime_approved.desc().nulls_last(),
        Reading.created_at.desc(),
    ).all()

    items: list[dict] = []
    for reading, version, doc, doc_type in rows:
        prefix = doc_type.code_prefix if doc_type else None
        document_code = (
            f"{prefix}:{doc.type_count:03d}:{version.rev_number:02d}"
            if prefix
            else None
        )
        items.append(
            {
                "document_id": doc.id,
                "document_name": doc.name,
                "document_code": document_code,
                "version_id": version.id,
                "version_code": reading.version_code,
                "status": reading.status.value
                if hasattr(reading.status, "value")
                else reading.status,
                "read_status": reading.read_status.value
                if hasattr(reading.read_status, "value")
                else reading.read_status,
                "date_read": reading.date_read,
                "is_printed": reading.is_printed,
                "active": reading.active,
            }
        )
    return items
