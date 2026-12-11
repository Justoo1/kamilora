"""Classified balance sheet.

Covers section classification (`_bs_section_key`), the current-year-earnings
fold into equity, and the fundamental invariant Assets = Liabilities + Equity.

The integration test posts one balanced move in an isolated far-future period so
the shared-tenant test database can't contaminate the figures.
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
from api.v1.accounting.reports import _bs_section_key, balance_sheet_report
from api.v1.company.models import Company


def _isolated_ledger(db, label):
    """Fresh company + journal so the cumulative balance sheet isn't
    contaminated by other tests sharing the session-scoped database."""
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
        ("1000", AccountType.asset, "current_assets"),
        ("1399", AccountType.asset, "current_assets"),
        ("1400", AccountType.asset, "non_current_assets"),
        ("1500", AccountType.asset, "non_current_assets"),
        ("2000", AccountType.liability, "current_liabilities"),
        ("2499", AccountType.liability, "current_liabilities"),
        ("2500", AccountType.liability, "non_current_liabilities"),
        ("3000", AccountType.equity, "equity"),
        ("3100", AccountType.equity, "equity"),
        # Non-numeric codes fall back to the current bucket for their type.
        ("XYZ", AccountType.asset, "current_assets"),
        ("ABC", AccountType.liability, "current_liabilities"),
    ],
)
def test_bs_section_classification(code, acct_type, expected):
    assert _bs_section_key(Account(code=code, type=acct_type)) == expected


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


def test_balance_sheet_classified_and_balances(db):
    """A balanced move (DR Bank 1000, Fixed Assets 500, Salaries 400 / CR AP 300,
    Common Stock 200, Sales 1400) ⇒ assets 1500 = liabilities 300 + equity 1200
    (Common Stock 200 + Current Year Earnings 1000)."""
    company, journal = _isolated_ledger(db, "Balance Sheet")
    company_id = company.id
    journal_id = journal.id

    bank = _get_or_create_account(db, company_id, "1010", "Bank", AccountType.asset)
    fixed = _get_or_create_account(
        db, company_id, "1400", "Fixed Assets", AccountType.asset
    )
    ap = _get_or_create_account(
        db, company_id, "2000", "Accounts Payable", AccountType.liability
    )
    stock = _get_or_create_account(
        db, company_id, "3000", "Common Stock", AccountType.equity
    )
    rev = _get_or_create_account(
        db, company_id, "4000", "Sales Revenue", AccountType.income
    )
    opex = _get_or_create_account(
        db, company_id, "5100", "Salaries & Wages", AccountType.expense
    )

    period = date(2099, 6, 1)
    move = AccountMove(
        company_id=company_id,
        journal_id=journal_id,
        date=period,
        state=MoveState.posted,
        move_type=MoveType.misc,
        name="TEST/BS/2099",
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

    _line(bank, debit="1000")
    _line(fixed, debit="500")
    _line(opex, debit="400")
    _line(ap, credit="300")
    _line(stock, credit="200")
    _line(rev, credit="1400")
    db.flush()

    r = balance_sheet_report(db, company_id=company_id, as_of_date=date(2099, 12, 31))

    assert r["current_assets"]["total"] == Decimal("1000")
    assert r["non_current_assets"]["total"] == Decimal("500")
    assert r["total_assets"] == Decimal("1500")
    assert r["current_liabilities"]["total"] == Decimal("300")
    assert r["total_liabilities"] == Decimal("300")
    assert r["equity"]["total"] == Decimal("200")
    assert r["current_year_earnings"] == Decimal("1000")
    assert r["total_equity"] == Decimal("1200")
    assert r["total_liabilities_and_equity"] == Decimal("1500")
    # The defining invariant.
    assert r["total_assets"] == r["total_liabilities_and_equity"]
