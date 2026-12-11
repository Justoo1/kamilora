"""State changes — the code path a *person* uses to write ``sr_study.state``.

The decision of whether a manual move is legal belongs entirely to
``domain/state_machine.py``, which is pure and exhaustively tested. This module
does the three things the pure layer cannot: gather the facts a precondition
needs, translate a ``DomainError`` into an HTTP response, and run the side
effects the transition names.

The other writer is ``services/milestones.py::_sync_state_to_status``, which
keeps ``state`` following ``status_id`` the way Odoo's own
``mark_started``/``mark_complete`` do — a direct assignment, deliberately
outside this table and its gates. See that function's docstring.

Side effects are dispatched from ``SIDE_EFFECTS`` below. The domain layer names
them as strings precisely so it never imports the services it triggers, which is
what keeps the transition table testable without a database.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..domain.errors import DomainError
from ..domain.state_machine import (
    TERMINAL_STATES,
    StudyState,
    Transition,
    TransitionContext,
    allowed_targets,
    validate_transition,
)
from ..models import Study
from . import chatter_log, esignature, numbering
from .studies import ENTITY, get_study

# ── Gathering the facts ───────────────────────────────────────────────────────


def _completed_and_started_status_codes(
    db: Session, study: Study
) -> tuple[frozenset[str], frozenset[str]]:
    """Which statuses this study has fully completed, and which it has begun.

    A study with no milestones has completed nothing, so both sets come back
    empty and the preconditions that read them correctly refuse.
    """
    from ..models import StudyMilestone, StudyStatus

    rows = (
        db.query(
            StudyStatus.code,
            StudyMilestone.date_actual_start,
            StudyMilestone.date_actual_completion,
        )
        .join(StudyStatus, StudyMilestone.status_id == StudyStatus.id)
        .filter(StudyMilestone.study_id == study.id)
        .all()
    )
    if not rows:
        return frozenset(), frozenset()

    by_code: dict[str, list[tuple[date | None, date | None]]] = {}
    for code, started, completed in rows:
        by_code.setdefault(code, []).append((started, completed))

    completed_codes = {
        code
        for code, entries in by_code.items()
        if all(completion is not None for _, completion in entries)
    }
    started_codes = {
        code
        for code, entries in by_code.items()
        if any(start is not None for start, _ in entries)
    }
    return frozenset(completed_codes), frozenset(started_codes)


def build_context(
    db: Session, study: Study, *, force: bool = False
) -> TransitionContext:
    """Assemble everything a precondition may read, eagerly.

    Eager on purpose: a precondition that could lazy-load would be a
    precondition that needs a Session, and the transition table would stop
    being testable without one.
    """
    design = study.design
    schedule = study.schedule
    completed, started = _completed_and_started_status_codes(db, study)

    return TransitionContext(
        sale_order_linked=study.sale_order_id is not None,
        costing_provided=bool(schedule and schedule.date_costing_provided),
        numbering_parts_set=not numbering.missing_parts(design),
        study_number_set=bool(study.study_number),
        study_director_assigned=study.study_director_id is not None,
        completed_status_codes=completed,
        started_status_codes=started,
        force=force,
    )


# ── Side effects ──────────────────────────────────────────────────────────────


def _generate_study_number(db: Session, study: Study, *, company_id, actor_id) -> None:
    numbering.generate_study_number(db, study, company_id=company_id, actor_id=actor_id)


def _snapshot_base_value(db: Session, study: Study, *, company_id, actor_id) -> None:
    """Freeze the quotation's value onto the study.

    A snapshot rather than a live read of the sale order: re-reading it later
    would restate a study's history every time sales edited a closed quote. From
    here on the value only moves through an approved change order or an explicit,
    audited ``POST /studies/{id}/resync-base-value``.

    Silent when the study has no quotation. A study won on a handshake is
    ordinary, and failing the transition for it would put sales operations in
    the way of a deal that is already closed; the base value can be typed in,
    and the data-quality screen reports studies with a value of zero.
    """
    from . import sales_bridge

    financials = study.financials
    if financials is None or study.sale_order_id is None:
        return None

    value = sales_bridge.snapshot_base_value(
        db, study.sale_order_id, company_id=company_id
    )
    if value is None or value == Decimal(financials.base_study_value or 0):
        return None

    old_base = Decimal(financials.base_study_value or 0)
    old_total = Decimal(financials.study_value or 0)
    financials.base_study_value = value
    financials.study_value = value + Decimal(financials.change_order_value or 0)

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=study.id,
        changes={
            "base_study_value": (old_base, value),
            "study_value": (old_total, financials.study_value),
        },
        actor_id=actor_id,
        what="Financials",
        reason="Snapshotted from the quotation when the study was won.",
    )
    return None


def _generate_default_milestones(db: Session, study: Study, *, company_id, actor_id):
    """Build the study's schedule from its template.

    Best-effort: a study can legitimately be won before anyone has chosen a
    template, and failing the transition for that would make the sales team's
    job wait on an operations decision. Milestones can be generated later from
    the study page, and the data-quality screen reports studies with none
    (spec 9.10).
    """
    from .milestones import generate_milestones

    try:
        generate_milestones(db, study.id, company_id=company_id, actor_id=actor_id)
    except HTTPException as exc:
        if exc.status_code == 422:
            return None
        raise


def _generate_invoice_schedule(db: Session, study: Study, *, company_id, actor_id):
    """Instantiate the billing stages for the study.

    Best-effort, for the same reason milestone generation is: a study can be won
    before its value is known or before anyone has configured stages for its
    type, and refusing the transition would make the sales team wait on a
    finance decision. The schedule can be generated later from the study page.
    """
    from .invoice_schedule import generate_for_study

    try:
        generate_for_study(db, study.id, company_id=company_id, actor_id=actor_id)
    except HTTPException as exc:
        if exc.status_code == 422:
            return None
        raise


def _cancel_open_invoice_schedule_lines(
    db: Session, study: Study, *, company_id, actor_id
):
    """Take a cancelled study off the finance queue.

    Only the containers that have not been billed. An invoiced container stays
    exactly as it is: the money was billed, and a cancellation is credited in
    accounting rather than erased here.

    The legacy system cleared nothing, so the queue accumulated dead work that
    somebody had to recognise and skip by hand every month.
    """
    from ..models import StudyInvoiceSchedule
    from ._scope import scoped

    containers = (
        scoped(db, StudyInvoiceSchedule, company_id)
        .filter(
            StudyInvoiceSchedule.study_id == study.id,
            StudyInvoiceSchedule.needs_invoicing.is_(True),
        )
        .all()
    )
    # One note for the batch rather than one per container: "12 containers\n# stood down" is what a reader wants, and twelve near-identical lines is
    # what buries it.
    for container in containers:
        container.needs_invoicing = False
    if containers:
        chatter_log.log(
            db,
            company_id=company_id,
            res_id=study.id,
            actor_id=actor_id,
            body=(
                f"{len(containers)} invoice schedule container(s) no longer "
                "need invoicing.\nReason: the study was cancelled."
            ),
        )


def _request_scheduling(db: Session, study: Study, *, company_id, actor_id) -> None:
    schedule = study.schedule
    if schedule and schedule.date_scheduling_requested is None:
        schedule.date_scheduling_requested = date.today()


def _request_study_director(db: Session, study: Study, *, company_id, actor_id) -> None:
    schedule = study.schedule
    if schedule and schedule.date_study_director_requested is None:
        schedule.date_study_director_requested = date.today()


def _stamp(field: str) -> Callable[..., None]:
    """A side effect that records today's date on the schedule, once.

    Once, because these dates are evidence of when something happened. The
    legacy equivalents were stored computes that silently recalculated whenever
    an unrelated dependency moved.
    """

    def apply(db: Session, study: Study, *, company_id, actor_id) -> None:
        schedule = study.schedule
        if schedule is None or getattr(schedule, field) is not None:
            return
        setattr(schedule, field, date.today())
        chatter_log.log(
            db,
            company_id=company_id,
            res_id=study.id,
            actor_id=actor_id,
            body=(
                f"Schedule — {field}: {chatter_log.render(date.today())}"
                "\nStamped by a state transition."
            ),
        )

    return apply


#: Name -> implementation. The domain layer names these; nothing else may.
SIDE_EFFECTS: dict[str, Callable[..., None]] = {
    "request_scheduling": _request_scheduling,
    "request_study_director": _request_study_director,
    "generate_study_number": _generate_study_number,
    "snapshot_base_value": _snapshot_base_value,
    "generate_default_milestones": _generate_default_milestones,
    "generate_invoice_schedule": _generate_invoice_schedule,
    "cancel_open_invoice_schedule_lines": _cancel_open_invoice_schedule_lines,
    "stamp_date_estimated_initiated": _stamp("date_estimated_initiated"),
    "stamp_date_initiated": _stamp("date_initiated"),
    "stamp_date_in_life_end": _stamp("date_in_life_end"),
    "stamp_date_completed": _stamp("date_completed"),
}


def _assert_side_effects_are_implemented() -> None:
    """Fail at import if the table names a hook nothing implements.

    A missing hook would otherwise surface as a transition that appears to
    succeed while quietly skipping the work it was supposed to trigger.
    """
    from ..domain.state_machine import TRANSITIONS  # noqa: PLC0415

    named = {name for t in TRANSITIONS.values() for name in t.side_effects}
    missing = named - set(SIDE_EFFECTS)
    if missing:
        raise RuntimeError(
            f"study_radar: transition side effect(s) with no implementation: "
            f"{sorted(missing)}"
        )


_assert_side_effects_are_implemented()


# ── The transition itself ─────────────────────────────────────────────────────


def _require_signature(
    db: Session,
    study: Study,
    transition: Transition,
    *,
    company_id: UUID,
    actor_id: UUID,
    password: str | None,
    reason: str | None,
    ip_address: str | None,
    user_agent: str | None,
) -> None:
    """Apply the signature this transition requires, re-authenticating first."""
    if transition.required_signature is None:
        return
    if not password:
        raise HTTPException(
            status_code=401,
            detail={
                "code": "transition.signature_required",
                "message": (
                    f"Moving to {transition.target.value!r} is a signed act. "
                    "Re-enter your password to sign."
                ),
                "meaning": transition.required_signature.value,
            },
        )
    esignature.sign(
        db,
        company_id=company_id,
        entity_type=ENTITY,
        entity_id=study.id,
        meaning=transition.required_signature,
        signer_id=actor_id,
        password=password,
        reason=reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )


def change_state(
    db: Session,
    study_id: UUID,
    target: StudyState,
    *,
    company_id: UUID,
    actor_id: UUID,
    held_permissions: frozenset[str],
    reason: str | None = None,
    password: str | None = None,
    force: bool = False,
    expected_version: int | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Study:
    """Move a study to ``target``, or refuse.

    Order matters: validate, apply, sign, audit, commit.

    Signing comes AFTER the state is applied because a signature fixes the state
    it attests to -- the Study Director is accepting appointment on a study that
    IS uninitiated, not one about to become so. Signing first would hash the old
    state and the signature would read as stale the moment it was written.

    That is safe because everything here shares one transaction: a failed
    re-authentication raises, ``safe_commit`` is never reached, and the session
    is closed without committing, so the study does not move.
    """
    study = get_study(db, study_id, company_id=company_id)

    if expected_version is not None and study.version != expected_version:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "study.version_conflict",
                "message": (
                    "This study was changed by someone else while you were "
                    "editing. Reload and try again."
                ),
                "your_version": expected_version,
                "current_version": study.version,
            },
        )

    source = study.state
    context = build_context(db, study, force=force)
    try:
        transition = validate_transition(source, target, context, held_permissions)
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
                "message": (
                    f"Moving to {target.value!r} is a regulated change and needs "
                    "a recorded reason."
                ),
            },
        )

    # Remembered so "Uncancel"/"Unarchive" can restore exactly where the study
    # left off, rather than guessing a default. ``source`` can never itself be
    # terminal -- TRANSITIONS has no edges leaving one -- so this is always
    # the real prior lifecycle position.
    if target in TERMINAL_STATES:
        study.state_before_terminal = source
    study.state = target
    if target is StudyState.cancelled:
        study.cancelled_reason = reason
    study.version += 1

    for name in transition.side_effects:
        SIDE_EFFECTS[name](db, study, company_id=company_id, actor_id=actor_id)

    # Flush so the signature's content hash sees the study as it now stands,
    # including anything a side effect wrote (a freshly generated number, say).
    db.flush()

    _require_signature(
        db,
        study,
        transition,
        company_id=company_id,
        actor_id=actor_id,
        password=password,
        reason=reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )

    # `state` is in `Study.__chatter_track__`, so the listener has already
    # posted the move itself. What it cannot carry is why: the reason belongs to
    # the transition, which is the one place the module still insists on one.
    if reason:
        chatter_log.log(
            db,
            company_id=company_id,
            res_id=study.id,
            actor_id=actor_id,
            body=(
                f"Moved {chatter_log.render(source)} → "
                f"{chatter_log.render(target)}.\nReason: {reason}"
            ),
        )

    safe_commit(db)
    db.refresh(study)
    return study


def _restore_from_terminal(
    db: Session,
    study_id: UUID,
    *,
    from_state: StudyState,
    required_permission: str,
    action_label: str,
    not_in_state_code: str,
    not_in_state_message: str,
    company_id: UUID,
    actor_id: UUID,
    held_permissions: frozenset[str],
    reason: str,
    expected_version: int | None,
) -> Study:
    """Shared body of ``uncancel_study``/``unarchive_study``: put a study back
    into the state it left, from one specific terminal state.

    Deliberately outside ``TRANSITIONS``. Every pair in that table is a fixed
    (source, target); where a cancelled or archived study lands depends on
    ``state_before_terminal``, a per-row fact, not a constant -- the same
    reason ``generate_study_number`` is a named action rather than a table
    entry. Requires the same verb leaving *into* ``from_state`` needed, and a
    reason, exactly like that one-way move did (CB-27: reopening is a
    regulated act too).
    """
    study = get_study(db, study_id, company_id=company_id)

    if expected_version is not None and study.version != expected_version:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "study.version_conflict",
                "message": (
                    "This study was changed by someone else while you were "
                    "editing. Reload and try again."
                ),
                "your_version": expected_version,
                "current_version": study.version,
            },
        )

    if study.state is not from_state:
        raise HTTPException(
            status_code=409,
            detail={"code": not_in_state_code, "message": not_in_state_message},
        )

    if required_permission not in held_permissions:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "transition.forbidden",
                "message": (
                    f"{action_label} requires the {required_permission!r} permission"
                ),
            },
        )

    if not (reason or "").strip():
        raise HTTPException(
            status_code=422,
            detail={
                "code": "transition.reason_required",
                "message": f"{action_label} is a regulated change and needs a recorded reason.",
            },
        )

    restored = study.state_before_terminal or StudyState.new
    study.state = restored
    study.state_before_terminal = None
    if from_state is StudyState.cancelled:
        study.cancelled_reason = None
    study.version += 1

    chatter_log.log(
        db,
        company_id=company_id,
        res_id=study.id,
        actor_id=actor_id,
        body=(
            f"{action_label} — restored to {chatter_log.render(restored)}."
            f"\nReason: {reason}"
        ),
    )

    safe_commit(db)
    db.refresh(study)
    return study


def uncancel_study(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    held_permissions: frozenset[str],
    reason: str,
    expected_version: int | None = None,
) -> Study:
    """Restore a cancelled study to the state it was cancelled from."""
    return _restore_from_terminal(
        db,
        study_id,
        from_state=StudyState.cancelled,
        required_permission="manage_operations",
        action_label="Uncancelling a study",
        not_in_state_code="study.not_cancelled",
        not_in_state_message="This study isn't cancelled, so there's nothing to uncancel.",
        company_id=company_id,
        actor_id=actor_id,
        held_permissions=held_permissions,
        reason=reason,
        expected_version=expected_version,
    )


def unarchive_study(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    held_permissions: frozenset[str],
    reason: str,
    expected_version: int | None = None,
) -> Study:
    """Restore an archived ("completed") study to the state it was archived from."""
    return _restore_from_terminal(
        db,
        study_id,
        from_state=StudyState.completed,
        required_permission="archive_study",
        action_label="Unarchiving a study",
        not_in_state_code="study.not_archived",
        not_in_state_message="This study isn't archived, so there's nothing to unarchive.",
        company_id=company_id,
        actor_id=actor_id,
        held_permissions=held_permissions,
        reason=reason,
        expected_version=expected_version,
    )


def available_transitions(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    held_permissions: frozenset[str],
) -> list[dict]:
    """What this caller could do to this study right now.

    Drives the kanban's drop targets and the detail page's action bar. Every
    target is returned, with a reason when it is not currently possible: an
    action that silently vanishes is harder to work with than one that explains
    itself.
    """
    study = get_study(db, study_id, company_id=company_id)
    context = build_context(db, study)

    results: list[dict] = []
    for target in allowed_targets(study.state):
        try:
            transition = validate_transition(
                study.state, target, context, held_permissions
            )
        except DomainError as exc:
            results.append(
                {
                    "target": target.value,
                    "allowed": False,
                    "reason": exc.message,
                    "requires_reason": False,
                    "requires_signature": None,
                }
            )
            continue
        results.append(
            {
                "target": target.value,
                "allowed": True,
                "reason": None,
                "requires_reason": transition.requires_reason,
                "requires_signature": (
                    transition.required_signature.value
                    if transition.required_signature
                    else None
                ),
            }
        )
    return results
