"""Deviation Tracker vocabulary and state machines.

Sprint 1 (ERP-601/603) shipped the enums only. Sprint 2 (ERP-605) adds the
``Deviation`` transition table below — guard conditions and
``validate_deviation_transition()``, in the same shape as
``qadm/domain/state_machine.py`` (a frozen ``TRANSITIONS`` mapping, a
``DomainError`` on an illegal move) — now that the signing/lifecycle-history
infrastructure (ERP-606) it depends on exists. ``Capa``'s own transition
table lands in Sprint 3 (ERP-608).

Standalone from ``qadm``: this module does not import anything from
``api.v1.qadm``. Where a shape below looks similar to QADM's own enums (e.g.
``RootCauseMethod``), that's because it is independently good design for the
same problem, not a shared type — see the module docstring in
``docs/JIRA_DEVIATION_TRACKER_SPRINTS.md`` for why the two systems stay split.

Deliberate deviation from the earlier Sprint 1 plan text: the legacy escape
hatch "completed/cancelled -> draft (reset), blocked if any signature exists"
is NOT implemented here. ``qadm``'s own from-scratch Deviation/NCR rebuild
dropped that transition entirely rather than recreate it, and that precedent
is the better call — an ambiguous permission question (who may undo a signed
closure?) for a path that mostly existed to paper over the legacy's weaker
guards in the first place. Reopening a closed record, if ever needed, is a
distinct administrative action for a later phase, not a bare state flip.
"""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass, field
from types import MappingProxyType

from .errors import DomainError


def _label(value: enum.Enum) -> str:
    """Display label for an error message — never a raw code (CB-17). A lazy
    import: ``labels`` imports the enums defined below."""
    from .labels import label

    return label(value)


# ── Deviation / NCR ─────────────────────────────────────────────────────


class DeviationRecordType(str, enum.Enum):
    deviation = "deviation"
    non_conformance = "non_conformance"


class DeviationClassification(str, enum.Enum):
    study = "study"
    facility = "facility"


class DeviationSecondaryClassification(str, enum.Enum):
    sop = "sop"
    protocol = "protocol"
    glp = "glp"
    method = "method"


class DeviationFunctionalArea(str, enum.Enum):
    animal_care = "animal_care"
    analytical = "analytical"
    clinical_lab = "clinical_lab"
    histology_necropsy = "histology_necropsy"
    in_life = "in_life"
    surgery = "surgery"
    formulation = "formulation"
    facility = "facility"


class DeviationDepartment(str, enum.Enum):
    pharmacology = "pharmacology"
    pharmacokinetics = "pharmacokinetics"
    toxicology = "toxicology"
    analytical = "analytical"
    facility = "facility"


class DeviationSeverity(str, enum.Enum):
    none = "none"
    minor = "minor"
    major = "major"
    critical = "critical"


class DeviationDispositionOutcome(str, enum.Enum):
    capa_required = "capa_required"
    closed_no_capa = "closed_no_capa"
    risk_accepted = "risk_accepted"
    rejected_not_a_deviation = "rejected_not_a_deviation"


class DeviationState(str, enum.Enum):
    draft = "draft"
    in_progress = "in_progress"
    reviewed = "reviewed"
    author_signed = "author_signed"
    completed = "completed"
    cancelled = "cancelled"


DEVIATION_TERMINAL_STATES: frozenset[DeviationState] = frozenset(
    {DeviationState.completed, DeviationState.cancelled}
)


# ── CAPA ────────────────────────────────────────────────────────────────


class CapaType(str, enum.Enum):
    corrective = "corrective"
    preventive = "preventive"
    both = "both"


class RootCauseMethod(str, enum.Enum):
    five_whys = "five_whys"
    fishbone_ishikawa = "fishbone_ishikawa"
    fmea = "fmea"
    other = "other"


class CapaPriority(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"
    urgent = "urgent"


class CapaState(str, enum.Enum):
    draft = "draft"
    approved = "approved"
    in_progress = "in_progress"
    completed = "completed"
    verified = "verified"
    closed = "closed"
    cancelled = "cancelled"


CAPA_TERMINAL_STATES: frozenset[CapaState] = frozenset(
    {CapaState.closed, CapaState.cancelled}
)


class CapaActionState(str, enum.Enum):
    pending = "pending"
    in_progress = "in_progress"
    completed = "completed"


# ── E-signature vocabulary (tables land in ERP-606) ────────────────────
#
# Declared here, not in models.py, so Sprint 2 can import the meaning enum
# without circularly depending on a signature table that doesn't exist yet.


class DeviationTrackerSignatureMeaning(str, enum.Enum):
    deviation_review = "deviation_review"
    deviation_author_sign = "deviation_author_sign"
    deviation_final_sign = "deviation_final_sign"
    capa_verification = "capa_verification"
    capa_closure = "capa_closure"


# ── Deviation transition table (ERP-605) ────────────────────────────────
#
# draft -> in_progress -> reviewed -> author_signed -> completed, each a
# distinct state with its own gated transition and its own signature event —
# the fix for the legacy module's "three popups collapsed into one state"
# design, where a second independent code path
# (``deviation.signature.reviewer.action_back()``) could set
# ``state='reviewed'`` without guaranteeing the matching notification fired.
# Every signatory's step here is reached through exactly one function
# (``services/deviations.py::transition_deviation``), one precondition, one
# signature.


@dataclass(frozen=True)
class DeviationTransitionContext:
    investigation_summary_set: bool = False
    #: True iff the caller is this deviation's ``reported_by_id`` — the
    #: author-sign step is an identity check, not a role check: the person
    #: who reported it is who attests to it, whichever permission ladder
    #: rung they otherwise hold. Computed by the service layer, same as
    #: every other boolean here.
    is_author: bool = False
    disposition_outcome_set: bool = False
    #: True once a CAPA has actually been spawned and linked (ERP-609) — a
    #: disposition of ``capa_required`` with no real link does not count,
    #: same reasoning as qadm's Deviation/Finding ``capa_linked``.
    capa_linked: bool = False
    capa_required: bool = False
    force: bool = False


DeviationPrecondition = Callable[[DeviationTransitionContext], "str | None"]


def _deviation_always_ok(_ctx: DeviationTransitionContext) -> str | None:
    return None


def _deviation_requires_investigation_summary(
    ctx: DeviationTransitionContext,
) -> str | None:
    if not ctx.investigation_summary_set:
        return "an investigation summary is required"
    return None


def _deviation_requires_author(ctx: DeviationTransitionContext) -> str | None:
    if not ctx.is_author:
        return "only the user who reported this deviation may sign as author"
    return None


def _deviation_requires_disposition_and_capa(
    ctx: DeviationTransitionContext,
) -> str | None:
    if not ctx.disposition_outcome_set:
        return "a disposition outcome must be set"
    if ctx.capa_required and not ctx.capa_linked:
        return "a CAPA must be initiated and linked before this record can close"
    return None


@dataclass(frozen=True)
class DeviationTransition:
    source: DeviationState
    target: DeviationState
    required_permission: str
    precondition: DeviationPrecondition = _deviation_always_ok
    requires_reason: bool = False
    required_signature: DeviationTrackerSignatureMeaning | None = None
    side_effects: tuple[str, ...] = field(default_factory=tuple)


def _dt(
    *args, **kwargs
) -> tuple[tuple[DeviationState, DeviationState], DeviationTransition]:
    tr = DeviationTransition(*args, **kwargs)
    return (tr.source, tr.target), tr


_DEVIATION_CANCELLABLE: tuple[DeviationState, ...] = tuple(
    s for s in DeviationState if s not in DEVIATION_TERMINAL_STATES
)

_DEVIATION_FORWARD: list[
    tuple[tuple[DeviationState, DeviationState], DeviationTransition]
] = [
    _dt(DeviationState.draft, DeviationState.in_progress, "deviation_investigate"),
    _dt(
        DeviationState.in_progress,
        DeviationState.reviewed,
        "deviation_review",
        precondition=_deviation_requires_investigation_summary,
        required_signature=DeviationTrackerSignatureMeaning.deviation_review,
    ),
    _dt(
        DeviationState.reviewed,
        DeviationState.author_signed,
        "deviation_investigate",
        precondition=_deviation_requires_author,
        required_signature=DeviationTrackerSignatureMeaning.deviation_author_sign,
    ),
    _dt(
        DeviationState.author_signed,
        DeviationState.completed,
        "deviation_final_sign",
        precondition=_deviation_requires_disposition_and_capa,
        requires_reason=True,
        required_signature=DeviationTrackerSignatureMeaning.deviation_final_sign,
    ),
]

_DEVIATION_CANCELLATIONS: list[
    tuple[tuple[DeviationState, DeviationState], DeviationTransition]
] = [
    _dt(source, DeviationState.cancelled, "deviation_investigate", requires_reason=True)
    for source in _DEVIATION_CANCELLABLE
]

DEVIATION_TRANSITIONS: MappingProxyType[
    tuple[DeviationState, DeviationState], DeviationTransition
] = MappingProxyType(dict(_DEVIATION_FORWARD + _DEVIATION_CANCELLATIONS))


def deviation_allowed_targets(source: DeviationState) -> tuple[DeviationState, ...]:
    return tuple(target for (src, target) in DEVIATION_TRANSITIONS if src == source)


def validate_deviation_transition(
    source: DeviationState,
    target: DeviationState,
    ctx: DeviationTransitionContext,
    held_permissions: frozenset[str] | set[str],
) -> DeviationTransition:
    transition = DEVIATION_TRANSITIONS.get((source, target))
    if transition is None:
        raise DomainError(
            "transition.not_allowed",
            f"A deviation can't move from {_label(source)} to {_label(target)}.",
            status_hint=409,
            source=source.value,
            target=target.value,
            allowed=[s.value for s in deviation_allowed_targets(source)],
        )
    if transition.required_permission not in held_permissions:
        raise DomainError(
            "transition.forbidden",
            f"You don't have permission to move a deviation to {_label(target)}.",
            status_hint=403,
            required_permission=transition.required_permission,
        )
    problem = transition.precondition(ctx)
    if problem is not None:
        raise DomainError(
            "transition.precondition_failed",
            f"Can't move to {_label(target)}: {problem}.",
            status_hint=409,
            source=source.value,
            target=target.value,
        )
    return transition


# ── CAPA transition table (ERP-608) ─────────────────────────────────────
#
# draft -> approved -> in_progress -> completed -> verified -> closed,
# mirroring the legacy module's own 6-state chain (the one part of the
# legacy design that wasn't broken) — cancellable from any non-terminal
# state. Severity->priority auto-mapping and the +30-day effectiveness-check
# scheduling are side effects applied by ``services/capa.py``, not guards
# here, same split qadm uses (closed_at stamping, etc. live in the service).
#
# Deliberately no "not effective -> reopen to action planning" loop, matching
# the legacy module's own scope (it didn't model this either — only a bare
# ``effectiveness_verified`` boolean). A real effectiveness-outcome enum with
# a reopen path is a reasonable future enhancement, not a Sprint 3 gap to
# paper over with an untested guess at the right shape.


@dataclass(frozen=True)
class CapaTransitionContext:
    corrective_action_set: bool = False
    effectiveness_comments_set: bool = False
    #: CAPA actions not yet completed (DEV-BUG-02) — a CAPA can't be marked
    #: completed while any of its own sub-tasks is still open.
    open_action_count: int = 0
    #: True iff the caller created (spawned) this CAPA (DEV-BUG-03) — nobody
    #: approves their own request (CB-29).
    is_creator: bool = False
    force: bool = False


CapaPrecondition = Callable[[CapaTransitionContext], "str | None"]


def _capa_always_ok(_ctx: CapaTransitionContext) -> str | None:
    return None


def _capa_requires_corrective_action(ctx: CapaTransitionContext) -> str | None:
    if not ctx.corrective_action_set:
        return "a corrective action is required"
    if ctx.open_action_count:
        noun = "action is" if ctx.open_action_count == 1 else "actions are"
        return f"{ctx.open_action_count} CAPA {noun} not completed yet"
    return None


def _capa_requires_other_approver(ctx: CapaTransitionContext) -> str | None:
    if ctx.is_creator:
        return "the person who raised a CAPA can't approve it — another user must"
    return None


def _capa_requires_effectiveness_comments(ctx: CapaTransitionContext) -> str | None:
    if not ctx.effectiveness_comments_set:
        return "effectiveness check comments are required"
    return None


@dataclass(frozen=True)
class CapaTransition:
    source: CapaState
    target: CapaState
    required_permission: str
    precondition: CapaPrecondition = _capa_always_ok
    requires_reason: bool = False
    required_signature: DeviationTrackerSignatureMeaning | None = None
    #: Password re-entry without a ledger signature row. Approval (DEV-BUG-03)
    #: uses this until ``dvt_signature_meaning_enum`` gains a ``capa_approval``
    #: value (needs an ALTER TYPE migration) — then it becomes a real
    #: ``required_signature`` like verification/closure.
    requires_reauthentication: bool = False
    side_effects: tuple[str, ...] = field(default_factory=tuple)


def _ct(*args, **kwargs) -> tuple[tuple[CapaState, CapaState], CapaTransition]:
    tr = CapaTransition(*args, **kwargs)
    return (tr.source, tr.target), tr


_CAPA_CANCELLABLE: tuple[CapaState, ...] = tuple(
    s for s in CapaState if s not in CAPA_TERMINAL_STATES
)

_CAPA_FORWARD: list[tuple[tuple[CapaState, CapaState], CapaTransition]] = [
    _ct(
        CapaState.draft,
        CapaState.approved,
        "capa_manage",
        precondition=_capa_requires_other_approver,
        requires_reauthentication=True,
    ),
    _ct(CapaState.approved, CapaState.in_progress, "capa_manage"),
    _ct(
        CapaState.in_progress,
        CapaState.completed,
        "capa_manage",
        precondition=_capa_requires_corrective_action,
        side_effects=(
            "set actual_completion_date",
            "schedule effectiveness_check_date +30d",
        ),
    ),
    _ct(
        CapaState.completed,
        CapaState.verified,
        "capa_manage",
        precondition=_capa_requires_effectiveness_comments,
        required_signature=DeviationTrackerSignatureMeaning.capa_verification,
        side_effects=("set effectiveness_verified",),
    ),
    _ct(
        CapaState.verified,
        CapaState.closed,
        "capa_close",
        requires_reason=True,
        required_signature=DeviationTrackerSignatureMeaning.capa_closure,
    ),
]

_CAPA_CANCELLATIONS: list[tuple[tuple[CapaState, CapaState], CapaTransition]] = [
    _ct(source, CapaState.cancelled, "capa_manage", requires_reason=True)
    for source in _CAPA_CANCELLABLE
]

CAPA_TRANSITIONS: MappingProxyType[tuple[CapaState, CapaState], CapaTransition] = (
    MappingProxyType(dict(_CAPA_FORWARD + _CAPA_CANCELLATIONS))
)


def capa_allowed_targets(source: CapaState) -> tuple[CapaState, ...]:
    return tuple(target for (src, target) in CAPA_TRANSITIONS if src == source)


def validate_capa_transition(
    source: CapaState,
    target: CapaState,
    ctx: CapaTransitionContext,
    held_permissions: frozenset[str] | set[str],
) -> CapaTransition:
    transition = CAPA_TRANSITIONS.get((source, target))
    if transition is None:
        raise DomainError(
            "transition.not_allowed",
            f"A CAPA can't move from {_label(source)} to {_label(target)}.",
            status_hint=409,
            source=source.value,
            target=target.value,
            allowed=[s.value for s in capa_allowed_targets(source)],
        )
    if transition.required_permission not in held_permissions:
        raise DomainError(
            "transition.forbidden",
            f"You don't have permission to move a CAPA to {_label(target)}.",
            status_hint=403,
            required_permission=transition.required_permission,
        )
    problem = transition.precondition(ctx)
    if problem is not None:
        raise DomainError(
            "transition.precondition_failed",
            f"Can't move to {_label(target)}: {problem}.",
            status_hint=409,
            source=source.value,
            target=target.value,
        )
    return transition
