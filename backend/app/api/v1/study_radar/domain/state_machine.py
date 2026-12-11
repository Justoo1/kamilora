"""The study lifecycle, as an explicit transition table.

Spec 3.3 and 5.1: the state machine is a first-class object, not conditionals
scattered through create/update hooks. The legacy system maintained ``state``
ad hoc inside ``write()`` overrides, and the compute method that should have
derived it was commented out.

Three properties this module guarantees:

* **Reject by default.** Only pairs present in ``TRANSITIONS`` are legal. A pair
  that is absent -- including a same-state no-op -- is rejected rather than
  quietly written.
* **Permission is data.** Each transition names the ``study_radar`` verb the
  caller must hold, so state-change RBAC comes from the same table as
  everything else about the transition.
* **Purity.** Preconditions read a ``TransitionContext`` the service layer has
  already populated. Nothing here opens a Session or raises HTTPException.

``side_effects`` are *names*, resolved to functions by a dispatch table in
``services/transitions.py``. Keeping them as strings is what lets this module
stay free of imports from the service layer it triggers.
"""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass, field
from types import MappingProxyType

from .errors import DomainError


class StudyState(str, enum.Enum):
    """Coarse lifecycle stage.

    Distinct from ``status``, which is finer-grained and carries the revenue
    percentage (spec 5.1).
    """

    new = "new"
    negotiation = "negotiation"
    blue_sky = "blue_sky"
    won = "won"
    uninitiated = "uninitiated"
    protocol_issued = "protocol_issued"
    experimental = "experimental"
    report_typing = "report_typing"
    unaudited_draft_report_delivered = "unaudited_draft_report_delivered"
    draft_report_delivered = "draft_report_delivered"
    final_report_delivered = "final_report_delivered"
    completed = "completed"  # displayed as "Archived"
    cancelled = "cancelled"


#: States a study can no longer leave. Nothing transitions out of these.
TERMINAL_STATES: frozenset[StudyState] = frozenset(
    {StudyState.completed, StudyState.cancelled}
)


class SignatureMeaning(str, enum.Enum):
    """The regulated acts that require a 21 CFR Part 11 signature (spec 9.1)."""

    study_director_assignment = "study_director_assignment"
    protocol_issue = "protocol_issue"
    report_approval = "report_approval"
    pps_sc_confirmation = "pps_sc_confirmation"
    pps_sd_confirmation = "pps_sd_confirmation"


@dataclass(frozen=True)
class TransitionContext:
    """Everything a precondition may read, pre-fetched by the service layer.

    Deliberately flat and eagerly populated: a precondition that could lazy-load
    would be a precondition that needs a Session, and the point of this module is
    that it does not.
    """

    sale_order_linked: bool = False
    costing_provided: bool = False
    #: study code, species and site are all set -- the parts a number needs.
    numbering_parts_set: bool = False
    study_number_set: bool = False
    study_director_assigned: bool = False
    #: Stable status codes whose milestones are all actually completed.
    completed_status_codes: frozenset[str] = frozenset()
    #: Stable status codes with at least one actually started milestone.
    started_status_codes: frozenset[str] = frozenset()
    #: Set by an explicit caller override on transitions marked overridable.
    force: bool = False


#: A precondition returns None when satisfied, or a human-readable reason.
Precondition = Callable[[TransitionContext], "str | None"]


def _always_ok(_ctx: TransitionContext) -> str | None:
    return None


def _requires_sale_order(ctx: TransitionContext) -> str | None:
    if not ctx.sale_order_linked:
        return "the study must be linked to a quotation first"
    return None


def _requires_costing(ctx: TransitionContext) -> str | None:
    if not ctx.costing_provided:
        return "costing must have been provided"
    return None


def _requires_numbering_parts(ctx: TransitionContext) -> str | None:
    if not ctx.numbering_parts_set:
        return "study code, species and site must all be set"
    return None


def _requires_study_director(ctx: TransitionContext) -> str | None:
    if not ctx.study_director_assigned:
        return "a study director must be assigned"
    return None


def _requires_status_started(code: str) -> Precondition:
    def check(ctx: TransitionContext) -> str | None:
        if code not in ctx.started_status_codes:
            return f"no {code!r} milestone has been started"
        return None

    return check


def _requires_status_complete(code: str) -> Precondition:
    def check(ctx: TransitionContext) -> str | None:
        if code not in ctx.completed_status_codes:
            return f"all {code!r} milestones must be complete"
        return None

    return check


@dataclass(frozen=True)
class Transition:
    source: StudyState
    target: StudyState
    #: The study_radar permission verb the caller must hold.
    required_permission: str
    precondition: Precondition = _always_ok
    #: Regulated changes need a reason recorded on the audit event (spec 9.1).
    requires_reason: bool = False
    required_signature: SignatureMeaning | None = None
    #: Named hooks, dispatched by services/transitions.py.
    side_effects: tuple[str, ...] = field(default_factory=tuple)
    #: True when the precondition honours ctx.force.
    overridable: bool = False


def _t(*args, **kwargs) -> tuple[tuple[StudyState, StudyState], Transition]:
    tr = Transition(*args, **kwargs)
    return (tr.source, tr.target), tr


#: Every state a study may be cancelled from: everything except the terminals.
_CANCELLABLE: tuple[StudyState, ...] = tuple(
    s for s in StudyState if s not in TERMINAL_STATES
)

_FORWARD: list[tuple[tuple[StudyState, StudyState], Transition]] = [
    _t(
        StudyState.new,
        StudyState.negotiation,
        "manage_pipeline",
        precondition=_requires_sale_order,
        side_effects=("request_scheduling",),
    ),
    _t(
        StudyState.negotiation,
        StudyState.blue_sky,
        "manage_pipeline",
        precondition=_requires_costing,
        side_effects=("request_study_director",),
    ),
    _t(
        StudyState.blue_sky,
        StudyState.won,
        "manage_pipeline",
        precondition=_requires_numbering_parts,
        side_effects=(
            "generate_study_number",
            "snapshot_base_value",
            "generate_default_milestones",
            "generate_invoice_schedule",
        ),
    ),
    _t(
        StudyState.won,
        StudyState.uninitiated,
        "manage_pipeline",
        precondition=_requires_study_director,
        requires_reason=True,
        required_signature=SignatureMeaning.study_director_assignment,
        side_effects=("stamp_date_estimated_initiated",),
    ),
    _t(
        StudyState.uninitiated,
        StudyState.protocol_issued,
        "manage_operations",
        precondition=_requires_status_started("protocol_issued"),
        requires_reason=True,
        required_signature=SignatureMeaning.protocol_issue,
        side_effects=("stamp_date_initiated",),
    ),
    _t(
        StudyState.protocol_issued,
        StudyState.experimental,
        "manage_operations",
        precondition=_requires_status_complete("protocol_issued"),
    ),
    _t(
        StudyState.experimental,
        StudyState.report_typing,
        "manage_operations",
        precondition=_requires_status_complete("experimental"),
        side_effects=("stamp_date_in_life_end",),
    ),
    _t(
        StudyState.report_typing,
        StudyState.unaudited_draft_report_delivered,
        "manage_operations",
        precondition=_requires_status_complete("report_typing"),
    ),
    _t(
        StudyState.unaudited_draft_report_delivered,
        StudyState.draft_report_delivered,
        "quality_review",
        precondition=_requires_status_complete("unaudited_draft_report_delivered"),
        side_effects=("stamp_date_completed",),
    ),
    _t(
        StudyState.draft_report_delivered,
        StudyState.final_report_delivered,
        "approve_report",
        requires_reason=True,
        required_signature=SignatureMeaning.report_approval,
    ),
]

#: Every state a study may be archived from -- same shape as _CANCELLABLE.
#: Archiving does not have to wait for the end of the ladder, and is no longer
#: gated on open invoice-schedule lines either: a study can be shelved from
#: wherever it happens to be, at any status, same as cancelling.
_ARCHIVABLE: tuple[StudyState, ...] = tuple(
    s for s in StudyState if s not in TERMINAL_STATES
)

_ARCHIVES: list[tuple[tuple[StudyState, StudyState], Transition]] = [
    _t(
        source,
        StudyState.completed,
        "archive_study",
        requires_reason=True,
    )
    for source in _ARCHIVABLE
]

_CANCELLATIONS: list[tuple[tuple[StudyState, StudyState], Transition]] = [
    _t(
        source,
        StudyState.cancelled,
        "manage_operations",
        requires_reason=True,
        side_effects=("cancel_open_invoice_schedule_lines",),
    )
    for source in _CANCELLABLE
]

#: The whole lifecycle. Read-only, so no caller can mutate it at runtime.
TRANSITIONS: MappingProxyType[tuple[StudyState, StudyState], Transition] = (
    MappingProxyType(dict(_FORWARD + _ARCHIVES + _CANCELLATIONS))
)


def get_transition(source: StudyState, target: StudyState) -> Transition | None:
    """The transition for a pair, or ``None`` if the pair is not allowed."""
    return TRANSITIONS.get((source, target))


def allowed_targets(source: StudyState) -> tuple[StudyState, ...]:
    """Every state reachable in one step. Drives the kanban's drop targets."""
    return tuple(target for (src, target) in TRANSITIONS if src == source)


def validate_transition(
    source: StudyState,
    target: StudyState,
    ctx: TransitionContext,
    held_permissions: frozenset[str] | set[str],
) -> Transition:
    """Return the transition, or raise ``DomainError``.

    Checked in order -- pair, then permission, then precondition -- so the error
    a caller sees names the first thing actually wrong, rather than leaking that
    a transition exists to someone not allowed to make it.
    """
    transition = TRANSITIONS.get((source, target))
    if transition is None:
        raise DomainError(
            "transition.not_allowed",
            f"a study cannot move from {source.value!r} to {target.value!r}",
            status_hint=409,
            source=source.value,
            target=target.value,
            allowed=[s.value for s in allowed_targets(source)],
        )

    if transition.required_permission not in held_permissions:
        raise DomainError(
            "transition.forbidden",
            f"moving a study to {target.value!r} requires the "
            f"{transition.required_permission!r} permission",
            status_hint=403,
            required_permission=transition.required_permission,
        )

    problem = transition.precondition(ctx)
    if problem is not None:
        raise DomainError(
            "transition.precondition_failed",
            f"cannot move to {target.value!r}: {problem}",
            status_hint=409,
            source=source.value,
            target=target.value,
        )

    return transition
