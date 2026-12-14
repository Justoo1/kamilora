"""Context builders for accounting PDF reports.

Each function:
  1. Queries the Company singleton for branding (logo, colors, date_format, etc.)
  2. Calls the existing report service function
  3. Returns a dict ready to pass to core.report_engine.render_pdf()

These are synchronous — call them from async endpoints via asyncio.to_thread().
"""

from __future__ import annotations

import re
from datetime import date, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.partners.models import Partner
from core.report_engine import fetch_logo_as_base64

from .budgets import STATE_LABELS, budget_report
from .models import InvoiceType, Journal
from .reports import (
    balance_sheet_report,
    cash_flow_statement_report,
    general_ledger_report,
    partner_ageing_report,
    partner_ledger_report,
    profit_and_loss_report,
    trial_balance_report,
)
from .services import get_invoice, get_payment


def _company_ctx(db: Session, company_id: UUID) -> dict:
    """Build the shared ``company`` block injected into every report context."""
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
            "payment": {},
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
    address = ", ".join(address_parts)

    return {
        "name": company.company_name or "Company",
        "address_line1": company.address_line1,
        "city": company.city,
        "state": company.state,
        "postal_code": company.postal_code,
        "country": company.country,
        "address": address,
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
        # Invoice remittance details (Settings → Company → Payment Details);
        # only the ones the company filled in.
        "payment": {
            key: value
            for key in (
                "bank_name",
                "bank_account_name",
                "bank_account_number",
                "bank_branch_code",
                "bank_swift_code",
                "payment_instructions",
            )
            if (value := getattr(company, key, None))
        },
    }


def _report_ctx(title: str, subtitle: str | None = None) -> dict:
    return {
        "title": title,
        "subtitle": subtitle,
        "print_date": datetime.now().strftime("%Y-%m-%d"),
    }


def _fmt_range(date_from: date, date_to: date, date_format: str) -> str:
    def _fmt(d: date) -> str:
        has_month_name = "MON" in date_format
        fmt = (
            date_format.replace("YYYY", "%Y")
            .replace("MON", "%b")
            .replace("MM", "%m")
            .replace("DD", "%d")
        )
        result = d.strftime(fmt)
        return result.upper() if has_month_name else result

    return f"{_fmt(date_from)} – {_fmt(date_to)}"


# ── Report context builders ───────────────────────────────────────────────────


def general_ledger_ctx(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
    account_ids: list[UUID] | None = None,
) -> dict:
    company = _company_ctx(db, company_id)
    data = general_ledger_report(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        account_ids=account_ids,
    )
    return {
        "company": company,
        "report": _report_ctx(
            "General Ledger", _fmt_range(date_from, date_to, company["date_format"])
        ),
        "data": data,
    }


def trial_balance_ctx(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
) -> dict:
    company = _company_ctx(db, company_id)
    data = trial_balance_report(
        db, company_id=company_id, date_from=date_from, date_to=date_to
    )
    return {
        "company": company,
        "report": _report_ctx(
            "Trial Balance", _fmt_range(date_from, date_to, company["date_format"])
        ),
        "data": data,
    }


def balance_sheet_ctx(
    db: Session,
    *,
    company_id: UUID,
    as_of_date: date,
) -> dict:
    company = _company_ctx(db, company_id)
    data = balance_sheet_report(db, company_id=company_id, as_of_date=as_of_date)
    return {
        "company": company,
        "report": _report_ctx("Balance Sheet"),
        "data": data,
    }


def profit_and_loss_ctx(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
) -> dict:
    company = _company_ctx(db, company_id)
    data = profit_and_loss_report(
        db, company_id=company_id, date_from=date_from, date_to=date_to
    )
    return {
        "company": company,
        "report": _report_ctx(
            "Profit & Loss Statement",
            _fmt_range(date_from, date_to, company["date_format"]),
        ),
        "data": data,
    }


def partner_ageing_ctx(
    db: Session,
    *,
    company_id: UUID,
    as_of_date: date,
    report_type: str = "receivable",
    partner_id: UUID | None = None,
    date_from: date | None = None,
) -> dict:
    company = _company_ctx(db, company_id)
    data = partner_ageing_report(
        db,
        company_id=company_id,
        as_of_date=as_of_date,
        report_type=report_type,
        partner_id=partner_id,
        date_from=date_from,
    )
    title = (
        "Accounts Receivable Ageing"
        if report_type == "receivable"
        else "Accounts Payable Ageing"
    )
    return {
        "company": company,
        "report": _report_ctx(title),
        "data": data,
    }


def cash_flow_ctx(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
) -> dict:
    company = _company_ctx(db, company_id)
    data = cash_flow_statement_report(
        db, company_id=company_id, date_from=date_from, date_to=date_to
    )
    return {
        "company": company,
        "report": _report_ctx(
            "Cash Flow Statement",
            _fmt_range(date_from, date_to, company["date_format"]),
        ),
        "data": data,
    }


def partner_ledger_ctx(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
    partner_id: UUID | None = None,
) -> dict:
    company = _company_ctx(db, company_id)
    data = partner_ledger_report(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        partner_id=partner_id,
    )
    return {
        "company": company,
        "report": _report_ctx(
            "Partner Ledger", _fmt_range(date_from, date_to, company["date_format"])
        ),
        "data": data,
    }


def budget_vs_actual_ctx(
    db: Session,
    *,
    company_id: UUID,
    budget_id: UUID,
    as_of_date: date | None = None,
) -> dict:
    """Budget vs actual for one budget; ``file_slug`` names the PDF file."""
    company = _company_ctx(db, company_id)
    data = budget_report(db, budget_id, company_id=company_id, as_of_date=as_of_date)
    slug = re.sub(r"[^a-z0-9]+", "-", data["budget_name"].lower()).strip("-")
    return {
        "company": company,
        "report": _report_ctx(
            "Budget vs Actual",
            _fmt_range(data["date_from"], data["as_of_date"], company["date_format"]),
        ),
        "data": data,
        "state_label": STATE_LABELS[data["state"]],
        "file_slug": slug or "budget",
    }


def invoice_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    invoice_id: UUID,
) -> dict:
    company = _company_ctx(db, company_id)
    invoice = get_invoice(db, invoice_id, company_id=company_id)

    partner = db.query(Partner).filter(Partner.id == invoice.partner_id).first()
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

    # Serialize invoice for template
    invoice_dict = {
        "number": invoice.number,
        "invoice_type": invoice.invoice_type.value,
        "date": invoice.date,
        "due_date": invoice.due_date,
        "status": invoice.status.value,
        "currency": invoice.currency,
        "amount_untaxed": invoice.amount_untaxed,
        "amount_tax": invoice.amount_tax,
        "amount_total": invoice.amount_total,
        "amount_residual": invoice.amount_residual,
        "ref": invoice.ref,
        "po_number": invoice.po_number,
        "study_number": invoice.study_number,
        "note": invoice.note,
        "lines": [
            {
                "description": line.description,
                "quantity": line.quantity,
                "price_unit": line.price_unit,
                "discount": line.discount,
                "subtotal": line.subtotal,
                "price_tax": line.price_tax,
                "price_total": line.price_total,
                "taxes": [
                    {"name": t.name, "amount": t.amount} for t in (line.taxes or [])
                ],
            }
            for line in invoice.lines
        ],
    }

    doc_type_labels = {
        InvoiceType.out_invoice: "Invoice",
        InvoiceType.in_invoice: "Bill",
        InvoiceType.out_refund: "Credit Note",
        InvoiceType.in_refund: "Vendor Credit Note",
    }
    report_title = doc_type_labels.get(invoice.invoice_type, "Invoice")
    number_display = (
        invoice.number if invoice.number and invoice.number != "/" else "Draft"
    )

    return {
        "company": company,
        "report": _report_ctx(report_title, number_display),
        "invoice": invoice_dict,
        "partner": partner_dict,
    }


def payment_receipt_ctx(
    db: Session,
    *,
    company_id: UUID,
    payment_id: UUID,
) -> dict:
    company = _company_ctx(db, company_id)
    payment = get_payment(db, payment_id, company_id=company_id)

    partner = db.query(Partner).filter(Partner.id == payment.partner_id).first()
    partner_dict = None
    if partner:
        partner_dict = {
            "name": partner.name,
            "email": getattr(partner, "email", None),
        }

    journal = db.query(Journal).filter(Journal.id == payment.journal_id).first()

    invoice_number = None
    invoice_total = None
    invoice_residual_after = None
    if payment.invoice:
        invoice_number = payment.invoice.number
        invoice_total = payment.invoice.amount_total
        invoice_residual_after = payment.invoice.amount_residual

    payment_dict = {
        "id": str(payment.id),
        "date": payment.date,
        "amount": payment.amount,
        "currency": payment.currency,
        "ref": payment.ref,
        "state": payment.state.value,
        "journal_name": journal.name if journal else None,
        "invoice_number": invoice_number,
        "invoice_total": invoice_total,
        "invoice_residual_after": invoice_residual_after,
    }

    return {
        "company": company,
        "report": _report_ctx("Payment Receipt"),
        "payment": payment_dict,
        "partner": partner_dict,
    }
