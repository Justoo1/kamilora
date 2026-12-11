"""Customer advances: money held before it is earned (spec 9.3).

The legacy system had no notion of this. It inferred "deferred revenue" from
``invoiced > recognised``, which is a different fact — that a study was billed
ahead of the work, not that a sponsor's cash is sitting against it. The two
diverge constantly, and only one of them is a liability somebody owes back.

Every movement here is double-entry, posted through
``accounting.create_manual_journal_entry`` so the ledger is the ledger:

* **Receipt** — DR bank, CR customer deposits. The money arrives and the CRO
  owes it.
* **Applied to an invoice** — DR customer deposits, CR accounts receivable. The
  debt is settled with money already held; the invoice's residual falls.
* **Recognised directly** — DR customer deposits, CR revenue. Taken to income
  with no invoice raised.

``remaining_balance`` is the running figure, and the CHECK on the table is what
makes overdrawing it impossible. Everything derived from it — a study's
unapplied balance, the WIP report's column — is summed live from these rows,
never cached.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from core.db import safe_commit, safe_flush

from ..models import (
    AdvanceAppliedTo,
    AdvanceStatus,
    CustomerAdvance,
    Study,
    StudyAdvanceApplication,
)
from . import chatter_log
from ._scope import get_or_404, scoped

ENTITY = "sr_customer_advance"
APPLICATION_ENTITY = "sr_advance_application"
ZERO = Decimal("0.00")

#: A PATCH may correct the paperwork around an advance, never its money. The
#: amount, the balance and the accounts are what the postings were made
#: against; changing them would leave the row disagreeing with the ledger.
ADVANCE_WRITABLE = frozenset({"reference", "notes"})


def _query(db: Session, company_id: UUID):
    return scoped(db, CustomerAdvance, company_id).options(
        selectinload(CustomerAdvance.applications)
    )


def list_advances(
    db: Session,
    *,
    company_id: UUID,
    study_id: UUID | None = None,
    partner_id: UUID | None = None,
    status: AdvanceStatus | None = None,
    open_only: bool = False,
) -> list[CustomerAdvance]:
    query = _query(db, company_id)
    if study_id is not None:
        query = query.filter(CustomerAdvance.study_id == study_id)
    if partner_id is not None:
        query = query.filter(CustomerAdvance.partner_id == partner_id)
    if status is not None:
        query = query.filter(CustomerAdvance.status == status)
    if open_only:
        query = query.filter(CustomerAdvance.remaining_balance > 0)
    return query.order_by(CustomerAdvance.received_date.desc()).all()


def get_advance(db: Session, advance_id: UUID, *, company_id: UUID) -> CustomerAdvance:
    advance = _query(db, company_id).filter(CustomerAdvance.id == advance_id).first()
    if advance is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Advance not found"},
        )
    return advance


def unapplied_balance(db: Session, study_id: UUID, *, company_id: UUID) -> Decimal:
    """A study's advances received and not yet applied.

    Summed on every call. This is the figure the study aggregate and the WIP
    report both show, and there is deliberately no column holding it: a second
    copy of the same money is free to drift from the liability account it is
    supposed to mirror.
    """
    total = (
        db.query(func.coalesce(func.sum(CustomerAdvance.remaining_balance), 0))
        .filter(
            CustomerAdvance.study_id == study_id,
            CustomerAdvance.company_id == company_id,
            CustomerAdvance.status != AdvanceStatus.closed,
        )
        .scalar()
    )
    return Decimal(total or 0)


def unapplied_balances_for(
    db: Session, study_ids: list[UUID], *, company_id: UUID
) -> dict[UUID, Decimal]:
    """The same figure for many studies at once.

    The list and report paths need it per row; asking one study at a time would
    be a query per line.
    """
    if not study_ids:
        return {}
    rows = (
        db.query(
            CustomerAdvance.study_id,
            func.coalesce(func.sum(CustomerAdvance.remaining_balance), 0),
        )
        .filter(
            CustomerAdvance.study_id.in_(study_ids),
            CustomerAdvance.company_id == company_id,
            CustomerAdvance.status != AdvanceStatus.closed,
        )
        .group_by(CustomerAdvance.study_id)
        .all()
    )
    return {row[0]: Decimal(row[1] or 0) for row in rows}


def _derive_status(advance: CustomerAdvance) -> AdvanceStatus:
    """Where the money has got to, from the balance alone.

    ``closed`` is never derived: it is a decision somebody makes about a
    remainder that will not be applied, and inferring it would be inventing one.
    """
    if advance.status is AdvanceStatus.closed:
        return AdvanceStatus.closed
    remaining = Decimal(advance.remaining_balance or 0)
    if remaining <= ZERO:
        return AdvanceStatus.applied
    if remaining < Decimal(advance.amount or 0):
        return AdvanceStatus.partially_applied
    return AdvanceStatus.open


def _post_entry(
    db: Session,
    *,
    company_id: UUID,
    journal_id: UUID,
    partner_id: UUID,
    entry_date,
    reference: str,
    debit_account_id: UUID,
    credit_account_id: UUID,
    amount: Decimal,
    description: str,
):
    """One balanced two-line journal entry, through accounting's own service.

    Imported inside the function rather than at module scope: this is the only
    place Study Radar writes to the ledger, and a top-level import would make
    that boundary invisible to anyone reading the imports.
    """
    from api.v1.accounting.schemas import JournalEntryCreate, JournalEntryLineCreate
    from api.v1.accounting.services import create_manual_journal_entry

    return create_manual_journal_entry(
        db,
        JournalEntryCreate(
            journal_id=journal_id,
            date=entry_date,
            ref=reference,
            lines=[
                JournalEntryLineCreate(
                    account_id=debit_account_id,
                    name=description,
                    debit=amount,
                    credit=ZERO,
                    partner_id=partner_id,
                ),
                JournalEntryLineCreate(
                    account_id=credit_account_id,
                    name=description,
                    debit=ZERO,
                    credit=amount,
                    partner_id=partner_id,
                ),
            ],
        ),
        company_id=company_id,
    )


def record_advance(
    db: Session, data, *, company_id: UUID, actor_id: UUID | None
) -> CustomerAdvance:
    """Record money received against a study, and post the receipt.

    DR bank, CR customer deposits. One transaction: an advance row with no
    posting behind it would be a liability nobody owed, and a posting with no
    row would be money nothing could apply.
    """
    study = get_or_404(db, Study, data.study_id, company_id, label="Study")

    partner_id = data.partner_id or study.client_id or study.sponsor_id
    if partner_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "advance.no_partner",
                "message": (
                    "This study has neither a sponsor nor a client, so there is "
                    "nobody the advance could be from. Name the partner."
                ),
            },
        )

    advance = CustomerAdvance(
        company_id=company_id,
        study_id=study.id,
        partner_id=partner_id,
        amount=data.amount,
        currency=data.currency
        or (study.financials.currency if study.financials else "USD"),
        received_date=data.received_date,
        reference=data.reference,
        liability_account_id=data.liability_account_id,
        remaining_balance=data.amount,
        status=AdvanceStatus.open,
        notes=data.notes,
    )
    db.add(advance)
    safe_flush(db)

    label = study.study_number or study.title
    move = _post_entry(
        db,
        company_id=company_id,
        journal_id=data.journal_id,
        partner_id=partner_id,
        entry_date=data.received_date,
        reference=data.reference or f"Advance — {label}",
        debit_account_id=data.bank_account_id,
        credit_account_id=data.liability_account_id,
        amount=data.amount,
        description=f"Advance received — {label}",
    )
    advance.move_id = move.id

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_id=advance.study_id,
        actor_id=actor_id,
        what=(
            f"Customer advance {advance.amount} {advance.currency} received "
            f"{advance.received_date}"
        ),
    )
    safe_commit(db)
    db.refresh(advance)
    return advance


def apply_advance(
    db: Session, advance_id: UUID, data, *, company_id: UUID, actor_id: UUID
) -> CustomerAdvance:
    """Use part or all of an advance.

    Against an invoice, or straight to revenue — spec 9.3 keeps the two apart,
    and the database CHECK enforces it, because they post to different accounts
    and getting it wrong misstates income rather than merely mislabelling a row.
    """
    advance = get_advance(db, advance_id, company_id=company_id)

    if advance.status is AdvanceStatus.closed:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "advance.closed",
                "message": (
                    "This advance is closed. Its remainder was refunded or "
                    "written off; record a new advance rather than reopening it."
                ),
            },
        )

    amount = Decimal(data.amount)
    remaining = Decimal(advance.remaining_balance or 0)
    if amount > remaining:
        # The CHECK would also catch this, but as a 409 quoting a constraint
        # name. The caller wants to know how much is actually left.
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "advance.insufficient_balance",
                "message": (
                    f"Only {remaining} of this advance is unapplied; "
                    f"{amount} was asked for."
                ),
                "remaining_balance": str(remaining),
                "requested": str(amount),
            },
        )

    study = get_or_404(db, Study, advance.study_id, company_id, label="Study")
    label = study.study_number or study.title

    if data.applied_to is AdvanceAppliedTo.invoice:
        credit_account_id, invoice = _invoice_target(
            db, data.invoice_id, advance, company_id=company_id
        )
        description = f"Advance applied to {invoice.number} — {label}"
    else:
        invoice = None
        if data.revenue_account_id is None:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "advance.revenue_account_required",
                    "message": (
                        "Recognising an advance directly credits revenue, so the "
                        "revenue account has to be named."
                    ),
                },
            )
        credit_account_id = data.revenue_account_id
        description = f"Advance recognised as revenue — {label}"

    move = _post_entry(
        db,
        company_id=company_id,
        journal_id=data.journal_id,
        partner_id=advance.partner_id,
        entry_date=data.applied_date,
        reference=advance.reference or f"Advance — {label}",
        debit_account_id=advance.liability_account_id,
        credit_account_id=credit_account_id,
        amount=amount,
        description=description,
    )

    application = StudyAdvanceApplication(
        company_id=company_id,
        advance_id=advance.id,
        applied_to=data.applied_to,
        invoice_id=invoice.id if invoice is not None else None,
        amount=amount,
        applied_by_id=actor_id,
        applied_at=datetime.now(UTC),
        move_id=move.id,
        notes=data.notes,
    )
    db.add(application)

    old_balance = remaining
    old_status = advance.status
    advance.remaining_balance = remaining - amount
    advance.status = _derive_status(advance)
    advance.version += 1

    if invoice is not None:
        # Mirrors `accounting.register_payment`: the debt really was settled,
        # with money already held rather than money arriving now.
        invoice.amount_residual = max(
            Decimal("0"), Decimal(invoice.amount_residual) - amount
        )
        if invoice.amount_residual == 0:
            from api.v1.accounting.models import InvoiceStatus

            invoice.status = InvoiceStatus.paid

    safe_flush(db)
    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=advance.study_id,
        changes={
            "remaining_balance": (old_balance, advance.remaining_balance),
            "status": (old_status, advance.status),
        },
        actor_id=actor_id,
        what=f"Advance applied — {amount} {data.applied_to.value}",
        reason=data.notes,
    )
    safe_commit(db)
    db.refresh(advance)
    return advance


def _invoice_target(db: Session, invoice_id, advance: CustomerAdvance, *, company_id):
    """The receivable account to credit, and the invoice being settled.

    The AR account comes from the invoice's own journal rather than from the
    caller: crediting some other receivable would settle a debt that is not the
    one being paid.
    """
    from api.v1.accounting.models import Invoice, InvoiceStatus, InvoiceType, Journal

    if invoice_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "advance.invoice_required",
                "message": "Applying to an invoice means naming one.",
            },
        )

    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.company_id == company_id)
        .first()
    )
    if invoice is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Invoice not found"},
        )
    if invoice.invoice_type is not InvoiceType.out_invoice:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "advance.not_a_customer_invoice",
                "message": (
                    "An advance settles a customer invoice. Vendor bills and "
                    "credit notes are somebody else's money."
                ),
            },
        )
    if invoice.status is InvoiceStatus.draft:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "advance.invoice_not_posted",
                "message": (
                    "A draft invoice has not billed anybody yet, so there is no "
                    "debt for the advance to settle. Post it first."
                ),
            },
        )
    if invoice.partner_id != advance.partner_id:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "advance.partner_mismatch",
                "message": (
                    "This invoice is to a different partner. One sponsor's money "
                    "cannot settle another's debt."
                ),
            },
        )

    journal = db.query(Journal).filter(Journal.id == invoice.journal_id).first()
    receivable_id = journal.default_debit_account_id if journal else None
    if receivable_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "advance.no_receivable_account",
                "message": (
                    "The invoice's journal has no default receivable account, so "
                    "there is nothing to credit."
                ),
            },
        )
    return receivable_id, invoice


def close_advance(
    db: Session, advance_id: UUID, *, company_id: UUID, actor_id: UUID, reason: str
) -> CustomerAdvance:
    """Retire an advance whose remainder will never be applied.

    Does not post anything. Refunding the money or writing it off is an
    accounting decision with its own entry; this only stops the remainder
    showing as available, and records who decided that and why.
    """
    advance = get_advance(db, advance_id, company_id=company_id)
    if advance.status is AdvanceStatus.closed:
        return advance

    old = advance.status
    advance.status = AdvanceStatus.closed
    advance.version += 1

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=advance.study_id,
        changes={"status": (old, AdvanceStatus.closed)},
        actor_id=actor_id,
        what="Customer advance",
        reason=reason,
    )
    safe_commit(db)
    db.refresh(advance)
    return advance


def update_advance(
    db: Session, advance_id: UUID, data, *, company_id: UUID, actor_id: UUID | None
) -> CustomerAdvance:
    """Correct the paperwork. The money is not editable."""
    advance = get_advance(db, advance_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    expected_version = payload.pop("expected_version", None)
    reason = payload.pop("reason", None)

    if expected_version is not None and advance.version != expected_version:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "advance.version_conflict",
                "message": (
                    "This advance was changed by someone else while you were "
                    "editing. Reload and reapply your changes."
                ),
                "your_version": expected_version,
                "current_version": advance.version,
            },
        )

    rejected = set(payload) - ADVANCE_WRITABLE
    if rejected:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "advance.field_not_writable",
                "message": (
                    "These fields cannot be set directly: "
                    + ", ".join(sorted(rejected))
                    + ". The amount and accounts are what the postings were made "
                    "against; correcting them means a reversing entry."
                ),
                "fields": sorted(rejected),
            },
        )

    changes: dict[str, tuple] = {}
    for field, new in payload.items():
        old = getattr(advance, field)
        if old != new:
            changes[field] = (old, new)
            setattr(advance, field, new)

    if changes:
        advance.version += 1

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=advance.study_id,
        changes=changes,
        actor_id=actor_id,
        what="Customer advance",
        reason=reason,
    )
    safe_commit(db)
    db.refresh(advance)
    return advance
