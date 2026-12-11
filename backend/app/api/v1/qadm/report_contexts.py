"""Context builders for QADM's PDF reports (Phase 6).

Same shape as ``sop_tracker/report_contexts.py``: each function returns a
plain dict of ``{"company": ..., "report": {...}, ...}`` for a Jinja2
template to render with no business logic of its own — severity/state
labels, "linked CAPA #" resolution, and user display names are all computed
here, not in the template.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.users.models import User
from core.report_engine import fetch_logo_as_base64

from .domain.labels import label, label_of
from .models import (
    Audit,
    Capa,
    Deviation,
    DocumentFormat,
    DocumentFormatTask,
    DocumentFormatType,
    Finding,
    QadmLifecycleHistory,
    QadmSignature,
)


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
    }


def _user_names(db: Session, user_ids: set[UUID | None]) -> dict[UUID, str]:
    ids = [uid for uid in user_ids if uid is not None]
    if not ids:
        return {}
    users = db.query(User).filter(User.id.in_(ids)).all()
    return {
        u.id: (u.profile.full_name if u.profile and u.profile.full_name else u.email)
        for u in users
    }


def _signatures_ctx(
    db: Session, *, entity_type: str, entity_id: UUID, user_names: dict
) -> list[dict]:
    signatures = (
        db.query(QadmSignature)
        .filter(
            QadmSignature.entity_type == entity_type,
            QadmSignature.entity_id == entity_id,
        )
        .order_by(QadmSignature.signed_at.asc())
        .all()
    )
    return [
        {
            "id": s.id,
            "signed_meaning": s.signed_meaning,
            "signer_name": user_names.get(s.signer_id, "—"),
            "signed_at": s.signed_at,
            "reason": s.reason,
        }
        for s in signatures
    ]


def _print_meta(title: str, subtitle: str | None = None) -> dict:
    return {
        "title": title,
        "subtitle": subtitle,
        "print_date": datetime.now(UTC).date(),
    }


# ── Audit Report ─────────────────────────────────────────────────────────


def audit_report_pdf_ctx(db: Session, *, company_id: UUID, audit_id: UUID) -> dict:
    audit = (
        db.query(Audit)
        .filter(Audit.id == audit_id, Audit.company_id == company_id)
        .one()
    )
    findings = (
        db.query(Finding)
        .filter(Finding.audit_id == audit.id)
        .order_by(Finding.sequence_in_audit.asc())
        .all()
    )

    capa_numbers = (
        {
            c.id: c.capa_number
            for c in db.query(Capa.id, Capa.capa_number).filter(
                Capa.id.in_([f.capa_id for f in findings if f.capa_id])
            )
        }
        if any(f.capa_id for f in findings)
        else {}
    )

    user_names = _user_names(
        db,
        {audit.lead_auditor_id, *(f.assignee_id for f in findings)},
    )

    return {
        "company": _company_ctx(db, company_id),
        "report": _print_meta(f"Audit Report — {audit.audit_number}"),
        "audit": {
            "audit_number": audit.audit_number,
            "audit_type": (
                audit.audit_type_catalog.name if audit.audit_type_catalog else "—"
            ),
            "state": label(audit.state),
            "scope_description": audit.scope_description,
            "lead_auditor_name": user_names.get(audit.lead_auditor_id, "Unassigned"),
            "scheduled_date": audit.scheduled_date,
            "actual_start_date": audit.actual_start_date,
            "actual_end_date": audit.actual_end_date,
        },
        "findings": [
            {
                "sequence": f.sequence_in_audit,
                "title": f.title,
                "severity": label(f.severity),
                "classification": label(f.classification),
                "assignee_name": user_names.get(f.assignee_id, "Unassigned"),
                "state": label(f.state),
                "disposition_outcome": (
                    label(f.disposition_outcome) if f.disposition_outcome else "—"
                ),
                "capa_number": capa_numbers.get(f.capa_id, "—"),
            }
            for f in findings
        ],
        "signatures": _signatures_ctx(
            db, entity_type="qadm_audit", entity_id=audit.id, user_names=user_names
        ),
    }


# ── CAPA Report ──────────────────────────────────────────────────────────


def capa_report_pdf_ctx(db: Session, *, company_id: UUID, capa_id: UUID) -> dict:
    capa = (
        db.query(Capa).filter(Capa.id == capa_id, Capa.company_id == company_id).one()
    )
    history = (
        db.query(QadmLifecycleHistory)
        .filter(
            QadmLifecycleHistory.entity_type == "qadm_capa",
            QadmLifecycleHistory.entity_id == capa.id,
        )
        .order_by(QadmLifecycleHistory.created_at.asc())
        .all()
    )
    user_names = _user_names(db, {capa.owner_id, *(h.actor_id for h in history)})

    return {
        "company": _company_ctx(db, company_id),
        "report": _print_meta(f"CAPA Report — {capa.capa_number}"),
        "capa": {
            "capa_number": capa.capa_number,
            "source_type": label(capa.source_type),
            "state": label(capa.state),
            "problem_description": capa.problem_description,
            "root_cause_method": (
                label(capa.root_cause_method) if capa.root_cause_method else "—"
            ),
            "root_cause_summary": capa.root_cause_summary,
            "corrective_action_plan": capa.corrective_action_plan,
            "preventive_action_plan": capa.preventive_action_plan,
            "owner_name": user_names.get(capa.owner_id, "Unassigned"),
            "due_date": capa.due_date,
            "implementation_notes": capa.implementation_notes,
            "implemented_at": capa.implemented_at,
            "effectiveness_check_due_date": capa.effectiveness_check_due_date,
            "effectiveness_check_outcome": (
                label(capa.effectiveness_check_outcome)
                if capa.effectiveness_check_outcome
                else "—"
            ),
            "effectiveness_check_notes": capa.effectiveness_check_notes,
            "closed_at": capa.closed_at,
        },
        "history": [
            {
                "from_state": label_of("CapaState", h.from_state),
                "to_state": label_of("CapaState", h.to_state),
                "action": label(h.action),
                "reason": h.reason,
                "actor_name": user_names.get(h.actor_id, "—"),
                "created_at": h.created_at,
            }
            for h in history
        ],
        "signatures": _signatures_ctx(
            db, entity_type="qadm_capa", entity_id=capa.id, user_names=user_names
        ),
    }


# ── Deviation / NCR Report ───────────────────────────────────────────────


def deviation_report_pdf_ctx(
    db: Session, *, company_id: UUID, deviation_id: UUID
) -> dict:
    deviation = (
        db.query(Deviation)
        .filter(Deviation.id == deviation_id, Deviation.company_id == company_id)
        .one()
    )
    recurrence_of_number = None
    if deviation.recurrence_of_id:
        prior = (
            db.query(Deviation)
            .filter(Deviation.id == deviation.recurrence_of_id)
            .first()
        )
        recurrence_of_number = prior.deviation_number if prior else None
    capa_number = None
    if deviation.capa_id:
        capa = db.query(Capa).filter(Capa.id == deviation.capa_id).first()
        capa_number = capa.capa_number if capa else None

    user_names = _user_names(db, {deviation.reported_by_id})

    return {
        "company": _company_ctx(db, company_id),
        "report": _print_meta(f"Deviation Report — {deviation.deviation_number}"),
        "deviation": {
            "deviation_number": deviation.deviation_number,
            "record_type": label(deviation.record_type),
            "state": label(deviation.state),
            "reported_by_name": user_names.get(deviation.reported_by_id, "—"),
            "description": deviation.description,
            "immediate_containment_action": deviation.immediate_containment_action,
            "investigation_summary": deviation.investigation_summary,
            "root_cause_summary": deviation.root_cause_summary,
            "disposition_outcome": (
                label(deviation.disposition_outcome)
                if deviation.disposition_outcome
                else "—"
            ),
            "disposition_reason": deviation.disposition_reason,
            "recurrence_flag": deviation.recurrence_flag,
            "recurrence_of_number": recurrence_of_number,
            "capa_number": capa_number,
            "closed_at": deviation.closed_at,
        },
        "signatures": _signatures_ctx(
            db,
            entity_type="qadm_deviation",
            entity_id=deviation.id,
            user_names=user_names,
        ),
    }


# ── Document Format Checklist ──────────────────────────────────────────


def document_format_checklist_pdf_ctx(
    db: Session, *, company_id: UUID, production_id: UUID
) -> dict:
    production = (
        db.query(DocumentFormat)
        .filter(
            DocumentFormat.id == production_id,
            DocumentFormat.company_id == company_id,
        )
        .one()
    )
    format_type = (
        db.query(DocumentFormatType)
        .filter(DocumentFormatType.id == production.format_type_id)
        .first()
    )
    tasks = (
        db.query(DocumentFormatTask)
        .filter(DocumentFormatTask.production_id == production.id)
        .order_by(DocumentFormatTask.sequence.asc())
        .all()
    )
    user_names = _user_names(
        db,
        {
            production.dm_owner_id,
            production.qa_owner_id,
            production.sd_owner_id,
            *(t.assignee_id for t in tasks),
        },
    )

    return {
        "company": _company_ctx(db, company_id),
        "report": _print_meta(
            f"Document Format Checklist — {production.production_number}"
        ),
        "production": {
            "production_number": production.production_number,
            "format_type_name": format_type.name if format_type else "—",
            "state": label(production.state),
            "dm_owner_name": user_names.get(production.dm_owner_id, "Unassigned"),
            "qa_owner_name": user_names.get(production.qa_owner_id, "Unassigned"),
            "sd_owner_name": user_names.get(production.sd_owner_id, "Unassigned"),
            "due_date": production.due_date,
        },
        "tasks": [
            {
                "sequence": t.sequence,
                "name": t.name,
                "is_required": t.is_required,
                "state": label(t.state),
                "assignee_name": user_names.get(t.assignee_id, "Unassigned"),
                "completed_at": t.completed_at,
                "waived_reason": t.waived_reason,
            }
            for t in tasks
        ],
    }
