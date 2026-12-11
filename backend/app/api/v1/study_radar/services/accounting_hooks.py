"""Registers this module's outstanding-credits hooks with accounting.

``accounting`` must never import ``study_radar`` (CLAUDE.md's one-way rule),
so ``accounting/outstanding.py`` exposes three empty hook lists instead and
calls whatever is registered there. This module is the other end: it imports
*from* accounting (same direction ``accounting_bridge.py`` already does) and
registers callables that restrict/validate outstanding credits to a study's
own moves, via ``accounting_bridge``'s reverse lookup (spec 3.5).

``register()`` is called once, from ``study_radar/__init__.py`` -- a package
``__init__`` always runs before any of its submodules, including
``controllers.py``, which ``core/module_loader.py`` imports for every module
at startup, so this is guaranteed to run exactly once before any request
reaches either module.

No ``after_reconcile`` hook is registered: today's Study Radar billing queue
(``invoice_schedule.recompute_queue``) tracks whether a container has been
*invoiced* at all, not whether that invoice was later paid, so there is no
existing "became paid" flag to update yet -- registering one would mean
inventing behaviour this spec doesn't ask for.

A second hook, ``register_predraft_guard`` (``accounting/services.py``),
blocks Reset to Draft / Cancel on an invoice a customer advance has been
applied to: ``StudyAdvanceApplication`` is append-only (reversing one adds a
row rather than deleting it), so there's no "unapply" this module could call
on the invoice's behalf -- the safe, honest choice is to refuse and point the
user at the advances screen, not to guess at an inverse it doesn't have.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.accounting.models import AccountMoveLine, Invoice
from api.v1.accounting.outstanding import (
    CandidateScope,
    register_assign_validator,
    register_candidate_filter,
)
from api.v1.accounting.services import register_predraft_guard

from ..models import StudyAdvanceApplication
from . import accounting_bridge

_registered = False


def _candidate_filter(
    db: Session, invoice: Invoice, company_id: UUID
) -> CandidateScope | None:
    study_id = accounting_bridge.study_for_invoice(
        db, invoice.id, company_id=company_id
    )
    if study_id is None:
        return None
    return CandidateScope(
        restrict_move_ids=accounting_bridge.study_move_ids(
            db, study_id, company_id=company_id
        )
    )


def _assign_validator(
    db: Session, invoice: Invoice, line_ids: list[UUID], company_id: UUID
) -> None:
    study_id = accounting_bridge.study_for_invoice(
        db, invoice.id, company_id=company_id
    )
    if study_id is None:
        return
    allowed_moves = accounting_bridge.study_move_ids(
        db, study_id, company_id=company_id
    )
    mismatched = (
        db.query(AccountMoveLine.id)
        .filter(
            AccountMoveLine.id.in_(line_ids),
            ~AccountMoveLine.move_id.in_(allowed_moves),
        )
        .first()
    )
    if mismatched:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "study_mismatch",
                "message": (
                    "One of the selected credits belongs to a different study "
                    "and can't be applied to this document."
                ),
            },
        )


def _advance_guard(db: Session, invoice: Invoice, company_id: UUID) -> None:
    applied = (
        db.query(StudyAdvanceApplication.id)
        .filter(
            StudyAdvanceApplication.company_id == company_id,
            StudyAdvanceApplication.invoice_id == invoice.id,
        )
        .first()
    )
    if applied:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "advance_applied",
                "message": (
                    "A customer advance has been applied to this document. "
                    "Undo that application in Projects before resetting or "
                    "cancelling it."
                ),
            },
        )


def register() -> None:
    """Idempotent: safe to call more than once (e.g. test app re-imports)."""
    global _registered
    if _registered:
        return
    register_candidate_filter(_candidate_filter)
    register_assign_validator(_assign_validator)
    register_predraft_guard(_advance_guard)
    _registered = True
