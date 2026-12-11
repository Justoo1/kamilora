"""Outstanding credits: finding and applying a candidate against an invoice.

An "outstanding credit" is an open journal item on the invoice's own
receivable/payable account with the opposite sign -- an unapplied payment, a
credit note, or (once Study Radar registers its hook) an advance moved there.
Linking one to an invoice means reconciling their journal items (spec 1.1):
nothing is written on the invoice itself beyond the derived
``amount_residual``/``status`` ``reconciliation.reconcile`` already keeps in
step.

``accounting`` must never import ``study_radar`` (CLAUDE.md). The three
module-level hook lists below are the one door the other direction goes
through: Study Radar registers callables here, at its own import time, and
this module calls them without knowing anything about studies.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session, joinedload

from api.v1.partners.models import Partner

from . import reconciliation
from .models import (
    Account,
    AccountMove,
    AccountMoveLine,
    AccPartialReconcile,
    Invoice,
    InvoiceStatus,
    InvoiceType,
    MoveState,
    Payment,
)

_ZERO = Decimal("0")


def _err(code_status: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=code_status, detail={"code": code, "message": message}
    )


# ── Study Radar hooks (registered from the other side, never imported here) ──


@dataclass
class CandidateScope:
    """What a candidate filter hook may narrow (spec 3.5)."""

    extra_partner_ids: set[UUID] = field(default_factory=set)
    # None = no restriction beyond the partner scope. A set restricts
    # candidates to lines on exactly these moves (e.g. "this study's moves").
    restrict_move_ids: set[UUID] | None = None


CandidateFilter = Callable[[Session, Invoice, UUID], CandidateScope | None]
AssignValidator = Callable[[Session, Invoice, list[UUID], UUID], None]
AfterReconcile = Callable[[Session, Invoice, UUID], None]

_candidate_filters: list[CandidateFilter] = []
_assign_validators: list[AssignValidator] = []
_after_reconcile_hooks: list[AfterReconcile] = []


def register_candidate_filter(fn: CandidateFilter) -> None:
    _candidate_filters.append(fn)


def register_assign_validator(fn: AssignValidator) -> None:
    _assign_validators.append(fn)


def register_after_reconcile(fn: AfterReconcile) -> None:
    _after_reconcile_hooks.append(fn)


# ── Partner scope ─────────────────────────────────────────────────────────────


def _commercial_partner_scope(
    db: Session, partner_id: UUID, *, company_id: UUID
) -> set[UUID]:
    """The invoice's partner, its commercial (root) parent, and that root's
    other children -- fixes the Odoo gap where a credit posted to a sibling
    contact is invisible (spec 1.9.1)."""
    partner = (
        db.query(Partner)
        .filter(Partner.id == partner_id, Partner.company_id == company_id)
        .first()
    )
    if partner is None:
        return {partner_id}
    root = partner
    visited = {root.id}
    while root.parent_id and root.parent_id not in visited:
        parent = db.query(Partner).filter(Partner.id == root.parent_id).first()
        if parent is None:
            break
        root = parent
        visited.add(root.id)
    children = {
        row.id for row in db.query(Partner.id).filter(Partner.parent_id == root.id)
    }
    return {partner_id, root.id} | children


# ── Candidates ────────────────────────────────────────────────────────────────


def _term_lines(
    db: Session, invoice: Invoice, *, company_id: UUID
) -> list[AccountMoveLine]:
    """The invoice's own receivable/payable line(s): the only ones on a
    reconcilable account within its own move (spec 1.9.3 -- not every open
    line on the account, just the term line)."""
    if invoice.move_id is None:
        return []
    return (
        db.query(AccountMoveLine)
        .join(Account, AccountMoveLine.account_id == Account.id)
        .filter(
            AccountMoveLine.company_id == company_id,
            AccountMoveLine.move_id == invoice.move_id,
            Account.is_reconcilable.is_(True),
        )
        .all()
    )


def _source(db: Session, move_id: UUID, *, company_id: UUID) -> str:
    if (
        db.query(Payment.id)
        .filter(Payment.company_id == company_id, Payment.move_id == move_id)
        .first()
    ):
        return "payment"
    other_invoice = (
        db.query(Invoice)
        .filter(Invoice.company_id == company_id, Invoice.move_id == move_id)
        .first()
    )
    if other_invoice and other_invoice.invoice_type in (
        InvoiceType.out_refund,
        InvoiceType.in_refund,
    ):
        return "credit_note"
    return "other"


def _require_invoice(db: Session, invoice_id: UUID, *, company_id: UUID) -> Invoice:
    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.company_id == company_id)
        .first()
    )
    if invoice is None:
        raise _err(status.HTTP_404_NOT_FOUND, "not_found", "Document not found")
    return invoice


def list_candidates(db: Session, invoice_id: UUID, *, company_id: UUID) -> list[dict]:
    invoice = _require_invoice(db, invoice_id, company_id=company_id)
    if invoice.status != InvoiceStatus.posted:
        raise _err(
            status.HTTP_409_CONFLICT,
            "invoice_not_open",
            "Only a posted, open document has outstanding credits to offer.",
        )

    term_lines = _term_lines(db, invoice, company_id=company_id)
    if not term_lines or invoice.amount_residual == _ZERO:
        return []

    account_ids = {line.account_id for line in term_lines}
    invoice_sign = term_lines[0].debit - term_lines[0].credit

    allowed_partners = _commercial_partner_scope(
        db, invoice.partner_id, company_id=company_id
    )
    restrict_move_ids: set[UUID] | None = None
    for hook in _candidate_filters:
        scope = hook(db, invoice, company_id)
        if scope is None:
            continue
        allowed_partners |= scope.extra_partner_ids
        if scope.restrict_move_ids is not None:
            restrict_move_ids = (
                scope.restrict_move_ids
                if restrict_move_ids is None
                else restrict_move_ids & scope.restrict_move_ids
            )

    query = (
        db.query(AccountMoveLine)
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .options(joinedload(AccountMoveLine.move))
        .filter(
            AccountMoveLine.company_id == company_id,
            AccountMoveLine.account_id.in_(account_ids),
            AccountMoveLine.reconciled.is_(False),
            AccountMoveLine.amount_residual != _ZERO,
            AccountMove.state == MoveState.posted,
            AccountMoveLine.partner_id.in_(allowed_partners),
            AccountMoveLine.move_id != invoice.move_id,
        )
    )
    if invoice_sign > _ZERO:
        query = query.filter(AccountMoveLine.debit < AccountMoveLine.credit)
    else:
        query = query.filter(AccountMoveLine.debit > AccountMoveLine.credit)
    if restrict_move_ids is not None:
        query = query.filter(AccountMoveLine.move_id.in_(restrict_move_ids))

    candidates = query.all()
    candidates.sort(key=lambda line: (line.date_maturity or line.move.date, line.id))

    invoice_open = abs(invoice.amount_residual)
    rows = []
    for line in candidates:
        open_amount = abs(line.amount_residual)
        rows.append(
            {
                "line_id": line.id,
                "move_id": line.move_id,
                "move_name": line.move.name,
                "ref": line.move.ref,
                "date": line.move.date,
                "due_date": line.date_maturity,
                "partner_id": line.partner_id,
                "open_amount": open_amount,
                "source": _source(db, line.move_id, company_id=company_id),
                "currency": invoice.currency,
                "suggested_amount": min(open_amount, invoice_open),
            }
        )
    return rows


def apply(
    db: Session,
    invoice_id: UUID,
    *,
    company_id: UUID,
    line_ids: list[UUID],
    amount: Decimal | None,
    user_id: UUID | None,
) -> Invoice:
    invoice = _require_invoice(db, invoice_id, company_id=company_id)
    if invoice.status != InvoiceStatus.posted:
        raise _err(
            status.HTTP_409_CONFLICT,
            "invoice_not_open",
            "Only a posted, open document can have credits applied.",
        )
    if not line_ids:
        raise _err(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "nothing_selected",
            "Select at least one outstanding credit to apply.",
        )

    candidate_ids = {
        row["line_id"] for row in list_candidates(db, invoice_id, company_id=company_id)
    }
    unknown = set(line_ids) - candidate_ids
    if unknown:
        raise _err(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "not_a_candidate",
            "One of the selected items is not an outstanding credit for this document.",
        )

    for validator in _assign_validators:
        validator(db, invoice, line_ids, company_id)

    term_line_ids = [
        line.id for line in _term_lines(db, invoice, company_id=company_id)
    ]
    reconciliation.reconcile(
        db,
        company_id=company_id,
        line_ids=term_line_ids + list(line_ids),
        user_id=user_id,
        amount_limit=amount,
    )

    for hook in _after_reconcile_hooks:
        hook(db, invoice, company_id)

    db.refresh(invoice)
    return invoice


def list_applied(db: Session, invoice_id: UUID, *, company_id: UUID) -> list[dict]:
    invoice = _require_invoice(db, invoice_id, company_id=company_id)
    term_line_ids = {
        line.id for line in _term_lines(db, invoice, company_id=company_id)
    }
    if not term_line_ids:
        return []

    partials = (
        db.query(AccPartialReconcile)
        .filter(
            AccPartialReconcile.company_id == company_id,
            (
                AccPartialReconcile.debit_line_id.in_(term_line_ids)
                | AccPartialReconcile.credit_line_id.in_(term_line_ids)
            ),
        )
        .all()
    )
    rows = []
    for partial in partials:
        counterpart_id = (
            partial.credit_line_id
            if partial.debit_line_id in term_line_ids
            else partial.debit_line_id
        )
        counterpart = (
            db.query(AccountMoveLine)
            .options(joinedload(AccountMoveLine.move))
            .filter(AccountMoveLine.id == counterpart_id)
            .first()
        )
        rows.append(
            {
                "partial_id": partial.id,
                "counterpart_line_id": counterpart_id,
                "move_name": counterpart.move.name if counterpart else None,
                "ref": counterpart.move.ref if counterpart else None,
                "date": partial.max_date,
                "amount": partial.amount,
                "matching_code": partial.full_reconcile_id
                and partial.full_reconcile.name,
                "source": _source(db, counterpart.move_id, company_id=company_id)
                if counterpart
                else "other",
                "created_by": partial.created_by,
                "created_at": partial.created_at,
            }
        )
    rows.sort(key=lambda row: row["date"], reverse=True)
    return rows
