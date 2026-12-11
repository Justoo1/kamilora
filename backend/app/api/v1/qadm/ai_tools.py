"""Read-only QADM tools for the AI assistant.

Owned by the qadm module and auto-discovered by
``api.v1.ai_assistant.tools.discovery`` (every ``api/v1/<module>/ai_tools.py``
is imported before the first registry build). The dependency runs one way:
this file imports the assistant's ``@tool`` decorator; the assistant imports
nothing from here by name.

Read-only on purpose: every QADM mutation is a signed, state-machine-guarded
GxP action (audits, findings, CAPAs, deviations, document formats all sign on
their closing transitions) — the assistant answers "where is RPT-2026-0005?"
and leaves the transitions to the humans who must sign them. All five record
types share one ``get_qadm_record`` lookup keyed by the reference-number
prefixes the sequences module stamps (AUD- / RPT- / QCAPA- / QDEV- / QNCR-), so
the model never needs to know which table a reference lives in.
"""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from api.v1.ai_assistant.tool_context import ToolContext
from api.v1.ai_assistant.tools.registry import tool
from api.v1.qadm.domain.state_machine import (
    AuditState,
    CapaState,
    DeviationState,
    DocumentFormatState,
    FindingState,
)
from api.v1.qadm.models import (
    Audit,
    Capa,
    Deviation,
    DocumentFormat,
    DocumentFormatTask,
    DocumentFormatType,
    Finding,
)
from core.search import LIKE_ESCAPE, contains_pattern

# Shown to the model by list_apps; matched against the user's message by the
# keyword warm-start (see ai_assistant/tools/registry.py). The bare prefixes
# ("rpt", "aud", "qcapa", "qdev", "qncr") are deliberate: a message quoting a
# reference number like RPT-2026-0005 warm-starts this app without an
# open_app hop.
AI_APP_LABEL = "Quality Assurance (QADM)"
AI_APP_DESCRIPTION = (
    "Look up QA audits, audit findings, CAPAs, deviations/NCRs and report "
    "document formats by reference number (AUD-, RPT-, QCAPA-, QDEV-, QNCR-), "
    "list them by state, and show one record's full detail."
)
AI_APP_ALIASES = [
    "qa",
    "quality",
    "quality assurance",
    "audit",
    "audits",
    "finding",
    "findings",
    # Not the bare "deviation"/"capa"/"ncr": those name the Deviation
    # Tracker's records (DEV-/NCR-/CAPA-); QADM's own carry a Q prefix.
    "qa capa",
    "qa deviation",
    "report production",
    "document format",
    "rpt",
    "aud",
    "qcapa",
    "qdev",
    "qncr",
]
AI_APP_PROMPTS = [
    "Which QA CAPAs are still open?",
    "List this year's audits and their findings",
]

DEFAULT_LIMIT = 20
MAX_LIMIT = 50

RecordType = Literal["audit", "finding", "document_format", "capa", "deviation"]

# Reference-number prefix → record type (the sequences module's codes).
_PREFIXES = {
    "AUD-": "audit",
    "RPT-": "document_format",
    "QCAPA-": "capa",
    "QDEV-": "deviation",
    "QNCR-": "deviation",
}

_STATE_ENUMS = {
    "audit": AuditState,
    "finding": FindingState,
    "document_format": DocumentFormatState,
    "capa": CapaState,
    "deviation": DeviationState,
}


def _user_label(db: Session, user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    from api.v1.user_profiles.models import UserProfile
    from api.v1.users.models import User

    profile = db.query(UserProfile).filter(UserProfile.user_id == user_id).first()
    if profile is not None and profile.full_name:
        return profile.full_name
    user = db.query(User).filter(User.id == user_id).first()
    return user.email if user else str(user_id)


def _state_value(state) -> str | None:
    if state is None:
        return None
    return state.value if hasattr(state, "value") else str(state)


def _short(text: str | None, n: int = 120) -> str | None:
    if not text:
        return text
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


# ── search ───────────────────────────────────────────────────────────────────


def _search_qadm(db: Session, *, company_id: UUID, q: str, limit: int) -> list[dict]:
    """One resolver across all five record types — also the module's
    AI_APP_SEARCH handler behind the generic ``search_records`` tool. Rows
    carry the reference (when the type has one) plus the UUID
    ``get_qadm_record`` takes."""
    needle = contains_pattern(q)
    rows: list[dict] = []

    for audit in (
        db.query(Audit)
        .filter(
            Audit.company_id == company_id,
            Audit.audit_number.ilike(needle, escape=LIKE_ESCAPE)
            | Audit.scope_description.ilike(needle, escape=LIKE_ESCAPE),
        )
        .order_by(Audit.created_at.desc())
        .limit(limit)
    ):
        rows.append(
            {
                "category": "audit",
                "id": audit.id,
                "reference": audit.audit_number,
                "label": _short(audit.scope_description) or audit.audit_number,
                "state": _state_value(audit.state),
            }
        )

    for finding in (
        db.query(Finding)
        .filter(
            Finding.company_id == company_id,
            Finding.title.ilike(needle, escape=LIKE_ESCAPE)
            | Finding.description.ilike(needle, escape=LIKE_ESCAPE),
        )
        .order_by(Finding.created_at.desc())
        .limit(limit)
    ):
        rows.append(
            {
                "category": "finding",
                "id": finding.id,
                "reference": None,
                "label": finding.title,
                "state": _state_value(finding.state),
            }
        )

    for production in (
        db.query(DocumentFormat)
        .filter(
            DocumentFormat.company_id == company_id,
            DocumentFormat.production_number.ilike(needle, escape=LIKE_ESCAPE),
        )
        .order_by(DocumentFormat.created_at.desc())
        .limit(limit)
    ):
        rows.append(
            {
                "category": "document_format",
                "id": production.id,
                "reference": production.production_number,
                "label": production.production_number,
                "state": _state_value(production.state),
            }
        )

    for capa in (
        db.query(Capa)
        .filter(
            Capa.company_id == company_id,
            Capa.capa_number.ilike(needle, escape=LIKE_ESCAPE)
            | Capa.problem_description.ilike(needle, escape=LIKE_ESCAPE),
        )
        .order_by(Capa.created_at.desc())
        .limit(limit)
    ):
        rows.append(
            {
                "category": "capa",
                "id": capa.id,
                "reference": capa.capa_number,
                "label": _short(capa.problem_description) or capa.capa_number,
                "state": _state_value(capa.state),
            }
        )

    for deviation in (
        db.query(Deviation)
        .filter(
            Deviation.company_id == company_id,
            Deviation.deviation_number.ilike(needle, escape=LIKE_ESCAPE)
            | Deviation.description.ilike(needle, escape=LIKE_ESCAPE),
        )
        .order_by(Deviation.created_at.desc())
        .limit(limit)
    ):
        rows.append(
            {
                "category": "deviation",
                "id": deviation.id,
                "reference": deviation.deviation_number,
                "label": _short(deviation.description) or deviation.deviation_number,
                "state": _state_value(deviation.state),
            }
        )

    return rows[:limit]


AI_APP_SEARCH = _search_qadm


class SearchQadmParams(BaseModel):
    q: str = Field(
        min_length=1,
        description="Reference number (AUD-/RPT-/QCAPA-/QDEV-/QNCR-…) or text.",
    )
    limit: int = Field(default=5, ge=1, le=20)


@tool(
    name="search_qadm",
    description=(
        "Resolve a reference number or text to QADM records only: QA audits, "
        "findings, CAPAs, deviations/NCRs and report document formats, "
        "returned as {category, id, reference, label, state}. Use the id with "
        "get_qadm_record for full detail. It knows nothing about accounting or "
        "facility records."
    ),
    required_permission=("qadm", ["read"]),
)
def search_qadm(db: Session, params: SearchQadmParams, *, ctx: ToolContext):
    return _search_qadm(db, company_id=ctx.company_id, q=params.q, limit=params.limit)


# ── list ─────────────────────────────────────────────────────────────────────


class ListQadmRecordsParams(BaseModel):
    record_type: RecordType = Field(
        description=(
            "audit | finding | document_format (report production, RPT "
            "numbers) | capa | deviation (deviations and NCRs)."
        )
    )
    state: str | None = Field(
        default=None, description="Optional state filter, e.g. 'draft', 'completed'."
    )
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)


_MODELS = {
    "audit": Audit,
    "finding": Finding,
    "document_format": DocumentFormat,
    "capa": Capa,
    "deviation": Deviation,
}


def _summary(db: Session, kind: str, record) -> dict:
    if kind == "audit":
        return {
            "id": record.id,
            "reference": record.audit_number,
            "audit_type": record.audit_type,
            "state": _state_value(record.state),
            "priority": _state_value(record.priority),
            "scheduled_date": record.scheduled_date,
            "lead_auditor": _user_label(db, record.lead_auditor_id),
        }
    if kind == "finding":
        return {
            "id": record.id,
            "title": record.title,
            "severity": _state_value(record.severity),
            "classification": _state_value(record.classification),
            "state": _state_value(record.state),
            "due_date": record.due_date,
        }
    if kind == "document_format":
        return {
            "id": record.id,
            "reference": record.production_number,
            "state": _state_value(record.state),
            "due_date": record.due_date,
        }
    if kind == "capa":
        return {
            "id": record.id,
            "reference": record.capa_number,
            "problem": _short(record.problem_description),
            "state": _state_value(record.state),
            "owner": _user_label(db, record.owner_id),
            "due_date": record.due_date,
        }
    return {  # deviation
        "id": record.id,
        "reference": record.deviation_number,
        "record_type": _state_value(record.record_type),
        "description": _short(record.description),
        "state": _state_value(record.state),
    }


@tool(
    name="list_qadm_records",
    description=(
        "List QADM records of one type (audit, finding, document_format, capa "
        "or deviation), newest first, with an optional state filter. Returns "
        "compact rows; use get_qadm_record for one record's full detail."
    ),
    required_permission=("qadm", ["read"]),
)
def list_qadm_records(db: Session, params: ListQadmRecordsParams, *, ctx: ToolContext):
    model = _MODELS[params.record_type]
    query = db.query(model).filter(model.company_id == ctx.company_id)
    if params.state is not None:
        enum_cls = _STATE_ENUMS[params.record_type]
        try:
            state = enum_cls(params.state.strip().lower())
        except ValueError:
            valid = ", ".join(s.value for s in enum_cls)
            raise ValueError(
                f"'{params.state}' is not a {params.record_type} state. "
                f"Valid states: {valid}."
            ) from None
        query = query.filter(model.state == state)
    total = query.count()
    records = query.order_by(model.created_at.desc()).limit(params.limit).all()
    return {
        "record_type": params.record_type,
        "total_matching": total,
        "returned": len(records),
        "rows": [_summary(db, params.record_type, r) for r in records],
    }


# ── detail ───────────────────────────────────────────────────────────────────


class GetQadmRecordParams(BaseModel):
    reference: str = Field(
        min_length=1,
        description=(
            "A reference number (AUD-/RPT-/QCAPA-/QDEV-/QNCR-…) or a record UUID "
            "from search_qadm."
        ),
    )
    record_type: RecordType | None = Field(
        default=None,
        description=(
            "Only needed when the reference is a UUID and you already know "
            "the type; reference numbers imply their type by prefix."
        ),
    )


def _resolve(
    db: Session, ctx: ToolContext, params: GetQadmRecordParams
) -> tuple[str, object]:
    reference = params.reference.strip()
    kinds = [params.record_type] if params.record_type else None

    try:
        record_id = UUID(reference)
    except ValueError:
        record_id = None

    if record_id is None:
        implied = next(
            (
                kind
                for prefix, kind in _PREFIXES.items()
                if reference.upper().startswith(prefix)
            ),
            None,
        )
        for kind in kinds or ([implied] if implied else list(_MODELS)):
            if kind is None or kind == "finding":
                continue  # findings have no reference number
            model = _MODELS[kind]
            number_column = {
                "audit": Audit.audit_number,
                "document_format": DocumentFormat.production_number,
                "capa": Capa.capa_number,
                "deviation": Deviation.deviation_number,
            }[kind]
            record = (
                db.query(model)
                .filter(
                    model.company_id == ctx.company_id,
                    number_column.ilike(reference),
                )
                .first()
            )
            if record is not None:
                return kind, record
        raise ValueError(
            f"No QADM record with reference '{reference}' was found. Try "
            "search_qadm to locate it, or check the number with the user."
        )

    for kind in kinds or list(_MODELS):
        model = _MODELS[kind]
        record = (
            db.query(model)
            .filter(model.company_id == ctx.company_id, model.id == record_id)
            .first()
        )
        if record is not None:
            return kind, record
    raise ValueError(
        f"No QADM record with id {record_id} was found. Use the id exactly as "
        "search_qadm returned it."
    )


def _detail(db: Session, kind: str, record) -> dict:
    base = _summary(db, kind, record)
    if kind == "audit":
        findings = (
            db.query(Finding)
            .filter(Finding.audit_id == record.id)
            .order_by(Finding.sequence_in_audit)
            .limit(10)
            .all()
        )
        return {
            **base,
            "scope_description": record.scope_description,
            "actual_start_date": record.actual_start_date,
            "actual_end_date": record.actual_end_date,
            "completed_at": record.completed_at,
            "on_hold_reason": record.on_hold_reason,
            "cancelled_reason": record.cancelled_reason,
            "file_location": record.file_location,
            "findings": [
                {
                    "id": f.id,
                    "seq": f.sequence_in_audit,
                    "title": f.title,
                    "severity": _state_value(f.severity),
                    "state": _state_value(f.state),
                }
                for f in findings
            ],
        }
    if kind == "finding":
        audit = db.query(Audit).filter(Audit.id == record.audit_id).first()
        return {
            **base,
            "audit_reference": audit.audit_number if audit else None,
            "audit_id": record.audit_id,
            "description": record.description,
            "assignee": _user_label(db, record.assignee_id),
            "disposition_outcome": _state_value(record.disposition_outcome),
            "disposition_reason": record.disposition_reason,
            "closed_at": record.closed_at,
            "capa_id": record.capa_id,
        }
    if kind == "document_format":
        format_type = (
            db.query(DocumentFormatType)
            .filter(DocumentFormatType.id == record.format_type_id)
            .first()
        )
        tasks = (
            db.query(DocumentFormatTask)
            .filter(DocumentFormatTask.production_id == record.id)
            .order_by(DocumentFormatTask.sequence)
            .limit(15)
            .all()
        )
        return {
            **base,
            "format_type": format_type.name if format_type else None,
            "study_id": record.study_id,
            "dm_owner": _user_label(db, record.dm_owner_id),
            "qa_owner": _user_label(db, record.qa_owner_id),
            "sd_owner": _user_label(db, record.sd_owner_id),
            "created_by": _user_label(db, record.created_by_id),
            "completed_at": record.completed_at,
            "on_hold_reason": record.on_hold_reason,
            "cancelled_reason": record.cancelled_reason,
            "file_location": record.file_location,
            "tasks": [
                {
                    "name": t.name,
                    "state": _state_value(t.state),
                    "required": t.is_required,
                    "assignee": _user_label(db, t.assignee_id),
                }
                for t in tasks
            ],
        }
    if kind == "capa":
        return {
            **base,
            "problem_description": record.problem_description,
            "source_type": _state_value(record.source_type),
            "source_id": record.source_id,
            "root_cause_method": _state_value(record.root_cause_method),
            "root_cause_summary": record.root_cause_summary,
            "corrective_action_plan": record.corrective_action_plan,
            "preventive_action_plan": record.preventive_action_plan,
            "implementation_notes": record.implementation_notes,
            "implemented_at": record.implemented_at,
            "effectiveness_check_due_date": record.effectiveness_check_due_date,
            "effectiveness_check_outcome": _state_value(
                record.effectiveness_check_outcome
            ),
            "closed_at": record.closed_at,
            "cancelled_reason": record.cancelled_reason,
        }
    return {  # deviation
        **base,
        "description": record.description,
        "reported_by": _user_label(db, record.reported_by_id),
        "immediate_containment_action": record.immediate_containment_action,
        "investigation_summary": record.investigation_summary,
        "root_cause_summary": record.root_cause_summary,
        "disposition_outcome": _state_value(record.disposition_outcome),
        "disposition_reason": record.disposition_reason,
        "recurrence_flag": record.recurrence_flag,
        "capa_id": record.capa_id,
        "closed_at": record.closed_at,
        "cancelled_reason": record.cancelled_reason,
    }


@tool(
    name="get_qadm_record",
    description=(
        "One QADM record's full detail by reference number (AUD-2026-0001, "
        "RPT-2026-0005, QCAPA-…, QDEV-…, QNCR-…) or by UUID from search_qadm. An "
        "audit includes its findings; a document format includes its checklist "
        "tasks and owners."
    ),
    required_permission=("qadm", ["read"]),
)
def get_qadm_record(db: Session, params: GetQadmRecordParams, *, ctx: ToolContext):
    kind, record = _resolve(db, ctx, params)
    return {"record_type": kind, **_detail(db, kind, record)}
