"""Context builder for sales PDF reports."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.partners.models import Partner
from core.report_engine import fetch_logo_as_base64

from .models import SaleOrder
from .services import _user_display_name


def _company_ctx(db: Session, company_id: UUID) -> dict:
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return {
            "name": "Company",
            "address_line1": None,
            "city": None,
            "state": None,
            "postal_code": None,
            "country": None,
            "address": "",
            "phone": None,
            "email": None,
            "website": None,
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
        "address_line1": company.address_line1,
        "city": company.city,
        "state": company.state,
        "postal_code": company.postal_code,
        "country": company.country,
        "address": ", ".join(address_parts),
        "phone": company.phone,
        "email": company.email,
        "website": company.website,
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        "decimal_accuracy": company.decimal_accuracy
        if company.decimal_accuracy is not None
        else 2,
        "currency": company.default_currency or "USD",
    }


def sale_order_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    order_id: UUID,
) -> dict:
    from fastapi import HTTPException
    from fastapi import status as http_status

    company = _company_ctx(db, company_id)

    order = (
        db.query(SaleOrder)
        .filter(SaleOrder.id == order_id, SaleOrder.company_id == company_id)
        .first()
    )
    if not order:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Sale order not found"
        )

    partner = db.query(Partner).filter(Partner.id == order.partner_id).first()
    partner_dict = None
    if partner:
        partner_dict = {
            "name": partner.name,
            "email": getattr(partner, "email", None),
            "phone": getattr(partner, "phone", None),
            "address_line1": getattr(partner, "address_line1", None),
            "city": getattr(partner, "city", None),
            "state": getattr(partner, "state", None),
            "postal_code": getattr(partner, "postal_code", None),
            "country": getattr(partner, "country", None),
        }

    order_dict = {
        "name": order.name,
        "state": order.state.value,
        "date_order": order.date_order,
        "validity_date": order.validity_date,
        "currency": order.currency
        if hasattr(order, "currency")
        else company["currency"],
        "amount_untaxed": order.amount_untaxed,
        "amount_tax": order.amount_tax,
        "amount_total": order.amount_total,
        "note": order.note,
        "client_reference": order.client_reference,
        "salesperson_name": _user_display_name(order.salesperson),
        "payment_terms": order.payment_terms,
        "invoice_schedule_lines": [
            {"stage_name": ln.stage_name, "percentage": ln.percentage}
            for ln in sorted(
                order.invoice_schedule_lines or [], key=lambda ln: ln.sequence
            )
        ],
        "lines": [
            {
                "description": line.description,
                "qty": line.qty,
                "price_unit": line.price_unit,
                "discount": line.discount,
                "price_subtotal": line.price_subtotal,
                "price_tax": line.price_tax,
                "price_total": line.price_total,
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
            "title": "Sale Order",
            "subtitle": order.name or "Draft",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "order": order_dict,
        "partner": partner_dict,
    }
