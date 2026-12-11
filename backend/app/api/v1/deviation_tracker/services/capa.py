"""CAPA: atomic creation from a Deviation, plain-field CRUD, the signed
draft->approved->in_progress->completed->verified->closed lifecycle, and
CAPA Action sub-tasks (ERP-608/609/610).

Standalone implementation — see the module-level note in
``domain/state_machine.py`` for why this isn't shared with ``qadm``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.sequences import services as sequence_services
from api.v1.users.models import User
from core.context import current_actor_id
from core.db import safe_commit
from core.esignature import reauthenticate_pin
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import company_today

from ..domain.errors import DomainError
from ..domain.labels import label
from ..domain.state_machine import (
    CAPA_TERMINAL_STATES,
    CapaActionState,
    CapaPriority,
    CapaState,
    CapaTransitionContext,
    DeviationDispositionOutcome,
    DeviationSeverity,
    validate_capa_transition,
)
from ..models import (
    Capa,
    CapaAction,
    Deviation,
    DeviationTrackerLifecycleAction,
    DeviationTrackerLifecycleHistory,
)
from . import audit, chatter_log, esignature, lifecycle_history
from .deviations import ensure_editable as ensure_deviation_editable

ENTITY_TYPE = "dvt_capa"

#: Auto-mapped at creation from the spawning deviation's severity — the one
#: idea worth keeping from the legacy module's CAPA model — user-overridable
#: afterward via CapaUpdate.
_PRIORITY_BY_SEVERITY: dict[DeviationSeverity, CapaPriority] = {
    DeviationSeverity.critical: CapaPriority.urgent,
    DeviationSeverity.major: CapaPriority.high,
    DeviationSeverity.minor: CapaPriority.medium,
    DeviationSeverity.none: CapaPriority.low,
}

#: Auto-scheduled on completion — same +30-day convention the legacy module used.
_EFFECTIVENESS_CHECK_WINDOW_DAYS = 30


def _signed_capa_content(db: Session, capa_id: UUID) -> dict:
    capa = db.query(Capa).filter(Capa.id == capa_id).one()
    return {
        "capa_number": capa.capa_number,
        "deviation_id": str(capa.deviation_id),
        "problem_description": capa.problem_description,
        "root_cause_method": capa.root_cause_method.value
        if capa.root_cause_method
        else None,
        "root_cause_summary": capa.root_cause_summary,
        "corrective_action": capa.corrective_action,
        "preventive_action": capa.preventive_action,
        "effectiveness_verified": capa.effectiveness_verified,
        "effectiveness_comments": capa.effectiveness_comments,
    }


esignature.register_content_builder(ENTITY_TYPE, _signed_capa_content)


def _draw_capa_number(db: Session, company_id: UUID) -> str:
    draw = sequence_services.next_by_code(db, company_id, "dvt_capa")
    if draw is None:
        raise HTTPException(
            status_code=500, detail="No 'dvt_capa' sequence configured for this company"
        )
    return draw.formatted


def get_capa(db: Session, capa_id: UUID, *, company_id: UUID) -> Capa:
    capa = (
        db.query(Capa).filter(Capa.id == capa_id, Capa.company_id == company_id).first()
    )
    if capa is None:
        raise HTTPException(status_code=404, detail="CAPA not found")
    # Not a column: read by CapaResponse.raised_by_id.
    capa.raised_by_id = capa_creator_id(db, capa)  # type: ignore[attr-defined]
    return capa


#: Column-heading sort keys for ``GET /capas``. Enum columns sort in their
#: declared order (priority low→urgent, state draft→cancelled).
CAPA_SORT_COLUMNS = {
    "capa_number": func.lower(Capa.capa_number),
    "capa_type": Capa.capa_type,
    "priority": Capa.priority,
    "state": Capa.state,
    "target_completion_date": Capa.target_completion_date,
    "created_at": Capa.created_at,
}


def list_capas(
    db: Session,
    *,
    company_id: UUID,
    state: CapaState | None = None,
    q: str | None = None,
    sort: str | None = None,
    deviation_id: UUID | None = None,
) -> list[Capa]:
    query = db.query(Capa).filter(Capa.company_id == company_id)
    if deviation_id is not None:
        query = query.filter(Capa.deviation_id == deviation_id)
    if state is not None:
        query = query.filter(Capa.state == state)
    match = ilike_any(q, Capa.capa_number, Capa.problem_description)
    if match is not None:
        query = query.filter(match)
    query = apply_sort(
        query,
        sort,
        CAPA_SORT_COLUMNS,
        default=Capa.created_at.desc(),
        tiebreak=Capa.id,
    )
    return query.all()


def ensure_editable(capa: Capa) -> None:
    """A closed or cancelled CAPA is read-only, on the API and not just in
    the UI (CB-27)."""
    if capa.state in CAPA_TERMINAL_STATES:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "capa.locked",
                "message": f"This CAPA is {label(capa.state)} and can no longer be changed.",
            },
        )


#: Once a CAPA is marked completed its action list is what was completed —
#: adding or reopening an action afterwards would contradict that.
_ACTIONS_LOCKED_STATES = frozenset(
    {CapaState.completed, CapaState.verified, *CAPA_TERMINAL_STATES}
)


def _ensure_actions_editable(capa: Capa) -> None:
    if capa.state in _ACTIONS_LOCKED_STATES:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "capa.actions_locked",
                "message": (
                    f"This CAPA is {label(capa.state)}, so its actions can no "
                    "longer be added or changed."
                ),
            },
        )


def spawn_capa_from_deviation(
    db: Session, deviation_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> Capa:
    """Atomically create a CAPA from a deviation/NCR and link both
    directions in one transaction, so the two can never drift.

    Guards against double-linking (409 if ``Deviation.capa_id`` is already set).
    """
    deviation = (
        db.query(Deviation)
        .filter(Deviation.id == deviation_id, Deviation.company_id == company_id)
        .first()
    )
    if deviation is None:
        raise HTTPException(status_code=404, detail="Deviation not found")
    ensure_deviation_editable(deviation)
    if deviation.capa_id is not None:
        raise HTTPException(
            status_code=409, detail="This deviation is already linked to a CAPA."
        )

    capa = Capa(
        company_id=company_id,
        capa_number=_draw_capa_number(db, company_id),
        deviation_id=deviation.id,
        # The deviation's description is rich text; a CAPA's problem
        # description is plain, so it takes the text, not the markup.
        problem_description=(
            f"{deviation.deviation_number}\n\n"
            f"{audit.html_to_text(deviation.description) or deviation.description}"
        ),
        priority=_PRIORITY_BY_SEVERITY[deviation.severity],
        state=CapaState.draft,
    )
    db.add(capa)
    db.flush()

    before = audit.snapshot(deviation, audit.DEVIATION_LABELLED_FIELDS)
    deviation.capa_id = capa.id
    if deviation.disposition_outcome is None:
        deviation.disposition_outcome = DeviationDispositionOutcome.capa_required
    audit.record_changes(
        db,
        obj=deviation,
        res_model="dvt_deviation",
        before=before,
        fields=audit.DEVIATION_LABELLED_FIELDS,
        actor_id=actor_id,
    )
    db.flush()

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=capa.id,
        actor_id=actor_id,
        what=f"CAPA {capa.capa_number} (from {deviation.deviation_number})",
    )
    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=capa.id,
        action=DeviationTrackerLifecycleAction.transition,
        to_state=CapaState.draft.value,
        actor_id=actor_id,
    )
    chatter_log.log(
        db,
        company_id=company_id,
        res_model="dvt_deviation",
        res_id=deviation.id,
        actor_id=actor_id,
        body=f"Linked to CAPA {capa.capa_number}.",
    )
    safe_commit(db)
    return capa


def _validate_owner(db: Session, *, company_id: UUID, owner_id: UUID | None) -> None:
    """``owner_id`` is a client-supplied cross-module FK (``users.id``) — a
    bare ``setattr`` would happily link a CAPA/CapaAction to another
    tenant's user with no error (same class of gap as Deviation's
    ``reported_by_id``/``study_contributor_id`` — see
    ``services/deviations.py::_validate_company_scoped_refs``)."""
    if owner_id is None:
        return
    exists = (
        db.query(User.id)
        .filter(User.id == owner_id, User.company_id == company_id)
        .first()
    )
    if exists is None:
        message = "No user with that id exists in this company."
        raise HTTPException(
            status_code=422,
            detail={
                "code": "reference.not_found",
                "message": message,
                "field": "owner_id",
                "fields": {"owner_id": message},
            },
        )


def update_capa(db: Session, capa_id: UUID, *, company_id: UUID, **fields) -> Capa:
    """``fields`` is expected to already be ``CapaUpdate.model_dump(exclude_unset=True)``
    from the controller, so an explicit ``null`` is honored rather than skipped."""
    capa = get_capa(db, capa_id, company_id=company_id)
    ensure_editable(capa)
    if "owner_id" in fields:
        _validate_owner(db, company_id=company_id, owner_id=fields["owner_id"])
    before = audit.snapshot(capa, audit.CAPA_LABELLED_FIELDS)
    for key, value in fields.items():
        setattr(capa, key, value)
    audit.record_changes(
        db,
        obj=capa,
        res_model=ENTITY_TYPE,
        before=before,
        fields=audit.CAPA_LABELLED_FIELDS,
    )
    safe_commit(db)
    return capa


def capa_creator_id(db: Session, capa: Capa) -> UUID | None:
    """Who raised this CAPA: the actor on its first lifecycle-history row
    (written by ``spawn_capa_from_deviation``). There is no ``created_by``
    column, and that ledger row is append-only, so it is the reliable source."""
    row = (
        db.query(DeviationTrackerLifecycleHistory.actor_id)
        .filter(
            DeviationTrackerLifecycleHistory.entity_type == ENTITY_TYPE,
            DeviationTrackerLifecycleHistory.entity_id == capa.id,
            DeviationTrackerLifecycleHistory.from_state.is_(None),
        )
        .order_by(DeviationTrackerLifecycleHistory.created_at.asc())
        .first()
    )
    return row[0] if row else None


def _open_action_count(db: Session, capa: Capa) -> int:
    return (
        db.query(func.count(CapaAction.id))
        .filter(
            CapaAction.capa_id == capa.id,
            CapaAction.state != CapaActionState.completed,
        )
        .scalar()
        or 0
    )


def _build_context(
    db: Session, capa: Capa, *, actor_id: UUID | None
) -> CapaTransitionContext:
    creator = capa_creator_id(db, capa)
    return CapaTransitionContext(
        corrective_action_set=bool((capa.corrective_action or "").strip()),
        effectiveness_comments_set=bool((capa.effectiveness_comments or "").strip()),
        open_action_count=_open_action_count(db, capa),
        is_creator=creator is not None and creator == actor_id,
    )


def transition_capa(
    db: Session,
    capa_id: UUID,
    *,
    company_id: UUID,
    target: CapaState,
    actor_id: UUID,
    held_permissions: frozenset[str],
    reason: str | None = None,
    pin: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    signature_image_base64: str | None = None,
) -> Capa:
    capa = get_capa(db, capa_id, company_id=company_id)
    source = capa.state

    context = _build_context(db, capa, actor_id=actor_id)
    try:
        transition = validate_capa_transition(source, target, context, held_permissions)
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.status_hint,
            detail={"code": exc.code, "message": exc.message, **exc.details},
        ) from exc

    reason = (reason or "").strip() or None
    if transition.requires_reason and reason is None:
        message = f"A reason is required to move this CAPA to {label(target)}."
        raise HTTPException(
            status_code=422,
            detail={
                "code": "transition.reason_required",
                "message": message,
                "fields": {"reason": message},
            },
        )
    if transition.requires_reauthentication:
        if not pin:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "signature.pin_required",
                    "message": "Enter your signature PIN to approve this CAPA.",
                    "fields": {"pin": "Enter your signature PIN to approve this CAPA."},
                },
            )
        reauthenticate_pin(db, actor_id, pin)

    capa.state = target
    if target is CapaState.completed:
        today = company_today(db, company_id)
        capa.actual_completion_date = today
        capa.effectiveness_check_date = today + timedelta(
            days=_EFFECTIVENESS_CHECK_WINDOW_DAYS
        )
    if target is CapaState.verified:
        capa.effectiveness_verified = True
    if target is CapaState.cancelled:
        capa.cancelled_reason = reason
    if target is CapaState.closed:
        capa.closed_at = datetime.now(UTC)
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
                    "message": "This action requires a drawn or typed signature.",
                },
            )
        signature = esignature.sign(
            db,
            company_id=company_id,
            entity_type=ENTITY_TYPE,
            entity_id=capa.id,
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
        entity_id=capa.id,
        action=(
            DeviationTrackerLifecycleAction.closure
            if target is CapaState.closed
            else DeviationTrackerLifecycleAction.cancel
            if target is CapaState.cancelled
            else DeviationTrackerLifecycleAction.transition
        ),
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
        res_id=capa.id,
        actor_id=actor_id,
        from_state=label(source),
        to_state=label(target),
        reason=reason,
    )
    safe_commit(db)
    return capa


# ── CAPA Action (multi-owner sub-tasks) ─────────────────────────────────


def get_capa_action(
    db: Session, capa_id: UUID, action_id: UUID, *, company_id: UUID
) -> CapaAction:
    action = (
        db.query(CapaAction)
        .filter(
            CapaAction.id == action_id,
            CapaAction.capa_id == capa_id,
            CapaAction.company_id == company_id,
        )
        .first()
    )
    if action is None:
        raise HTTPException(status_code=404, detail="CAPA action not found")
    return action


def list_capa_actions(
    db: Session, capa_id: UUID, *, company_id: UUID
) -> list[CapaAction]:
    return (
        db.query(CapaAction)
        .filter(CapaAction.capa_id == capa_id, CapaAction.company_id == company_id)
        .order_by(CapaAction.created_at.asc())
        .all()
    )


def create_capa_action(
    db: Session,
    capa_id: UUID,
    *,
    company_id: UUID,
    description: str,
    owner_id: UUID | None,
    due_date: date | None,
) -> CapaAction:
    capa = get_capa(db, capa_id, company_id=company_id)
    _ensure_actions_editable(capa)
    _validate_owner(db, company_id=company_id, owner_id=owner_id)
    action = CapaAction(
        company_id=company_id,
        capa_id=capa_id,
        description=description,
        owner_id=owner_id,
        due_date=due_date,
        state=CapaActionState.pending,
    )
    db.add(action)
    details = [f"owner {_user_name(db, owner_id)}"]
    if due_date is not None:
        details.append(f"due {due_date.isoformat()}")
    chatter_log.log(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=capa.id,
        actor_id=current_actor_id.get(),
        body=f"CAPA action added: {description} ({', '.join(details)}).",
    )
    safe_commit(db)
    return action


def _user_name(db: Session, user_id: Any) -> str:
    if user_id is None:
        return "Unassigned"
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return "Unknown user"
    return str((user.profile.full_name if user.profile else None) or user.email)


def update_capa_action(
    db: Session,
    capa_id: UUID,
    action_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    held_permissions: frozenset[str],
    description: str | None = None,
    owner_id: UUID | None = None,
    due_date: date | None = None,
    state: CapaActionState | None = None,
) -> CapaAction:
    """Row-scoped: a bare 'CAPA Action Owner' may only update their own row —
    ``capa_manage`` holders may update any. Plain CRUD with a simple state
    field on purpose, not a full transition table — see
    ``domain/state_machine.py``'s own note on why CAPA Action stays loose.

    Ownership alone is not enough — the caller must also hold
    ``capa_action_update`` (or ``capa_manage``). Otherwise *any* user who
    merely happens to be listed as ``owner_id`` could act on a CAPA action
    with no CAPA-related permission at all, which defeats the point of a
    dedicated 'CAPA Action Owner' role.
    """
    action = get_capa_action(db, capa_id, action_id, company_id=company_id)
    _ensure_actions_editable(get_capa(db, capa_id, company_id=company_id))

    may_manage_any = "capa_manage" in held_permissions
    may_manage_own = (
        "capa_action_update" in held_permissions and action.owner_id == actor_id
    )
    if not (may_manage_any or may_manage_own):
        raise HTTPException(
            status_code=403, detail="You can only update CAPA actions assigned to you."
        )

    changes: list[str] = []
    if description is not None and description != action.description:
        changes.append(f"Description: {action.description} → {description}")
        action.description = description
    if owner_id is not None and owner_id != action.owner_id:
        _validate_owner(db, company_id=company_id, owner_id=owner_id)
        changes.append(
            f"Owner: {_user_name(db, action.owner_id)} → {_user_name(db, owner_id)}"
        )
        action.owner_id = owner_id
    if due_date is not None and due_date != action.due_date:
        old_due = action.due_date.isoformat() if action.due_date else "—"
        changes.append(f"Due date: {old_due} → {due_date.isoformat()}")
        action.due_date = due_date
    if state is not None and state != action.state:
        changes.append(f"State: {label(action.state)} → {label(state)}")
        action.state = state
        action.completed_at = (
            datetime.now(UTC) if state is CapaActionState.completed else None
        )

    if changes:
        chatter_log.log(
            db,
            company_id=company_id,
            res_model=ENTITY_TYPE,
            res_id=capa_id,
            actor_id=actor_id,
            body=f'CAPA action "{action.description}" updated. '
            + "; ".join(changes)
            + ".",
        )
    safe_commit(db)
    return action
