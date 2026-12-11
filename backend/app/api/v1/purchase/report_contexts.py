"""Context builder for purchase PDF reports."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.partners.models import Partner
from core.report_engine import fetch_logo_as_base64

from .models import PurchaseOrder
from .services import _qty_billed_map, _qty_received_map, _shown_vendor_code


def _company_ctx(db: Session, company_id: UUID) -> dict:
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return {
            "name": "Company",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
            "decimal_accuracy": 2,
            "currency": "USD",
        }
    address_parts = filter(
        None,
        [
            company.address_line1,
            company.city,
            company.state,
            company.postal_code,
            company.country,
        ],
    )
    return {
        "name": company.company_name or "Company",
        "address": ", ".join(address_parts),
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        "decimal_accuracy": company.decimal_accuracy
        if company.decimal_accuracy is not None
        else 2,
        "currency": company.default_currency or "USD",
    }


def purchase_order_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    order_id: UUID,
) -> dict:
    """Build the Jinja2 context for a purchase order PDF."""
    company = _company_ctx(db, company_id)

    order = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.id == order_id, PurchaseOrder.company_id == company_id)
        .first()
    )
    if not order:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Purchase order not found",
        )

    vendor = db.query(Partner).filter(Partner.id == order.vendor_id).first()
    vendor_dict = None
    if vendor:
        vendor_dict = {
            "name": vendor.name,
            "email": getattr(vendor, "email", None),
            "phone": getattr(vendor, "phone", None),
            "address_line1": getattr(vendor, "address_line1", None),
            "city": getattr(vendor, "city", None),
        }

    # 3-way match figures, so the printed PO shows ordered vs received vs billed.
    received = _qty_received_map(db, order.id)
    billed = _qty_billed_map(db, order.id)
    zero = 0

    order_dict = {
        "name": order.name,
        "state": order.state.value,
        "date_order": order.date_order,
        "date_planned": order.date_planned,
        "currency": order.currency or company["currency"],
        "amount_untaxed": order.amount_untaxed,
        "amount_tax": order.amount_tax,
        "amount_total": order.amount_total,
        "note": order.note,
        "lines": [
            {
                "description": line.description,
                "vendor_code": _shown_vendor_code(db, order, line),
                "qty": line.product_qty,
                "price_unit": line.price_unit,
                "price_subtotal": line.price_subtotal,
                "price_tax": line.price_tax,
                "price_total": line.price_total,
                "qty_received": received.get(line.id, zero),
                "qty_billed": billed.get(line.id, zero),
                "taxes": [
                    {"name": t.name} for t in (getattr(line, "taxes", None) or [])
                ],
            }
            for line in (order.lines or [])
        ],
    }

    return {
        "company": company,
        "report": {
            "title": "Purchase Order",
            "subtitle": order.name or "Draft",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "order": order_dict,
        "vendor": vendor_dict,
        "buyer_name": _buyer_name(order),
    }


def _buyer_name(order: PurchaseOrder) -> str | None:
    if not order.buyer:
        return None
    profile = order.buyer.profile
    return (profile.full_name if profile else None) or order.buyer.email
