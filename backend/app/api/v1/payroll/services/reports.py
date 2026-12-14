"""A pay run's statutory and payment reports, read from its payslips (the
frozen figures, so a posted run's reports never change):

- PAYE schedule: employee, TIN, basic, allowances, taxable income, PAYE —
  PDF and XLSX, for the GRA return.
- SSNIT contributions: employee, SSNIT number, basic, employee and employer
  contributions, Tier 1 and Tier 2 — PDF and XLSX.
- Bank payment list: employee, method, bank, branch, account or mobile money
  number, net pay — XLSX, for the bank or the cashier.

A draft run's reports say "draft figures" in their title.
"""

from __future__ import annotations

import io
import re
from decimal import Decimal

from ..calculation import ZERO
from ..models import PaymentMethod, PayPayslip, PayRun, RunState
from .common import PAYMENT_METHOD_LABELS, rate_text

REPORTS = {
    "paye": "PAYE schedule",
    "ssnit": "SSNIT contributions",
    "bank": "Bank payment list",
}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def report_title(run: PayRun, key: str) -> str:
    title = f"{REPORTS[key]} — {run.period:%B %Y}"
    if run.state == RunState.draft:
        title += " (draft figures)"
    return title


def report_filename(run: PayRun, key: str, ext: str) -> str:
    return f"{slug(f'{REPORTS[key]} {run.period:%B %Y}')}.{ext}"


def ordered(run: PayRun) -> list[PayPayslip]:
    return sorted(
        run.payslips,
        key=lambda s: (s.employee_name.lower(), s.employee_number or "", str(s.id)),
    )


def _d(value) -> Decimal:
    return Decimal(value) if value is not None else ZERO


def paye_rows(run: PayRun) -> tuple[list[dict], dict]:
    rows = [
        {
            "employee": s.employee_name,
            "employee_number": s.employee_number,
            "tin": s.tax_id,
            "basic": _d(s.basic_salary),
            "allowances": _d(s.total_allowances),
            "taxable_income": _d(s.taxable_income),
            "paye": _d(s.paye),
            "exempt": s.paye_exempt,
        }
        for s in ordered(run)
    ]
    totals = {
        k: sum((r[k] for r in rows), ZERO)
        for k in ("basic", "allowances", "taxable_income", "paye")
    }
    return rows, totals


def ssnit_rows(run: PayRun) -> tuple[list[dict], dict]:
    rows = [
        {
            "employee": s.employee_name,
            "employee_number": s.employee_number,
            "ssnit_number": s.ssnit_number,
            "basic": _d(s.basic_salary),
            "base": _d(s.ssnit_base),
            "employee_ssnit": _d(s.employee_ssnit),
            "employer_ssnit": _d(s.employer_ssnit),
            "total": _d(s.employee_ssnit) + _d(s.employer_ssnit),
            "tier1": _d(s.tier1),
            "tier2": _d(s.tier2),
            "exempt": s.ssnit_exempt,
        }
        for s in ordered(run)
    ]
    totals = {
        k: sum((r[k] for r in rows), ZERO)
        for k in (
            "basic",
            "base",
            "employee_ssnit",
            "employer_ssnit",
            "total",
            "tier1",
            "tier2",
        )
    }
    return rows, totals


def ssnit_labels(run: PayRun) -> dict[str, str]:
    """Column headings with the run's own rates ("Employee 5.5%")."""
    rates = run.rates or {}

    def r(key: str, default: str) -> str:
        return rate_text(Decimal(rates.get(key) or default))

    return {
        "employee": f"Employee {r('employee_rate', '5.5')}",
        "employer": f"Employer {r('employer_rate', '13')}",
        "tier1": f"Tier 1 {r('tier1_rate', '13.5')}",
        "tier2": f"Tier 2 {r('tier2_rate', '5')}",
        "cap": (
            f"Insurable earnings capped at {rates['cap']} a month."
            if rates.get("cap")
            else ""
        ),
    }


def bank_rows(run: PayRun) -> tuple[list[dict], Decimal]:
    rows = []
    for s in ordered(run):
        if s.payment_method == PaymentMethod.mobile_money:
            account = s.mobile_money_number
        elif s.payment_method == PaymentMethod.bank:
            account = s.bank_account_number
        else:
            account = None
        rows.append(
            {
                "employee": s.employee_name,
                "employee_number": s.employee_number,
                "method": PAYMENT_METHOD_LABELS[s.payment_method],
                "bank": s.bank_name,
                "branch": s.bank_branch,
                "account": account,
                "net": _d(s.net_pay),
            }
        )
    return rows, sum((r["net"] for r in rows), ZERO)


# ── Spreadsheets ──────────────────────────────────────────────────────────────


def _book(title: str, headers: list[str]):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    book = Workbook()
    ws = book.active
    ws.title = title[:31]
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append(headers)
    for cell in ws[2]:
        cell.font = Font(bold=True)
    return book, ws


def _finish(book, ws, money_columns: list[int], widths: dict[str, int]) -> bytes:
    from openpyxl.styles import Font

    for row in ws.iter_rows(min_row=3):
        for index in money_columns:
            cell = row[index]
            if cell.value is not None:
                cell.number_format = "#,##0.00"
    for cell in ws[ws.max_row]:
        if ws.max_row > 2:
            cell.font = Font(bold=True)
    for column, width in widths.items():
        ws.column_dimensions[column].width = width
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def paye_xlsx(run: PayRun) -> tuple[bytes, str]:
    rows, totals = paye_rows(run)
    book, ws = _book(
        report_title(run, "paye"),
        [
            "Employee number",
            "Employee",
            "TIN / Ghana Card",
            "Basic salary",
            "Allowances",
            "Taxable income",
            "PAYE",
        ],
    )
    for r in rows:
        ws.append(
            [
                r["employee_number"],
                r["employee"] + (" (PAYE exempt)" if r["exempt"] else ""),
                r["tin"],
                r["basic"],
                r["allowances"],
                r["taxable_income"],
                r["paye"],
            ]
        )
    ws.append(
        [
            None,
            "Total",
            None,
            totals["basic"],
            totals["allowances"],
            totals["taxable_income"],
            totals["paye"],
        ]
    )
    content = _finish(book, ws, [3, 4, 5, 6], {"A": 16, "B": 30, "C": 20})
    return content, report_filename(run, "paye", "xlsx")


def ssnit_xlsx(run: PayRun) -> tuple[bytes, str]:
    rows, totals = ssnit_rows(run)
    labels = ssnit_labels(run)
    book, ws = _book(
        report_title(run, "ssnit"),
        [
            "Employee number",
            "Employee",
            "SSNIT number",
            "Basic salary",
            "Insurable earnings",
            labels["employee"],
            labels["employer"],
            "Total",
            labels["tier1"],
            labels["tier2"],
        ],
    )
    for r in rows:
        ws.append(
            [
                r["employee_number"],
                r["employee"] + (" (SSNIT exempt)" if r["exempt"] else ""),
                r["ssnit_number"],
                r["basic"],
                r["base"],
                r["employee_ssnit"],
                r["employer_ssnit"],
                r["total"],
                r["tier1"],
                r["tier2"],
            ]
        )
    ws.append(
        [
            None,
            "Total",
            None,
            totals["basic"],
            totals["base"],
            totals["employee_ssnit"],
            totals["employer_ssnit"],
            totals["total"],
            totals["tier1"],
            totals["tier2"],
        ]
    )
    content = _finish(book, ws, [3, 4, 5, 6, 7, 8, 9], {"A": 16, "B": 30, "C": 18})
    return content, report_filename(run, "ssnit", "xlsx")


def bank_xlsx(run: PayRun) -> tuple[bytes, str]:
    rows, total = bank_rows(run)
    book, ws = _book(
        report_title(run, "bank"),
        [
            "Employee number",
            "Employee",
            "Payment method",
            "Bank",
            "Branch",
            "Account / mobile money number",
            "Net pay",
        ],
    )
    for r in rows:
        ws.append(
            [
                r["employee_number"],
                r["employee"],
                r["method"],
                r["bank"],
                r["branch"],
                r["account"],
                r["net"],
            ]
        )
    ws.append([None, "Total", None, None, None, None, total])
    content = _finish(
        book, ws, [6], {"A": 16, "B": 30, "C": 16, "D": 22, "E": 18, "F": 26}
    )
    return content, report_filename(run, "bank", "xlsx")
