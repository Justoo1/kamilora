"""Context builders for Deviation Tracker's PDF reports (ERP-618).

Same shape as ``qadm/report_contexts.py`` (and before it,
``sop_tracker/report_contexts.py``): each function returns a plain dict of
``{"company": ..., "report": {...}, ...}`` for a Jinja2 template to render
with no business logic of its own — state/severity labels and signer/actor
display names are all resolved here, not in the template. Scope is
deliberately smaller than the legacy module's report wizard, which offered
6 report types and only 1 actually worked: this ships exactly two PDFs, both
real (see docs/JIRA_DEVIATION_TRACKER_SPRINTS.md, ERP-618's AC).
"""

from __future__ import annotations

from datetime import UTC, datetime
from html import escape
from html.parser import HTMLParser
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.users.models import User
from core.report_engine import fetch_logo_as_base64

from .domain.labels import label, state_label
from .domain.state_machine import CapaState
from .models import (
    Capa,
    Deviation,
    DeviationResponsible,
    DeviationTrackerLifecycleHistory,
    DeviationTrackerSignature,
)

#: Formatting the shared RichTextEditor produces. Anything else in a
#: rich-text value — a tag typed or pasted as text, or markup sent straight
#: to the API — is printed literally, escaped, exactly as it was stored
#: (DEV-BUG-13), never interpreted: no images, links, styles or scripts reach
#: the PDF renderer.
_RICH_TEXT_TAGS = frozenset(
    {
        "p",
        "br",
        "strong",
        "b",
        "em",
        "i",
        "u",
        "s",
        "strike",
        "ul",
        "ol",
        "li",
        "blockquote",
        "h1",
        "h2",
        "h3",
        "h4",
        "code",
        "pre",
        "hr",
    }
)
_VOID_TAGS = frozenset({"br", "hr"})


class _RichTextPrinter(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in _RICH_TEXT_TAGS:
            self.out.append(f"<{tag}>")
        else:
            self.out.append(escape(self.get_starttag_text() or ""))

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        if tag in _VOID_TAGS:
            self.out.append(f"<{tag}>")
        else:
            self.out.append(escape(self.get_starttag_text() or ""))

    def handle_endtag(self, tag: str) -> None:
        if tag in _RICH_TEXT_TAGS and tag not in _VOID_TAGS:
            self.out.append(f"</{tag}>")
        elif tag not in _VOID_TAGS:
            self.out.append(escape(f"</{tag}>"))

    def handle_data(self, data: str) -> None:
        self.out.append(escape(data))

    def handle_comment(self, data: str) -> None:
        self.out.append(escape(f"<!--{data}-->"))

    def handle_decl(self, decl: str) -> None:
        self.out.append(escape(f"<!{decl}>"))

    def unknown_decl(self, data: str) -> None:
        self.out.append(escape(f"<![{data}]>"))


def safe_rich_text(value: Any) -> str | None:
    """Rich-text HTML reduced to plain formatting tags; everything else
    escaped. The template prints the result with ``|safe``."""
    if not value:
        return value
    printer = _RichTextPrinter()
    printer.feed(value)
    printer.close()
    rawdata = getattr(printer, "rawdata", "")
    if rawdata:  # an unterminated "<..." the parser held back
        printer.out.append(escape(rawdata))
    return "".join(printer.out)


def rich_or_plain(value: Any) -> str | None:
    """A field that is rich text now but held plain text before (a
    deviation's description, before 2026-11-26): HTML through
    ``safe_rich_text``, plain text escaped with its line breaks kept."""
    if not value:
        return value
    if "<" in value and ">" in value:
        return safe_rich_text(value)
    return str(escape(value)).replace("\n", "<br>")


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
        db.query(DeviationTrackerSignature)
        .filter(
            DeviationTrackerSignature.entity_type == entity_type,
            DeviationTrackerSignature.entity_id == entity_id,
        )
        .order_by(DeviationTrackerSignature.signed_at.asc())
        .all()
    )
    return [
        {
            "id": s.id,
            "signed_meaning": s.signed_meaning,
            "signer_name": user_names.get(s.signer_id, "—"),
            "signed_at": s.signed_at,
            "reason": s.reason,
            "signature_image_base64": s.signature_image_base64,
        }
        for s in signatures
    ]


def _history_ctx(
    db: Session, *, entity_type: str, entity_id: UUID, user_names: dict
) -> list[dict]:
    history = (
        db.query(DeviationTrackerLifecycleHistory)
        .filter(
            DeviationTrackerLifecycleHistory.entity_type == entity_type,
            DeviationTrackerLifecycleHistory.entity_id == entity_id,
        )
        .order_by(DeviationTrackerLifecycleHistory.created_at.asc())
        .all()
    )
    return [
        {
            "from_state": state_label(CapaState, h.from_state),
            "to_state": state_label(CapaState, h.to_state),
            "action": h.action.value.replace("_", " ").title(),
            "reason": h.reason,
            "actor_name": user_names.get(h.actor_id, "—"),
            "created_at": h.created_at,
        }
        for h in history
    ]


def _print_meta(title: str, subtitle: str | None = None) -> dict:
    return {
        "title": title,
        "subtitle": subtitle,
        "print_date": datetime.now(UTC).date(),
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

    raw_signatures = (
        db.query(DeviationTrackerSignature.signer_id)
        .filter(
            DeviationTrackerSignature.entity_type == "dvt_deviation",
            DeviationTrackerSignature.entity_id == deviation.id,
        )
        .all()
    )
    responsible_ids = [
        row.user_id
        for row in db.query(DeviationResponsible)
        .filter(DeviationResponsible.deviation_id == deviation.id)
        .all()
    ]
    #: Includes every signature's signer, not just the reporter — a prior
    #: version of this context only resolved ``reported_by_id``, so any
    #: signature by the reviewer/author/final-signer (almost always a
    #: different user) silently rendered "—" instead of their name.
    user_names = _user_names(
        db,
        {
            deviation.reported_by_id,
            deviation.study_contributor_id,
            deviation.study_director_id,
            deviation.responsible_party_id,
            deviation.assigned_to_id,
            *(row.signer_id for row in raw_signatures),
            *responsible_ids,
        },
    )

    return {
        "company": _company_ctx(db, company_id),
        "report": _print_meta(f"Deviation Report — {deviation.deviation_number}"),
        "deviation": {
            "deviation_number": deviation.deviation_number,
            "record_type": label(deviation.record_type),
            "state": label(deviation.state),
            "severity": label(deviation.severity),
            "functional_area": label(deviation.functional_area),
            "department_impacted": label(deviation.department_impacted),
            "reported_by_name": user_names.get(deviation.reported_by_id, "—"),
            "study_label": deviation.study_label,
            "sponsor_name": deviation.sponsor_name,
            "study_director_name": user_names.get(deviation.study_director_id),
            "responsible_party_name": user_names.get(deviation.responsible_party_id),
            "assigned_to_name": user_names.get(deviation.assigned_to_id),
            "protocol_deviation_number": deviation.protocol_deviation_number,
            "facility_deviation_number": deviation.facility_deviation_number,
            "date_completed": deviation.date_completed,
            "responsible_names": [user_names.get(uid, "—") for uid in responsible_ids],
            "due_date": deviation.due_date,
            "date_of_occurrence": deviation.date_of_occurrence,
            "date_initiated": deviation.date_initiated,
            "study_day": deviation.study_day,
            "description": rich_or_plain(deviation.description),
            "directive": safe_rich_text(deviation.directive),
            "impact_note": safe_rich_text(deviation.impact_note),
            "additional_information": deviation.additional_information,
            "affected_animal": deviation.affected_animal,
            "sop_section_title": deviation.sop_section_title,
            "protocol_section_title": deviation.protocol_section_title,
            "method_section_title": deviation.method_section_title,
            "method_sequence": deviation.method_sequence,
            "external_study_director": deviation.external_study_director,
            "study_contributor_name": user_names.get(
                deviation.study_contributor_id, "—"
            ),
            "immediate_containment_action": deviation.immediate_containment_action,
            "investigation_summary": deviation.investigation_summary,
            "root_cause_summary": deviation.root_cause_summary,
            "disposition_outcome": label(deviation.disposition_outcome),
            "disposition_reason": deviation.disposition_reason,
            "recurrence_flag": deviation.recurrence_flag,
            "recurrence_of_number": recurrence_of_number,
            "capa_number": capa_number,
            "closed_at": deviation.closed_at,
            "is_active": deviation.is_active,
        },
        "signatures": _signatures_ctx(
            db,
            entity_type="dvt_deviation",
            entity_id=deviation.id,
            user_names=user_names,
        ),
    }


# ── CAPA Report ───────────────────────────────────────────────────────────


def capa_report_pdf_ctx(db: Session, *, company_id: UUID, capa_id: UUID) -> dict:
    capa = (
        db.query(Capa).filter(Capa.id == capa_id, Capa.company_id == company_id).one()
    )
    deviation = db.query(Deviation).filter(Deviation.id == capa.deviation_id).first()

    raw_history = (
        db.query(DeviationTrackerLifecycleHistory)
        .filter(
            DeviationTrackerLifecycleHistory.entity_type == "dvt_capa",
            DeviationTrackerLifecycleHistory.entity_id == capa.id,
        )
        .all()
    )
    user_names = _user_names(db, {capa.owner_id, *(h.actor_id for h in raw_history)})
    history = _history_ctx(
        db, entity_type="dvt_capa", entity_id=capa.id, user_names=user_names
    )

    return {
        "company": _company_ctx(db, company_id),
        "report": _print_meta(f"CAPA Report — {capa.capa_number}"),
        "capa": {
            "capa_number": capa.capa_number,
            "deviation_number": deviation.deviation_number if deviation else "—",
            "capa_type": label(capa.capa_type),
            "state": label(capa.state),
            "priority": label(capa.priority),
            "problem_description": capa.problem_description,
            "root_cause_method": label(capa.root_cause_method),
            "root_cause_summary": capa.root_cause_summary,
            "impact_assessment": capa.impact_assessment,
            "corrective_action": capa.corrective_action,
            "preventive_action": capa.preventive_action,
            "owner_name": user_names.get(capa.owner_id, "Unassigned"),
            "target_completion_date": capa.target_completion_date,
            "actual_completion_date": capa.actual_completion_date,
            "effectiveness_check_date": capa.effectiveness_check_date,
            "effectiveness_verified": capa.effectiveness_verified,
            "effectiveness_comments": capa.effectiveness_comments,
            "closed_at": capa.closed_at,
        },
        "history": history,
        "signatures": _signatures_ctx(
            db, entity_type="dvt_capa", entity_id=capa.id, user_names=user_names
        ),
    }
