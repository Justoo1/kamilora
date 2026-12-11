"""QADM lifecycles, as explicit transition tables — one per entity.

Same shape as ``study_radar/domain/state_machine.py``: a ``Transition``
dataclass, a frozen ``TRANSITIONS`` mapping per entity, and
``validate_*_transition()`` raising ``DomainError`` (never ``HTTPException``
— nothing here imports FastAPI or opens a Session). Preconditions read a
context the service layer has already populated.

Document Format, CAPA and Deviation/NCR each get their own
``*TransitionContext`` / ``Transition`` table / ``TRANSITIONS`` map added
here in their own later phase, once their tables exist — Audit and Finding
are Phase 1.
"""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass, field
from types import MappingProxyType

from .errors import DomainError
from .labels import label

# ── Shared signature vocabulary ────────────────────────────────────────────


class QadmSignatureMeaning(str, enum.Enum):
    finding_disposition_closure = "finding_disposition_closure"
    audit_completion = "audit_completion"
    report_production_sd_approval = "report_production_sd_approval"
    capa_closure = "capa_closure"
    deviation_disposition = "deviation_disposition"


# ── Audit ───────────────────────────────────────────────────────────────


class AuditState(str, enum.Enum):
    draft = "draft"
    qa_action = "qa_action"
    sd_action = "sd_action"
    completed = "completed"
    on_hold = "on_hold"
    cancelled = "cancelled"


AUDIT_TERMINAL_STATES: frozenset[AuditState] = frozenset(
    {AuditState.completed, AuditState.cancelled}
)


@dataclass(frozen=True)
class AuditTransitionContext:
    lead_auditor_assigned: bool = False
    scope_description_set: bool = False
    #: True once no finding on this audit is open/in_progress/disposition_pending.
    findings_resolved: bool = False
    #: True once every finding is closed, or is capa_initiated with a linked CAPA.
    findings_closed_or_capa_linked: bool = False
    force: bool = False


AuditPrecondition = Callable[[AuditTransitionContext], "str | None"]


def _audit_always_ok(_ctx: AuditTransitionContext) -> str | None:
    return None


def _audit_requires_scope(ctx: AuditTransitionContext) -> str | None:
    if not ctx.lead_auditor_assigned:
        return "a lead auditor must be assigned"
    if not ctx.scope_description_set:
        return "a scope description must be set"
    return None


def _audit_requires_findings_resolved(ctx: AuditTransitionContext) -> str | None:
    if not ctx.findings_resolved:
        return "every finding must be closed before this audit leaves QA review"
    return None


def _audit_requires_findings_closed_or_capa(ctx: AuditTransitionContext) -> str | None:
    if not ctx.findings_closed_or_capa_linked:
        return (
            "every finding must be closed, or dispositioned with a CAPA "
            "initiated and linked, before this audit can be completed"
        )
    return None


@dataclass(frozen=True)
class AuditTransition:
    source: AuditState
    target: AuditState
    required_permission: str
    precondition: AuditPrecondition = _audit_always_ok
    requires_reason: bool = False
    required_signature: QadmSignatureMeaning | None = None
    side_effects: tuple[str, ...] = field(default_factory=tuple)
    overridable: bool = False


def _at(*args, **kwargs) -> tuple[tuple[AuditState, AuditState], AuditTransition]:
    tr = AuditTransition(*args, **kwargs)
    return (tr.source, tr.target), tr


_AUDIT_CANCELLABLE: tuple[AuditState, ...] = tuple(
    s for s in AuditState if s not in AUDIT_TERMINAL_STATES
)

_AUDIT_FORWARD: list[tuple[tuple[AuditState, AuditState], AuditTransition]] = [
    _at(
        AuditState.draft,
        AuditState.qa_action,
        "qa_review",
        precondition=_audit_requires_scope,
    ),
    _at(
        AuditState.qa_action,
        AuditState.sd_action,
        "qa_review",
        precondition=_audit_requires_findings_resolved,
    ),
    _at(
        AuditState.sd_action,
        AuditState.completed,
        "sd_review",
        precondition=_audit_requires_findings_closed_or_capa,
        requires_reason=True,
        required_signature=QadmSignatureMeaning.audit_completion,
    ),
]

_AUDIT_HOLDS: list[tuple[tuple[AuditState, AuditState], AuditTransition]] = [
    _at(source, AuditState.on_hold, "qa_review", requires_reason=True)
    for source in _AUDIT_CANCELLABLE
    if source is not AuditState.on_hold
]

_AUDIT_CANCELLATIONS: list[tuple[tuple[AuditState, AuditState], AuditTransition]] = [
    _at(source, AuditState.cancelled, "qa_review", requires_reason=True)
    for source in _AUDIT_CANCELLABLE
]

#: Resume from on_hold is handled specially by the service layer (it targets
#: ``state_before_hold``, a per-row value, not a single fixed state) — see
#: ``services/audits.py::resume_audit``. Every non-hold, non-terminal state is
#: a legal resume target so the same validation still applies.
_AUDIT_RESUMES: list[tuple[tuple[AuditState, AuditState], AuditTransition]] = [
    _at(AuditState.on_hold, target, "qa_review")
    for target in _AUDIT_CANCELLABLE
    if target is not AuditState.on_hold
]

AUDIT_TRANSITIONS: MappingProxyType[tuple[AuditState, AuditState], AuditTransition] = (
    MappingProxyType(
        dict(_AUDIT_FORWARD + _AUDIT_HOLDS + _AUDIT_CANCELLATIONS + _AUDIT_RESUMES)
    )
)


def audit_allowed_targets(source: AuditState) -> tuple[AuditState, ...]:
    return tuple(target for (src, target) in AUDIT_TRANSITIONS if src == source)


def validate_audit_transition(
    source: AuditState,
    target: AuditState,
    ctx: AuditTransitionContext,
    held_permissions: frozenset[str] | set[str],
) -> AuditTransition:
    transition = AUDIT_TRANSITIONS.get((source, target))
    if transition is None:
        raise DomainError(
            "transition.not_allowed",
            f"An audit can't move from {label(source)} to {label(target)}.",
            status_hint=409,
            source=source.value,
            target=target.value,
            allowed=[s.value for s in audit_allowed_targets(source)],
        )
    if transition.required_permission not in held_permissions:
        raise DomainError(
            "transition.forbidden",
            f"You don't have permission to move an audit to {label(target)}.",
            status_hint=403,
            required_permission=transition.required_permission,
        )
    problem = transition.precondition(ctx)
    if problem is not None:
        raise DomainError(
            "transition.precondition_failed",
            f"Can't move to {label(target)}: {problem}.",
            status_hint=409,
            source=source.value,
            target=target.value,
        )
    return transition


# ── Finding ─────────────────────────────────────────────────────────────


class FindingState(str, enum.Enum):
    open = "open"
    in_progress = "in_progress"
    disposition_pending = "disposition_pending"
    closed = "closed"


FINDING_TERMINAL_STATES: frozenset[FindingState] = frozenset({FindingState.closed})


class FindingDispositionOutcome(str, enum.Enum):
    no_action_required = "no_action_required"
    capa_initiated = "capa_initiated"
    risk_accepted = "risk_accepted"
    duplicate_rejected = "duplicate_rejected"


@dataclass(frozen=True)
class FindingTransitionContext:
    description_set: bool = False
    disposition_outcome: FindingDispositionOutcome | None = None
    #: True once a CAPA has actually been spawned and linked. Always False
    #: until the CAPA phase lands (qadm_finding.capa_id does not exist yet),
    #: which is deliberate: a finding dispositioned capa_initiated cannot
    #: close until it is really linked to a CAPA, so there is no window where
    #: "CAPA initiated" can mean "and then nobody followed up."
    capa_linked: bool = False


FindingPrecondition = Callable[[FindingTransitionContext], "str | None"]


def _finding_always_ok(_ctx: FindingTransitionContext) -> str | None:
    return None


def _finding_requires_description(ctx: FindingTransitionContext) -> str | None:
    if not ctx.description_set:
        return "a description is required"
    return None


def _finding_requires_disposition(ctx: FindingTransitionContext) -> str | None:
    if ctx.disposition_outcome is None:
        return "a disposition outcome must be set"
    if (
        ctx.disposition_outcome is FindingDispositionOutcome.capa_initiated
        and not ctx.capa_linked
    ):
        return "a CAPA must be initiated and linked before this finding can close"
    return None


@dataclass(frozen=True)
class FindingTransition:
    source: FindingState
    target: FindingState
    required_permission: str
    precondition: FindingPrecondition = _finding_always_ok
    requires_reason: bool = False
    required_signature: QadmSignatureMeaning | None = None
    side_effects: tuple[str, ...] = field(default_factory=tuple)


def _ft(*args, **kwargs) -> tuple[tuple[FindingState, FindingState], FindingTransition]:
    tr = FindingTransition(*args, **kwargs)
    return (tr.source, tr.target), tr


FINDING_TRANSITIONS: MappingProxyType[
    tuple[FindingState, FindingState], FindingTransition
] = MappingProxyType(
    dict(
        [
            _ft(FindingState.open, FindingState.in_progress, "manage_findings"),
            _ft(
                FindingState.in_progress,
                FindingState.disposition_pending,
                "manage_findings",
                precondition=_finding_requires_description,
            ),
            _ft(
                FindingState.disposition_pending,
                FindingState.closed,
                "dispose_finding",
                precondition=_finding_requires_disposition,
                requires_reason=True,
                required_signature=QadmSignatureMeaning.finding_disposition_closure,
            ),
        ]
    )
)


def finding_allowed_targets(source: FindingState) -> tuple[FindingState, ...]:
    return tuple(target for (src, target) in FINDING_TRANSITIONS if src == source)


def validate_finding_transition(
    source: FindingState,
    target: FindingState,
    ctx: FindingTransitionContext,
    held_permissions: frozenset[str] | set[str],
) -> FindingTransition:
    transition = FINDING_TRANSITIONS.get((source, target))
    if transition is None:
        raise DomainError(
            "transition.not_allowed",
            f"A finding can't move from {label(source)} to {label(target)}.",
            status_hint=409,
            source=source.value,
            target=target.value,
            allowed=[s.value for s in finding_allowed_targets(source)],
        )
    if transition.required_permission not in held_permissions:
        raise DomainError(
            "transition.forbidden",
            f"You don't have permission to move a finding to {label(target)}.",
            status_hint=403,
            required_permission=transition.required_permission,
        )
    problem = transition.precondition(ctx)
    if problem is not None:
        raise DomainError(
            "transition.precondition_failed",
            f"Can't move to {label(target)}: {problem}.",
            status_hint=409,
            source=source.value,
            target=target.value,
        )
    return transition


# ── Document Format (Phase 3) ────────────────────────────────────────────
#
# Fixes the legacy's known weak point: ``study.document.format``'s DM/QA/SD
# transition guards were commented out over time until the workflow was
# effectively wide open. Every transition below is enforced from day one —
# see ``tests/api/v1/qadm/test_document_format.py`` for the regression test
# proving ``qa_action -> sd_action`` 403s without ``report_qa_action``.


class DocumentFormatState(str, enum.Enum):
    draft = "draft"
    dm_action = "dm_action"
    qa_action = "qa_action"
    sd_action = "sd_action"
    completed = "completed"
    on_hold = "on_hold"
    cancelled = "cancelled"


DOCUMENT_FORMAT_TERMINAL_STATES: frozenset[DocumentFormatState] = frozenset(
    {DocumentFormatState.completed, DocumentFormatState.cancelled}
)


@dataclass(frozen=True)
class DocumentFormatTransitionContext:
    #: True once every required (non-waived) checklist task is completed or waived.
    all_required_tasks_done: bool = False
    #: False when the record has no checklist at all. "Every required task is
    #: done" is vacuously true for an empty checklist, which let a record with
    #: no tasks sail through review (QADM-BUG-01).
    has_tasks: bool = False
    force: bool = False


DocumentFormatPrecondition = Callable[[DocumentFormatTransitionContext], "str | None"]


def _document_format_always_ok(_ctx: DocumentFormatTransitionContext) -> str | None:
    return None


def _document_format_requires_checklist(
    ctx: DocumentFormatTransitionContext,
) -> str | None:
    if not ctx.has_tasks:
        return "this record has no checklist tasks — add tasks to its format type first"
    return None


def _document_format_requires_tasks_done(
    ctx: DocumentFormatTransitionContext,
) -> str | None:
    if not ctx.has_tasks:
        return "this record has no checklist tasks — add tasks to its format type first"
    if not ctx.all_required_tasks_done:
        return "every required checklist task must be completed or waived first"
    return None


@dataclass(frozen=True)
class DocumentFormatTransition:
    source: DocumentFormatState
    target: DocumentFormatState
    required_permission: str
    precondition: DocumentFormatPrecondition = _document_format_always_ok
    requires_reason: bool = False
    required_signature: QadmSignatureMeaning | None = None
    side_effects: tuple[str, ...] = field(default_factory=tuple)


def _rpt(
    *args, **kwargs
) -> tuple[tuple[DocumentFormatState, DocumentFormatState], DocumentFormatTransition]:
    tr = DocumentFormatTransition(*args, **kwargs)
    return (tr.source, tr.target), tr


_DOCUMENT_FORMAT_CANCELLABLE: tuple[DocumentFormatState, ...] = tuple(
    s for s in DocumentFormatState if s not in DOCUMENT_FORMAT_TERMINAL_STATES
)

_DOCUMENT_FORMAT_FORWARD: list[
    tuple[tuple[DocumentFormatState, DocumentFormatState], DocumentFormatTransition]
] = [
    _rpt(
        DocumentFormatState.draft,
        DocumentFormatState.dm_action,
        "report_dm_action",
        precondition=_document_format_requires_checklist,
    ),
    _rpt(
        DocumentFormatState.dm_action,
        DocumentFormatState.qa_action,
        "report_dm_action",
        precondition=_document_format_requires_tasks_done,
    ),
    _rpt(
        DocumentFormatState.qa_action,
        DocumentFormatState.sd_action,
        "report_qa_action",
    ),
    _rpt(
        DocumentFormatState.sd_action,
        DocumentFormatState.completed,
        "report_sd_action",
        requires_reason=True,
        required_signature=QadmSignatureMeaning.report_production_sd_approval,
    ),
]

_DOCUMENT_FORMAT_HOLDS: list[
    tuple[tuple[DocumentFormatState, DocumentFormatState], DocumentFormatTransition]
] = [
    _rpt(source, DocumentFormatState.on_hold, "report_qa_action", requires_reason=True)
    for source in _DOCUMENT_FORMAT_CANCELLABLE
    if source is not DocumentFormatState.on_hold
]

_DOCUMENT_FORMAT_CANCELLATIONS: list[
    tuple[tuple[DocumentFormatState, DocumentFormatState], DocumentFormatTransition]
] = [
    _rpt(
        source,
        DocumentFormatState.cancelled,
        "report_qa_action",
        requires_reason=True,
    )
    for source in _DOCUMENT_FORMAT_CANCELLABLE
]

_DOCUMENT_FORMAT_RESUMES: list[
    tuple[tuple[DocumentFormatState, DocumentFormatState], DocumentFormatTransition]
] = [
    _rpt(DocumentFormatState.on_hold, target, "report_qa_action")
    for target in _DOCUMENT_FORMAT_CANCELLABLE
    if target is not DocumentFormatState.on_hold
]

DOCUMENT_FORMAT_TRANSITIONS: MappingProxyType[
    tuple[DocumentFormatState, DocumentFormatState], DocumentFormatTransition
] = MappingProxyType(
    dict(
        _DOCUMENT_FORMAT_FORWARD
        + _DOCUMENT_FORMAT_HOLDS
        + _DOCUMENT_FORMAT_CANCELLATIONS
        + _DOCUMENT_FORMAT_RESUMES
    )
)


def document_format_allowed_targets(
    source: DocumentFormatState,
) -> tuple[DocumentFormatState, ...]:
    return tuple(
        target for (src, target) in DOCUMENT_FORMAT_TRANSITIONS if src == source
    )


def validate_document_format_transition(
    source: DocumentFormatState,
    target: DocumentFormatState,
    ctx: DocumentFormatTransitionContext,
    held_permissions: frozenset[str] | set[str],
) -> DocumentFormatTransition:
    transition = DOCUMENT_FORMAT_TRANSITIONS.get((source, target))
    if transition is None:
        raise DomainError(
            "transition.not_allowed",
            f"A document format can't move from {label(source)} to {label(target)}.",
            status_hint=409,
            source=source.value,
            target=target.value,
            allowed=[s.value for s in document_format_allowed_targets(source)],
        )
    if transition.required_permission not in held_permissions:
        raise DomainError(
            "transition.forbidden",
            f"You don't have permission to move a document format to {label(target)}.",
            status_hint=403,
            required_permission=transition.required_permission,
        )
    problem = transition.precondition(ctx)
    if problem is not None:
        raise DomainError(
            "transition.precondition_failed",
            f"Can't move to {label(target)}: {problem}.",
            status_hint=409,
            source=source.value,
            target=target.value,
        )
    return transition


# ── Document Format Task (the DM-stage checklist) ────────────────────────────


class FormatTaskState(str, enum.Enum):
    pending = "pending"
    in_progress = "in_progress"
    completed = "completed"
    waived = "waived"


@dataclass(frozen=True)
class FormatTaskTransition:
    source: FormatTaskState
    target: FormatTaskState
    required_permission: str
    requires_reason: bool = False


def _ftt(
    *args, **kwargs
) -> tuple[tuple[FormatTaskState, FormatTaskState], FormatTaskTransition]:
    tr = FormatTaskTransition(*args, **kwargs)
    return (tr.source, tr.target), tr


FORMAT_TASK_TRANSITIONS: MappingProxyType[
    tuple[FormatTaskState, FormatTaskState], FormatTaskTransition
] = MappingProxyType(
    dict(
        [
            _ftt(
                FormatTaskState.pending, FormatTaskState.in_progress, "report_dm_action"
            ),
            _ftt(
                FormatTaskState.in_progress,
                FormatTaskState.completed,
                "report_dm_action",
            ),
            _ftt(
                FormatTaskState.pending,
                FormatTaskState.waived,
                "report_dm_action",
                requires_reason=True,
            ),
            _ftt(
                FormatTaskState.in_progress,
                FormatTaskState.waived,
                "report_dm_action",
                requires_reason=True,
            ),
        ]
    )
)


def format_task_allowed_targets(source: FormatTaskState) -> tuple[FormatTaskState, ...]:
    return tuple(target for (src, target) in FORMAT_TASK_TRANSITIONS if src == source)


def validate_format_task_transition(
    source: FormatTaskState,
    target: FormatTaskState,
    held_permissions: frozenset[str] | set[str],
) -> FormatTaskTransition:
    transition = FORMAT_TASK_TRANSITIONS.get((source, target))
    if transition is None:
        raise DomainError(
            "transition.not_allowed",
            f"A checklist task can't move from {label(source)} to {label(target)}.",
            status_hint=409,
            source=source.value,
            target=target.value,
            allowed=[s.value for s in format_task_allowed_targets(source)],
        )
    if transition.required_permission not in held_permissions:
        raise DomainError(
            "transition.forbidden",
            f"You don't have permission to move a checklist task to {label(target)}.",
            status_hint=403,
            required_permission=transition.required_permission,
        )
    return transition


# ── Document Format Action (ad-hoc follow-up items) ──────────────────────
#
# Mirrors the legacy's ``study.format.action`` — a free-text to-do item raised
# against a document format, the same lineage as ``study.audit.action``
# (which this rebuild upgraded into the structured ``Finding``). This one
# stays a plain CRUD state, same reasoning as ``CapaActionState``: no
# severity/classification taxonomy, no signature — just a to-do's states.


class DocumentFormatActionState(str, enum.Enum):
    draft = "draft"
    in_progress = "in_progress"
    completed = "completed"
    cancelled = "cancelled"


# ── CAPA (Phase 4) ──────────────────────────────────────────────────────────
#
# Net-new, not a port — the legacy module had no corrective/preventive action
# concept at all. Findings and deviations route into this via
# ``spawn_capa_from_finding()``/``spawn_capa_from_deviation()``, which write
# both the polymorphic ``source_type``/``source_id`` on the CAPA and the real
# FK-enforced reverse pointer (``capa_id``) on the spawning record atomically.


class CapaSourceType(str, enum.Enum):
    audit_finding = "audit_finding"
    deviation = "deviation"
    ncr = "ncr"
    management_review = "management_review"
    customer_complaint = "customer_complaint"
    trend_analysis = "trend_analysis"
    other = "other"


class RootCauseMethod(str, enum.Enum):
    five_whys = "five_whys"
    fishbone_ishikawa = "fishbone_ishikawa"
    fmea = "fmea"
    other = "other"


class EffectivenessOutcome(str, enum.Enum):
    effective = "effective"
    not_effective = "not_effective"
    inconclusive = "inconclusive"


class CapaState(str, enum.Enum):
    draft = "draft"
    investigation = "investigation"
    action_planning = "action_planning"
    implementation = "implementation"
    pending_effectiveness_check = "pending_effectiveness_check"
    closed = "closed"
    cancelled = "cancelled"


CAPA_TERMINAL_STATES: frozenset[CapaState] = frozenset(
    {CapaState.closed, CapaState.cancelled}
)


@dataclass(frozen=True)
class CapaTransitionContext:
    problem_description_set: bool = False
    root_cause_set: bool = False
    action_plan_set: bool = False
    implementation_recorded: bool = False
    #: CAPA actions not yet completed. An effectiveness check of a plan that
    #: is still being carried out checks nothing (QADM-BUG-02).
    open_action_count: int = 0
    #: "Implemented at" later than today in the company's time zone.
    implemented_in_future: bool = False
    effectiveness_outcome: EffectivenessOutcome | None = None
    force: bool = False


CapaPrecondition = Callable[[CapaTransitionContext], "str | None"]


def _capa_always_ok(_ctx: CapaTransitionContext) -> str | None:
    return None


def _capa_requires_problem_description(ctx: CapaTransitionContext) -> str | None:
    if not ctx.problem_description_set:
        return "a problem description is required"
    return None


def _capa_requires_root_cause(ctx: CapaTransitionContext) -> str | None:
    if not ctx.root_cause_set:
        return "a root cause method and summary are required"
    return None


def _capa_requires_action_plan(ctx: CapaTransitionContext) -> str | None:
    if not ctx.action_plan_set:
        return "a corrective action plan, owner, and due date are required"
    return None


def _capa_requires_implementation_recorded(ctx: CapaTransitionContext) -> str | None:
    if not ctx.implementation_recorded:
        return (
            "implementation notes, the implementation date and an "
            "effectiveness check due date are required"
        )
    if ctx.implemented_in_future:
        return "the implementation date can't be in the future"
    if ctx.open_action_count:
        noun = "action is" if ctx.open_action_count == 1 else "actions are"
        return (
            f"{ctx.open_action_count} CAPA {noun} still open — complete every "
            "action first"
        )
    return None


def _capa_requires_not_effective(ctx: CapaTransitionContext) -> str | None:
    if ctx.effectiveness_outcome is not EffectivenessOutcome.not_effective:
        return "reopening requires an effectiveness check outcome of Not Effective"
    return None


def _capa_requires_effective(ctx: CapaTransitionContext) -> str | None:
    if ctx.effectiveness_outcome is not EffectivenessOutcome.effective:
        return "closing requires an effectiveness check outcome of Effective"
    return None


@dataclass(frozen=True)
class CapaTransition:
    source: CapaState
    target: CapaState
    required_permission: str
    precondition: CapaPrecondition = _capa_always_ok
    requires_reason: bool = False
    required_signature: QadmSignatureMeaning | None = None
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
        CapaState.investigation,
        "capa_manage",
        precondition=_capa_requires_problem_description,
    ),
    _ct(
        CapaState.investigation,
        CapaState.action_planning,
        "capa_manage",
        precondition=_capa_requires_root_cause,
    ),
    _ct(
        CapaState.action_planning,
        CapaState.implementation,
        "capa_manage",
        precondition=_capa_requires_action_plan,
    ),
    _ct(
        CapaState.implementation,
        CapaState.pending_effectiveness_check,
        "capa_manage",
        precondition=_capa_requires_implementation_recorded,
    ),
    _ct(
        CapaState.pending_effectiveness_check,
        CapaState.action_planning,
        "capa_manage",
        precondition=_capa_requires_not_effective,
        requires_reason=True,
    ),
    _ct(
        CapaState.pending_effectiveness_check,
        CapaState.closed,
        "capa_close",
        precondition=_capa_requires_effective,
        requires_reason=True,
        required_signature=QadmSignatureMeaning.capa_closure,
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
            f"A CAPA can't move from {label(source)} to {label(target)}.",
            status_hint=409,
            source=source.value,
            target=target.value,
            allowed=[s.value for s in capa_allowed_targets(source)],
        )
    if transition.required_permission not in held_permissions:
        raise DomainError(
            "transition.forbidden",
            f"You don't have permission to move a CAPA to {label(target)}.",
            status_hint=403,
            required_permission=transition.required_permission,
        )
    problem = transition.precondition(ctx)
    if problem is not None:
        raise DomainError(
            "transition.precondition_failed",
            f"Can't move to {label(target)}: {problem}.",
            status_hint=409,
            source=source.value,
            target=target.value,
        )
    return transition


# ── CAPA Action (multi-owner sub-tasks under one CAP) ──────────────────────
#
# Looser than the Document Format checklist on purpose: a corrective action
# plan's sub-tasks are owned by different people doing different things, not
# a single-role ordered checklist, so this is CRUD with a simple state field
# rather than a full permission-per-transition table. Row-scoping (an action
# owner may only touch their own row) is enforced in the service layer.


class CapaActionState(str, enum.Enum):
    pending = "pending"
    in_progress = "in_progress"
    completed = "completed"


# ── Deviation / NCR (Phase 5) ────────────────────────────────────────────────
#
# One table with a ``record_type`` discriminator rather than split tables:
# a deviation and a non-conformance share an identical workflow shape, same
# reasoning as Audit's ``audit_type`` discriminator. Findings and deviations
# are the two sources that route into CAPA via a real, FK-enforced reverse
# pointer — see ``services/capa.py::spawn_capa_from_deviation`` — mirroring
# exactly how ``spawn_capa_from_finding`` already works.


class DeviationRecordType(str, enum.Enum):
    deviation = "deviation"
    non_conformance = "non_conformance"


class DeviationState(str, enum.Enum):
    draft = "draft"
    investigation = "investigation"
    disposition_pending = "disposition_pending"
    closed = "closed"
    cancelled = "cancelled"


DEVIATION_TERMINAL_STATES: frozenset[DeviationState] = frozenset(
    {DeviationState.closed, DeviationState.cancelled}
)


class DeviationDispositionOutcome(str, enum.Enum):
    capa_required = "capa_required"
    closed_no_capa = "closed_no_capa"
    risk_accepted = "risk_accepted"
    rejected_not_a_deviation = "rejected_not_a_deviation"


@dataclass(frozen=True)
class DeviationTransitionContext:
    description_set: bool = False
    investigation_summary_set: bool = False
    disposition_outcome: DeviationDispositionOutcome | None = None
    #: True once a CAPA has actually been spawned and linked — same
    #: reasoning as Finding's capa_linked: a disposition of capa_required
    #: with no real link does not count, so there is no window where
    #: "CAPA required" can mean "and then nobody followed up."
    capa_linked: bool = False
    force: bool = False


DeviationPrecondition = Callable[[DeviationTransitionContext], "str | None"]


def _deviation_always_ok(_ctx: DeviationTransitionContext) -> str | None:
    return None


def _deviation_requires_description(ctx: DeviationTransitionContext) -> str | None:
    if not ctx.description_set:
        return "a description is required"
    return None


def _deviation_requires_investigation_summary(
    ctx: DeviationTransitionContext,
) -> str | None:
    if not ctx.investigation_summary_set:
        return "an investigation summary is required"
    return None


def _deviation_requires_disposition(ctx: DeviationTransitionContext) -> str | None:
    if ctx.disposition_outcome is None:
        return "a disposition outcome must be set"
    if (
        ctx.disposition_outcome is DeviationDispositionOutcome.capa_required
        and not ctx.capa_linked
    ):
        return "a CAPA must be initiated and linked before this record can close"
    return None


@dataclass(frozen=True)
class DeviationTransition:
    source: DeviationState
    target: DeviationState
    required_permission: str
    precondition: DeviationPrecondition = _deviation_always_ok
    requires_reason: bool = False
    required_signature: QadmSignatureMeaning | None = None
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
    _dt(
        DeviationState.draft,
        DeviationState.investigation,
        "deviation_investigate",
        precondition=_deviation_requires_description,
    ),
    _dt(
        DeviationState.investigation,
        DeviationState.disposition_pending,
        "deviation_investigate",
        precondition=_deviation_requires_investigation_summary,
    ),
    _dt(
        DeviationState.disposition_pending,
        DeviationState.closed,
        "deviation_disposition",
        precondition=_deviation_requires_disposition,
        requires_reason=True,
        required_signature=QadmSignatureMeaning.deviation_disposition,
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
            f"A deviation can't move from {label(source)} to {label(target)}.",
            status_hint=409,
            source=source.value,
            target=target.value,
            allowed=[s.value for s in deviation_allowed_targets(source)],
        )
    if transition.required_permission not in held_permissions:
        raise DomainError(
            "transition.forbidden",
            f"You don't have permission to move a deviation to {label(target)}.",
            status_hint=403,
            required_permission=transition.required_permission,
        )
    problem = transition.precondition(ctx)
    if problem is not None:
        raise DomainError(
            "transition.precondition_failed",
            f"Can't move to {label(target)}: {problem}.",
            status_hint=409,
            source=source.value,
            target=target.value,
        )
    return transition
