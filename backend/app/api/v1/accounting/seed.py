"""Default chart of accounts and journals — seeded once per company at startup.

Mirrors the standard Odoo 18 generic chart of accounts structure so the
system is immediately usable after a new company is created.

Seeding is idempotent and reconciles by account *code*: a company gets whatever
default accounts it is missing and nothing else. Existing rows are never
touched, so a tenant's own renames and archives survive. Safe to call on every
application startup — which is also how a tenant created before a module landed
picks up the accounts that module needs (NAP-139's stock accounts, say).
"""

import logging

from sqlalchemy.orm import Session

from api.v1.accounting.models import (
    Account,
    AccountType,
    CashFlowSection,
    Journal,
    JournalType,
)
from api.v1.company.models import Company

logger = logging.getLogger(__name__)

# ── Default accounts ──────────────────────────────────────────────────────────
# (code, name, type, is_reconcilable, cash_flow_section)
# cash_flow_section=None for cash/bank accounts — they ARE the cash being measured.

_CFS = CashFlowSection  # short alias

_DEFAULT_ACCOUNTS: list[tuple[str, str, AccountType, bool, CashFlowSection | None]] = [
    # ── Assets ────────────────────────────────────────────────────────────────
    ("1000", "Cash", AccountType.asset, False, None),
    ("1010", "Bank", AccountType.asset, True, None),
    ("1100", "Accounts Receivable", AccountType.asset, True, _CFS.operating),
    ("1200", "Inventory", AccountType.asset, False, _CFS.operating),
    # ── Stock valuation (NAP-139) ─────────────────────────────────────────────
    # 1210 holds what's on the shelf. The two interim accounts are clearing
    # accounts: 1220 is "goods here, no bill yet", 1230 is "goods gone, no
    # invoice yet". Both should drain back to zero — NAP-141 is what drains
    # them. There is no fourth account here on purpose: cost of goods sold
    # belongs in 5000, and a second COGS account would split the P&L in two.
    ("1210", "Stock Valuation", AccountType.asset, False, _CFS.operating),
    ("1220", "Stock Interim (Received)", AccountType.asset, False, _CFS.operating),
    ("1230", "Stock Interim (Delivered)", AccountType.asset, False, _CFS.operating),
    ("1300", "Prepaid Expenses", AccountType.asset, False, _CFS.operating),
    ("1400", "Fixed Assets", AccountType.asset, False, _CFS.investing),
    ("1500", "Accumulated Depreciation", AccountType.asset, False, _CFS.investing),
    # ── Liabilities ───────────────────────────────────────────────────────────
    ("2000", "Accounts Payable", AccountType.liability, True, _CFS.operating),
    ("2100", "Tax Payable", AccountType.liability, False, _CFS.operating),
    ("2200", "Accrued Liabilities", AccountType.liability, False, _CFS.operating),
    ("2300", "Short-term Loans Payable", AccountType.liability, False, _CFS.financing),
    ("2400", "Deferred Revenue", AccountType.liability, False, _CFS.operating),
    # ── Equity ────────────────────────────────────────────────────────────────
    ("3000", "Common Stock", AccountType.equity, False, _CFS.financing),
    ("3100", "Retained Earnings", AccountType.equity, False, _CFS.financing),
    ("3200", "Additional Paid-in Capital", AccountType.equity, False, _CFS.financing),
    # ── Income ────────────────────────────────────────────────────────────────
    ("4000", "Sales Revenue", AccountType.income, False, _CFS.operating),
    ("4100", "Service Revenue", AccountType.income, False, _CFS.operating),
    ("4200", "Other Income", AccountType.income, False, _CFS.operating),
    ("4300", "Interest Income", AccountType.income, False, _CFS.operating),
    # ── Expenses ──────────────────────────────────────────────────────────────
    ("5000", "Cost of Goods Sold", AccountType.expense, False, _CFS.operating),
    # NAP-141 — where a bill priced differently from the cost the receipt
    # capitalised lands. Without it the variance would have to rewrite stock
    # valuation, retroactively changing the value of goods that may already
    # have been sold.
    ("5050", "Purchase Price Difference", AccountType.expense, False, _CFS.operating),
    ("5100", "Salaries & Wages", AccountType.expense, False, _CFS.operating),
    ("5200", "Rent Expense", AccountType.expense, False, _CFS.operating),
    ("5300", "Utilities Expense", AccountType.expense, False, _CFS.operating),
    ("5400", "Office Supplies", AccountType.expense, False, _CFS.operating),
    ("5500", "Marketing & Advertising", AccountType.expense, False, _CFS.operating),
    ("5600", "Depreciation Expense", AccountType.expense, False, _CFS.operating),
    ("5700", "Interest Expense", AccountType.expense, False, _CFS.financing),
    ("5800", "Income Tax Expense", AccountType.expense, False, _CFS.operating),
    ("5900", "Other Expenses", AccountType.expense, False, _CFS.unclassified),
]

# ── Default journals ──────────────────────────────────────────────────────────
# (name, code, type, debit_account_code, credit_account_code)
# debit/credit codes reference the accounts created above.

_DEFAULT_JOURNALS: list[tuple[str, str, JournalType, str, str]] = [
    # Sales journal  — AR as default debit, Sales Revenue as default credit
    ("Customer Invoices", "SAJ", JournalType.sales, "1100", "4000"),
    # Purchase journal — COGS as default debit, AP as default credit
    ("Vendor Bills", "PURCH", JournalType.purchase, "5000", "2000"),
    # Cash journal     — Cash account for both sides
    ("Cash", "CSH", JournalType.cash, "1000", "1000"),
    # Bank journal     — Bank account for both sides
    ("Bank", "BNK", JournalType.bank, "1010", "1010"),
    # Inventory Valuation journal (NAP-140) — where automatic stock valuation
    # entries land.
    # An AccountMove needs a journal, and keeping stock entries out of the sales
    # and purchase journals is what lets finance read either one without wading
    # through a warehouse's worth of movements. Typed `misc` because it is not
    # a sales/purchase/cash book; both defaults point at Stock Valuation, since
    # every stock entry has that account on one side or the other.
    ("Inventory Valuation", "STJ", JournalType.misc, "1210", "1210"),
]


# ── Seed function ─────────────────────────────────────────────────────────────


def seed_accounting_defaults(db: Session) -> None:
    """Create default chart of accounts and journals for any company that lacks them.

    Commits once per company seeded. Rolls back and logs on error without
    crashing the application startup.
    """
    try:
        companies = db.query(Company).all()
    except Exception:
        logger.warning("Could not query companies during accounting seed — skipping")
        return

    for company in companies:
        try:
            _seed_company(db, company.id, company.company_name)
        except Exception:
            db.rollback()
            logger.exception(
                "Failed to seed accounting defaults for company %s", company.id
            )


def seed_accounting_for_company(db: Session, company_id, company_name: str) -> None:
    """One company's chart of accounts and journals (idempotent)."""
    _seed_company(db, company_id, company_name)


def _seed_company(db: Session, company_id, company_name: str) -> None:
    """Bring one company's chart up to the current defaults.

    Reconciles by *code* rather than skipping wholesale when the company has
    any accounts at all. That distinction matters: the default list grows as
    modules land (NAP-139 added the stock accounts), and an all-or-nothing
    guard would hand them to new tenants only, leaving every existing tenant
    with a feature it cannot configure.

    Only ever adds. An account or journal a tenant renamed, re-typed, re-wired
    or archived is left exactly as it is — this is a backfill, not a reset.
    Nothing here re-points a live journal, which would move where a running
    business posts.
    """
    existing_codes = {
        code
        for (code,) in db.query(Account.code).filter(Account.company_id == company_id)
    }
    missing = [row for row in _DEFAULT_ACCOUNTS if row[0] not in existing_codes]

    # Journals reconcile by code for the same reason accounts do: NAP-140 added
    # the Stock journal, and a "has any journals at all" guard would have kept
    # it from every tenant that already existed.
    existing_journal_codes = {
        code
        for (code,) in db.query(Journal.code).filter(Journal.company_id == company_id)
    }
    missing_journals = [
        row for row in _DEFAULT_JOURNALS if row[1] not in existing_journal_codes
    ]

    if not missing and not missing_journals:
        return

    logger.info("Reconciling default chart of accounts for company '%s'", company_name)

    account_map: dict[str, Account] = {}
    for code, name, acct_type, reconcilable, cfs in missing:
        acct = Account(
            company_id=company_id,
            code=code,
            name=name,
            type=acct_type,
            is_reconcilable=reconcilable,
            cash_flow_section=cfs,
        )
        db.add(acct)
        db.flush()  # populate acct.id
        account_map[code] = acct

    if missing_journals:
        # A journal's accounts may have been seeded on an earlier run rather
        # than just now, so look up whatever isn't already in hand.
        needed = {j[3] for j in missing_journals} | {j[4] for j in missing_journals}
        for acct in (
            db.query(Account)
            .filter(
                Account.company_id == company_id,
                Account.code.in_(needed - set(account_map)),
            )
            .all()
        ):
            account_map.setdefault(acct.code, acct)

        for jname, jcode, jtype, debit_code, credit_code in missing_journals:
            debit, credit = account_map.get(debit_code), account_map.get(credit_code)
            if debit is None or credit is None:
                # A tenant that deleted one of the accounts a default journal
                # points at. Skip that journal rather than raising and losing
                # the whole company's seed — the rest is still worth having.
                logger.warning(
                    "Skipping journal '%s' for company '%s': account %s is missing",
                    jcode,
                    company_name,
                    debit_code if debit is None else credit_code,
                )
                continue
            journal = Journal(
                company_id=company_id,
                name=jname,
                code=jcode,
                type=jtype,
                default_debit_account_id=debit.id,
                default_credit_account_id=credit.id,
            )
            db.add(journal)

    db.commit()
    logger.info(
        "Seeded %d accounts and %d journals for company '%s'",
        len(missing),
        len(missing_journals),
        company_name,
    )
