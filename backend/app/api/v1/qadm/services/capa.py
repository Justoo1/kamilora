"""CAPA: creation, lifecycle, effectiveness-check loop, and the closed-loop
finding/deviation linkage (Phase 4).

Net-new — the legacy module had no corrective/preventive action concept at
all. ``spawn_capa_from_finding`` is the heart of the closed loop: it writes
both the polymorphic ``source_type``/``source_id`` on the CAPA and the real
FK-enforced reverse pointer (``Finding.capa_id``) atomically, in one
transaction, so the two can never drift — see ``models.py::Capa`` for why
both directions exist.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.sequences import services as sequence_services
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import company_today, field_error

from ..domain.errors import DomainError
from ..domain.labels import label
from ..domain.state_machine import (
    CAPA_TERMINAL_STATES,
    CapaActionState,
    CapaSourceType,
    CapaState,
    CapaTransitionContext,
    DeviationDispositionOutcome,
    FindingDispositionOutcome,
    validate_capa_transition,
)
from ..models import Capa, CapaAction, Deviation, Finding, LifecycleAction
from . import chatter_log, esignature, lifecycle_history
from .rules import date_order, not_future, read_only
from .tenant_refs import require_user_in_company

ENTITY_TYPE = "qadm_capa"
SEQUENCE_CODE = "qadm_capa"


def _signed_capa_content(db: Session, capa_id: UUID) -> dict:
    capa = db.query(Capa).filter(Capa.id == capa_id).one()
    return {
        "capa_number": capa.capa_number,
        "problem_description": capa.problem_description,
        "root_cause_method": capa.root_cause_method.value
        if capa.root_cause_method
        else None,
        "root_cause_summary": capa.root_cause_summary,
        "corrective_action_plan": capa.corrective_action_plan,
        "owner_id": str(capa.owner_id) if capa.owner_id else None,
        "due_date": capa.due_date.isoformat() if capa.due_date else None,
        "implementation_notes": capa.implementation_notes,
        "effectiveness_check_outcome": (
            capa.effectiveness_check_outcome.value
            if capa.effectiveness_check_outcome
            else None
        ),
    }


esignature.register_content_builder(ENTITY_TYPE, _signed_capa_content)


CAPA_SORT_COLUMNS = {
    "capa_number": Capa.capa_number,
    "source_type": Capa.source_type,
    "state": Capa.state,
    "due_date": Capa.due_date,
    "created_at": Capa.created_at,
}


def list_capas_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    state: CapaState | None = None,
    sort: str | None = None,
):
    query = db.query(Capa).filter(Capa.company_id == company_id)
    cond = ilike_any(q, Capa.capa_number, Capa.problem_description)
    if cond is not None:
        query = query.filter(cond)
    if state is not None:
        query = query.filter(Capa.state == state)
    return apply_sort(
        query,
        sort,
        CAPA_SORT_COLUMNS,
        default=Capa.created_at.desc(),
        tiebreak=Capa.id.desc(),
    )


#: The last state in which each field may still change — "state → editable
#: fields", enforced here on the API rather than only by hiding a section's
#: Save button (CB-27). Mirrors the order the transition guards need them in:
#: the problem is fixed once investigation ends, the root cause once planning
#: ends, and so on. Effectiveness fields open only at the check itself.
_CAPA_ORDER = [
    CapaState.draft,
    CapaState.investigation,
    CapaState.action_planning,
    CapaState.implementation,
    CapaState.pending_effectiveness_check,
]
_CAPA_EDITABLE_UNTIL: dict[str, CapaState] = {
    "problem_description": CapaState.investigation,
    "root_cause_method": CapaState.action_planning,
    "root_cause_summary": CapaState.action_planning,
    "corrective_action_plan": CapaState.implementation,
    "preventive_action_plan": CapaState.implementation,
    "owner_id": CapaState.implementation,
    "due_date": CapaState.implementation,
    "implementation_notes": CapaState.pending_effectiveness_check,
    "implemented_at": CapaState.pending_effectiveness_check,
    "effectiveness_check_due_date": CapaState.pending_effectiveness_check,
}
_CAPA_EFFECTIVENESS_FIELDS = frozenset(
    {"effectiveness_check_outcome", "effectiveness_check_notes"}
)


def _check_capa_editable(capa: Capa, fields: dict) -> None:
    if capa.state in CAPA_TERMINAL_STATES:
        raise read_only("CAPA", label(capa.state).lower())
    position = _CAPA_ORDER.index(capa.state)
    for key in fields:
        field_label = Capa.TRACKED_FIELDS.get(key, key)
        if key in _CAPA_EFFECTIVENESS_FIELDS:
            if capa.state is not CapaState.pending_effectiveness_check:
                raise field_error(
                    key,
                    f"{field_label} can only be recorded during the "
                    "effectiveness check.",
                    409,
                )
            continue
        until = _CAPA_EDITABLE_UNTIL.get(key)
        if until is not None and position > _CAPA_ORDER.index(until):
            raise field_error(
                key,
                f"{field_label} can't be changed once the CAPA is in "
                f"{label(capa.state)}.",
                409,
            )


def get_capa(db: Session, capa_id: UUID, *, company_id: UUID) -> Capa:
    capa = (
        db.query(Capa).filter(Capa.id == capa_id, Capa.company_id == company_id).first()
    )
    if capa is None:
        raise HTTPException(status_code=404, detail="CAPA not found")
    return capa


def _draw_capa_number(db: Session, company_id: UUID) -> str:
    draw = sequence_services.next_by_code(db, company_id, SEQUENCE_CODE)
    if draw is None:
        raise HTTPException(
            status_code=500,
            detail=f"No '{SEQUENCE_CODE}' sequence configured for this company",
        )
    return draw.formatted


def create_capa(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    source_type: CapaSourceType,
    problem_description: str,
    owner_id: UUID | None,
    due_date,
) -> Capa:
    """Direct creation for sources with no row of their own. A finding/
    deviation routes in through its own convert-to-CAPA action instead — see
    ``spawn_capa_from_finding``."""
    require_user_in_company(db, owner_id, company_id=company_id)
    capa = Capa(
        company_id=company_id,
        capa_number=_draw_capa_number(db, company_id),
        source_type=source_type,
        source_id=None,
        problem_description=problem_description,
        owner_id=owner_id,
        due_date=due_date,
        state=CapaState.draft,
    )
    db.add(capa)
    db.flush()

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=capa.id,
        actor_id=actor_id,
        what=f"CAPA {capa.capa_number}",
    )
    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=capa.id,
        action=LifecycleAction.transition,
        to_state=CapaState.draft.value,
        actor_id=actor_id,
    )
    safe_commit(db)
    return capa


def spawn_capa_from_finding(
    db: Session, finding_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> Capa:
    """Atomically create a CAPA from a finding and link both directions.

    One server-side action rather than a client-filled form, specifically so
    the traceability link can never be dropped by an abandoned form — see the
    approved plan's frontend UX rationale.
    """
    finding = (
        db.query(Finding)
        .filter(Finding.id == finding_id, Finding.company_id == company_id)
        .first()
    )
    if finding is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    if finding.capa_id is not None:
        raise HTTPException(
            status_code=409, detail="This finding is already linked to a CAPA."
        )

    capa = Capa(
        company_id=company_id,
        capa_number=_draw_capa_number(db, company_id),
        source_type=CapaSourceType.audit_finding,
        source_id=finding.id,
        problem_description=f"{finding.title}\n\n{finding.description}",
        state=CapaState.draft,
    )
    db.add(capa)
    db.flush()

    finding_before = chatter_log.snapshot(finding, Finding.TRACKED_FIELDS)
    finding.capa_id = capa.id
    if finding.disposition_outcome is None:
        finding.disposition_outcome = FindingDispositionOutcome.capa_initiated
    db.flush()
    chatter_log.record_changes(
        db,
        obj=finding,
        before=finding_before,
        fields=Finding.TRACKED_FIELDS,
        res_model="qadm_finding",
        company_id=company_id,
        actor_id=actor_id,
    )

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=capa.id,
        actor_id=actor_id,
        what=f"CAPA {capa.capa_number} (from finding {finding.title!r})",
    )
    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=capa.id,
        action=LifecycleAction.transition,
        to_state=CapaState.draft.value,
        actor_id=actor_id,
    )
    # Explicit note on the finding's own thread too — Chatter's automatic
    # tracking listener watches `qadm_finding`'s own columns, but capa_id
    # changing on a satellite relationship is exactly the gap this module's
    # chatter_log wrapper exists to fill.
    chatter_log.log(
        db,
        company_id=company_id,
        res_model="qadm_finding",
        res_id=finding.id,
        actor_id=actor_id,
        body=f"Linked to CAPA {capa.capa_number}.",
    )
    safe_commit(db)
    return capa


def spawn_capa_from_deviation(
    db: Session, deviation_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> Capa:
    """Atomically create a CAPA from a deviation/NCR and link both directions.

    Mirrors ``spawn_capa_from_finding`` exactly — same rationale, same
    atomicity guarantee (one transaction, so the two can never drift).
    """
    deviation = (
        db.query(Deviation)
        .filter(Deviation.id == deviation_id, Deviation.company_id == company_id)
        .first()
    )
    if deviation is None:
        raise HTTPException(status_code=404, detail="Deviation not found")
    if deviation.capa_id is not None:
        raise HTTPException(
            status_code=409, detail="This record is already linked to a CAPA."
        )

    capa = Capa(
        company_id=company_id,
        capa_number=_draw_capa_number(db, company_id),
        source_type=CapaSourceType.deviation,
        source_id=deviation.id,
        problem_description=f"{deviation.deviation_number}\n\n{deviation.description}",
        state=CapaState.draft,
    )
    db.add(capa)
    db.flush()

    deviation_before = chatter_log.snapshot(deviation, Deviation.TRACKED_FIELDS)
    deviation.capa_id = capa.id
    if deviation.disposition_outcome is None:
        deviation.disposition_outcome = DeviationDispositionOutcome.capa_required
    db.flush()
    chatter_log.record_changes(
        db,
        obj=deviation,
        before=deviation_before,
        fields=Deviation.TRACKED_FIELDS,
        res_model="qadm_deviation",
        company_id=company_id,
        actor_id=actor_id,
    )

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
        action=LifecycleAction.transition,
        to_state=CapaState.draft.value,
        actor_id=actor_id,
    )
    chatter_log.log(
        db,
        company_id=company_id,
        res_model="qadm_deviation",
        res_id=deviation.id,
        actor_id=actor_id,
        body=f"Linked to CAPA {capa.capa_number}.",
    )
    safe_commit(db)
    return capa


def update_capa(db: Session, capa_id: UUID, *, company_id: UUID, **fields) -> Capa:
    """``fields`` is expected to already be ``CapaUpdate.model_dump(exclude_unset=True)``
    from the controller, so an explicit ``null`` is honored rather than skipped."""
    capa = get_capa(db, capa_id, company_id=company_id)
    _check_capa_editable(capa, fields)
    if "problem_description" in fields and fields["problem_description"] is None:
        raise field_error("problem_description", "Problem description is required.")
    if "owner_id" in fields:
        require_user_in_company(db, fields["owner_id"], company_id=company_id)
    if "implemented_at" in fields:
        not_future(
            db,
            company_id,
            fields["implemented_at"],
            label="Implemented at",
            field="implemented_at",
        )
    # Merged values: a PATCH of only the due date is still checked against
    # the stored implementation date, and vice versa (CB-01, QADM-BUG-05).
    date_order(
        fields.get("implemented_at", capa.implemented_at),
        fields.get("effectiveness_check_due_date", capa.effectiveness_check_due_date),
        start_label="Implemented at",
        end_label="Effectiveness check due date",
        end_field="effectiveness_check_due_date",
    )
    before = chatter_log.snapshot(capa, Capa.TRACKED_FIELDS)
    for key, value in fields.items():
        setattr(capa, key, value)
    db.flush()
    chatter_log.record_changes(
        db,
        obj=capa,
        before=before,
        fields=Capa.TRACKED_FIELDS,
        res_model=ENTITY_TYPE,
        company_id=company_id,
    )
    safe_commit(db)
    return capa


def _build_context(db: Session, capa: Capa) -> CapaTransitionContext:
    open_actions = (
        db.query(func.count(CapaAction.id))
        .filter(
            CapaAction.capa_id == capa.id,
            CapaAction.state != CapaActionState.completed,
        )
        .scalar()
    )
    implemented_in_future = bool(
        capa.implemented_at
        and capa.implemented_at.date() > company_today(db, capa.company_id)
    )
    return CapaTransitionContext(
        problem_description_set=bool((capa.problem_description or "").strip()),
        root_cause_set=bool(
            capa.root_cause_method and (capa.root_cause_summary or "").strip()
        ),
        action_plan_set=bool(
            (capa.corrective_action_plan or "").strip()
            and capa.owner_id
            and capa.due_date
        ),
        implementation_recorded=bool(
            (capa.implementation_notes or "").strip()
            and capa.implemented_at
            and capa.effectiveness_check_due_date
        ),
        open_action_count=open_actions or 0,
        implemented_in_future=implemented_in_future,
        effectiveness_outcome=capa.effectiveness_check_outcome,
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
) -> Capa:
    capa = get_capa(db, capa_id, company_id=company_id)
    source = capa.state

    context = _build_context(db, capa)
    try:
        transition = validate_capa_transition(source, target, context, held_permissions)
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

    capa.state = target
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
        )
        signature_id = signature.id

    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=capa.id,
        action=LifecycleAction.closure
        if target is CapaState.closed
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
        res_id=capa.id,
        actor_id=actor_id,
        from_state=label(source),
        to_state=label(target),
        reason=reason,
    )
    safe_commit(db)
    return capa


# ── CAPA Action (multi-owner sub-tasks) ────────────────────────────────────


def list_capa_actions(
    db: Session, capa_id: UUID, *, company_id: UUID
) -> list[CapaAction]:
    return (
        db.query(CapaAction)
        .filter(CapaAction.capa_id == capa_id, CapaAction.company_id == company_id)
        .order_by(CapaAction.created_at.asc())
        .all()
    )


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


def create_capa_action(
    db: Session,
    capa_id: UUID,
    *,
    company_id: UUID,
    description: str,
    owner_id: UUID | None,
    due_date,
) -> CapaAction:
    capa = get_capa(db, capa_id, company_id=company_id)
    if capa.state in CAPA_TERMINAL_STATES:
        raise read_only("CAPA", label(capa.state).lower())
    require_user_in_company(db, owner_id, company_id=company_id)
    action = CapaAction(
        company_id=company_id,
        capa_id=capa_id,
        description=description,
        owner_id=owner_id,
        due_date=due_date,
        state=CapaActionState.pending,
    )
    db.add(action)
    db.flush()
    chatter_log.log(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=capa.id,
        body=f"CAPA action added: {description}",
        actor_id=_actor(),
    )
    safe_commit(db)
    return action


def _actor() -> UUID | None:
    from core.context import current_actor_id

    return current_actor_id.get()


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
    due_date=None,
    state: CapaActionState | None = None,
) -> CapaAction:
    """Row-scoped: a bare 'CAPA Action Owner' may only update their own row —
    `capa_manage` holders may update any. Looser than a formal transition
    table on purpose; see domain/state_machine.py::CapaActionState.

    Ownership alone is not enough — the caller must also hold
    `capa_action_update` (or `capa_manage`). Otherwise *any* qadm user who
    merely happens to be listed as `owner_id` could act on a CAPA action
    with no CAPA-related permission at all, which defeats the point of a
    dedicated 'CAPA Action Owner' role.
    """
    action = get_capa_action(db, capa_id, action_id, company_id=company_id)
    capa = get_capa(db, capa_id, company_id=company_id)
    if capa.state in CAPA_TERMINAL_STATES:
        raise read_only("CAPA", label(capa.state).lower())

    may_manage_any = "capa_manage" in held_permissions
    may_manage_own = (
        "capa_action_update" in held_permissions and action.owner_id == actor_id
    )
    if not (may_manage_any or may_manage_own):
        raise HTTPException(
            status_code=403,
            detail="You can only update CAPA actions assigned to you.",
        )

    changes: dict[str, tuple] = {}
    if description is not None and description != action.description:
        changes["Description"] = (action.description, description)
        action.description = description
    if owner_id is not None and owner_id != action.owner_id:
        require_user_in_company(db, owner_id, company_id=company_id)
        changes["Owner"] = (
            _user_label(db, action.owner_id),
            _user_label(db, owner_id),
        )
        action.owner_id = owner_id
    if due_date is not None and due_date != action.due_date:
        changes["Due date"] = (action.due_date, due_date)
        action.due_date = due_date
    if state is not None and state != action.state:
        changes["State"] = (action.state, state)
        action.state = state
        action.completed_at = (
            datetime.now(UTC) if state is CapaActionState.completed else None
        )

    if changes:
        chatter_log.log_changes(
            db,
            company_id=company_id,
            res_model=ENTITY_TYPE,
            res_id=capa.id,
            changes=changes,
            actor_id=actor_id,
            what=f"CAPA action '{_short(action.description)}'",
        )
    safe_commit(db)
    return action


def _short(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _user_label(db: Session, user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    from api.v1.chatter.tracking import _display_name
    from api.v1.users.models import User

    return _display_name(db, User, user_id)
