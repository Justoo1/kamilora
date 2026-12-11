"""Study expense roll-ups — what a study has asked for, committed, ordered and
been billed, through the item requests that name it.

Odoo kept sixteen computed fields on `study` (total / recognized / invoiced /
variance × overall / General / Subcontractor / Animal), summed over purchase
lines in EVERY state — drafts and cancelled included — with the category read
off an expense-account tag and an invoiced side that had been dead since the
Odoo 13 upgrade (variance always equalled "recognized"). Three decisions
reshape it here:

* **Confirmed orders only count as spent** (decision 8). An RFQ the buyer is
  still shaping is shown separately as *committed*; a request not yet on any
  order as *requested*. Cancelled orders count for nothing, because the
  request they carried has gone back to approved (purchase_link).
* **Category is the product's category** (decision 7), not an account tag.
* **"Recognized" (× the study's percentage complete) is dropped** until a user
  asks for it — SPEC question 5's default. Invoiced is real again: posted or
  paid vendor bills whose lines point at the request's PO line, refunds
  subtracted.

Everything is derived at read time from this module's requests and the
purchase and accounting rows they point at; nothing is stored on the study,
so the figures cannot go stale the way Odoo's `is_updated` flag admitted
they did. The screen lives under Supply Ordering (decision 1's "on the study
page" needs a Study Radar change and waits for one).
"""

from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.accounting.models import Invoice, InvoiceLine, InvoiceStatus, InvoiceType
from api.v1.products.models import ProductCategory, ProductTemplate, ProductVariant
from api.v1.purchase.models import PurchaseOrder, PurchaseOrderLine
from api.v1.study_radar.models import Study
from core.search import ilike_any

from .models import STATE_LABELS, ItemRequest, ItemRequestState
from .purchase_link import CONFIRMED_STATES, OPEN_STATES
from .schemas import (
    StudyExpenseCategory,
    StudyExpenseDetail,
    StudyExpenseLine,
    StudyExpenseSummary,
)

ZERO = Decimal("0")
UNCATEGORISED = "Uncategorised"

# Which bucket a request's money sits in. Rejected and archived requests sit
# in none.
REQUESTED_STATES = (ItemRequestState.submitted, ItemRequestState.approved)
COMMITTED_STATES = (ItemRequestState.on_po,)
ORDERED_STATES = (ItemRequestState.ordered, ItemRequestState.delivered)
_BILL_COUNTS = (InvoiceStatus.posted, InvoiceStatus.paid)


@dataclass
class _Bucket:
    requested: Decimal = ZERO
    committed: Decimal = ZERO
    ordered: Decimal = ZERO
    invoiced: Decimal = ZERO
    from_stock: Decimal = ZERO
    request_count: int = 0

    @property
    def variance(self) -> Decimal:
        # What was ordered and not yet billed — the one figure Odoo's dead
        # invoiced side made meaningless.
        return self.ordered - self.invoiced


@dataclass
class _Row:
    req: ItemRequest
    category: str
    amount: Decimal
    order: PurchaseOrder | None
    invoiced: Decimal
    category_id: UUID | None = None
    from_stock: Decimal = ZERO
    extra: dict = field(default_factory=dict)


def _amount(req: ItemRequest, line: PurchaseOrderLine | None) -> Decimal:
    """What is bought: the purchase line's figures once there is one — the
    buyer may have corrected the price — else the request's own estimate for
    the part the shelves do not cover."""
    if line is not None:
        return Decimal(str(line.product_qty)) * Decimal(str(line.price_unit))
    from .purchase_link import to_order

    rest = to_order(req)
    return rest * Decimal(str(req.unit_price))


def _from_stock(req: ItemRequest) -> Decimal:
    """What the shelves cover, at the request's unit price (stock first)."""
    return Decimal(str(req.qty_from_stock or 0)) * Decimal(str(req.unit_price))


def _invoiced_by_line(db: Session, line_ids: list[UUID]) -> dict[UUID, Decimal]:
    """Posted or paid vendor bill subtotals per PO line, refunds subtracted."""
    if not line_ids:
        return {}
    rows = (
        db.query(
            InvoiceLine.purchase_order_line_id,
            Invoice.invoice_type,
            func.sum(InvoiceLine.subtotal),
        )
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .filter(
            InvoiceLine.purchase_order_line_id.in_(line_ids),
            Invoice.status.in_(_BILL_COUNTS),
            Invoice.invoice_type.in_([InvoiceType.in_invoice, InvoiceType.in_refund]),
        )
        .group_by(InvoiceLine.purchase_order_line_id, Invoice.invoice_type)
        .all()
    )
    out: dict[UUID, Decimal] = {}
    for line_id, invoice_type, total in rows:
        signed = Decimal(str(total or 0))
        if invoice_type == InvoiceType.in_refund:
            signed = -signed
        out[line_id] = out.get(line_id, ZERO) + signed
    return out


def _rows_for(
    db: Session, company_id: UUID, study_ids: list[UUID] | None
) -> list[_Row]:
    query = (
        db.query(ItemRequest)
        .filter(
            ItemRequest.company_id == company_id,
            ItemRequest.is_active.is_(True),
            ItemRequest.state != ItemRequestState.rejected,
            ItemRequest.study_id.isnot(None),
        )
        .order_by(ItemRequest.created_at.desc())
    )
    if study_ids is not None:
        query = query.filter(ItemRequest.study_id.in_(study_ids))
    requests = query.all()
    if not requests:
        return []

    line_ids = [r.purchase_order_line_id for r in requests if r.purchase_order_line_id]
    lines = (
        {
            line.id: line
            for line in db.query(PurchaseOrderLine)
            .filter(PurchaseOrderLine.id.in_(line_ids))
            .all()
        }
        if line_ids
        else {}
    )
    orders = (
        {
            o.id: o
            for o in db.query(PurchaseOrder)
            .filter(PurchaseOrder.id.in_({line.order_id for line in lines.values()}))
            .all()
        }
        if lines
        else {}
    )
    invoiced = _invoiced_by_line(db, list(lines))

    template_ids = {
        r.product.product_tmpl_id for r in requests if r.product is not None
    }
    categories: dict[UUID, tuple[UUID | None, str]] = {}
    if template_ids:
        for tmpl_id, cat_id, cat_name in (
            db.query(ProductTemplate.id, ProductCategory.id, ProductCategory.name)
            .outerjoin(ProductCategory, ProductCategory.id == ProductTemplate.categ_id)
            .filter(ProductTemplate.id.in_(template_ids))
            .all()
        ):
            categories[tmpl_id] = (cat_id, cat_name or UNCATEGORISED)

    rows: list[_Row] = []
    for req in requests:
        line = (
            lines.get(req.purchase_order_line_id)
            if req.purchase_order_line_id
            else None
        )
        order = orders.get(line.order_id) if line is not None else None
        cat_id, cat_name = categories.get(
            req.product.product_tmpl_id if req.product is not None else None,
            (None, UNCATEGORISED),
        )
        rows.append(
            _Row(
                req=req,
                category=cat_name,
                category_id=cat_id,
                amount=_amount(req, line),
                order=order,
                invoiced=invoiced.get(line.id, ZERO) if line is not None else ZERO,
                from_stock=_from_stock(req),
            )
        )
    return rows


def _add(bucket: _Bucket, row: _Row) -> None:
    bucket.request_count += 1
    bucket.invoiced += row.invoiced
    bucket.from_stock += row.from_stock
    if row.order is not None:
        # The bought part follows its order. A request taking part from stock
        # can read Ready to Issue while its order is long confirmed.
        if row.order.state in CONFIRMED_STATES:
            bucket.ordered += row.amount
        elif row.order.state in OPEN_STATES:
            bucket.committed += row.amount
    elif row.req.state in REQUESTED_STATES:
        bucket.requested += row.amount
    elif row.req.state in COMMITTED_STATES:
        bucket.committed += row.amount
    elif row.req.state in ORDERED_STATES:
        bucket.ordered += row.amount


def _summary(study: Study, bucket: _Bucket) -> StudyExpenseSummary:
    return StudyExpenseSummary(
        study_id=study.id,
        study_number=study.study_number,
        study_title=study.title,
        study_state=study.state.value if study.state is not None else None,
        request_count=bucket.request_count,
        requested=bucket.requested,
        committed=bucket.committed,
        ordered=bucket.ordered,
        invoiced=bucket.invoiced,
        variance=bucket.variance,
        from_stock=bucket.from_stock,
    )


def list_study_expenses(
    db: Session, *, company_id: UUID, q: str | None = None
) -> list[StudyExpenseSummary]:
    """Every study with at least one live request, biggest spend first."""
    rows = _rows_for(db, company_id, None)
    if not rows:
        return []
    buckets: dict[UUID, _Bucket] = {}
    for row in rows:
        _add(buckets.setdefault(row.req.study_id, _Bucket()), row)

    study_query = db.query(Study).filter(
        Study.company_id == company_id, Study.id.in_(list(buckets))
    )
    cond = ilike_any(q, Study.study_number, Study.title)
    if cond is not None:
        study_query = study_query.filter(cond)
    studies = study_query.all()
    summaries = [_summary(s, buckets[s.id]) for s in studies]
    summaries.sort(
        key=lambda s: (s.ordered + s.committed + s.requested, s.study_number or ""),
        reverse=True,
    )
    return summaries


def study_expense_detail(
    db: Session, *, company_id: UUID, study_id: UUID
) -> StudyExpenseDetail:
    study = (
        db.query(Study)
        .filter(Study.id == study_id, Study.company_id == company_id)
        .first()
    )
    if study is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Study not found")
    rows = _rows_for(db, company_id, [study_id])

    total = _Bucket()
    by_category: dict[str, _Bucket] = {}
    for row in rows:
        _add(total, row)
        _add(by_category.setdefault(row.category, _Bucket()), row)

    categories = [
        StudyExpenseCategory(
            category=name,
            request_count=b.request_count,
            requested=b.requested,
            committed=b.committed,
            ordered=b.ordered,
            invoiced=b.invoiced,
            variance=b.variance,
            from_stock=b.from_stock,
        )
        for name, b in sorted(
            by_category.items(),
            key=lambda kv: kv[1].ordered + kv[1].committed,
            reverse=True,
        )
    ]
    lines = [
        StudyExpenseLine(
            request_id=row.req.id,
            name=row.req.name,
            state=row.req.state,
            state_label=STATE_LABELS[row.req.state],
            product_name=_product_name(row.req.product),
            category=row.category,
            quantity=Decimal(str(row.req.quantity)),
            unit_price=Decimal(str(row.req.unit_price)),
            amount=row.amount,
            from_stock=row.from_stock,
            purchase_order_id=row.order.id if row.order is not None else None,
            purchase_order_name=row.order.name if row.order is not None else None,
            purchase_order_state=row.order.state.value
            if row.order is not None
            else None,
            invoiced=row.invoiced,
            requester_name=_requester_name(row.req),
            date_needed=row.req.date_needed,
        )
        for row in rows
    ]
    return StudyExpenseDetail(
        **_summary(study, total).model_dump(), by_category=categories, lines=lines
    )


def _product_name(variant: ProductVariant | None) -> str:
    from .services import _product_name as name

    return name(variant)


def _requester_name(req: ItemRequest) -> str | None:
    from .services import _user_name

    return _user_name(req.requester)
