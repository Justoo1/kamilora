"""Multi-step Profit & Loss report.

Covers the section classification (`_pl_section_key`) and the subtotal
arithmetic (gross profit → operating income → income before tax → net profit).

The integration test posts a single move in an isolated far-future period so the
shared-tenant test database can't contaminate the figures.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from api.v1.accounting.models import (
    Account,
    AccountMove,
    AccountMoveLine,
    AccountType,
    Journal,
    JournalType,
    MoveState,
    MoveType,
)
from api.v1.accounting.reports import _pl_section_key, profit_and_loss_report
from api.v1.company.models import Company


def _isolated_ledger(db, label):
    """Fresh company + journal so report figures aren't contaminated by other
    tests sharing the session-scoped database."""
    company = Company(id=uuid.uuid4(), company_name=f"{label} Test Co")
    db.add(company)
    db.flush()
    journal = Journal(
        company_id=company.id, name="Misc", code="MISC", type=JournalType.sales
    )
    db.add(journal)
    db.flush()
    return company, journal


@pytest.mark.parametrize(
    "code,acct_type,expected",
    [
        ("4000", AccountType.income, "operating_revenue"),
        ("4199", AccountType.income, "operating_revenue"),
        ("4200", AccountType.income, "other_income"),
        ("4300", AccountType.income, "other_income"),
        ("4400", AccountType.income, "other_income"),
        ("5000", AccountType.expense, "cost_of_sales"),
        ("5099", AccountType.expense, "cost_of_sales"),
        ("5100", AccountType.expense, "operating_expenses"),
        ("5700", AccountType.expense, "operating_expenses"),
        ("5800", AccountType.expense, "income_tax"),
        ("5900", AccountType.expense, "other_expenses"),
        ("5910", AccountType.expense, "other_expenses"),
        # Numeric income >= 4200 is non-operating, even for custom codes.
        ("9999", AccountType.income, "other_income"),
        # Non-numeric codes fall back to the broad operating bucket per type.
        ("XYZ", AccountType.income, "operating_revenue"),
        ("ABC", AccountType.expense, "operating_expenses"),
    ],
)
def test_pl_section_classification(code, acct_type, expected):
    assert _pl_section_key(Account(code=code, type=acct_type)) == expected


def _get_or_create_account(db, company_id, code, name, atype):
    acc = (
        db.query(Account)
        .filter(Account.company_id == company_id, Account.code == code)
        .first()
    )
    if acc is None:
        acc = Account(company_id=company_id, code=code, name=name, type=atype)
        db.add(acc)
        db.flush()
    return acc


def test_profit_and_loss_multi_step_subtotals(db):
    """Revenue 1000 / Interest income 100 / COGS 300 / Salaries 200 /
    Income tax 50 ⇒ gross 700, operating 500, pre-tax 600, net 550."""
    company, journal = _isolated_ledger(db, "P&L")
    company_id = company.id
    journal_id = journal.id

    rev = _get_or_create_account(
        db, company_id, "4000", "Sales Revenue", AccountType.income
    )
    other_inc = _get_or_create_account(
        db, company_id, "4300", "Interest Income", AccountType.income
    )
    cogs = _get_or_create_account(
        db, company_id, "5000", "Cost of Goods Sold", AccountType.expense
    )
    opex = _get_or_create_account(
        db, company_id, "5100", "Salaries & Wages", AccountType.expense
    )
    tax = _get_or_create_account(
        db, company_id, "5800", "Income Tax Expense", AccountType.expense
    )

    period = date(2099, 6, 1)
    move = AccountMove(
        company_id=company_id,
        journal_id=journal_id,
        date=period,
        state=MoveState.posted,
        move_type=MoveType.misc,
        name="TEST/PL/2099",
    )
    db.add(move)
    db.flush()

    def _line(account, *, debit="0", credit="0"):
        db.add(
            AccountMoveLine(
                move_id=move.id,
                account_id=account.id,
                company_id=company_id,
                debit=Decimal(debit),
                credit=Decimal(credit),
            )
        )

    _line(rev, credit="1000")
    _line(other_inc, credit="100")
    _line(cogs, debit="300")
    _line(opex, debit="200")
    _line(tax, debit="50")
    db.flush()

    r = profit_and_loss_report(
        db,
        company_id=company_id,
        date_from=date(2099, 1, 1),
        date_to=date(2099, 12, 31),
    )

    assert r["operating_revenue"]["total"] == Decimal("1000")
    assert r["cost_of_sales"]["total"] == Decimal("300")
    assert r["gross_profit"] == Decimal("700")
    assert r["operating_expenses"]["total"] == Decimal("200")
    assert r["operating_income"] == Decimal("500")
    assert r["other_income"]["total"] == Decimal("100")
    assert r["other_expenses"]["total"] == Decimal("0")
    assert r["income_before_tax"] == Decimal("600")
    assert r["income_tax"]["total"] == Decimal("50")
    assert r["net_profit"] == Decimal("550")
