"""Quality Dashboard: one server-aggregated endpoint (Phase 6).

Mirrors ``facility``'s ``get_today_activity_dashboard`` precedent — several
small, targeted queries combined in Python, not one giant join and not five
separate client-side fetches. Each KPI tile gets its own count plus a short
"due soon" list, pre-resolved (label/href) so the frontend never needs a
follow-up lookup per item.
"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from core.validators import company_today

from ..domain.state_machine import (
    AuditState,
    CapaState,
    DeviationState,
    DocumentFormatState,
    FindingState,
)
from ..models import Audit, Capa, Deviation, DocumentFormat, Finding

DUE_SOON_WINDOW_DAYS = 7
MAX_ITEMS_PER_KPI = 5

_OPEN_FINDING_STATES = (
    FindingState.open,
    FindingState.in_progress,
    FindingState.disposition_pending,
)
_CAPA_TERMINAL_STATES = (CapaState.closed, CapaState.cancelled)
_DEVIATION_TERMINAL_STATES = (DeviationState.closed, DeviationState.cancelled)
_AUDIT_TERMINAL_STATES = (AuditState.completed, AuditState.cancelled)
_DOCUMENT_FORMAT_TERMINAL_STATES = (
    DocumentFormatState.completed,
    DocumentFormatState.cancelled,
)


def _kpi(count: int, items: list[dict]) -> dict:
    return {"count": count, "items": items}


def get_dashboard(db: Session, *, company_id: UUID, today: date | None = None) -> dict:
    today = today or company_today(db, company_id)
    due_soon_by = today + timedelta(days=DUE_SOON_WINDOW_DAYS)

    # ── Open findings ───────────────────────────────────────────────────
    findings_q = (
        db.query(Finding)
        .filter(
            Finding.company_id == company_id, Finding.state.in_(_OPEN_FINDING_STATES)
        )
        .order_by(Finding.due_date.asc().nulls_last())
    )
    open_findings_count = findings_q.count()
    open_findings_items = [
        {
            "id": f.id,
            "label": f.title,
            "due_date": f.due_date,
            "href": f"/qadm/audits/{f.audit_id}/findings/{f.id}",
        }
        for f in findings_q.limit(MAX_ITEMS_PER_KPI).all()
    ]

    # ── Open CAPAs ───────────────────────────────────────────────────────
    capas_q = (
        db.query(Capa)
        .filter(Capa.company_id == company_id, ~Capa.state.in_(_CAPA_TERMINAL_STATES))
        .order_by(Capa.due_date.asc().nulls_last())
    )
    open_capas_count = capas_q.count()
    open_capas_items = [
        {
            "id": c.id,
            "label": c.capa_number,
            "due_date": c.due_date,
            "href": f"/qadm/capas/{c.id}",
        }
        for c in capas_q.limit(MAX_ITEMS_PER_KPI).all()
    ]

    # ── CAPAs with an overdue effectiveness check ───────────────────────
    capa_overdue_eff_q = (
        db.query(Capa)
        .filter(
            Capa.company_id == company_id,
            Capa.state == CapaState.pending_effectiveness_check,
            Capa.effectiveness_check_due_date.isnot(None),
            Capa.effectiveness_check_due_date < today,
        )
        .order_by(Capa.effectiveness_check_due_date.asc())
    )
    capas_overdue_effectiveness_count = capa_overdue_eff_q.count()
    capas_overdue_effectiveness_items = [
        {
            "id": c.id,
            "label": c.capa_number,
            "due_date": c.effectiveness_check_due_date,
            "href": f"/qadm/capas/{c.id}",
        }
        for c in capa_overdue_eff_q.limit(MAX_ITEMS_PER_KPI).all()
    ]

    # ── Open deviations/NCRs ─────────────────────────────────────────────
    # No due_date field on Deviation — ordered oldest-open-first instead, a
    # reasonable proxy for "needs attention" when no due date exists.
    deviations_q = (
        db.query(Deviation)
        .filter(
            Deviation.company_id == company_id,
            ~Deviation.state.in_(_DEVIATION_TERMINAL_STATES),
        )
        .order_by(Deviation.created_at.asc())
    )
    open_deviations_count = deviations_q.count()
    open_deviations_items = [
        {
            "id": d.id,
            "label": d.deviation_number,
            "due_date": None,
            "href": f"/qadm/deviations/{d.id}",
        }
        for d in deviations_q.limit(MAX_ITEMS_PER_KPI).all()
    ]

    # ── Document formats (Document Formats) due soon ──────────────────
    productions_q = (
        db.query(DocumentFormat)
        .filter(
            DocumentFormat.company_id == company_id,
            ~DocumentFormat.state.in_(_DOCUMENT_FORMAT_TERMINAL_STATES),
            DocumentFormat.due_date.isnot(None),
            DocumentFormat.due_date <= due_soon_by,
        )
        .order_by(DocumentFormat.due_date.asc())
    )
    document_formats_due_soon_count = productions_q.count()
    document_formats_due_soon_items = [
        {
            "id": p.id,
            "label": p.production_number,
            "due_date": p.due_date,
            "href": f"/qadm/document-formats/{p.id}",
        }
        for p in productions_q.limit(MAX_ITEMS_PER_KPI).all()
    ]

    # ── Overdue audits ───────────────────────────────────────────────────
    audits_q = (
        db.query(Audit)
        .filter(
            Audit.company_id == company_id,
            ~Audit.state.in_(_AUDIT_TERMINAL_STATES),
            Audit.scheduled_date.isnot(None),
            Audit.scheduled_date < today,
        )
        .order_by(Audit.scheduled_date.asc())
    )
    audits_overdue_count = audits_q.count()
    audits_overdue_items = [
        {
            "id": a.id,
            "label": a.audit_number,
            "due_date": a.scheduled_date,
            "href": f"/qadm/audits/{a.id}",
        }
        for a in audits_q.limit(MAX_ITEMS_PER_KPI).all()
    ]

    return {
        "open_findings": _kpi(open_findings_count, open_findings_items),
        "open_capas": _kpi(open_capas_count, open_capas_items),
        "capas_overdue_effectiveness": _kpi(
            capas_overdue_effectiveness_count, capas_overdue_effectiveness_items
        ),
        "open_deviations": _kpi(open_deviations_count, open_deviations_items),
        "document_formats_due_soon": _kpi(
            document_formats_due_soon_count, document_formats_due_soon_items
        ),
        "audits_overdue": _kpi(audits_overdue_count, audits_overdue_items),
    }
