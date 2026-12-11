"""Context builders for SOP Tracker PDF reports."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from bs4 import BeautifulSoup
from dateutil.relativedelta import relativedelta
from fastapi import HTTPException, status
from sqlalchemy.orm import Session, joinedload

from api.v1.company.models import Company
from api.v1.hr.models import DocumentType as HrDocumentType
from api.v1.users.models import User
from core.config import config
from core.report_engine import fetch_logo_as_base64
from core.validators import company_today

from .models import (
    Document,
    DocumentType,
    Signature,
    SignatureKind,
    SopVersion,
    SopVersionState,
)
from .services.documents import compute_document_code
from .services.procedures import list_procedure_tree
from .services.read_status import _load_employee_for_tenant
from .services.reports import (
    employee_history_report,
    employee_readings_report,
    employee_sop_read_report,
    employee_unread_report,
    reading_compliance_report,
    sop_index_report,
    version_expiration_report,
)
from .services.sop_index_snapshots import get_sop_index_snapshot

_REVIEW_STATUS_LABELS = {
    "overdue": "Overdue",
    "due_soon": "Due Soon",
    "current": "Current",
}


def _days_text(days: int) -> str:
    """'3 days overdue' / 'Due today' / '1 day' for the expiration report."""
    if days == 0:
        return "Due today"
    unit = "day" if abs(days) == 1 else "days"
    return f"{abs(days)} {unit} overdue" if days < 0 else f"{days} {unit}"


_READING_STATUS_LABELS = {
    "unread": "Unread",
    "updated": "Needs Re-Read",
}

_READ_STATUS_LABELS = {
    "unread": "Unread",
    "updated": "Update — sign required",
    "read": "Read",
}


def _plain_text(value: str | None) -> str | None:
    """Text of a field that is plain text here but was an Html field in Odoo.

    reason_for_change/reason_for_reject come off a textarea in this app, but
    the Odoo import carried them over as markup (`<p style='...'>Biennial
    review.</p>`). The template autoescapes, so markup would print as literal
    tags; print the text either way.
    """
    if not value:
        return None
    text = BeautifulSoup(value, "html.parser").get_text(separator=" ")
    return " ".join(text.split()) or None


def _company_ctx(db: Session, company_id: UUID) -> dict:
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return {
            "name": "Company",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
            "decimal_accuracy": 2,
            "currency": "USD",
        }
    address_parts = filter(
        None,
        [
            company.address_line1,
            company.city,
            company.state,
            company.postal_code,
            company.country,
        ],
    )
    return {
        "name": company.company_name or "Company",
        "address": ", ".join(address_parts),
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        # Dates print in the company's time zone (core/report_engine.py).
        "timezone": company.timezone,
        "decimal_accuracy": company.decimal_accuracy
        if company.decimal_accuracy is not None
        else 2,
        "currency": company.default_currency or "USD",
    }


def _user_name(user: User | None) -> str | None:
    if user is None:
        return None
    if user.profile and user.profile.full_name:
        return user.profile.full_name
    return user.email


def sop_index_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    include_internal: bool,
) -> dict:
    categories = sop_index_report(
        db, company_id=company_id, include_internal=include_internal
    )
    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "SOP Index",
            "subtitle": "Live",
            "generated_at": None,
            "print_date": datetime.now().strftime("%Y-%m-%d"),
            "categories": categories,
        },
    }


def sop_index_snapshot_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    snapshot_id: UUID,
) -> dict:
    snapshot = get_sop_index_snapshot(
        db, snapshot_id=snapshot_id, company_id=company_id
    )
    categories = [
        {
            "type_id": cat.type_id,
            "type_name": cat.type_name,
            "code_prefix": cat.code_prefix,
            "is_internal": cat.is_internal,
            "documents": [
                {"id": doc.id, "name": doc.name, "code": doc.code}
                for doc in cat.documents
            ],
        }
        for cat in snapshot.categories
    ]
    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "SOP Index",
            "subtitle": snapshot.name,
            "generated_at": snapshot.created_at,
            "print_date": datetime.now().strftime("%Y-%m-%d"),
            "categories": categories,
        },
    }


def sop_version_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    version_id: UUID,
) -> dict:
    version = (
        db.query(SopVersion)
        .filter(SopVersion.id == version_id, SopVersion.company_id == company_id)
        .first()
    )
    if not version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Version not found"
        )

    doc = (
        db.query(Document)
        .filter(Document.id == version.document_id, Document.company_id == company_id)
        .first()
    )
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Document not found"
        )
    type_ = db.query(DocumentType).filter(DocumentType.id == doc.type_id).first()

    history_rows = (
        db.query(SopVersion)
        .filter(
            SopVersion.document_id == doc.id,
            SopVersion.state == SopVersionState.approved,
            # A printed version carries the history up to itself, never the
            # revisions approved after it: Rev 3's print must not announce
            # Rev 4 (Nii, 2026-11-11). A draft holds the revision number it
            # was raised from, so it lists every revision before it.
            SopVersion.rev_number <= version.rev_number,
        )
        .order_by(SopVersion.rev_number.desc())
        .all()
    )

    signatures_by_kind = {
        sig.kind: sig
        for sig in db.query(Signature).filter(Signature.version_id == version.id).all()
    }
    submitter_sig = signatures_by_kind.get(SignatureKind.submitter)
    approver_sig = signatures_by_kind.get(SignatureKind.approver)
    reviewer_sig = signatures_by_kind.get(SignatureKind.reviewer)

    # Prepared by is the document's owner as of this version, as Odoo printed
    # it (Nii, 2026-11-11), not the submitter who raised the revision. There
    # is no version.reviewer_id: sign-off is per-signature, so the reviewer's
    # name comes off that row.
    prepared_by_id = version.document_owner_id or version.owner_id
    reviewed_by_id = reviewer_sig.signed_by_user_id if reviewer_sig else None
    user_ids = {prepared_by_id, version.approver_id, reviewed_by_id}
    user_ids.discard(None)
    users_by_id = {
        u.id: u
        for u in db.query(User)
        .options(joinedload(User.profile))
        .filter(User.id.in_(user_ids))
        .all()
    }

    document_code = compute_document_code(
        doc, type_, latest_approved_rev=version.rev_number
    )
    printed_at = datetime.now()

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": doc.name,
            "subtitle": f"Rev {version.rev_number}",
            "print_date": printed_at.strftime("%Y-%m-%d"),
            # A printed copy is only valid for 2 days — past that, a reader
            # should pull a fresh one rather than trust one that may now be
            # stale against a newer approved version. Fixed MM/DD/YYYY
            # wording per spec, not the company's own date format.
            "print_footer": (
                f"Date Printed: {printed_at:%m/%d/%Y}, and this printed "
                f"copy is valid until {printed_at + timedelta(days=2):%m/%d/%Y} only"
            ),
        },
        "document": {
            "id": doc.id,
            "name": doc.name,
            "code": document_code,
        },
        "version": {
            "id": version.id,
            "state": version.state.value,
            "rev_number": version.rev_number,
            "date_effective": version.date_effective,
            "datetime_approved": version.datetime_approved,
            "content": version.content,
            "definitions": version.definitions,
            "safety": version.safety,
            "equipment_and_materials": version.equipment_and_materials,
            "references": version.references,
            "attachments_appendices": version.attachments_appendices,
            "owner_name": _user_name(users_by_id.get(prepared_by_id)),
            "approver_name": _user_name(users_by_id.get(version.approver_id)),
            "reviewer_name": _user_name(users_by_id.get(reviewed_by_id)),
        },
        # Reviewer sign-off row on the PDF is gated on the region's flag, not
        # on whether this particular version has one — a region that just
        # turned the sub-feature on should see the (empty) row on old
        # versions too, matching how "Prepared by" / "Approved by" always
        # render regardless of whether they're signed yet.
        "reviewer_enabled": config.FEATURE_SOP_REVIEWER,
        "procedures": list_procedure_tree(
            db, version_id=version.id, company_id=company_id
        ),
        "history": [
            {
                "rev_number": h.rev_number,
                "datetime_approved": h.datetime_approved,
                "reason_for_change": _plain_text(h.reason_for_change),
            }
            for h in history_rows
        ],
        # Each row prints the date its own signature was made, not the
        # approval date for all three (Nii, 2026-11-11).
        "signatures": {
            "submitter": _signature_ctx(submitter_sig),
            "approver": _signature_ctx(approver_sig),
            "reviewer": _signature_ctx(reviewer_sig),
        },
    }


def _signature_ctx(sig: Signature | None) -> dict | None:
    if sig is None:
        return None
    return {"image": sig.image_base64, "id": sig.id, "signed_at": sig.signed_at}


def employee_record_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    employee_id: UUID,
    section: str = "readings",
) -> dict:
    employee = _load_employee_for_tenant(
        db, employee_id=employee_id, company_id=company_id
    )
    display_name = (employee.preferred_name or "").strip() or (
        f"{employee.first_name} {employee.last_name}"
    )

    readings = []
    history = []
    if section == "readings":
        # Only SOPs the employee has actually acknowledged — an assignment
        # still awaiting a read has no date_read and does not belong on the
        # "READ SOPs" print-out.
        readings = [
            r
            for r in employee_readings_report(
                db, employee=employee, company_id=company_id
            )
            if r["date_read"] is not None
        ]
        subtitle = "Read SOPs"
    else:
        history = [
            {
                **h,
                "read_status_label": _READ_STATUS_LABELS.get(
                    h["read_status"], h["read_status"]
                ),
            }
            for h in employee_history_report(
                db, employee=employee, company_id=company_id
            )
        ]
        subtitle = "Full History"

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": display_name,
            "subtitle": subtitle,
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "employee": {"id": employee.id, "name": display_name},
        "section": section,
        "readings": readings,
        "history": history,
    }


def sop_read_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    employee_id: UUID,
) -> dict:
    employee = _load_employee_for_tenant(
        db, employee_id=employee_id, company_id=company_id
    )
    display_name = (employee.preferred_name or "").strip() or (
        f"{employee.first_name} {employee.last_name}"
    )

    readings = employee_sop_read_report(db, employee=employee, company_id=company_id)

    # HR's loader re-checks the sign-off against the current readings first:
    # readings changed since the employee signed void the signatures, so this
    # print never shows a signature over a list the employee didn't sign.
    from api.v1.hr.services import load_verified_signable

    signable, _voided = load_verified_signable(
        db, HrDocumentType.sop, employee_id, company_id=company_id
    )
    signatures = {
        "employee": {
            "name": (_user_name(signable.employee_signed_by) if signable else None)
            or display_name,
            "image": signable.employee_signature if signable else None,
            "id": signable.employee_signature_uuid if signable else None,
            "date": signable.employee_signed_date if signable else None,
        },
        "approver": {
            "name": _user_name(signable.approver) if signable else None,
            "image": signable.approver_signature if signable else None,
            "id": signable.approver_signature_uuid if signable else None,
            "date": signable.approver_signed_date if signable else None,
        },
    }

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": display_name,
            "subtitle": "Standard Operating Procedures (SOPs) Read",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "employee": {"id": employee.id, "name": display_name},
        "readings": readings,
        "signatures": signatures,
    }


def employee_unread_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    employee_id: UUID,
) -> dict:
    employee = _load_employee_for_tenant(
        db, employee_id=employee_id, company_id=company_id
    )
    display_name = (employee.preferred_name or "").strip() or (
        f"{employee.first_name} {employee.last_name}"
    )

    readings = [
        {
            **r,
            "read_status_label": _READ_STATUS_LABELS.get(
                r["read_status"], r["read_status"]
            ),
        }
        for r in employee_unread_report(db, employee=employee, company_id=company_id)
    ]

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": display_name,
            "subtitle": "SOPs Not Yet Read",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "employee": {"id": employee.id, "name": display_name},
        "readings": readings,
    }


def version_expiration_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    month: int = 6,
    include_overdue: bool = True,
) -> dict:
    rows = version_expiration_report(
        db, company_id=company_id, month=month, include_overdue=include_overdue
    )

    owner_ids = {r["owner_id"] for r in rows}
    owner_ids.discard(None)
    owners_by_id = {
        u.id: u
        for u in db.query(User)
        .options(joinedload(User.profile))
        .filter(User.id.in_(owner_ids))
        .all()
    }

    # "no_review_date" is always 0: version_expiration_report only ever
    # returns documents that already have an effective date (a document
    # without one is skipped before it reaches `rows`). Kept as an explicit
    # stat so the summary boxes match the legacy report's 4-box layout.
    stats = {
        "overdue": 0,
        "due_soon": 0,
        "current": 0,
        "no_review_date": 0,
        "total": len(rows),
    }
    items = []
    for r in rows:
        stats[r["review_status"]] = stats.get(r["review_status"], 0) + 1
        days = r["days_until_due"]
        items.append(
            {
                **r,
                "owner_name": _user_name(owners_by_id.get(r["owner_id"])),
                "review_status_label": _REVIEW_STATUS_LABELS.get(
                    r["review_status"], r["review_status"]
                ),
                "days_text": _days_text(days),
                "row_class": "row-overdue"
                if r["review_status"] == "overdue"
                else ("row-due-soon" if r["review_status"] == "due_soon" else ""),
            }
        )

    today = company_today(db, company_id)
    target_date = today + relativedelta(months=month)

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "Due for Expiration",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "meta": {
            "month": month,
            "target_date": target_date,
            "include_overdue": include_overdue,
        },
        "stats": stats,
        "items": items,
    }


def reading_compliance_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    include_updated: bool = False,
    user_id: UUID | None = None,
    include_business_procedures: bool = False,
) -> dict:
    rows = reading_compliance_report(
        db,
        company_id=company_id,
        include_updated=include_updated,
        user_id=user_id,
        include_business_procedures=include_business_procedures,
    )

    user_ids = {r["user_id"] for r in rows}
    users_by_id = {
        u.id: u
        for u in db.query(User)
        .options(joinedload(User.profile))
        .filter(User.id.in_(user_ids))
        .all()
    }

    stats = {
        "total_assignments": len(rows),
        "total_unread": 0,
        "total_updated": 0,
    }
    unique_sops: set[UUID] = set()
    users_by_id_bucket: dict[UUID, dict] = {}
    for r in rows:
        unique_sops.add(r["document_id"])
        if r["read_status"] == "unread":
            stats["total_unread"] += 1
        else:
            stats["total_updated"] += 1

        user = users_by_id.get(r["user_id"])
        bucket = users_by_id_bucket.setdefault(
            r["user_id"],
            {
                "user_name": _user_name(user) or r["user_email"],
                "user_email": r["user_email"],
                "readings": [],
            },
        )
        bucket["readings"].append(
            {
                **r,
                "status_label": _READING_STATUS_LABELS.get(
                    r["read_status"], r["read_status"]
                ),
                "row_class": "row-unread"
                if r["read_status"] == "unread"
                else "row-updated",
            }
        )
    stats["unique_users"] = len(users_by_id_bucket)
    stats["unique_sops"] = len(unique_sops)
    users = sorted(users_by_id_bucket.values(), key=lambda u: u["user_name"])

    filter_user = "All Users"
    if user_id is not None:
        filtered = db.query(User).filter(User.id == user_id).first()
        if filtered:
            filter_user = _user_name(filtered) or filtered.email

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "SOP Reading Compliance Report",
            "subtitle": "Overdue SOP reading assignments",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "meta": {
            "include_updated": include_updated,
            "include_business_procedures": include_business_procedures,
            "filter_user": filter_user,
        },
        "stats": stats,
        "users": users,
    }
