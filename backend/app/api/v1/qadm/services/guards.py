"""Which moves are open on a record right now, and why the others aren't.

QA found buttons that opened the e-signature dialog and only then failed a
guard ("Close" asked for a password before an outcome was chosen,
QADM-BUG-07), and buttons that were enabled with nothing to explain why they
would fail (CB-29). The fix is to ask the *same* state machine the transition
endpoint enforces, before any dialog opens: this module runs each
``validate_*_transition`` for every target the current state allows, with the
caller's own verbs, and returns the outcome. The detail pages disable a
button whose guard fails and show the reason; the transition endpoint still
re-checks everything, so this is advisory, never a bypass.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from enum import Enum
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from ..domain.errors import DomainError
from ..domain.state_machine import (
    AuditState,
    DocumentFormatState,
    FindingDispositionOutcome,
    FindingTransitionContext,
    audit_allowed_targets,
    capa_allowed_targets,
    deviation_allowed_targets,
    document_format_allowed_targets,
    finding_allowed_targets,
    validate_audit_transition,
    validate_capa_transition,
    validate_deviation_transition,
    validate_document_format_transition,
    validate_finding_transition,
)


def _sentence(text: str) -> str:
    text = text.strip()
    return text[:1].upper() + text[1:] if text else text


def _options(
    targets: Iterable[Enum],
    validate: Callable[[Any], Any],
) -> list[dict]:
    out: list[dict] = []
    for target in targets:
        try:
            transition = validate(target)
        except DomainError as exc:
            out.append(
                {
                    "target": target.value,
                    "allowed": False,
                    "reason": _sentence(exc.message),
                    "requires_reason": False,
                    "requires_signature": False,
                }
            )
            continue
        out.append(
            {
                "target": target.value,
                "allowed": True,
                "reason": None,
                "requires_reason": transition.requires_reason,
                "requires_signature": transition.required_signature is not None,
            }
        )
    return out


def audit_options(
    db: Session, audit_id: UUID, *, company_id: UUID, held: frozenset[str]
) -> list[dict]:
    from . import audits

    audit = audits.get_audit(db, audit_id, company_id=company_id)
    ctx = audits._build_context(db, audit)
    targets = audit_allowed_targets(audit.state)
    if audit.state is AuditState.on_hold:
        # Resume goes back to the held-from state through /resume; offering
        # every other state as a "move" would be noise.
        targets = tuple(t for t in targets if t is AuditState.cancelled)
    return _options(
        targets, lambda t: validate_audit_transition(audit.state, t, ctx, held)
    )


def finding_options(
    db: Session,
    finding_id: UUID,
    *,
    company_id: UUID,
    held: frozenset[str],
    disposition_outcome: FindingDispositionOutcome | None = None,
) -> list[dict]:
    """``disposition_outcome`` is the value picked on screen but not saved
    yet — closing sends it with the transition, so the guard is checked
    against it, not only the stored one."""
    from . import findings

    finding = findings.get_finding(db, finding_id, company_id=company_id)
    ctx = FindingTransitionContext(
        description_set=bool((finding.description or "").strip()),
        disposition_outcome=disposition_outcome or finding.disposition_outcome,
        capa_linked=finding.capa_id is not None,
    )
    return _options(
        finding_allowed_targets(finding.state),
        lambda t: validate_finding_transition(finding.state, t, ctx, held),
    )


def capa_options(
    db: Session, capa_id: UUID, *, company_id: UUID, held: frozenset[str]
) -> list[dict]:
    from . import capa as capa_service

    capa = capa_service.get_capa(db, capa_id, company_id=company_id)
    ctx = capa_service._build_context(db, capa)
    return _options(
        capa_allowed_targets(capa.state),
        lambda t: validate_capa_transition(capa.state, t, ctx, held),
    )


def deviation_options(
    db: Session, deviation_id: UUID, *, company_id: UUID, held: frozenset[str]
) -> list[dict]:
    from . import deviations

    deviation = deviations.get_deviation(db, deviation_id, company_id=company_id)
    ctx = deviations._build_context(deviation)
    return _options(
        deviation_allowed_targets(deviation.state),
        lambda t: validate_deviation_transition(deviation.state, t, ctx, held),
    )


def document_format_options(
    db: Session, production_id: UUID, *, company_id: UUID, held: frozenset[str]
) -> list[dict]:
    from . import document_format

    production = document_format.get_document_format(
        db, production_id, company_id=company_id
    )
    ctx = document_format._build_context(db, production)
    targets = document_format_allowed_targets(production.state)
    if production.state is DocumentFormatState.on_hold:
        targets = tuple(t for t in targets if t is DocumentFormatState.cancelled)
    return _options(
        targets,
        lambda t: validate_document_format_transition(production.state, t, ctx, held),
    )
