"""Finding CRUD and disposition lifecycle (Phase 1 of the QADM rebuild)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..domain.errors import DomainError
from ..domain.labels import label
from ..domain.state_machine import (
    AUDIT_TERMINAL_STATES,
    FindingDispositionOutcome,
    FindingState,
    FindingTransitionContext,
    validate_finding_transition,
)
from ..models import Audit, Finding, LifecycleAction
from . import chatter_log, esignature, lifecycle_history
from .rules import read_only
from .tenant_refs import require_user_in_company

ENTITY_TYPE = "qadm_finding"


def _signed_finding_content(db: Session, finding_id: UUID) -> dict:
    finding = db.query(Finding).filter(Finding.id == finding_id).one()
    return {
        "audit_id": str(finding.audit_id),
        "title": finding.title,
        "description": finding.description,
        "severity": finding.severity.value,
        "classification": finding.classification.value,
        "disposition_outcome": (
            finding.disposition_outcome.value if finding.disposition_outcome else None
        ),
        "disposition_reason": finding.disposition_reason,
    }


esignature.register_content_builder(ENTITY_TYPE, _signed_finding_content)


def get_finding(db: Session, finding_id: UUID, *, company_id: UUID) -> Finding:
    finding = (
        db.query(Finding)
        .filter(Finding.id == finding_id, Finding.company_id == company_id)
        .first()
    )
    if finding is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    return finding


def list_findings_for_audit(
    db: Session, audit_id: UUID, *, company_id: UUID
) -> list[Finding]:
    return (
        db.query(Finding)
        .filter(Finding.audit_id == audit_id, Finding.company_id == company_id)
        .order_by(Finding.sequence_in_audit.asc())
        .all()
    )


def create_finding(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    audit_id: UUID,
    title: str,
    description: str,
    severity,
    classification,
    assignee_id: UUID | None,
    due_date: date | None,
) -> Finding:
    audit = (
        db.query(Audit)
        .filter(Audit.id == audit_id, Audit.company_id == company_id)
        .first()
    )
    if audit is None:
        raise HTTPException(status_code=404, detail="Audit not found")
    if audit.state in AUDIT_TERMINAL_STATES:
        raise read_only("audit", label(audit.state).lower())
    next_seq = (
        db.query(func.coalesce(func.max(Finding.sequence_in_audit), 0))
        .filter(Finding.audit_id == audit_id)
        .scalar()
        + 1
    )
    require_user_in_company(db, assignee_id, company_id=company_id)

    finding = Finding(
        company_id=company_id,
        audit_id=audit_id,
        sequence_in_audit=next_seq,
        title=title,
        description=description,
        severity=severity,
        classification=classification,
        assignee_id=assignee_id,
        due_date=due_date,
        state=FindingState.open,
    )
    db.add(finding)
    db.flush()

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=finding.id,
        actor_id=actor_id,
        what=f"Finding {title}",
    )
    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=finding.id,
        action=LifecycleAction.transition,
        to_state=FindingState.open.value,
        actor_id=actor_id,
    )
    safe_commit(db)
    return finding


def transition_finding(
    db: Session,
    finding_id: UUID,
    *,
    company_id: UUID,
    target: FindingState,
    actor_id: UUID,
    held_permissions: frozenset[str],
    reason: str | None = None,
    pin: str | None = None,
    disposition_outcome: FindingDispositionOutcome | None = None,
    disposition_reason: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    signature_image_base64: str | None = None,
) -> Finding:
    """Move a finding to ``target``, or refuse. Same order as ``transition_audit``:
    validate, apply, sign, record history."""
    finding = get_finding(db, finding_id, company_id=company_id)
    source = finding.state

    effective_outcome = disposition_outcome or finding.disposition_outcome
    context = FindingTransitionContext(
        description_set=bool((finding.description or "").strip()),
        disposition_outcome=effective_outcome,
        capa_linked=finding.capa_id is not None,
    )
    try:
        transition = validate_finding_transition(
            source, target, context, held_permissions
        )
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.status_hint,
            detail={"code": exc.code, "message": exc.message, **exc.details},
        ) from exc

    if transition.requires_reason and not (reason or "").strip():
        raise HTTPException(
            status_code=422,
            detail={
                "code": "transition.reason_required",
                "message": f"Moving to {label(target)} needs a recorded reason.",
                "fields": {"reason": "Reason is required."},
            },
        )

    before = chatter_log.snapshot(finding, Finding.TRACKED_FIELDS)
    if disposition_outcome is not None:
        finding.disposition_outcome = disposition_outcome
    if disposition_reason is not None:
        finding.disposition_reason = disposition_reason
    finding.state = target
    if target is FindingState.closed:
        finding.closed_at = datetime.now(UTC)
    db.flush()

    signature_id = None
    if transition.required_signature is not None:
        if not pin:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "signature.pin_required",
                    "message": "Enter your signature PIN to sign.",
                    "fields": {"pin": "PIN is required."},
                },
            )
        if not signature_image_base64:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "signature.image_required",
                    "message": "Draw or type your signature to sign.",
                    "fields": {"signature_image": "Signature is required."},
                },
            )
        signature = esignature.sign(
            db,
            company_id=company_id,
            entity_type=ENTITY_TYPE,
            entity_id=finding.id,
            meaning=transition.required_signature,
            signer_id=actor_id,
            pin=pin,
            reason=reason,
            ip_address=ip_address,
            user_agent=user_agent,
            signature_image_base64=signature_image_base64,
        )
        signature_id = signature.id

    chatter_log.record_changes(
        db,
        obj=finding,
        before=before,
        fields=Finding.TRACKED_FIELDS,
        res_model=ENTITY_TYPE,
        company_id=company_id,
        actor_id=actor_id,
    )
    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=finding.id,
        action=LifecycleAction.disposition
        if target is FindingState.closed
        else LifecycleAction.transition,
        from_state=source.value,
        to_state=target.value,
        reason=reason,
        signature_id=signature_id,
        actor_id=actor_id,
    )
    chatter_log.log_transition(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=finding.id,
        actor_id=actor_id,
        from_state=label(source),
        to_state=label(target),
        reason=reason,
    )
    safe_commit(db)
    return finding
