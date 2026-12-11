"""Care-case transitions.

The addon's buttons, one function each (`action_submit`, `action_start_progress`,
`action_complete`, `action_cancel`, `action_reset_to_draft`), become one table.
Actor rules the addon enforced are kept; the ones it lacked are logged as
deviations in docs/VETERINARY_PORT_SPEC.md §3:

* submit — only the requester (addon rule).
* start — only the assignee (addon rule). "Take & start" is the same move
  preceded by a self-assignment, so it passes the same check.
* complete — the assignee, or anyone holding `treat` (addon: anyone could
  press Complete on an in-progress task). A clinical care type needs an
  outcome and completion notes.
* cancel — the requester, the assignee, or `treat`.
* reset to draft — from cancelled only, Manager only. The addon allowed it
  from *completed*, silently erasing the completion date of a finished case.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from types import MappingProxyType

from ..models import CaseState
from .errors import DomainError

SUBMIT = "submit"
START = "start"
COMPLETE = "complete"
CANCEL = "cancel"
RESET = "reset"


@dataclass(frozen=True)
class CaseContext:
    is_requester: bool = False
    is_assignee: bool = False
    has_assignee: bool = False
    can_treat: bool = False
    can_configure: bool = False
    is_clinical: bool = False
    outcome_set: bool = False
    completion_notes_set: bool = False


Guard = Callable[[CaseContext], "str | None"]


def _requester_only(ctx: CaseContext) -> str | None:
    if not ctx.is_requester:
        return "Only the user who requested this case can submit it."
    return None


def _assignee_only(ctx: CaseContext) -> str | None:
    if not ctx.has_assignee:
        return "The case must be assigned before work can start."
    if not ctx.is_assignee:
        return "Only the assigned user can start this case."
    return None


def _can_complete(ctx: CaseContext) -> str | None:
    if not (ctx.is_assignee or ctx.can_treat):
        return "Only the assigned user or a veterinarian can complete this case."
    if ctx.is_clinical and not ctx.outcome_set:
        return "An outcome is required to complete a clinical case."
    if ctx.is_clinical and not ctx.completion_notes_set:
        return "Completion notes are required to complete a clinical case."
    return None


def _can_cancel(ctx: CaseContext) -> str | None:
    if not (ctx.is_requester or ctx.is_assignee or ctx.can_treat):
        return (
            "Only the requester, the assignee or a veterinarian can cancel this case."
        )
    return None


def _manager_only(ctx: CaseContext) -> str | None:
    if not ctx.can_configure:
        return "Only a Veterinary Manager can reset a cancelled case to draft."
    return None


@dataclass(frozen=True)
class Transition:
    action: str
    sources: frozenset[CaseState]
    target: CaseState
    guard: Guard


TRANSITIONS: MappingProxyType[str, Transition] = MappingProxyType(
    {
        SUBMIT: Transition(
            SUBMIT, frozenset({CaseState.draft}), CaseState.submitted, _requester_only
        ),
        START: Transition(
            START,
            # The addon let a draft be started directly; kept.
            frozenset({CaseState.draft, CaseState.submitted}),
            CaseState.in_progress,
            _assignee_only,
        ),
        COMPLETE: Transition(
            COMPLETE,
            frozenset({CaseState.in_progress}),
            CaseState.completed,
            _can_complete,
        ),
        CANCEL: Transition(
            CANCEL,
            frozenset({CaseState.draft, CaseState.submitted, CaseState.in_progress}),
            CaseState.cancelled,
            _can_cancel,
        ),
        RESET: Transition(
            RESET, frozenset({CaseState.cancelled}), CaseState.draft, _manager_only
        ),
    }
)


def validate_transition(action: str, state: CaseState, ctx: CaseContext) -> CaseState:
    """Return the target state, or raise `DomainError`."""
    transition = TRANSITIONS.get(action)
    if transition is None:
        raise DomainError(
            "unknown_action", f"Unknown action '{action}'.", status_hint=422
        )
    if state not in transition.sources:
        raise DomainError(
            "invalid_transition",
            f"Cannot {action} a case that is {state.value.replace('_', ' ')}.",
        )
    reason = transition.guard(ctx)
    if reason:
        status = 422 if "required" in reason else 403
        raise DomainError("transition_refused", reason, status_hint=status)
    return transition.target


def available_actions(state: CaseState, ctx: CaseContext) -> list[str]:
    """What the UI should offer. Guards that only fail on missing input
    (outcome, notes) still offer the action — the dialog collects it."""
    lenient = replace(ctx, outcome_set=True, completion_notes_set=True)
    out: list[str] = []
    for action, transition in TRANSITIONS.items():
        if state in transition.sources and transition.guard(lenient) is None:
            out.append(action)
    return out
