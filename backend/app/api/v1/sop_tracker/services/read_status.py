from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from api.v1.hr.models import Employee

from ..models import (
    Document,
    DocumentType,
    LatestDocumentReadStatus,
    SopVersion,
)


def _employee_display_name(employee: Employee) -> str:
    """preferred_name or 'first last'. Sprint 1 display-name convention."""
    if employee.preferred_name:
        return employee.preferred_name
    return f"{employee.first_name} {employee.last_name}"


def _load_employee_for_tenant(
    db: Session, *, employee_id: UUID, company_id: UUID
) -> Employee:
    emp = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    return emp


def list_status_for_employee(
    db: Session, *, employee: Employee, company_id: UUID
) -> list[dict]:
    """Return one row per document this employee has been assigned to read,
    via the LatestDocumentReadStatus snapshot. The employee's user_id is
    required — if NULL, return an empty list (no readings could ever have been
    created for an unlinked employee)."""
    if employee.user_id is None:
        return []
    rows = (
        db.query(LatestDocumentReadStatus, Document, DocumentType, SopVersion)
        .join(Document, Document.id == LatestDocumentReadStatus.document_id)
        .outerjoin(DocumentType, DocumentType.id == Document.type_id)
        .join(SopVersion, SopVersion.id == LatestDocumentReadStatus.version_id)
        .filter(
            LatestDocumentReadStatus.user_id == employee.user_id,
            LatestDocumentReadStatus.company_id == company_id,
        )
        .order_by(Document.name.asc())
        .all()
    )
    items: list[dict] = []
    for status, doc, doc_type, version in rows:
        code = None
        if doc_type and doc.type_count is not None:
            code = (
                f"{doc_type.code_prefix}:{doc.type_count:03d}:{version.rev_number:02d}"
            )
        items.append(
            {
                "document_id": doc.id,
                "document_name": doc.name,
                "document_code": code,
                "version_id": status.version_id,
                "reading_id": status.reading_id,
                "read_status": status.read_status.value
                if hasattr(status.read_status, "value")
                else status.read_status,
                "date_read": status.date_read,
            }
        )
    return items


def _load_document_for_tenant(
    db: Session, *, document_id: UUID, company_id: UUID
) -> Document:
    doc = (
        db.query(Document)
        .filter(Document.id == document_id, Document.company_id == company_id)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


def list_status_for_document(
    db: Session, *, document_id: UUID, company_id: UUID
) -> list[dict]:
    """Return one row per user assigned to read this document."""
    rows = (
        db.query(LatestDocumentReadStatus)
        .filter(
            LatestDocumentReadStatus.document_id == document_id,
            LatestDocumentReadStatus.company_id == company_id,
        )
        .all()
    )
    # Same reasoning as the compliance report: this grid is what an owner reads
    # to see who still owes them a signature, so it must not list someone whose
    # role cannot open the document.
    if rows:
        from .reading_scope import users_in_scope_for

        in_scope = users_in_scope_for(
            db, pairs={(r.user_id, document_id) for r in rows}
        )
        rows = [r for r in rows if (r.user_id, document_id) in in_scope]
    if not rows:
        return []

    # Bulk-load the employees keyed by user_id (left outer — some users may
    # not have an HR Employee row).
    user_ids = [r.user_id for r in rows]
    emps_by_user_id = {
        e.user_id: e
        for e in db.query(Employee).filter(Employee.user_id.in_(user_ids)).all()
    }

    items: list[dict] = []
    for row in rows:
        emp = emps_by_user_id.get(row.user_id)
        items.append(
            {
                "user_id": row.user_id,
                "employee_id": emp.id if emp else None,
                "employee_display_name": _employee_display_name(emp) if emp else None,
                "version_id": row.version_id,
                "reading_id": row.reading_id,
                "read_status": row.read_status.value
                if hasattr(row.read_status, "value")
                else row.read_status,
                "date_read": row.date_read,
            }
        )
    return items


def _user_can_see_any_grid(db: Session, user_id: UUID) -> bool:
    """Who may look at a read-status grid that isn't their own.

    `manage_readings`, so it covers the Document Admin tier and anyone given
    the Reading Admin add-on, plus platform admins.
    """
    from .rights import has_sop_right

    return has_sop_right(db, user_id, "manage_readings")
