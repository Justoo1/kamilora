"""Context builders for Payroll PDFs (``templates/reports/payroll``):
payslips (one per page) and a run's PAYE schedule and SSNIT report."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from core.report_engine import fetch_logo_as_base64

from .models import PayPayslip, PayRun, RunState
from .services.common import PAYMENT_METHOD_LABELS, money, rate_text, today
from .services.reports import (
    paye_rows,
    report_title,
    ssnit_labels,
    ssnit_rows,
)


def company_ctx(db: Session, company_id: UUID) -> dict:
    """Letterhead, scoped to the caller's company."""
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
            "currency": "GHS",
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
        "timezone": company.timezone,
        "decimal_accuracy": 2,
        "currency": company.default_currency or "GHS",
    }


def _payslip_card(slip: PayPayslip) -> dict:
    lines = slip.lines or []
    allowances = [ln for ln in lines if ln["kind"] == "allowance"]
    deductions = [ln for ln in lines if ln["kind"] == "deduction"]

    def label(ln: dict) -> str:
        if ln.get("amount_type") == "percent" and ln.get("rate") is not None:
            return f"{ln['name']} ({rate_text(Decimal(ln['rate']))} of basic)"
        return ln["name"]

    method = PAYMENT_METHOD_LABELS[slip.payment_method]
    if slip.payment_method == "bank":
        paid_to = ", ".join(
            filter(None, [slip.bank_name, slip.bank_branch, slip.bank_account_number])
        )
    elif slip.payment_method == "mobile_money":
        paid_to = slip.mobile_money_number or ""
    else:
        paid_to = ""
    return {
        "slip": slip,
        "allowances": [
            {
                "label": label(ln),
                "amount": Decimal(ln["amount"]),
                "taxable": ln.get("taxable", False),
            }
            for ln in allowances
        ],
        "before_tax": [
            {"label": label(ln), "amount": Decimal(ln["amount"])}
            for ln in deductions
            if ln.get("before_tax")
        ],
        "after_tax": [
            {"label": label(ln), "amount": Decimal(ln["amount"])}
            for ln in deductions
            if not ln.get("before_tax")
        ],
        "bands": [
            {
                "rate": rate_text(Decimal(b["rate"])),
                "amount": Decimal(b["amount"]),
                "tax": Decimal(b["tax"]),
            }
            for b in slip.paye_bands or []
        ],
        "method": method,
        "paid_to": paid_to,
    }


def _rates(run: PayRun) -> dict:
    rates = run.rates or {}

    def r(key: str, default: str) -> str:
        return rate_text(Decimal(rates.get(key) or default))

    return {
        "employee": r("employee_rate", "5.5"),
        "employer": r("employer_rate", "13"),
        "tier1": r("tier1_rate", "13.5"),
        "tier2": r("tier2_rate", "5"),
    }


def payslips_pdf_ctx(
    db: Session, *, company_id: UUID, run: PayRun, slips: list[PayPayslip]
) -> dict:
    return {
        "company": company_ctx(db, company_id),
        "report": {
            "title": f"Payslip — {run.period:%B %Y}",
            "subtitle": "",
            "print_date": today(db, company_id),
        },
        "run": run,
        "month": f"{run.period:%B %Y}",
        "cards": [_payslip_card(s) for s in slips],
        "rates": _rates(run),
        "draft": run.state == RunState.draft,
        "money": money,
    }


def paye_pdf_ctx(db: Session, *, company_id: UUID, run: PayRun) -> dict:
    rows, totals = paye_rows(run)
    return {
        "company": company_ctx(db, company_id),
        "report": {
            "title": report_title(run, "paye"),
            "subtitle": f"Pay date {run.pay_date:%d %b %Y}",
            "print_date": today(db, company_id),
        },
        "rows": rows,
        "totals": totals,
        "money": money,
    }


def ssnit_pdf_ctx(db: Session, *, company_id: UUID, run: PayRun) -> dict:
    rows, totals = ssnit_rows(run)
    return {
        "company": company_ctx(db, company_id),
        "report": {
            "title": report_title(run, "ssnit"),
            "subtitle": f"Pay date {run.pay_date:%d %b %Y}",
            "print_date": today(db, company_id),
            "landscape": True,
        },
        "rows": rows,
        "totals": totals,
        "labels": ssnit_labels(run),
        "money": money,
    }
