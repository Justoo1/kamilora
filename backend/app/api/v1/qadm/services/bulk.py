"""Bulk delete for QADM records and bulk (CSV) import for the three catalogs.

Bulk delete never fails the whole batch: every id the caller named is either
deleted or comes back in ``skipped`` with a reason. The workflow entities
(audit, CAPA, deviation, document format) may only be deleted while still in
``draft`` — anything that has left draft is part of the compliance record —
and never once a signature exists or another record points at them. The
catalogs have no state, so "in use" is the equivalent.

Chatter threads have no FK to their record and by design outlive it (see
``chatter/README.md``), so deletion posts a final note instead of removing the
thread. ``qadm_lifecycle_history`` is the append-only ledger and is left
alone: a draft has no transitions to lose, and its enum has no "deleted"
action (adding one needs a migration).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import name_key

from ..domain.labels import label
from ..domain.state_machine import (
    AuditState,
    CapaState,
    DeviationState,
    DocumentFormatState,
)
from ..models import (
    Audit,
    AuditType,
    Capa,
    CapaAction,
    Deviation,
    DocumentFormat,
    DocumentFormatAction,
    DocumentFormatTask,
    DocumentFormatTaskTemplate,
    DocumentFormatType,
    Finding,
    InLifeAuditType,
    QadmSignature,
)
from ..schemas import (
    AuditTypeCreate,
    BulkDeleteResult,
    BulkDeleteSkipped,
    CatalogImportResult,
    CatalogImportRow,
    DocumentFormatTypeCreate,
    InLifeAuditTypeCreate,
)
from . import chatter_log

# ── Bulk delete ──────────────────────────────────────────────────────────

NOT_FOUND = "Not found."


def _ids_where(db: Session, column, ids: list[UUID], *extra) -> set[UUID]:
    """The distinct values of ``column`` among ``ids`` — for dependents checks."""
    if not ids:
        return set()
    rows = db.query(column).filter(column.in_(ids), *extra).distinct().all()
    return {r[0] for r in rows}


def _signed(
    db: Session, company_id: UUID, entity_type: str, ids: list[UUID]
) -> set[UUID]:
    return _ids_where(
        db,
        QadmSignature.entity_id,
        ids,
        QadmSignature.company_id == company_id,
        QadmSignature.entity_type == entity_type,
    )


Blockers = Callable[[Session, UUID, list[UUID]], dict[UUID, str]]


@dataclass(frozen=True)
class _Spec:
    model: Any
    entity_type: str
    label: str
    #: Draft-only entities name their draft state; catalogs leave it ``None``.
    draft_state: Any | None
    blockers: Blockers
    #: Cleanup of owned child rows, run just before the parent is deleted.
    cleanup: Callable[[Session, list[UUID]], None] | None = None


def _audit_blockers(db, company_id, ids):
    out: dict[UUID, str] = {}
    for i in _signed(db, company_id, "qadm_audit", ids):
        out[i] = "Has e-signatures."
    for i in _ids_where(db, Finding.audit_id, ids):
        out.setdefault(i, "Has findings.")
    return out


def _capa_blockers(db, company_id, ids):
    out: dict[UUID, str] = {}
    for i in _signed(db, company_id, "qadm_capa", ids):
        out[i] = "Has e-signatures."
    for i in _ids_where(db, CapaAction.capa_id, ids):
        out.setdefault(i, "Has CAPA actions.")
    for i in _ids_where(db, Finding.capa_id, ids):
        out.setdefault(i, "Referenced by a finding.")
    for i in _ids_where(db, Deviation.capa_id, ids):
        out.setdefault(i, "Referenced by a deviation.")
    return out


def _deviation_blockers(db, company_id, ids):
    out: dict[UUID, str] = {}
    for i in _signed(db, company_id, "qadm_deviation", ids):
        out[i] = "Has e-signatures."
    for i in _ids_where(db, Capa.source_id, ids):
        out.setdefault(i, "Referenced by a CAPA.")
    for i in _ids_where(db, Deviation.recurrence_of_id, ids):
        out.setdefault(i, "Referenced as the original of a recurring deviation.")
    for i in _ids_where(db, Deviation.id, ids, Deviation.capa_id.isnot(None)):
        out.setdefault(i, "Has a linked CAPA.")
    return out


def _document_format_blockers(db, company_id, ids):
    out: dict[UUID, str] = {}
    for i in _signed(db, company_id, "qadm_report_production", ids):
        out[i] = "Has e-signatures."
    for i in _ids_where(db, DocumentFormatAction.production_id, ids):
        out.setdefault(i, "Has follow-up actions.")
    return out


def _delete_format_tasks(db: Session, ids: list[UUID]) -> None:
    # The checklist is instantiated with the record, so it goes with it.
    db.query(DocumentFormatTask).filter(
        DocumentFormatTask.production_id.in_(ids)
    ).delete(synchronize_session=False)


def _audit_type_blockers(db, company_id, ids):
    return {
        i: "In use by one or more audits."
        for i in _ids_where(db, Audit.audit_type_id, ids)
    }


def _in_life_audit_type_blockers(db, company_id, ids):
    return {
        i: "In use by one or more audits."
        for i in _ids_where(db, Audit.in_life_audit_type_id, ids)
    }


def _format_type_blockers(db, company_id, ids):
    return {
        i: "In use by one or more document formats."
        for i in _ids_where(db, DocumentFormat.format_type_id, ids)
    }


def _delete_templates(db: Session, ids: list[UUID]) -> None:
    db.query(DocumentFormatTaskTemplate).filter(
        DocumentFormatTaskTemplate.format_type_id.in_(ids)
    ).delete(synchronize_session=False)


SPECS: dict[str, _Spec] = {
    "audits": _Spec(Audit, "qadm_audit", "Audit", AuditState.draft, _audit_blockers),
    "capas": _Spec(Capa, "qadm_capa", "CAPA", CapaState.draft, _capa_blockers),
    "deviations": _Spec(
        Deviation,
        "qadm_deviation",
        "Deviation",
        DeviationState.draft,
        _deviation_blockers,
    ),
    "document-formats": _Spec(
        DocumentFormat,
        "qadm_report_production",
        "Document format",
        DocumentFormatState.draft,
        _document_format_blockers,
        _delete_format_tasks,
    ),
    "audit-types": _Spec(AuditType, "", "Audit type", None, _audit_type_blockers),
    "in-life-audit-types": _Spec(
        InLifeAuditType, "", "In-life audit type", None, _in_life_audit_type_blockers
    ),
    "document-format-types": _Spec(
        DocumentFormatType,
        "",
        "Document format type",
        None,
        _format_type_blockers,
        _delete_templates,
    ),
}


def bulk_delete(
    db: Session,
    resource: str,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    ids: list[UUID],
) -> BulkDeleteResult:
    spec = SPECS[resource]
    unique_ids = list(dict.fromkeys(ids))
    rows = (
        db.query(spec.model)
        .filter(spec.model.company_id == company_id, spec.model.id.in_(unique_ids))
        .all()
    )
    by_id = {r.id: r for r in rows}
    skipped: dict[UUID, str] = {i: NOT_FOUND for i in unique_ids if i not in by_id}

    candidates: list[UUID] = []
    for row in rows:
        if spec.draft_state is not None and row.state != spec.draft_state:
            skipped[row.id] = (
                f"Only draft records can be deleted (this one is {label(row.state)})."
            )
        else:
            candidates.append(row.id)

    blockers = spec.blockers(db, company_id, candidates) if candidates else {}
    to_delete = [i for i in candidates if i not in blockers]
    skipped.update({i: blockers[i] for i in candidates if i in blockers})

    if to_delete:
        if spec.cleanup:
            spec.cleanup(db, to_delete)
        for i in to_delete:
            if spec.entity_type:
                chatter_log.log(
                    db,
                    company_id=company_id,
                    res_model=spec.entity_type,
                    res_id=i,
                    actor_id=actor_id,
                    body=f"{spec.label} deleted (bulk delete of a draft).",
                )
            db.delete(by_id[i])
        safe_commit(db)

    return BulkDeleteResult(
        deleted=len(to_delete),
        skipped=[
            BulkDeleteSkipped(id=i, reason=skipped[i])
            for i in unique_ids
            if i in skipped
        ],
    )


# ── Catalog import ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class _ImportSpec:
    schema: type[BaseModel]
    model: Any
    #: Normalised duplicate key of a parsed row / an existing row.
    key_of_row: Callable[[Any], str]
    key_of_existing: Callable[[Any], str]
    key_label: str


def _code(v: Any) -> str:
    # Codes compare case-insensitively (stored lower-case since CB-12).
    return v.code.strip().casefold()


def _name(v: Any) -> str:
    # Names compare ignoring case and extra spaces (CB-13).
    return name_key(v.name) or ""


IMPORT_SPECS: dict[str, _ImportSpec] = {
    "audit-types": _ImportSpec(AuditTypeCreate, AuditType, _code, _code, "code"),
    "in-life-audit-types": _ImportSpec(
        InLifeAuditTypeCreate, InLifeAuditType, _code, _code, "code"
    ),
    "document-format-types": _ImportSpec(
        DocumentFormatTypeCreate, DocumentFormatType, _name, _name, "name"
    ),
}


def _error_message(exc: ValidationError) -> str:
    """Plain per-field wording ("Sequence can't be negative.") — the same
    text the 422 handler gives a form, not pydantic's own."""
    from core.exception_handlers import validation_error_content

    return validation_error_content(list(exc.errors()))["message"]


def import_catalog(
    db: Session,
    resource: str,
    *,
    company_id: UUID,
    rows: list[dict[str, Any]],
    dry_run: bool,
) -> CatalogImportResult:
    spec = IMPORT_SPECS[resource]
    existing = db.query(spec.model).filter(spec.model.company_id == company_id).all()
    seen = {spec.key_of_existing(r) for r in existing}
    #: Names are unique too, even where the duplicate key is the code (CB-13).
    seen_names = {_name(r) for r in existing}

    results: list[CatalogImportRow] = []
    to_create: list[BaseModel] = []
    for n, raw in enumerate(rows, start=1):
        try:
            parsed = spec.schema.model_validate(raw)
        except ValidationError as exc:
            results.append(
                CatalogImportRow(row=n, action="error", message=_error_message(exc))
            )
            continue
        key = spec.key_of_row(parsed)
        if key in seen or _name(parsed) in seen_names:
            results.append(
                CatalogImportRow(
                    row=n,
                    action="skip",
                    message=f"A record with this {spec.key_label} or name already "
                    "exists or is repeated earlier in the file.",
                )
            )
            continue
        seen.add(key)
        seen_names.add(_name(parsed))
        to_create.append(parsed)
        results.append(CatalogImportRow(row=n, action="create"))

    if dry_run or not to_create:
        return CatalogImportResult(rows=results, created=0)

    for parsed in to_create:
        db.add(spec.model(company_id=company_id, **parsed.model_dump()))
    safe_commit(db)
    return CatalogImportResult(rows=results, created=len(to_create))
