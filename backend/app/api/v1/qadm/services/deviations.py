"""Deviation/NCR: creation, investigation, disposition, and the closed-loop
CAPA linkage (Phase 5).

Net-new — the legacy module had no deviation/non-conformance concept at all.
``spawn_capa_from_deviation`` mirrors ``spawn_capa_from_finding`` exactly: it
writes both the polymorphic ``source_type``/``source_id`` on the CAPA and the
real FK-enforced reverse pointer (``Deviation.capa_id``) atomically, in one
transaction, so the two can never drift.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from api.v1.sequences import services as sequence_services
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error

from .. import document_links
from ..domain.errors import DomainError
from ..domain.labels import label
from ..domain.state_machine import (
    DEVIATION_TERMINAL_STATES,
    DeviationRecordType,
    DeviationState,
    DeviationTransitionContext,
    validate_deviation_transition,
)
from ..models import Deviation, LifecycleAction
from . import chatter_log, esignature, lifecycle_history
from .rules import read_only
from .tenant_refs import (
    require_deviation_in_company,
    require_room_in_company,
    require_study_in_company,
    require_user_in_company,
)

ENTITY_TYPE = "qadm_deviation"

#: One sequence per record type — a deviation and an NCR are numbered from
#: independent no-gap series (QDEV-/QNCR-), not a shared one, so a run of NCRs
#: doesn't leave gaps in the deviation series an inspector would ask about.
_SEQUENCE_CODE_BY_RECORD_TYPE = {
    DeviationRecordType.deviation: "qadm_deviation",
    DeviationRecordType.non_conformance: "qadm_ncr",
}


def _signed_deviation_content(db: Session, deviation_id: UUID) -> dict:
    deviation = db.query(Deviation).filter(Deviation.id == deviation_id).one()
    return {
        "deviation_number": deviation.deviation_number,
        "record_type": deviation.record_type.value,
        "description": deviation.description,
        "immediate_containment_action": deviation.immediate_containment_action,
        "investigation_summary": deviation.investigation_summary,
        "root_cause_summary": deviation.root_cause_summary,
        "disposition_outcome": (
            deviation.disposition_outcome.value
            if deviation.disposition_outcome
            else None
        ),
        "disposition_reason": deviation.disposition_reason,
        "capa_id": str(deviation.capa_id) if deviation.capa_id else None,
    }


esignature.register_content_builder(ENTITY_TYPE, _signed_deviation_content)


DEVIATION_SORT_COLUMNS = {
    "deviation_number": Deviation.deviation_number,
    "record_type": Deviation.record_type,
    "state": Deviation.state,
    "disposition_outcome": Deviation.disposition_outcome,
    "created_at": Deviation.created_at,
}


def list_deviations_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    record_type: DeviationRecordType | None = None,
    state: DeviationState | None = None,
    sort: str | None = None,
):
    query = db.query(Deviation).filter(Deviation.company_id == company_id)
    cond = ilike_any(q, Deviation.deviation_number, Deviation.description)
    if cond is not None:
        query = query.filter(cond)
    if record_type is not None:
        query = query.filter(Deviation.record_type == record_type)
    if state is not None:
        query = query.filter(Deviation.state == state)
    return apply_sort(
        query,
        sort,
        DEVIATION_SORT_COLUMNS,
        default=Deviation.created_at.desc(),
        tiebreak=Deviation.id.desc(),
    )


def get_deviation(db: Session, deviation_id: UUID, *, company_id: UUID) -> Deviation:
    deviation = (
        db.query(Deviation)
        .filter(Deviation.id == deviation_id, Deviation.company_id == company_id)
        .first()
    )
    if deviation is None:
        raise HTTPException(status_code=404, detail="Deviation not found")
    return deviation


def _draw_deviation_number(
    db: Session, company_id: UUID, record_type: DeviationRecordType
) -> str:
    sequence_code = _SEQUENCE_CODE_BY_RECORD_TYPE[record_type]
    draw = sequence_services.next_by_code(db, company_id, sequence_code)
    if draw is None:
        raise HTTPException(
            status_code=500,
            detail=f"No '{sequence_code}' sequence configured for this company",
        )
    return draw.formatted


def create_deviation(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    record_type: DeviationRecordType,
    description: str,
    study_id: UUID | None,
    room_id: UUID | None,
    reported_by_id: UUID | None,
) -> Deviation:
    require_study_in_company(db, study_id, company_id=company_id)
    require_room_in_company(db, room_id, company_id=company_id)
    require_user_in_company(db, reported_by_id, company_id=company_id)
    deviation = Deviation(
        company_id=company_id,
        deviation_number=_draw_deviation_number(db, company_id, record_type),
        record_type=record_type,
        description=description,
        study_id=study_id,
        room_id=room_id,
        reported_by_id=reported_by_id,
        state=DeviationState.draft,
    )
    db.add(deviation)
    db.flush()

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=deviation.id,
        actor_id=actor_id,
        what=f"{label(record_type)} {deviation.deviation_number}",
    )
    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=deviation.id,
        action=LifecycleAction.transition,
        to_state=DeviationState.draft.value,
        actor_id=actor_id,
    )
    safe_commit(db)
    return deviation


def update_deviation(
    db: Session, deviation_id: UUID, *, company_id: UUID, **fields
) -> Deviation:
    """``fields`` is expected to already be ``DeviationUpdate.model_dump(exclude_unset=True)``
    from the controller, so an explicit ``null`` is honored rather than skipped."""
    deviation = get_deviation(db, deviation_id, company_id=company_id)
    if deviation.state in DEVIATION_TERMINAL_STATES:
        raise read_only("record", label(deviation.state).lower())
    if "description" in fields and fields["description"] is None:
        raise field_error("description", "Description is required.")
    if (
        fields.get("recurrence_of_id") is not None
        and fields["recurrence_of_id"] == deviation.id
    ):
        raise field_error(
            "recurrence_of_id", "A record can't be a recurrence of itself."
        )
    if "study_id" in fields:
        require_study_in_company(db, fields["study_id"], company_id=company_id)
    if "room_id" in fields:
        require_room_in_company(db, fields["room_id"], company_id=company_id)
    if "reported_by_id" in fields:
        require_user_in_company(db, fields["reported_by_id"], company_id=company_id)
    recurrence_of_id = fields.get("recurrence_of_id", "__unset__")
    if recurrence_of_id not in ("__unset__", None):
        require_deviation_in_company(db, recurrence_of_id, company_id=company_id)
    before = chatter_log.snapshot(deviation, Deviation.TRACKED_FIELDS)
    old_study_id = deviation.study_id
    for key, value in fields.items():
        setattr(deviation, key, value)
    if recurrence_of_id != "__unset__":
        deviation.recurrence_flag = recurrence_of_id is not None
    db.flush()
    if deviation.study_id != old_study_id:
        document_links.on_study_changed(
            db, company_id=company_id, res_model=ENTITY_TYPE, res_id=deviation.id
        )
    chatter_log.record_changes(
        db,
        obj=deviation,
        before=before,
        fields=Deviation.TRACKED_FIELDS,
        res_model=ENTITY_TYPE,
        company_id=company_id,
    )
    safe_commit(db)
    return deviation


def _build_context(deviation: Deviation) -> DeviationTransitionContext:
    return DeviationTransitionContext(
        description_set=bool((deviation.description or "").strip()),
        investigation_summary_set=bool((deviation.investigation_summary or "").strip()),
        disposition_outcome=deviation.disposition_outcome,
        capa_linked=deviation.capa_id is not None,
    )


def transition_deviation(
    db: Session,
    deviation_id: UUID,
    *,
    company_id: UUID,
    target: DeviationState,
    actor_id: UUID,
    held_permissions: frozenset[str],
    reason: str | None = None,
    pin: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Deviation:
    deviation = get_deviation(db, deviation_id, company_id=company_id)
    source = deviation.state

    context = _build_context(deviation)
    try:
        transition = validate_deviation_transition(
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

    deviation.state = target
    if target is DeviationState.cancelled:
        deviation.cancelled_reason = reason
    if target is DeviationState.closed:
        deviation.closed_at = datetime.now(UTC)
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
        signature = esignature.sign(
            db,
            company_id=company_id,
            entity_type=ENTITY_TYPE,
            entity_id=deviation.id,
            meaning=transition.required_signature,
            signer_id=actor_id,
            pin=pin,
            reason=reason,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        signature_id = signature.id

    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=deviation.id,
        action=LifecycleAction.closure
        if target is DeviationState.closed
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
        res_id=deviation.id,
        actor_id=actor_id,
        from_state=label(source),
        to_state=label(target),
        reason=reason,
    )
    safe_commit(db)
    return deviation
