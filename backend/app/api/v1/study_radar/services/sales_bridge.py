"""Reading a study's client, agreed value and billing schedule from its order.

A study originates from a **confirmed** sale order, and three things come from
it rather than being typed in:

* **The client.** The legacy model made ``partner_id`` a computed stored field
  (``item.partner_id = item.order_id.partner_id``) precisely so that the study
  and the order could never name different customers. That is reproduced here:
  setting the order sets the client.
* **The agreed value.** ``base_study_value`` comes from the order's total.
* **The billing schedule**, when the order is flagged ``study_sale`` and
  carries its own Invoice Schedule lines — ``read_invoice_schedule_lines``
  below. ``services/invoice_schedule.py::generate_for_study`` prefers these
  over the company-wide Invoice Schedule Config when they exist.

The client and the value are **snapshotted**, not joined. Reading them live
from the sale order would restate recognised revenue every time sales tidied a
closed quotation, and would restate it for periods that had already been
reported. So the order is read when it is attached, and thereafter only when
somebody explicitly asks for a resync — an audited act with a reason, not a
refresh.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from api.v1.sales.models import SaleOrder, SaleOrderInvoiceScheduleLine, SaleOrderState

TWO_PLACES = Decimal("0.01")


def snapshot_base_value(
    db: Session, sale_order_id: UUID | None, *, company_id: UUID
) -> Decimal | None:
    """The quotation total, at this module's precision.

    ``None`` when the study has no sale order — an enquiry that never became a
    quotation is a legitimate state, and returning zero would look like an
    agreed value of nothing.

    Sale orders are ``Numeric(20, 6)``; the same half-up rule as the accounting
    boundary applies, for the same reason.
    """
    if sale_order_id is None:
        return None

    order = (
        db.query(SaleOrder)
        .filter(SaleOrder.id == sale_order_id, SaleOrder.company_id == company_id)
        .first()
    )
    if order is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "sales.order_not_found",
                "message": (
                    "This study points at a sale order that is not in this "
                    "company. Its value cannot be read."
                ),
            },
        )

    return Decimal(order.amount_total or 0).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


#: A sale order has to be confirmed before a study can be built on it. A draft
#: or a sent quotation is a proposal: its value and even its customer can still
#: change, and a study derived from one would be derived from a guess.
CONFIRMED = SaleOrderState.sale


@dataclass(frozen=True)
class OrderFacts:
    """What a study takes from the order it originates from."""

    order_id: UUID
    partner_id: UUID
    amount_total: Decimal
    currency: str


def read_confirmed_order(
    db: Session, sale_order_id: UUID, *, company_id: UUID
) -> OrderFacts:
    """The order's client and value, or a clear refusal.

    Refuses anything not confirmed. The legacy field was merely ``required``,
    with nothing checking the state -- so a study could be built on a draft
    quotation whose value then changed underneath it, and the study's recognised
    revenue changed with it and nobody knew why.
    """
    order = (
        db.query(SaleOrder)
        .filter(SaleOrder.id == sale_order_id, SaleOrder.company_id == company_id)
        .first()
    )
    if order is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "sales.order_not_found",
                "message": "That sale order is not in this company.",
            },
        )

    if order.state is not CONFIRMED:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "sales.order_not_confirmed",
                "message": (
                    f"Sale order {order.name} is {order.state.value}. A study "
                    "takes its client and its value from the order, so the "
                    "order has to be confirmed first -- otherwise both could "
                    "still change underneath it."
                ),
                "state": order.state.value,
            },
        )

    if order.partner_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "sales.order_has_no_customer",
                "message": (
                    f"Sale order {order.name} names no customer, so there is "
                    "nobody to make the study's client."
                ),
            },
        )

    return OrderFacts(
        order_id=order.id,
        partner_id=order.partner_id,
        # The order total, per the business rule. Note this is inclusive of tax
        # (`amount_untaxed` is the other figure the order carries), which is
        # worth confirming with finance if a study's value is meant to be net.
        amount_total=Decimal(order.amount_total or 0).quantize(
            TWO_PLACES, rounding=ROUND_HALF_UP
        ),
        currency=order.currency or "USD",
    )


@dataclass(frozen=True)
class OrderInvoiceScheduleLine:
    """One billing stage as the order itself recorded it."""

    stage_id: UUID
    stage_name: str
    percentage: Decimal
    sequence: int


def read_invoice_schedule_lines(
    db: Session, sale_order_id: UUID | None, *, company_id: UUID
) -> list[OrderInvoiceScheduleLine]:
    """The order's own billing stages, if it has any to prefer.

    Empty rather than an error in every case that means "nothing to prefer
    over the company-wide Invoice Schedule Config": no order attached, an
    order not flagged ``study_sale``, or one that simply has no stages yet.
    ``services/invoice_schedule.py::generate_for_study`` treats an empty list
    exactly the same as it always has -- falling back to the config templates.
    """
    if sale_order_id is None:
        return []

    order = (
        db.query(SaleOrder)
        .filter(SaleOrder.id == sale_order_id, SaleOrder.company_id == company_id)
        .first()
    )
    if order is None or not order.study_sale:
        return []

    rows = (
        db.query(SaleOrderInvoiceScheduleLine)
        .filter(SaleOrderInvoiceScheduleLine.order_id == sale_order_id)
        .order_by(SaleOrderInvoiceScheduleLine.sequence)
        .all()
    )
    return [
        OrderInvoiceScheduleLine(
            stage_id=row.stage_id,
            stage_name=row.stage_name,
            percentage=Decimal(str(row.percentage)),
            sequence=row.sequence,
        )
        for row in rows
    ]
