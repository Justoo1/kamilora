"""The one door between Study Radar and accounting (spec 5.3).

Everything Study Radar knows about a customer invoice comes through this module.
That is the whole design: the legacy system's revenue bug was not a bad formula,
it was a bad *query* — a generic "any accounting document" relation, summed with
``amount_total`` regardless of what the document was. Payments inflated revenue.
Credit notes inflated revenue. Nothing in the formula could have fixed that.

So the filtering lives here, once, at the only place that reads
``accounting.Invoice``:

* **Only customer documents.** ``invoice_type IN (out_invoice, out_refund)``.
  Vendor bills and vendor credit notes are somebody else's money.
* **Only posted ones.** A draft invoice is a proposal; counting it would
  recognise revenue nobody has been billed for.
* **Payments never appear at all.** They are ``Payment`` rows with their own
  ``AccountMove``, and nothing here queries either. There is no "exclude
  payments" branch to get wrong, because payments are not in the source.

Anything downstream receives ``InvoiceFact`` objects, which can only describe a
customer invoice or a credit note. The pure engine in ``domain/revenue.py``
therefore has no document-type decision left to make.

**Rounding.** Accounting stores money as ``Numeric(18, 6)``; Study Radar uses
``Numeric(16, 2)`` per spec 3.5. The conversion happens here and only here,
half-up, so there is one rule to point finance at rather than a scattering of
quantize calls.

One function breaks the "only posted" rule on purpose: ``list_study_invoices``
is the "show me this study's invoices" view for a human, not the revenue
engine, so a draft awaiting posting is still something worth showing them.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.accounting.models import Invoice, InvoiceStatus, InvoiceType

from ..domain.revenue import InvoiceFact
from ..models import StudyInvoiceSchedule

TWO_PLACES = Decimal("0.01")

#: The only document types that may reach the revenue engine.
CUSTOMER_TYPES = (InvoiceType.out_invoice, InvoiceType.out_refund)

#: A draft invoice has not billed anybody. ``reversed`` and ``paid`` both stay
#: in: the money was billed, and whether it came back or was cancelled by a
#: credit note is expressed by the credit note's own negative sign, not by
#: dropping the original.
COUNTED_STATUSES = (
    InvoiceStatus.posted,
    InvoiceStatus.paid,
    InvoiceStatus.reversed,
)


def to_module_money(value: Decimal | None) -> Decimal:
    """Bring an accounting amount into this module's precision.

    ``Numeric(18, 6)`` to ``Numeric(16, 2)``, half-up. The single rounding rule
    at the boundary; spec 3.5 and the plan both single it out for finance
    sign-off, so it is one function with one test rather than an idiom.
    """
    if value is None:
        return Decimal("0.00")
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def study_invoice_ids(db: Session, study_id: UUID, *, company_id: UUID) -> set[UUID]:
    """The invoices this study's schedule containers point at.

    ``sr_study_invoice_schedule.invoice_id`` is the ONLY link between a study
    and an accounting document. Anything not reachable through it is not this
    study's revenue.
    """
    rows = (
        db.query(StudyInvoiceSchedule.invoice_id)
        .filter(
            StudyInvoiceSchedule.study_id == study_id,
            StudyInvoiceSchedule.company_id == company_id,
            StudyInvoiceSchedule.invoice_id.isnot(None),
        )
        .all()
    )
    return {row[0] for row in rows}


def fetch_customer_invoices(
    db: Session, study_id: UUID, *, company_id: UUID
) -> list[Invoice]:
    """Every posted customer document attributable to a study.

    Two sources, and the second is the one that makes credit notes work:

    1. The invoices the study's containers were billed on.
    2. Credit notes that reverse any of those invoices — found through
       accounting's own ``source_invoice_id``, not through a second link of our
       own. Finance raises credit notes in the accounting module, against the
       invoice; requiring them to also attach one to a Study Radar container
       would mean the study's revenue silently ignored every credit note raised
       the ordinary way.
    """
    linked = study_invoice_ids(db, study_id, company_id=company_id)
    if not linked:
        return []

    direct = (
        db.query(Invoice)
        .filter(
            Invoice.company_id == company_id,
            Invoice.id.in_(linked),
            Invoice.invoice_type.in_(CUSTOMER_TYPES),
            Invoice.status.in_(COUNTED_STATUSES),
        )
        .all()
    )

    reversals = (
        db.query(Invoice)
        .filter(
            Invoice.company_id == company_id,
            Invoice.source_invoice_id.in_(linked),
            Invoice.invoice_type == InvoiceType.out_refund,
            Invoice.status.in_(COUNTED_STATUSES),
        )
        .all()
    )

    # A credit note could be reached both ways if a container was pointed at it
    # directly. Deduplicate by id rather than by object: the two queries return
    # distinct instances from the same identity map only by luck.
    by_id = {invoice.id: invoice for invoice in (*direct, *reversals)}
    return list(by_id.values())


def list_study_invoices(
    db: Session, study_id: UUID, *, company_id: UUID
) -> list[Invoice]:
    """Every accounting document attributable to this study, whatever its
    status — draft included, unlike ``fetch_customer_invoices``'s strict
    posted-only view. This is for a human asking "what's been invoiced for
    this study", who wants to see one still awaiting posting too, not for the
    revenue engine, which must not count it yet.

    Newest first, matching every other document list in this app.
    """
    linked = study_invoice_ids(db, study_id, company_id=company_id)
    if not linked:
        return []

    direct = db.query(Invoice).filter(
        Invoice.company_id == company_id, Invoice.id.in_(linked)
    )
    reversals = db.query(Invoice).filter(
        Invoice.company_id == company_id, Invoice.source_invoice_id.in_(linked)
    )
    by_id = {invoice.id: invoice for invoice in (*direct, *reversals)}
    return sorted(by_id.values(), key=lambda invoice: invoice.date, reverse=True)


def study_for_invoice(
    db: Session, invoice_id: UUID, *, company_id: UUID
) -> UUID | None:
    """The study this invoice is attributed to, if any -- the reverse of
    ``study_invoice_ids``. Used only by ``accounting_hooks.py`` to answer
    accounting's outstanding-credits hooks (spec 3.5): accounting itself never
    queries ``StudyInvoiceSchedule`` directly, and this module never writes to
    ``accounting`` from here, it only reads.
    """
    row = (
        db.query(StudyInvoiceSchedule.study_id)
        .filter(
            StudyInvoiceSchedule.invoice_id == invoice_id,
            StudyInvoiceSchedule.company_id == company_id,
        )
        .first()
    )
    return row[0] if row else None


def study_move_ids(db: Session, study_id: UUID, *, company_id: UUID) -> set[UUID]:
    """Every accounting journal entry (move) attributable to this study --
    the move side of ``study_invoice_ids``, including credit notes that
    reverse one of its invoices (``list_study_invoices``' own reasoning for
    why those must count applies here too: a credit note raised against the
    study's invoice is the study's credit, not a stray one).
    """
    return {
        invoice.move_id
        for invoice in list_study_invoices(db, study_id, company_id=company_id)
        if invoice.move_id is not None
    }


def fetch_invoice_facts(
    db: Session, study_id: UUID, *, company_id: UUID
) -> list[InvoiceFact]:
    """The invoices as the pure revenue engine sees them.

    Constructing an ``InvoiceFact`` is what settles the sign: ``out_refund``
    carries -1. Defect 1 is fixed by the type system rather than by a branch
    somebody has to remember to write.
    """
    return [
        InvoiceFact(
            invoice_type=invoice.invoice_type.value,
            amount_total=to_module_money(invoice.amount_total),
        )
        for invoice in fetch_customer_invoices(db, study_id, company_id=company_id)
    ]
