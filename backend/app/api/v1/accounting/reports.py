"""Accounting report queries.

All functions are pure service-layer helpers: they take a SQLAlchemy session
and keyword arguments, and return plain dicts/lists. No FastAPI concerns here.

Report functions:
  general_ledger_report     — per-account transaction listing with running balance
  trial_balance_report      — opening / period / closing debit+credit per account
  balance_sheet_report      — snapshot of assets, liabilities, equity at a date
  profit_and_loss_report    — income vs expense for a period
  partner_ageing_report     — outstanding invoices bucketed by days overdue
  cash_flow_statement_report — cash inflows/outflows via cash/bank journal accounts
  budget_vs_actual_report   — a budget's lines against posted actuals in its range
"""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.partners.models import Partner

from .models import (
    AccBudget,
    Account,
    AccountMove,
    AccountMoveLine,
    AccountType,
    CashFlowSection,
    Invoice,
    InvoiceStatus,
    InvoiceType,
    Journal,
    JournalType,
    MoveState,
)

D0 = Decimal("0")

# ── Helpers ───────────────────────────────────────────────────────────────────


def _batch_partner_names(db: Session, partner_ids: set) -> dict:
    if not partner_ids:
        return {}
    return {
        p.id: p.name
        for p in db.query(Partner.id, Partner.name)
        .filter(Partner.id.in_(partner_ids))
        .all()
    }


def _agg_move_lines(
    db: Session,
    *,
    company_id: UUID,
    account_ids: list,
    date_lt: date | None = None,
    date_gte: date | None = None,
    date_lte: date | None = None,
) -> dict:
    """Return {account_id: (debit, credit)} aggregated over posted move lines."""
    q = (
        db.query(
            AccountMoveLine.account_id,
            func.coalesce(func.sum(AccountMoveLine.debit), 0).label("debit"),
            func.coalesce(func.sum(AccountMoveLine.credit), 0).label("credit"),
        )
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .filter(
            AccountMove.company_id == company_id,
            AccountMove.state == MoveState.posted,
            AccountMoveLine.account_id.in_(account_ids),
        )
    )
    if date_lt is not None:
        q = q.filter(AccountMove.date < date_lt)
    if date_gte is not None:
        q = q.filter(AccountMove.date >= date_gte)
    if date_lte is not None:
        q = q.filter(AccountMove.date <= date_lte)
    rows = q.group_by(AccountMoveLine.account_id).all()
    return {
        row.account_id: (Decimal(str(row.debit)), Decimal(str(row.credit)))
        for row in rows
    }


# ── General Ledger ────────────────────────────────────────────────────────────


def general_ledger_report(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
    account_ids: list[UUID] | None = None,
) -> dict:
    accounts_q = db.query(Account).filter(Account.company_id == company_id)
    if account_ids:
        accounts_q = accounts_q.filter(Account.id.in_(account_ids))
    accounts = accounts_q.order_by(Account.code).all()

    if not accounts:
        return {"date_from": date_from, "date_to": date_to, "accounts": []}

    scope_ids = [a.id for a in accounts]

    opening_map = _agg_move_lines(
        db, company_id=company_id, account_ids=scope_ids, date_lt=date_from
    )

    period_lines = (
        db.query(AccountMoveLine, AccountMove)
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .filter(
            AccountMove.company_id == company_id,
            AccountMove.state == MoveState.posted,
            AccountMove.date >= date_from,
            AccountMove.date <= date_to,
            AccountMoveLine.account_id.in_(scope_ids),
        )
        .order_by(AccountMove.date, AccountMove.name, AccountMoveLine.id)
        .all()
    )

    partner_ids = {aml.partner_id for aml, _ in period_lines if aml.partner_id}
    partner_names = _batch_partner_names(db, partner_ids)

    lines_by_account: dict[UUID, list] = {}
    for aml, move in period_lines:
        lines_by_account.setdefault(aml.account_id, []).append((aml, move))

    result_accounts = []
    for account in accounts:
        o_d, o_c = opening_map.get(account.id, (D0, D0))
        opening_balance = o_d - o_c
        acct_lines = lines_by_account.get(account.id, [])

        if not acct_lines and opening_balance == D0:
            continue

        total_debit = D0
        total_credit = D0
        running = opening_balance
        lines = []

        for aml, move in acct_lines:
            debit = Decimal(str(aml.debit))
            credit = Decimal(str(aml.credit))
            running += debit - credit
            total_debit += debit
            total_credit += credit
            lines.append(
                {
                    "date": move.date,
                    "move_name": move.name,
                    "partner_name": partner_names.get(aml.partner_id)
                    if aml.partner_id
                    else None,
                    "description": aml.name,
                    "debit": debit,
                    "credit": credit,
                    "balance": running,
                }
            )

        result_accounts.append(
            {
                "account_id": account.id,
                "account_code": account.code,
                "account_name": account.name,
                "account_type": account.type.value,
                "opening_balance": opening_balance,
                "total_debit": total_debit,
                "total_credit": total_credit,
                "closing_balance": opening_balance + total_debit - total_credit,
                "lines": lines,
            }
        )

    return {"date_from": date_from, "date_to": date_to, "accounts": result_accounts}


# ── Trial Balance ─────────────────────────────────────────────────────────────


def trial_balance_report(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
) -> dict:
    accounts = (
        db.query(Account)
        .filter(Account.company_id == company_id)
        .order_by(Account.code)
        .all()
    )

    empty_totals = {
        "opening_debit": D0,
        "opening_credit": D0,
        "period_debit": D0,
        "period_credit": D0,
        "closing_debit": D0,
        "closing_credit": D0,
    }
    if not accounts:
        return {
            "date_from": date_from,
            "date_to": date_to,
            "accounts": [],
            "totals": empty_totals,
        }

    account_ids = [a.id for a in accounts]

    opening_map = _agg_move_lines(
        db, company_id=company_id, account_ids=account_ids, date_lt=date_from
    )
    period_map = _agg_move_lines(
        db,
        company_id=company_id,
        account_ids=account_ids,
        date_gte=date_from,
        date_lte=date_to,
    )

    result_accounts = []
    totals = dict(empty_totals)

    for account in accounts:
        o_d, o_c = opening_map.get(account.id, (D0, D0))
        p_d, p_c = period_map.get(account.id, (D0, D0))

        if o_d == D0 and o_c == D0 and p_d == D0 and p_c == D0:
            continue

        opening_net = o_d - o_c
        od_norm = max(opening_net, D0)
        oc_norm = max(-opening_net, D0)

        closing_net = opening_net + (p_d - p_c)
        cd_norm = max(closing_net, D0)
        cc_norm = max(-closing_net, D0)

        result_accounts.append(
            {
                "account_id": account.id,
                "account_code": account.code,
                "account_name": account.name,
                "account_type": account.type.value,
                "opening_debit": od_norm,
                "opening_credit": oc_norm,
                "period_debit": p_d,
                "period_credit": p_c,
                "closing_debit": cd_norm,
                "closing_credit": cc_norm,
            }
        )

        totals["opening_debit"] += od_norm
        totals["opening_credit"] += oc_norm
        totals["period_debit"] += p_d
        totals["period_credit"] += p_c
        totals["closing_debit"] += cd_norm
        totals["closing_credit"] += cc_norm

    return {
        "date_from": date_from,
        "date_to": date_to,
        "accounts": result_accounts,
        "totals": totals,
    }


# ── Balance Sheet ─────────────────────────────────────────────────────────────


def _bs_section_key(account: Account) -> str:
    """Classify a balance-sheet account into a classified-statement section.

    Asset      1000-1399 -> current_assets ;  1400+ -> non_current_assets
    Liability  2000-2499 -> current_liabilities ;  2500+ -> non_current_liabilities
    Equity     -> equity

    Non-standard codes fall back to the current bucket for their type.
    """
    code_num = _leading_code_int(account.code)
    if account.type == AccountType.asset:
        if code_num is not None and code_num >= 1400:
            return "non_current_assets"
        return "current_assets"
    if account.type == AccountType.liability:
        if code_num is not None and code_num >= 2500:
            return "non_current_liabilities"
        return "current_liabilities"
    return "equity"


def balance_sheet_report(
    db: Session,
    *,
    company_id: UUID,
    as_of_date: date,
) -> dict:
    """Classified balance sheet (current vs non-current) as of a date.

    Income/expense accounts are not closed to retained earnings in this system,
    so the net P&L result up to ``as_of_date`` is surfaced as a computed
    "Current Year Earnings" line in equity. Without it the statement would not
    balance (Assets = Liabilities + Equity).
    """
    pl_types = (AccountType.income, AccountType.expense)
    bs_types = (AccountType.asset, AccountType.liability, AccountType.equity)
    accounts = (
        db.query(Account)
        .filter(
            Account.company_id == company_id,
            Account.type.in_(bs_types + pl_types),
        )
        .order_by(Account.code)
        .all()
    )

    balance_map = _agg_move_lines(
        db,
        company_id=company_id,
        account_ids=[a.id for a in accounts],
        date_lte=as_of_date,
    )

    sections: dict[str, dict] = {
        key: {"total": D0, "accounts": []}
        for key in (
            "current_assets",
            "non_current_assets",
            "current_liabilities",
            "non_current_liabilities",
            "equity",
        )
    }
    current_year_earnings = D0

    for account in accounts:
        d, c = balance_map.get(account.id, (D0, D0))
        if account.type in pl_types:
            # Net income = income (credit-normal) - expense (debit-normal).
            current_year_earnings += (
                (c - d) if account.type == AccountType.income else -(d - c)
            )
            continue
        # Assets are debit-normal; liabilities and equity are credit-normal.
        balance = (d - c) if account.type == AccountType.asset else (c - d)
        if balance == D0:
            continue
        section = sections[_bs_section_key(account)]
        section["accounts"].append(
            {
                "account_id": account.id,
                "account_code": account.code,
                "account_name": account.name,
                "balance": balance,
            }
        )
        section["total"] += balance

    total_assets = (
        sections["current_assets"]["total"] + sections["non_current_assets"]["total"]
    )
    total_liabilities = (
        sections["current_liabilities"]["total"]
        + sections["non_current_liabilities"]["total"]
    )
    total_equity = sections["equity"]["total"] + current_year_earnings
    total_le = total_liabilities + total_equity

    return {
        "as_of_date": as_of_date,
        "current_assets": sections["current_assets"],
        "non_current_assets": sections["non_current_assets"],
        "total_assets": total_assets,
        "current_liabilities": sections["current_liabilities"],
        "non_current_liabilities": sections["non_current_liabilities"],
        "total_liabilities": total_liabilities,
        "equity": sections["equity"],
        "current_year_earnings": current_year_earnings,
        "total_equity": total_equity,
        "total_liabilities_and_equity": total_le,
    }


# ── Profit and Loss ───────────────────────────────────────────────────────────


def _leading_code_int(code: str) -> int | None:
    """Leading integer of an account code (``"5000-A"`` -> ``5000``), or None."""
    m = re.match(r"\d+", code or "")
    return int(m.group()) if m else None


def _pl_section_key(account: Account) -> str:
    """Map a P&L account to a multi-step section by chart-of-accounts code range.

    Income   4000-4199 -> operating_revenue ;  4200+ -> other_income
    Expense  5000-5099 -> cost_of_sales ;  5800-5899 -> income_tax ;
             5900-5999 -> other_expenses ;  otherwise -> operating_expenses

    Non-standard codes fall back to the broad operating bucket for their type,
    so a custom account still appears in the statement (never dropped).
    """
    code_num = _leading_code_int(account.code)
    if account.type == AccountType.income:
        if code_num is not None and code_num >= 4200:
            return "other_income"
        return "operating_revenue"
    # expense
    if code_num is None:
        return "operating_expenses"
    if 5000 <= code_num < 5100:
        return "cost_of_sales"
    if 5800 <= code_num < 5900:
        return "income_tax"
    if 5900 <= code_num < 6000:
        return "other_expenses"
    return "operating_expenses"


def profit_and_loss_report(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
) -> dict:
    """Multi-step P&L: Revenue - COGS = Gross Profit; - OpEx = Operating Income;
    +/- other income/expense = Income Before Tax; - income tax = Net Profit."""
    pl_types = [AccountType.income, AccountType.expense]
    accounts = (
        db.query(Account)
        .filter(
            Account.company_id == company_id,
            Account.type.in_(pl_types),
        )
        .order_by(Account.code)
        .all()
    )

    account_ids = [a.id for a in accounts]
    balance_map = _agg_move_lines(
        db,
        company_id=company_id,
        account_ids=account_ids,
        date_gte=date_from,
        date_lte=date_to,
    )

    sections: dict[str, dict] = {
        key: {"total": D0, "accounts": []}
        for key in (
            "operating_revenue",
            "cost_of_sales",
            "operating_expenses",
            "other_income",
            "other_expenses",
            "income_tax",
        )
    }

    for account in accounts:
        d, c = balance_map.get(account.id, (D0, D0))
        # Income accounts are credit-normal; expense accounts debit-normal.
        balance = (c - d) if account.type == AccountType.income else (d - c)
        if balance == D0:
            continue
        section = sections[_pl_section_key(account)]
        section["accounts"].append(
            {
                "account_id": account.id,
                "account_code": account.code,
                "account_name": account.name,
                "balance": balance,
            }
        )
        section["total"] += balance

    gross_profit = (
        sections["operating_revenue"]["total"] - sections["cost_of_sales"]["total"]
    )
    operating_income = gross_profit - sections["operating_expenses"]["total"]
    income_before_tax = (
        operating_income
        + sections["other_income"]["total"]
        - sections["other_expenses"]["total"]
    )
    net_profit = income_before_tax - sections["income_tax"]["total"]

    return {
        "date_from": date_from,
        "date_to": date_to,
        "operating_revenue": sections["operating_revenue"],
        "cost_of_sales": sections["cost_of_sales"],
        "gross_profit": gross_profit,
        "operating_expenses": sections["operating_expenses"],
        "operating_income": operating_income,
        "other_income": sections["other_income"],
        "other_expenses": sections["other_expenses"],
        "income_before_tax": income_before_tax,
        "income_tax": sections["income_tax"],
        "net_profit": net_profit,
    }


# ── Partner Ageing ────────────────────────────────────────────────────────────


def partner_ageing_report(
    db: Session,
    *,
    company_id: UUID,
    as_of_date: date,
    report_type: str = "receivable",
    partner_id: UUID | None = None,
    date_from: date | None = None,
) -> dict:
    invoice_type = (
        InvoiceType.out_invoice
        if report_type == "receivable"
        else InvoiceType.in_invoice
    )

    query = db.query(Invoice).filter(
        Invoice.company_id == company_id,
        Invoice.invoice_type == invoice_type,
        Invoice.status.in_([InvoiceStatus.posted, InvoiceStatus.paid]),
        Invoice.amount_residual > 0,
        # Snapshot as of the reference date — ignore documents dated after it.
        Invoice.date <= as_of_date,
    )
    if date_from is not None:
        query = query.filter(Invoice.date >= date_from)
    if partner_id is not None:
        query = query.filter(Invoice.partner_id == partner_id)
    invoices = query.all()

    zero_buckets: dict = {
        "current": D0,
        "bucket_1_30": D0,
        "bucket_31_60": D0,
        "bucket_61_90": D0,
        "bucket_91_plus": D0,
        "total": D0,
    }
    if not invoices:
        return {
            "as_of_date": as_of_date,
            "date_from": date_from,
            "report_type": report_type,
            "partners": [],
            "totals": dict(zero_buckets),
        }

    partner_ids = {inv.partner_id for inv in invoices}
    partner_names = _batch_partner_names(db, partner_ids)

    partner_data: dict[UUID, dict] = {}

    for inv in invoices:
        due = inv.due_date or inv.date
        days_overdue = (as_of_date - due).days
        residual = Decimal(str(inv.amount_residual))
        pid = inv.partner_id

        if pid not in partner_data:
            partner_data[pid] = {
                "partner_id": pid,
                "partner_name": partner_names.get(pid, "Unknown"),
                **dict(zero_buckets),
            }

        partner_data[pid]["total"] += residual
        if days_overdue <= 0:
            partner_data[pid]["current"] += residual
        elif days_overdue <= 30:
            partner_data[pid]["bucket_1_30"] += residual
        elif days_overdue <= 60:
            partner_data[pid]["bucket_31_60"] += residual
        elif days_overdue <= 90:
            partner_data[pid]["bucket_61_90"] += residual
        else:
            partner_data[pid]["bucket_91_plus"] += residual

    partners = sorted(partner_data.values(), key=lambda x: x["partner_name"])

    totals: dict = dict(zero_buckets)
    for p in partners:
        for k in totals:
            totals[k] += p[k]

    return {
        "as_of_date": as_of_date,
        "date_from": date_from,
        "report_type": report_type,
        "partners": partners,
        "totals": totals,
    }


# ── Cash Flow Statement ───────────────────────────────────────────────────────

_CF_SECTION_LABELS: dict[str, str] = {
    CashFlowSection.operating.value: "Operating Activities",
    CashFlowSection.investing.value: "Investing and Extraordinary Activities",
    CashFlowSection.financing.value: "Financing Activities",
    CashFlowSection.unclassified.value: "Unclassified Activities",
}
_CF_SECTION_ORDER = [
    CashFlowSection.operating.value,
    CashFlowSection.investing.value,
    CashFlowSection.financing.value,
    CashFlowSection.unclassified.value,
]


def cash_flow_statement_report(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
) -> dict:
    """Odoo 17-style cash flow statement.

    For each posted AccountMove in the period that involves a cash/bank account,
    the counterpart (non-cash) account lines classify the cash movement by their
    ``cash_flow_section``.  Formula per counterpart line:
        contribution = credit − debit
        (credit on counterpart → cash received; debit on counterpart → cash paid)
    """
    cash_bank_journals = (
        db.query(Journal)
        .filter(
            Journal.company_id == company_id,
            Journal.type.in_([JournalType.cash, JournalType.bank]),
        )
        .all()
    )

    def _empty() -> dict:
        return {
            "date_from": date_from,
            "date_to": date_to,
            "sections": [
                {"key": k, "label": _CF_SECTION_LABELS[k], "lines": [], "total": D0}
                for k in _CF_SECTION_ORDER
            ],
            "opening_cash_balance": D0,
            "closing_cash_balance": D0,
            "net_cash_change": D0,
        }

    if not cash_bank_journals:
        return _empty()

    # Build cash account ID set from journal defaults
    cash_account_ids: set = set()
    for j in cash_bank_journals:
        if j.default_debit_account_id:
            cash_account_ids.add(j.default_debit_account_id)
        if j.default_credit_account_id:
            cash_account_ids.add(j.default_credit_account_id)

    if not cash_account_ids:
        return _empty()

    cash_account_ids_list = list(cash_account_ids)

    # ── Opening cash balance ──────────────────────────────────────────────────
    opening_row = (
        db.query(
            func.coalesce(func.sum(AccountMoveLine.debit), 0).label("debit"),
            func.coalesce(func.sum(AccountMoveLine.credit), 0).label("credit"),
        )
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .filter(
            AccountMove.company_id == company_id,
            AccountMove.state == MoveState.posted,
            AccountMove.date < date_from,
            AccountMoveLine.account_id.in_(cash_account_ids_list),
        )
        .first()
    )
    opening_cash = (
        Decimal(str(opening_row.debit)) - Decimal(str(opening_row.credit))
        if opening_row
        else D0
    )

    # ── Counterpart-tracing: aggregate non-cash lines from moves touching cash ─
    # Step 1: IDs of moves in the period that touch at least one cash account.
    cash_move_id_subq = (
        db.query(AccountMoveLine.move_id)
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .filter(
            AccountMove.company_id == company_id,
            AccountMove.state == MoveState.posted,
            AccountMove.date >= date_from,
            AccountMove.date <= date_to,
            AccountMoveLine.account_id.in_(cash_account_ids_list),
        )
        .distinct()
        .subquery()
    )

    # Step 2: Aggregate non-cash lines from those moves.
    non_cash_rows = (
        db.query(
            AccountMoveLine.account_id,
            func.coalesce(func.sum(AccountMoveLine.credit), 0).label("credit"),
            func.coalesce(func.sum(AccountMoveLine.debit), 0).label("debit"),
        )
        .filter(
            AccountMoveLine.move_id.in_(cash_move_id_subq),
            AccountMoveLine.account_id.notin_(cash_account_ids_list),
        )
        .group_by(AccountMoveLine.account_id)
        .all()
    )

    if not non_cash_rows:
        result = _empty()
        result["opening_cash_balance"] = opening_cash
        result["closing_cash_balance"] = opening_cash
        return result

    # Step 3: Load Account metadata for all counterpart accounts in one query.
    counterpart_ids = [r.account_id for r in non_cash_rows]
    accounts_map: dict = {
        a.id: a for a in db.query(Account).filter(Account.id.in_(counterpart_ids)).all()
    }

    # Step 4: Accumulate contributions by section → account.
    # contribution = credit − debit  (positive = cash in, negative = cash out)
    section_accounts: dict[str, dict] = {k: {} for k in _CF_SECTION_ORDER}

    for row in non_cash_rows:
        account = accounts_map.get(row.account_id)
        if not account:
            continue
        section_key = (
            account.cash_flow_section.value
            if account.cash_flow_section
            else CashFlowSection.unclassified.value
        )
        contribution = Decimal(str(row.credit)) - Decimal(str(row.debit))
        if contribution == D0:
            continue
        acc_bucket = section_accounts[section_key]
        if row.account_id not in acc_bucket:
            acc_bucket[row.account_id] = {
                "account_id": row.account_id,
                "account_code": account.code,
                "account_name": account.name,
                "amount": D0,
            }
        acc_bucket[row.account_id]["amount"] += contribution

    # Step 5: Build ordered sections list (all 4 sections always present).
    sections = []
    net_cash_change = D0
    for key in _CF_SECTION_ORDER:
        lines = sorted(section_accounts[key].values(), key=lambda x: x["account_code"])
        total = sum((ln["amount"] for ln in lines), D0)
        net_cash_change += total
        sections.append(
            {
                "key": key,
                "label": _CF_SECTION_LABELS[key],
                "lines": lines,
                "total": total,
            }
        )

    closing_cash = opening_cash + net_cash_change

    return {
        "date_from": date_from,
        "date_to": date_to,
        "sections": sections,
        "opening_cash_balance": opening_cash,
        "closing_cash_balance": closing_cash,
        "net_cash_change": net_cash_change,
    }


# ── Partner Ledger ────────────────────────────────────────────────────────────


def partner_ledger_report(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
    partner_id: UUID | None = None,
) -> dict:
    """Per-partner transaction listing with running balance (similar to GL but grouped by partner)."""
    # Resolve journal names for the company up front
    journal_names = {
        j.id: j.name
        for j in db.query(Journal.id, Journal.name)
        .filter(Journal.company_id == company_id)
        .all()
    }

    # Build base filters for move lines
    base_filters = [
        AccountMove.company_id == company_id,
        AccountMove.state == MoveState.posted,
        AccountMoveLine.partner_id.isnot(None),
    ]
    if partner_id is not None:
        base_filters.append(AccountMoveLine.partner_id == partner_id)

    # Collect all partner ids that appear in the full history (opening + period)
    all_partner_ids_q = (
        db.query(AccountMoveLine.partner_id)
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .filter(*base_filters)
        .distinct()
    )
    all_partner_ids = {row.partner_id for row in all_partner_ids_q}

    if not all_partner_ids:
        return {"date_from": date_from, "date_to": date_to, "partners": []}

    partner_names = _batch_partner_names(db, all_partner_ids)

    # Opening balance per partner (posted lines before date_from)
    opening_rows = (
        db.query(
            AccountMoveLine.partner_id,
            func.coalesce(func.sum(AccountMoveLine.debit), 0).label("debit"),
            func.coalesce(func.sum(AccountMoveLine.credit), 0).label("credit"),
        )
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .filter(
            *base_filters,
            AccountMove.date < date_from,
        )
        .group_by(AccountMoveLine.partner_id)
        .all()
    )
    opening_map = {
        row.partner_id: Decimal(str(row.debit)) - Decimal(str(row.credit))
        for row in opening_rows
    }

    # Period lines with account info
    period_lines = (
        db.query(AccountMoveLine, AccountMove, Account)
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .join(Account, AccountMoveLine.account_id == Account.id)
        .filter(
            *base_filters,
            AccountMove.date >= date_from,
            AccountMove.date <= date_to,
        )
        .order_by(
            AccountMoveLine.partner_id,
            AccountMove.date,
            AccountMove.name,
            AccountMoveLine.id,
        )
        .all()
    )

    # Group period lines by partner
    lines_by_partner: dict[UUID, list] = {}
    for aml, move, account in period_lines:
        lines_by_partner.setdefault(aml.partner_id, []).append((aml, move, account))

    result_partners = []
    for pid in sorted(all_partner_ids, key=lambda p: partner_names.get(p, "")):
        opening = opening_map.get(pid, D0)
        partner_lines = lines_by_partner.get(pid, [])

        if not partner_lines and opening == D0:
            continue

        total_debit = D0
        total_credit = D0
        running = opening
        lines = []

        for aml, move, account in partner_lines:
            debit = Decimal(str(aml.debit))
            credit = Decimal(str(aml.credit))
            running += debit - credit
            total_debit += debit
            total_credit += credit
            lines.append(
                {
                    "date": move.date,
                    "move_name": move.name,
                    "journal_name": journal_names.get(move.journal_id, ""),
                    "account_code": account.code,
                    "account_name": account.name,
                    "description": aml.name,
                    "debit": debit,
                    "credit": credit,
                    "balance": running,
                }
            )

        result_partners.append(
            {
                "partner_id": pid,
                "partner_name": partner_names.get(pid, "Unknown"),
                "opening_balance": opening,
                "total_debit": total_debit,
                "total_credit": total_credit,
                "closing_balance": opening + total_debit - total_credit,
                "lines": lines,
            }
        )

    return {"date_from": date_from, "date_to": date_to, "partners": result_partners}


# ── Budget vs Actual ──────────────────────────────────────────────────────────

_CENT = Decimal("0.01")
_TENTH = Decimal("0.1")


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(_CENT, rounding=ROUND_HALF_UP)


def _pct_used(actual: Decimal, budget: Decimal) -> Decimal | None:
    """actual / budget x 100 to one decimal; nothing to measure against 0."""
    if budget == D0:
        return None
    return (actual / budget * 100).quantize(_TENTH, rounding=ROUND_HALF_UP)


def _favourable(account_type: AccountType, actual: Decimal, budget: Decimal) -> bool:
    """Under budget is good for spending, over budget is good for earning."""
    if account_type == AccountType.income:
        return actual >= budget
    return actual <= budget


def budget_vs_actual_report(
    db: Session,
    *,
    company_id: UUID,
    budget: AccBudget,
    as_of_date: date | None = None,
) -> dict:
    """Each budget line against what was posted to its account from the
    budget's start to ``as_of_date`` (default and at most the budget's end).

    Posted journal lines only; draft entries never count. Expense actual =
    debit - credit, income actual = credit - debit. Variance = actual -
    budget. Lines are grouped into Income and Expense, by account code, with
    subtotals summed from the rounded line figures (CB-09), and the net
    (income less expense) of both.
    """
    date_to = budget.date_to
    if as_of_date is not None and as_of_date < date_to:
        date_to = as_of_date

    lines = sorted(budget.lines, key=lambda line: (line.account.code, line.id))
    balances = _agg_move_lines(
        db,
        company_id=company_id,
        account_ids=[line.account_id for line in lines],
        date_gte=budget.date_from,
        date_lte=date_to,
    )

    sections: dict[AccountType, list[dict]] = {
        AccountType.income: [],
        AccountType.expense: [],
    }
    for line in lines:
        account = line.account
        if account.type not in sections:
            # Lines are only ever income or expense; anything else is skipped
            # rather than mis-signed.
            continue
        debit, credit = balances.get(line.account_id, (D0, D0))
        raw = (
            (credit - debit) if account.type == AccountType.income else (debit - credit)
        )
        actual = _money(raw)
        amount = _money(line.amount or D0)
        sections[account.type].append(
            {
                "line_id": line.id,
                "account_id": account.id,
                "account_code": account.code,
                "account_name": account.name,
                "note": line.note,
                "budget": amount,
                "actual": actual,
                "variance": actual - amount,
                "pct_used": _pct_used(actual, amount),
                "favourable": _favourable(account.type, actual, amount),
            }
        )

    def _section(account_type: AccountType) -> dict:
        rows = sections[account_type]
        budget_total = sum((r["budget"] for r in rows), D0)
        actual_total = sum((r["actual"] for r in rows), D0)
        return {
            "lines": rows,
            "budget": budget_total,
            "actual": actual_total,
            "variance": actual_total - budget_total,
            "pct_used": _pct_used(actual_total, budget_total),
            "favourable": _favourable(account_type, actual_total, budget_total),
        }

    income = _section(AccountType.income)
    expense = _section(AccountType.expense)
    net_budget = income["budget"] - expense["budget"]
    net_actual = income["actual"] - expense["actual"]
    return {
        "budget_id": budget.id,
        "budget_name": budget.name,
        "state": budget.state,
        "date_from": budget.date_from,
        "date_to": budget.date_to,
        "as_of_date": date_to,
        "income": income,
        "expense": expense,
        "net_budget": net_budget,
        "net_actual": net_actual,
        "net_variance": net_actual - net_budget,
    }
