"""Read-only accounting tools for the AI assistant.

Owned by the accounting module and auto-discovered by
``api.v1.ai_assistant.tools.discovery`` (every ``api/v1/<module>/ai_tools.py``
is imported before the first registry build). The dependency runs one way:
this file imports the assistant's ``@tool`` decorator; the assistant imports
nothing from here by name.

Each wraps an existing service/report function unchanged — tenancy is the
service's own keyword-only ``company_id`` filter, injected from ToolContext.
Two local responsibilities only: caps (``list_journal_entries`` has no limit
or date filter in the service, so the tool layer adds both) and compaction
(reports return every account with every line; a 16k-context model gets the
totals and the top rows, with an honest note about what was dropped).
"""

from datetime import date
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from api.v1.accounting import reports as accounting_reports
from api.v1.accounting import services as accounting_services
from api.v1.accounting.models import (
    InvoiceStatus,
    MoveState,
    MoveType,
    PaymentState,
)
from api.v1.ai_assistant.tool_context import ToolContext
from api.v1.ai_assistant.tools.registry import tool

# Shown to the model by list_apps; matched against the user's message by the
# keyword warm-start (see ai_assistant/tools/registry.py).
AI_APP_LABEL = "Accounting"
AI_APP_DESCRIPTION = (
    "Look up journal entries, invoices, bills, credit notes and payments, and "
    "generate financial reports (P&L, balance sheet, trial balance, ledgers)."
)
AI_APP_ALIASES = [
    "invoice",
    "invoices",
    "bill",
    "bills",
    "payment",
    "payments",
    "journal",
    "ledger",
    "balance sheet",
    "profit",
    "p&l",
    "trial balance",
    "credit note",
    "financial",
    "finance",
    "revenue",
    "expense",
]
AI_APP_PROMPTS = [
    "Give me a P&L for last month",
    "Show posted invoices from last month",
]

DEFAULT_LIMIT = 20
MAX_LIMIT = 50


# ── search_accounting ────────────────────────────────────────────────────────


class SearchAccountingParams(BaseModel):
    q: str = Field(min_length=1, description="Name, number, code or reference text.")
    limit: int = Field(default=5, ge=1, le=20)


@tool(
    name="search_accounting",
    description=(
        "Resolve a name or reference to ACCOUNTING records only: accounts, "
        "journals, invoices, bills, credit notes and partners, returned as "
        "{category, id, label, sublabel}. Call it to turn a partner/account/"
        "document name into the UUID accounting tools need. It knows nothing "
        "about facility reservations or rooms — use the facility tools for those."
    ),
    required_permission=("accounting", ["read"]),
)
def search_accounting(db: Session, params: SearchAccountingParams, *, ctx: ToolContext):
    return accounting_services.search_accounting(
        db, company_id=ctx.company_id, q=params.q, limit=params.limit
    )


def _generic_search(db: Session, *, company_id: UUID, q: str, limit: int):
    """The generic ``search_records`` surface — same resolver as
    search_accounting (see ai_assistant/tools/core.py)."""
    return accounting_services.search_accounting(
        db, company_id=company_id, q=q, limit=limit
    )


AI_APP_SEARCH = _generic_search


# ── journal entries ──────────────────────────────────────────────────────────


class QueryJournalEntriesParams(BaseModel):
    state: MoveState | None = Field(
        default=None, description="Entry state. Financial reports only count posted."
    )
    move_type: MoveType | None = None
    partner_id: UUID | None = Field(
        default=None, description="Partner UUID from search_accounting."
    )
    journal_id: UUID | None = Field(
        default=None, description="Journal UUID from search_accounting."
    )
    date_from: date | None = Field(default=None, description="Inclusive, YYYY-MM-DD.")
    date_to: date | None = Field(default=None, description="Inclusive, YYYY-MM-DD.")
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)


@tool(
    name="query_journal_entries",
    description=(
        "List journal entries (account moves), newest first. Filter by state, "
        "type, partner, journal and date range. Returns compact rows; use "
        "get_journal_entry for a specific entry's debit/credit lines."
    ),
    required_permission=("accounting", ["read"]),
)
def query_journal_entries(
    db: Session, params: QueryJournalEntriesParams, *, ctx: ToolContext
):
    moves = accounting_services.list_journal_entries(
        db,
        company_id=ctx.company_id,
        move_type=params.move_type,
        state=params.state,
        partner_id=params.partner_id,
        journal_id=params.journal_id,
        exclude_journal_id=None,
    )
    # The service has neither a date filter nor a cap — both enforced here so
    # a real dataset can't flood the model's context.
    if params.date_from:
        moves = [m for m in moves if m.date >= params.date_from]
    if params.date_to:
        moves = [m for m in moves if m.date <= params.date_to]
    total = len(moves)
    rows = [
        {
            "id": m.id,
            "name": m.name,
            "date": m.date,
            "state": m.state,
            "move_type": m.move_type,
            "ref": m.ref,
            "partner_name": getattr(m, "partner_name", None),
            "source_number": getattr(m, "source_number", None),
        }
        for m in moves[: params.limit]
    ]
    return {"total_matching": total, "returned": len(rows), "entries": rows}


class GetJournalEntryParams(BaseModel):
    move_id: UUID = Field(description="Journal entry UUID.")


@tool(
    name="get_journal_entry",
    description="One journal entry with its debit/credit lines.",
    required_permission=("accounting", ["read"]),
)
def get_journal_entry(db: Session, params: GetJournalEntryParams, *, ctx: ToolContext):
    move = accounting_services.get_journal_entry(
        db, params.move_id, company_id=ctx.company_id
    )
    return {
        "id": move.id,
        "name": move.name,
        "date": move.date,
        "state": move.state,
        "move_type": move.move_type,
        "ref": move.ref,
        "lines": [
            {
                "account_id": line.account_id,
                "label": line.name,
                "debit": line.debit,
                "credit": line.credit,
                "partner_id": line.partner_id,
                "reconciled": line.reconciled,
            }
            for line in move.lines
        ],
    }


# ── transactions ─────────────────────────────────────────────────────────────


class ListTransactionsParams(BaseModel):
    kind: Literal["invoice", "bill", "credit_note", "payment"]
    status: str | None = Field(
        default=None,
        description=(
            "invoice/bill/credit_note: draft|posted|paid|reversed. "
            "payment: draft|posted|cancelled."
        ),
    )
    partner_id: UUID | None = None
    date_from: date | None = None
    date_to: date | None = None
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)


@tool(
    name="list_transactions",
    description=(
        "List customer invoices, vendor bills, credit notes or payments, with "
        "status/partner/date filters."
    ),
    required_permission=("accounting", ["read"]),
)
def list_transactions(db: Session, params: ListTransactionsParams, *, ctx: ToolContext):
    if params.kind == "payment":
        state = PaymentState(params.status) if params.status else None
        payments = accounting_services.list_payments(
            db,
            company_id=ctx.company_id,
            partner_id=params.partner_id,
            invoice_id=None,
            state=state,
            date_from=params.date_from,
            date_to=params.date_to,
            payment_type=None,
        )
        rows = [
            {
                "id": p.id,
                "date": p.date,
                "amount": p.amount,
                "state": p.state,
                "payment_type": p.payment_type,
                "partner_id": p.partner_id,
                "ref": p.ref,
            }
            for p in payments[: params.limit]
        ]
        return {"total_matching": len(payments), "returned": len(rows), "rows": rows}

    status_filter = InvoiceStatus(params.status) if params.status else None
    lister = {
        "invoice": accounting_services.list_invoices,
        "bill": accounting_services.list_bills,
        "credit_note": accounting_services.list_credit_notes,
    }[params.kind]
    invoices = lister(
        db,
        company_id=ctx.company_id,
        status_filter=status_filter,
        partner_id=params.partner_id,
        date_from=params.date_from,
        date_to=params.date_to,
    )
    rows = [
        {
            "id": inv.id,
            "number": inv.number,
            "date": inv.date,
            "due_date": inv.due_date,
            "status": inv.status,
            "partner_id": inv.partner_id,
            "amount_total": inv.amount_total,
            "amount_residual": inv.amount_residual,
        }
        for inv in invoices[: params.limit]
    ]
    return {"total_matching": len(invoices), "returned": len(rows), "rows": rows}


# ── financial reports ────────────────────────────────────────────────────────

ReportName = Literal[
    "general_ledger",
    "trial_balance",
    "balance_sheet",
    "profit_and_loss",
    "partner_ageing",
    "cash_flow",
    "partner_ledger",
]

_PERIOD_REPORTS = {
    "general_ledger",
    "trial_balance",
    "profit_and_loss",
    "cash_flow",
    "partner_ledger",
}
_AS_OF_REPORTS = {"balance_sheet", "partner_ageing"}


class GenerateFinancialReportParams(BaseModel):
    report: ReportName
    date_from: date | None = Field(
        default=None, description="Required for period reports. YYYY-MM-DD."
    )
    date_to: date | None = Field(
        default=None, description="Required for period reports. YYYY-MM-DD."
    )
    as_of_date: date | None = Field(
        default=None, description="Required for balance_sheet and partner_ageing."
    )
    partner_id: UUID | None = Field(
        default=None, description="Optional filter for partner_ageing/partner_ledger."
    )
    report_type: Literal["receivable", "payable"] | None = Field(
        default=None, description="partner_ageing only; default receivable."
    )
    format: Literal["summary", "pdf_link"] = Field(
        default="summary",
        description=(
            "pdf_link additionally returns pdf_path — a download link to the "
            "rendered PDF. Use it when the user asks for the report as a "
            "file/PDF/printout."
        ),
    )


# The EXISTING accounting PDF endpoints — the deep link re-renders on demand
# with the user's own session, re-enforcing accounting.read at click time.
# No worker-side rendering, no stored artifacts (settled design decision).
_PDF_SLUGS: dict[str, str] = {
    "general_ledger": "general-ledger",
    "trial_balance": "trial-balance",
    "balance_sheet": "balance-sheet",
    "profit_and_loss": "profit-and-loss",
    "partner_ageing": "partner-ageing",
    "cash_flow": "cash-flow",
    "partner_ledger": "partner-ledger",
}


def _pdf_path(params: "GenerateFinancialReportParams") -> str:
    from urllib.parse import urlencode

    query: dict[str, str] = {}
    if params.report in _AS_OF_REPORTS:
        query["as_of_date"] = params.as_of_date.isoformat()  # validated upstream
    else:
        query["date_from"] = params.date_from.isoformat()
        query["date_to"] = params.date_to.isoformat()
    if params.report == "partner_ageing" and params.report_type:
        query["report_type"] = params.report_type
    if params.report in ("partner_ageing", "partner_ledger") and params.partner_id:
        query["partner_id"] = str(params.partner_id)
    return f"/accounting/reports/{_PDF_SLUGS[params.report]}/pdf?{urlencode(query)}"


def _cap(rows: list, n: int) -> tuple[list, int]:
    return rows[:n], max(0, len(rows) - n)


def _compact(report: str, data: dict[str, Any]) -> dict[str, Any]:
    """Totals and top rows only — per-line detail does not fit a small model's
    context and the user has the real report screens for drill-down. Every cap
    is declared in the payload so the model never presents a truncated list as
    complete."""
    if report in ("general_ledger", "partner_ledger"):
        key = "accounts" if report == "general_ledger" else "partners"
        rows = [
            {k: v for k, v in row.items() if k != "lines"} for row in data.get(key, [])
        ]
        rows, dropped = _cap(rows, 40)
        return {
            **data,
            key: rows,
            "rows_omitted": dropped,
            "note": "line detail omitted",
        }
    if report == "trial_balance":
        rows, dropped = _cap(data.get("accounts", []), 60)
        return {**data, "accounts": rows, "rows_omitted": dropped}
    if report == "partner_ageing":
        rows, dropped = _cap(data.get("partners", []), 40)
        return {**data, "partners": rows, "rows_omitted": dropped}
    if report in ("balance_sheet", "profit_and_loss"):
        out = dict(data)
        for section, value in data.items():
            if isinstance(value, dict) and "accounts" in value:
                accounts, dropped = _cap(value["accounts"], 15)
                out[section] = {**value, "accounts": accounts, "rows_omitted": dropped}
        return out
    if report == "cash_flow":
        sections = []
        for section in data.get("sections", []):
            lines, dropped = _cap(section.get("lines", []), 20)
            sections.append({**section, "lines": lines, "rows_omitted": dropped})
        return {**data, "sections": sections}
    return data


@tool(
    name="generate_financial_report",
    description=(
        "Generate a financial report from POSTED entries only. Period reports "
        "(general_ledger, trial_balance, profit_and_loss, cash_flow, "
        "partner_ledger) need date_from and date_to; balance_sheet and "
        "partner_ageing need as_of_date. Returns totals and top rows — tell "
        "the user the full report is available on the Accounting reports page. "
        "When the user wants the report as a PDF/file/printout, pass "
        "format='pdf_link' and tell them to use the download button."
    ),
    required_permission=("accounting", ["read"]),
)
def generate_financial_report(
    db: Session, params: GenerateFinancialReportParams, *, ctx: ToolContext
):
    if params.report in _PERIOD_REPORTS and not (params.date_from and params.date_to):
        raise ValueError(f"{params.report} needs both date_from and date_to")
    if params.report in _AS_OF_REPORTS and not params.as_of_date:
        raise ValueError(f"{params.report} needs as_of_date")

    if params.report == "general_ledger":
        data = accounting_reports.general_ledger_report(
            db,
            company_id=ctx.company_id,
            date_from=params.date_from,
            date_to=params.date_to,
        )
    elif params.report == "trial_balance":
        data = accounting_reports.trial_balance_report(
            db,
            company_id=ctx.company_id,
            date_from=params.date_from,
            date_to=params.date_to,
        )
    elif params.report == "balance_sheet":
        data = accounting_reports.balance_sheet_report(
            db, company_id=ctx.company_id, as_of_date=params.as_of_date
        )
    elif params.report == "profit_and_loss":
        data = accounting_reports.profit_and_loss_report(
            db,
            company_id=ctx.company_id,
            date_from=params.date_from,
            date_to=params.date_to,
        )
    elif params.report == "partner_ageing":
        data = accounting_reports.partner_ageing_report(
            db,
            company_id=ctx.company_id,
            as_of_date=params.as_of_date,
            report_type=params.report_type or "receivable",
            partner_id=params.partner_id,
        )
    elif params.report == "cash_flow":
        data = accounting_reports.cash_flow_statement_report(
            db,
            company_id=ctx.company_id,
            date_from=params.date_from,
            date_to=params.date_to,
        )
    else:  # partner_ledger
        data = accounting_reports.partner_ledger_report(
            db,
            company_id=ctx.company_id,
            date_from=params.date_from,
            date_to=params.date_to,
            partner_id=params.partner_id,
        )
    result = {"report": params.report, **_compact(params.report, data)}
    if params.format == "pdf_link":
        # Relative API path — the frontend fetches it with the user's own
        # session, so accounting.read is re-enforced at click time.
        result["pdf_path"] = _pdf_path(params)
    return result


# ── bank reconciliation suggestions ─────────────────────────────────────────


class SuggestBankMatchesParams(BaseModel):
    statement: str = Field(
        min_length=1,
        max_length=64,
        description="The bank statement's name (e.g. 'BNK1/2026/0004') or id.",
    )


@tool(
    name="suggest_bank_matches",
    description=(
        "For each bank statement line still unreconciled, the likely ledger "
        "entries with a score and the reasons (same amount, days apart, same "
        "partner, memo mentions the invoice). Suggestions only — tell the user "
        "to match them on the statement's reconciliation page."
    ),
    required_permission=("accounting", ["read"]),
)
def suggest_bank_matches(
    db: Session, params: SuggestBankMatchesParams, *, ctx: ToolContext
):
    from api.v1.accounting.models import BankStatement
    from api.v1.ai_assistant.inprocess import RouteCallError, call_route
    from api.v1.ai_assistant.tool_context import ToolPermissionError

    text = params.statement.strip()
    try:
        statement_id = UUID(text)
    except ValueError:
        row = (
            db.query(BankStatement.id)
            .filter(
                BankStatement.company_id == ctx.company_id,
                BankStatement.name.ilike(text),
            )
            .first()
        )
        if row is None:
            raise ValueError(f"no bank statement is named {text!r}") from None
        statement_id = row[0]
    try:
        lines = call_route(
            db, ctx, "GET", f"/accounting/bank-statements/{statement_id}/suggestions"
        )
    except RouteCallError as exc:
        if exc.status in (401, 403):
            raise ToolPermissionError(
                f"Permission denied: {exc.message}", app="bank_reconciliation"
            ) from None
        raise ValueError(exc.message) from None
    return {
        "statement_id": statement_id,
        "open_lines": lines,
        "link": f"/accounting/bank-reconciliation/{statement_id}",
        "note": (
            "Suggestions only — the user matches them on the reconciliation "
            "page. Say which lines have no likely match."
        ),
    }
