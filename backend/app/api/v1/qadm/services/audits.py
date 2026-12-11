"""Audit CRUD and lifecycle (Phase 1 of the QADM rebuild)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.sequences import services as sequence_services
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort

from .. import document_links
from ..domain.errors import DomainError
from ..domain.labels import label
from ..domain.state_machine import (
    AUDIT_TERMINAL_STATES,
    AuditState,
    AuditTransitionContext,
    FindingDispositionOutcome,
    FindingState,
    validate_audit_transition,
)
from ..models import Audit, AuditPriority, AuditType, Finding, LifecycleAction
from . import audit_types as audit_types_service
from . import chatter_log, esignature, lifecycle_history
from .rules import date_order, not_future, read_only
from .tenant_refs import (
    require_room_in_company,
    require_study_in_company,
    require_user_in_company,
)

ENTITY_TYPE = "qadm_audit"
SEQUENCE_CODE = "qadm_audit"


def _signed_audit_content(db: Session, audit_id: UUID) -> dict:
    """What an ``audit_completion`` signature fixes.

    "Complete" attests to the findings, not just the header, so every
    finding's disposition is part of what gets hashed — an edit to a finding
    after signing must show up as a chain break, not slip past unnoticed.
    """
    audit = db.query(Audit).filter(Audit.id == audit_id).one()
    findings = (
        db.query(Finding)
        .filter(Finding.audit_id == audit_id)
        .order_by(Finding.sequence_in_audit.asc())
        .all()
    )
    return {
        "audit_number": audit.audit_number,
        "audit_type": audit.audit_type,
        "study_id": str(audit.study_id) if audit.study_id else None,
        "room_id": str(audit.room_id) if audit.room_id else None,
        "findings": [
            {
                "id": str(f.id),
                "severity": f.severity.value,
                "classification": f.classification.value,
                "disposition_outcome": (
                    f.disposition_outcome.value if f.disposition_outcome else None
                ),
            }
            for f in findings
        ],
    }


esignature.register_content_builder(ENTITY_TYPE, _signed_audit_content)


#: Clicking a column heading sorts by it (``?sort=key`` / ``?sort=-key``).
AUDIT_SORT_COLUMNS = {
    "audit_number": Audit.audit_number,
    "audit_type": func.lower(AuditType.name),
    "state": Audit.state,
    "scheduled_date": Audit.scheduled_date,
    "priority": Audit.priority,
    "created_at": Audit.created_at,
}


def list_audits_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    state: AuditState | None = None,
    sort: str | None = None,
):
    query = (
        db.query(Audit)
        .outerjoin(AuditType, AuditType.id == Audit.audit_type_id)
        .filter(Audit.company_id == company_id)
    )
    cond = ilike_any(q, Audit.audit_number, Audit.scope_description, AuditType.name)
    if cond is not None:
        query = query.filter(cond)
    if state is not None:
        query = query.filter(Audit.state == state)
    return apply_sort(
        query,
        sort,
        AUDIT_SORT_COLUMNS,
        default=Audit.created_at.desc(),
        tiebreak=Audit.id.desc(),
    )


def get_audit(db: Session, audit_id: UUID, *, company_id: UUID) -> Audit:
    audit = (
        db.query(Audit)
        .filter(Audit.id == audit_id, Audit.company_id == company_id)
        .first()
    )
    if audit is None:
        raise HTTPException(status_code=404, detail="Audit not found")
    return audit


def create_audit(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    audit_type: str,
    in_life_audit_type: str | None = None,
    study_id: UUID | None,
    room_id: UUID | None,
    scope_description: str | None,
    lead_auditor_id: UUID | None,
    scheduled_date: date | None,
    priority: AuditPriority = AuditPriority.normal,
) -> Audit:
    draw = sequence_services.next_by_code(db, company_id, SEQUENCE_CODE)
    if draw is None:
        raise HTTPException(
            status_code=500,
            detail=f"No '{SEQUENCE_CODE}' sequence configured for this company",
        )

    audit_type_row = audit_types_service.get_audit_type_by_code(
        db, audit_type, company_id=company_id
    )
    in_life_audit_type_row = (
        audit_types_service.get_in_life_audit_type_by_code(
            db, in_life_audit_type, company_id=company_id
        )
        if in_life_audit_type
        else None
    )
    require_study_in_company(db, study_id, company_id=company_id)
    require_room_in_company(db, room_id, company_id=company_id)
    require_user_in_company(db, lead_auditor_id, company_id=company_id)

    audit = Audit(
        company_id=company_id,
        audit_number=draw.formatted,
        audit_type_id=audit_type_row.id,
        in_life_audit_type_id=(
            in_life_audit_type_row.id if in_life_audit_type_row else None
        ),
        study_id=study_id,
        room_id=room_id,
        scope_description=scope_description,
        lead_auditor_id=lead_auditor_id,
        scheduled_date=scheduled_date,
        priority=priority,
        state=AuditState.draft,
    )
    db.add(audit)
    db.flush()

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=audit.id,
        actor_id=actor_id,
        what=f"Audit {audit.audit_number}",
    )
    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=audit.id,
        action=LifecycleAction.transition,
        to_state=AuditState.draft.value,
        actor_id=actor_id,
    )
    safe_commit(db)
    return audit


#: Changing what an audit even covers shouldn't be possible mid-review —
#: same reasoning as Document Format's Study/Format Type rule.
_SCOPE_FIELDS = frozenset({"audit_type", "in_life_audit_type", "study_id", "room_id"})


def update_audit(db: Session, audit_id: UUID, *, company_id: UUID, **fields) -> Audit:
    """``fields`` is expected to already be
    ``AuditUpdate.model_dump(exclude_unset=True)`` from the controller.
    Guarded by the ``update_audit`` verb at the route level; Audit
    Type/Study/Room additionally require the audit still be in Draft."""
    audit = get_audit(db, audit_id, company_id=company_id)
    if audit.state in AUDIT_TERMINAL_STATES:
        raise read_only("audit", label(audit.state).lower())

    if (_SCOPE_FIELDS & fields.keys()) and audit.state != AuditState.draft:
        raise HTTPException(
            status_code=409,
            detail="Audit Type, Study, and Room can only be changed while the "
            "audit is in Draft.",
        )
    if "audit_type" in fields and fields["audit_type"] is None:
        fields.pop("audit_type")

    # Actual dates record what happened, so they can't be in the future, and
    # the end can't precede the start — compared on the merged values so a
    # PATCH of just one side is still checked against the stored other side.
    for key, text in (
        ("actual_start_date", "Actual start date"),
        ("actual_end_date", "Actual end date"),
    ):
        if key in fields:
            not_future(db, company_id, fields[key], label=text, field=key)
    date_order(
        fields.get("actual_start_date", audit.actual_start_date),
        fields.get("actual_end_date", audit.actual_end_date),
        start_label="Actual start date",
        end_label="Actual end date",
        end_field="actual_end_date",
    )
    before = chatter_log.snapshot(audit, Audit.TRACKED_FIELDS)
    old_study_id = audit.study_id

    #: ``audit_type``/``in_life_audit_type`` are read-only code properties
    #: on the model (derived from the catalog relationship) — resolve them
    #: to the real FK columns rather than ``setattr``-ing the property.
    if "audit_type" in fields:
        code = fields.pop("audit_type")
        row = audit_types_service.get_audit_type_by_code(
            db, code, company_id=company_id
        )
        audit.audit_type_id = row.id
    if "in_life_audit_type" in fields:
        code = fields.pop("in_life_audit_type")
        row = (
            audit_types_service.get_in_life_audit_type_by_code(
                db, code, company_id=company_id
            )
            if code
            else None
        )
        audit.in_life_audit_type_id = row.id if row else None

    if "study_id" in fields:
        require_study_in_company(db, fields["study_id"], company_id=company_id)
    if "room_id" in fields:
        require_room_in_company(db, fields["room_id"], company_id=company_id)
    if "lead_auditor_id" in fields:
        require_user_in_company(db, fields["lead_auditor_id"], company_id=company_id)

    for key, value in fields.items():
        setattr(audit, key, value)

    db.flush()
    if audit.study_id != old_study_id:
        document_links.on_study_changed(
            db, company_id=company_id, res_model=ENTITY_TYPE, res_id=audit.id
        )
    chatter_log.record_changes(
        db,
        obj=audit,
        before=before,
        fields=Audit.TRACKED_FIELDS,
        res_model=ENTITY_TYPE,
        company_id=company_id,
    )
    safe_commit(db)
    return audit


def _build_context(
    db: Session, audit: Audit, *, force: bool = False
) -> AuditTransitionContext:
    findings = db.query(Finding).filter(Finding.audit_id == audit.id).all()
    unresolved = {
        FindingState.open,
        FindingState.in_progress,
        FindingState.disposition_pending,
    }
    findings_resolved = all(f.state not in unresolved for f in findings)

    def _closed_or_capa_linked(f: Finding) -> bool:
        # The audit does not wait for the CAPA itself to close — only that
        # follow-up was properly initiated and actually linked, not just
        # claimed. A capa_initiated disposition with no capa_id (impossible
        # via the API, since the finding's own transition enforces this, but
        # checked again here as the second line of defense) does not count.
        if f.state is FindingState.closed:
            return True
        return (
            f.disposition_outcome is FindingDispositionOutcome.capa_initiated
            and f.capa_id is not None
        )

    return AuditTransitionContext(
        lead_auditor_assigned=audit.lead_auditor_id is not None,
        scope_description_set=bool((audit.scope_description or "").strip()),
        findings_resolved=findings_resolved,
        findings_closed_or_capa_linked=all(_closed_or_capa_linked(f) for f in findings),
        force=force,
    )


def transition_audit(
    db: Session,
    audit_id: UUID,
    *,
    company_id: UUID,
    target: AuditState,
    actor_id: UUID,
    held_permissions: frozenset[str],
    reason: str | None = None,
    pin: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    signature_image_base64: str | None = None,
) -> Audit:
    """Move an audit to ``target``, or refuse.

    Order matters: validate, apply, sign, record history. Signing happens
    after the state is applied because a signature fixes the state it
    attests to — "complete" is being signed for an audit that IS complete,
    not one about to become so. That is safe because everything here shares
    one transaction: a failed re-authentication raises, ``safe_commit`` is
    never reached, and the session closes without committing.
    """
    audit = get_audit(db, audit_id, company_id=company_id)
    source = audit.state

    context = _build_context(db, audit)
    try:
        transition = validate_audit_transition(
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

    if target is AuditState.on_hold:
        audit.state_before_hold = source.value
        audit.on_hold_reason = reason
    elif source is AuditState.on_hold:
        audit.state_before_hold = None

    if target is AuditState.cancelled:
        audit.cancelled_reason = reason

    if target is AuditState.completed:
        audit.completed_at = datetime.now(UTC)

    audit.state = target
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
            entity_id=audit.id,
            meaning=transition.required_signature,
            signer_id=actor_id,
            pin=pin,
            reason=reason,
            ip_address=ip_address,
            user_agent=user_agent,
            signature_image_base64=signature_image_base64,
        )
        signature_id = signature.id

    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=audit.id,
        action=LifecycleAction.transition,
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
        res_id=audit.id,
        actor_id=actor_id,
        from_state=label(source),
        to_state=label(target),
        reason=reason,
    )
    safe_commit(db)
    return audit


def resume_audit(
    db: Session,
    audit_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    held_permissions: frozenset[str],
) -> Audit:
    """Resume an on-hold audit to the state it was held from."""
    audit = get_audit(db, audit_id, company_id=company_id)
    if audit.state != AuditState.on_hold or not audit.state_before_hold:
        raise HTTPException(
            status_code=409, detail="This audit is not currently on hold."
        )
    target = AuditState(audit.state_before_hold)
    return transition_audit(
        db,
        audit_id,
        company_id=company_id,
        target=target,
        actor_id=actor_id,
        held_permissions=held_permissions,
    )
