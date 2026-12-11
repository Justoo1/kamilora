"""What happened to an invoice, bill or credit note, written to its Chatter thread.

``Invoice`` is Chatter-enabled (``models.py``), so a change to one of its
``__chatter_track__`` columns — status, partner, dates, journal, reference —
is logged automatically, old → new, by the tracking listener. What that
listener cannot see is posted here explicitly (QA common bug CB-24):

- a document being created (tracking fires on updates only);
- its lines, which are rows of their own and are replaced wholesale on edit;
- payments and credit notes settling it, which change it from another record;
- a draft being deleted (the thread outlives the row, by design).

Each note is one ``note`` message authored by the acting user, added to the
same unit of work as the change it describes — the caller commits both or
neither. Amounts are written the way the page shows them (2 decimals), never
as the column's raw ``100.000000``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from api.v1.chatter.models import Message, MessageType
from core.context import current_actor_id

from .models import Invoice, InvoiceStatus, InvoiceType
from .schemas import plain_text

RES_MODEL = "invoices"

DOCUMENT_LABELS = {
    InvoiceType.out_invoice: "Invoice",
    InvoiceType.in_invoice: "Vendor bill",
    InvoiceType.out_refund: "Customer credit note",
    InvoiceType.in_refund: "Vendor credit note",
}


def document_label(invoice: Invoice) -> str:
    return DOCUMENT_LABELS.get(invoice.invoice_type, "Document")  # type: ignore[arg-type]


def money(value, currency: Any = None) -> str:
    amount = Decimal(str(value or 0)).quantize(Decimal("0.01"))
    text = f"{amount:,.2f}"
    return f"{text} {currency}" if currency else text


def number(value) -> str:
    """A quantity without the column's trailing zeros: 2.000000 → 2."""
    normalized = Decimal(str(value or 0)).normalize()
    return f"{normalized:f}"


def log(db: Session, invoice: Invoice, body: str) -> None:
    """Add one internal note to the document's thread. Never commits."""
    db.add(
        Message(
            company_id=invoice.company_id,
            res_model=RES_MODEL,
            res_id=invoice.id,
            author_id=current_actor_id.get(),
            message_type=MessageType.note,
            body=body,
            is_internal=True,
        )
    )


# ── Lines ────────────────────────────────────────────────────────────────────


def snapshot_lines(invoice: Invoice) -> list[dict]:
    """The readable state of each line, captured before an edit replaces them."""
    rows = []
    for line in invoice.lines:
        rows.append(
            {
                "description": plain_text(line.description) or "/",
                "account": line.account.name if line.account else str(line.account_id),
                "quantity": Decimal(str(line.quantity)),
                "price_unit": Decimal(str(line.price_unit)),
                "discount": Decimal(str(line.discount or 0)),
                "taxes": ", ".join(sorted(t.name for t in line.taxes)) or "—",
            }
        )
    return rows


_LINE_FIELDS = (
    ("description", "Description", str),
    ("account", "Account", str),
    ("quantity", "Quantity", number),
    ("price_unit", "Unit price", lambda v: money(v)),
    ("discount", "Discount %", number),
    ("taxes", "Taxes", str),
)


def _describe(row: dict, currency: Any) -> str:
    return (
        f"{row['description']} — {number(row['quantity'])} × "
        f"{money(row['price_unit'], currency)}"
    )


def line_changes(before: list[dict], after: list[dict], currency: Any) -> list[str]:
    """Readable add / edit / remove entries, matching lines by position."""
    changes: list[str] = []
    for index in range(max(len(before), len(after))):
        old = before[index] if index < len(before) else None
        new = after[index] if index < len(after) else None
        if old is None and new is not None:
            changes.append(f"Line {index + 1} added: {_describe(new, currency)}")
        elif new is None and old is not None:
            changes.append(f"Line {index + 1} removed: {_describe(old, currency)}")
        elif old is not None and new is not None:
            diffs = [
                f"{label}: {fmt(old[key])} → {fmt(new[key])}"
                for key, label, fmt in _LINE_FIELDS
                if old[key] != new[key]
            ]
            if diffs:
                changes.append(
                    f"Line {index + 1} ({new['description']}) changed — "
                    + "; ".join(diffs)
                )
    return changes


def log_created(
    db: Session, invoice: Invoice, *, line_count: int, source: Invoice | None = None
) -> None:
    # The date is spelled out here rather than left to the entry's own
    # timestamp, which the UI only ever shows relative ("3 days ago") and
    # which a printed or exported audit trail would otherwise lose entirely.
    body = (
        f"{document_label(invoice)} created with {line_count} line(s), total "
        f"{money(invoice.amount_total, invoice.currency)}."
        f"\nDate: {datetime.now(UTC).date().isoformat()}"
    )
    if source is not None:
        body += f"\nReverses {source.number}."
    log(db, invoice, body)


def log_lines_updated(
    db: Session,
    invoice: Invoice,
    before: list[dict],
    total_before,
) -> None:
    changes = line_changes(before, snapshot_lines(invoice), invoice.currency)
    if Decimal(str(total_before or 0)) != Decimal(str(invoice.amount_total or 0)):
        changes.append(
            f"Total: {money(total_before, invoice.currency)} → "
            f"{money(invoice.amount_total, invoice.currency)}"
        )
    if changes:
        log(db, invoice, "\n".join(changes))


def log_deleted(db: Session, invoice: Invoice) -> None:
    log(db, invoice, f"Draft {document_label(invoice).lower()} deleted.")


def log_payment(
    db: Session, invoice: Invoice, *, pay_number: str, amount, currency: str
) -> None:
    log(
        db,
        invoice,
        f"Payment {pay_number} of {money(amount, currency)} registered. "
        f"Amount due: {money(invoice.amount_residual, invoice.currency)}.",
    )


def log_payment_cancelled(
    db: Session,
    invoice: Invoice,
    *,
    pay_number: str | None,
    amount,
    currency: str,
    reason: str,
) -> None:
    log(
        db,
        invoice,
        f"Payment {pay_number or '(no number)'} of {money(amount, currency)} cancelled. "
        f"Amount due: {money(invoice.amount_residual, invoice.currency)}. Reason: {reason}",
    )


def log_payment_deleted(
    db: Session, invoice: Invoice, *, amount, currency: str
) -> None:
    """The payment's own number is gone by now -- ``cancel_payment`` already
    deleted its journal entry -- so this names it by amount instead."""
    log(db, invoice, f"Cancelled payment of {money(amount, currency)} deleted.")


def log_payment_unreconciled(
    db: Session,
    invoice: Invoice,
    *,
    pay_number: str | None,
    amount,
    currency: str,
    reason: str,
) -> None:
    log(
        db,
        invoice,
        f"Payment {pay_number or '(no number)'} of {money(amount, currency)} "
        f"unreconciled -- it stays posted and can be applied elsewhere. "
        f"Amount due: {money(invoice.amount_residual, invoice.currency)}. Reason: {reason}",
    )


def log_payment_reconciled(
    db: Session, invoice: Invoice, *, pay_number: str | None, amount, currency: str
) -> None:
    """A free payment applied here from its own page -- the reverse of
    ``log_payment_unreconciled``. Worded distinctly from ``log_payment``
    (registration time), since this one was already open money, not new."""
    log(
        db,
        invoice,
        f"Payment {pay_number or '(no number)'} of {money(amount, currency)} reconciled "
        f"against this document. Amount due: {money(invoice.amount_residual, invoice.currency)}.",
    )


def log_reversed_by(db: Session, source: Invoice, credit_note: Invoice) -> None:
    log(
        db,
        source,
        f"Credit note {credit_note.number} for "
        f"{money(credit_note.amount_total, credit_note.currency)} posted against this "
        f"{document_label(source).lower()}. Amount due: "
        f"{money(source.amount_residual, source.currency)}.",
    )


def log_reversal_created(db: Session, source: Invoice) -> None:
    log(
        db,
        source,
        f"Draft credit note created to reverse this {document_label(source).lower()}.",
    )


def log_reset_to_draft(
    db: Session, invoice: Invoice, *, reason: str, was: InvoiceStatus
) -> None:
    log(
        db,
        invoice,
        f"{document_label(invoice)} reset to draft from '{was.value}'. "
        f"Reason: {reason}",
    )


def log_cancelled(db: Session, invoice: Invoice, *, reason: str) -> None:
    log(
        db,
        invoice,
        f"{document_label(invoice)} cancelled. Reason: {reason}",
    )
