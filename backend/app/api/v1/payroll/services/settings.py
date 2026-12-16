"""Payroll settings: SSNIT and PAYE switches and rates, the cap on
insurable earnings, and where runs post in accounting. Also the account and
journal pickers, and "Set up payroll accounts", which adds the usual payroll
accounts and a Salaries journal to the chart and fills the settings left
empty.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.v1.accounting.models import (
    Account,
    AccountType,
    CashFlowSection,
    Journal,
    JournalType,
)
from core.db import safe_commit, safe_flush

from ..calculation import Rates
from ..models import PaySettings
from ..schemas import (
    ACCOUNT_FIELDS,
    AccountOption,
    AccountRef,
    JournalOption,
    Options,
    Ref,
    SettingsIn,
    SettingsOut,
)
from ..seed import new_settings, seed_tax_bands
from .common import as_float, field_error, money, post_note, rate_text, yes_no

RES_MODEL = PaySettings.__chatter_model__
PAYMENT_JOURNAL_TYPES = (JournalType.bank, JournalType.cash)
#: A run's entry (salaries owed) is a general entry; a bank or cash journal
#: is for paying it, and a sales or purchase journal for invoices.
PAYROLL_JOURNAL_TYPES = (JournalType.misc,)


def journal_problem(journal: Journal | None) -> str | None:
    """Why ``journal`` can't take the pay runs' entries, or None."""
    if journal is None or journal.type in PAYROLL_JOURNAL_TYPES:
        return None
    return (
        f"{journal.name} ({journal.code}) is a {journal.type.value} journal. "
        "Pay runs are posted to a general journal, such as Salaries (SAL), "
        "and paid from the bank or cash journal."
    )


def get_settings_row(db: Session, company_id: UUID) -> PaySettings:
    """The company's payroll settings, made (with the 2024 GRA bands) the
    first time anything asks, for a company the seed missed."""
    row = db.query(PaySettings).filter(PaySettings.company_id == company_id).first()
    if row is not None:
        return row
    try:
        with db.begin_nested():
            row = new_settings(db, company_id)
            seed_tax_bands(db, company_id)
        db.commit()
    except IntegrityError:
        db.rollback()
        row = db.query(PaySettings).filter(PaySettings.company_id == company_id).first()
    return row


def rates_of(row: PaySettings) -> Rates:
    return Rates(
        ssnit_enabled=row.ssnit_enabled,
        paye_enabled=row.paye_enabled,
        employee_rate=Decimal(row.ssnit_employee_rate),
        employer_rate=Decimal(row.ssnit_employer_rate),
        tier1_rate=Decimal(row.ssnit_tier1_rate),
        tier2_rate=Decimal(row.ssnit_tier2_rate),
        cap=Decimal(row.ssnit_cap) if row.ssnit_cap is not None else None,
    )


def rates_snapshot(rates: Rates) -> dict:
    """The rates a run was computed with, as stored on the run."""
    return {
        "ssnit_enabled": rates.ssnit_enabled,
        "paye_enabled": rates.paye_enabled,
        "employee_rate": str(rates.employee_rate),
        "employer_rate": str(rates.employer_rate),
        "tier1_rate": str(rates.tier1_rate),
        "tier2_rate": str(rates.tier2_rate),
        "cap": str(rates.cap) if rates.cap is not None else None,
    }


def _accounts_by_id(db: Session, company_id: UUID, ids) -> dict[UUID, Account]:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return {
        a.id: a
        for a in db.query(Account).filter(
            Account.company_id == company_id, Account.id.in_(ids)
        )
    }


def missing_setup(row: PaySettings) -> list[str]:
    """Labels of the journal and accounts not set."""
    missing = (
        []
        if row.journal_id and journal_problem(row.journal) is None
        else ["Payroll journal (a general journal)"]
    )
    missing += [label for f, label in ACCOUNT_FIELDS.items() if not getattr(row, f)]
    return missing


def settings_out(db: Session, row: PaySettings) -> SettingsOut:
    accounts = _accounts_by_id(
        db, row.company_id, (getattr(row, f) for f in ACCOUNT_FIELDS)
    )

    def acc(field: str) -> AccountRef | None:
        a = accounts.get(getattr(row, field))
        return AccountRef(id=a.id, code=a.code, name=a.name) if a else None

    journal = row.journal if row.journal_id else None
    return SettingsOut(
        id=row.id,
        ssnit_enabled=row.ssnit_enabled,
        paye_enabled=row.paye_enabled,
        ssnit_employee_rate=float(row.ssnit_employee_rate),
        ssnit_employer_rate=float(row.ssnit_employer_rate),
        ssnit_tier1_rate=float(row.ssnit_tier1_rate),
        ssnit_tier2_rate=float(row.ssnit_tier2_rate),
        ssnit_cap=as_float(row.ssnit_cap),
        journal=Ref(id=journal.id, name=f"{journal.name} ({journal.code})")
        if journal
        else None,
        salaries_expense_account=acc("salaries_expense_account_id"),
        employer_ssnit_expense_account=acc("employer_ssnit_expense_account_id"),
        paye_payable_account=acc("paye_payable_account_id"),
        tier1_payable_account=acc("tier1_payable_account_id"),
        tier2_payable_account=acc("tier2_payable_account_id"),
        deductions_payable_account=acc("deductions_payable_account_id"),
        net_payable_account=acc("net_payable_account_id"),
        missing=missing_setup(row),
    )


def get_settings(db: Session, *, company_id: UUID) -> SettingsOut:
    return settings_out(db, get_settings_row(db, company_id))


_RATE_FIELDS = {
    "ssnit_employee_rate": "SSNIT employee rate",
    "ssnit_employer_rate": "SSNIT employer rate",
    "ssnit_tier1_rate": "Tier 1 rate",
    "ssnit_tier2_rate": "Tier 2 rate",
}


def _account_text(account: Account | None) -> str:
    return f"{account.code} {account.name}" if account else "—"


def update_settings(
    db: Session, data: SettingsIn, *, company_id: UUID, actor_id: UUID | None
) -> SettingsOut:
    row = get_settings_row(db, company_id)
    new_accounts = _accounts_by_id(
        db, company_id, (getattr(data, f) for f in ACCOUNT_FIELDS)
    )
    for field in ACCOUNT_FIELDS:
        value = getattr(data, field)
        if value is not None and value not in new_accounts:
            raise field_error(field, f"{ACCOUNT_FIELDS[field]}: account not found.")
    journal = None
    if data.journal_id is not None:
        journal = (
            db.query(Journal)
            .filter(Journal.id == data.journal_id, Journal.company_id == company_id)
            .first()
        )
        if journal is None:
            raise field_error("journal_id", "Payroll journal not found.")
        problem = journal_problem(journal)
        if problem and journal.id != row.journal_id:
            raise field_error("journal_id", problem)

    old_accounts = _accounts_by_id(
        db, company_id, (getattr(row, f) for f in ACCOUNT_FIELDS)
    )
    changes: list[str] = []
    for field, label in (
        ("ssnit_enabled", "SSNIT"),
        ("paye_enabled", "PAYE"),
    ):
        old, new = getattr(row, field), getattr(data, field)
        if old != new:
            changes.append(f"{label}: {yes_no(old)} → {yes_no(new)}")
            setattr(row, field, new)
    for field, label in _RATE_FIELDS.items():
        old, new = Decimal(getattr(row, field)), getattr(data, field)
        if old != new:
            changes.append(f"{label}: {rate_text(old)} → {rate_text(new)}")
            setattr(row, field, new)
    old_cap = Decimal(row.ssnit_cap) if row.ssnit_cap is not None else None
    if old_cap != data.ssnit_cap:
        changes.append(
            "Monthly cap on insurable earnings: "
            f"{money(old_cap) if old_cap is not None else 'no cap'} → "
            f"{money(data.ssnit_cap) if data.ssnit_cap is not None else 'no cap'}"
        )
        row.ssnit_cap = data.ssnit_cap
    if row.journal_id != data.journal_id:
        old_journal = row.journal
        changes.append(
            "Payroll journal: "
            f"{old_journal.name if old_journal else '—'} → "
            f"{journal.name if journal else '—'}"
        )
        row.journal_id = data.journal_id
    for field, label in ACCOUNT_FIELDS.items():
        old, new = getattr(row, field), getattr(data, field)
        if old != new:
            changes.append(
                f"{label}: {_account_text(old_accounts.get(old))} → "
                f"{_account_text(new_accounts.get(new))}"
            )
            setattr(row, field, new)
    if changes:
        safe_flush(db)
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=row.id,
            company_id=company_id,
            actor_id=actor_id,
            body="Settings changed:\n" + "\n".join(changes),
        )
    else:
        safe_commit(db)
    db.expire_all()
    return get_settings(db, company_id=company_id)


# ── Pickers ───────────────────────────────────────────────────────────────────


def options(db: Session, *, company_id: UUID) -> Options:
    accounts = (
        db.query(Account)
        .filter(Account.company_id == company_id, Account.is_active.is_(True))
        .order_by(Account.code, Account.id)
        .all()
    )
    journals = (
        db.query(Journal)
        .filter(Journal.company_id == company_id)
        .order_by(func.lower(Journal.name), Journal.id)
        .all()
    )

    def j(row: Journal) -> JournalOption:
        return JournalOption(
            id=row.id, code=row.code, name=row.name, type=row.type.value
        )

    return Options(
        accounts=[
            AccountOption(id=a.id, code=a.code, name=a.name, type=a.type.value)
            for a in accounts
        ],
        journals=[j(row) for row in journals if row.type in PAYROLL_JOURNAL_TYPES],
        payment_journals=[
            j(row) for row in journals if row.type in PAYMENT_JOURNAL_TYPES
        ],
    )


# ── Set up the accounts ───────────────────────────────────────────────────────

#: settings field → (code, name, type) of the account "Set up" adds.
DEFAULT_ACCOUNTS: dict[str, tuple[str, str, AccountType]] = {
    "salaries_expense_account_id": ("5100", "Salaries & Wages", AccountType.expense),
    "employer_ssnit_expense_account_id": (
        "5110",
        "Employer SSNIT Contributions",
        AccountType.expense,
    ),
    "paye_payable_account_id": ("2110", "PAYE Payable", AccountType.liability),
    "tier1_payable_account_id": (
        "2120",
        "SSNIT Tier 1 Payable",
        AccountType.liability,
    ),
    "tier2_payable_account_id": (
        "2130",
        "SSNIT Tier 2 Payable",
        AccountType.liability,
    ),
    "deductions_payable_account_id": (
        "2140",
        "Payroll Deductions Payable",
        AccountType.liability,
    ),
    "net_payable_account_id": ("2150", "Net Salaries Payable", AccountType.liability),
}
SALARIES_JOURNAL = ("Salaries", "SAL")


def setup_accounts(
    db: Session, *, company_id: UUID, actor_id: UUID | None
) -> SettingsOut:
    """Fill every empty account and the journal: an account with the default
    code is used if the chart has one, else it is added; the Salaries journal
    (SAL) likewise. Settings already chosen are left alone."""
    row = get_settings_row(db, company_id)
    by_code = {
        a.code: a
        for a in db.query(Account).filter(
            Account.company_id == company_id,
            Account.code.in_([c for c, _, _ in DEFAULT_ACCOUNTS.values()]),
        )
    }
    added: list[str] = []
    filled: list[str] = []
    for field, (code, name, kind) in DEFAULT_ACCOUNTS.items():
        if getattr(row, field):
            continue
        account = by_code.get(code)
        if account is None:
            account = Account(
                company_id=company_id,
                code=code,
                name=name,
                type=kind,
                is_reconcilable=False,
                cash_flow_section=CashFlowSection.operating,
            )
            db.add(account)
            db.flush()
            by_code[code] = account
            added.append(f"{code} {name}")
        setattr(row, field, account.id)
        filled.append(f"{ACCOUNT_FIELDS[field]}: {code} {account.name}")
    if not row.journal_id or journal_problem(row.journal):
        name, code = SALARIES_JOURNAL
        journal = (
            db.query(Journal)
            .filter(Journal.company_id == company_id, Journal.code == code)
            .first()
        )
        if journal is None:
            journal = Journal(
                company_id=company_id,
                name=name,
                code=code,
                type=JournalType.misc,
                default_debit_account_id=row.salaries_expense_account_id,
                default_credit_account_id=row.net_payable_account_id,
            )
            db.add(journal)
            db.flush()
            added.append(f"journal {name} ({code})")
        row.journal_id = journal.id
        filled.append(f"Payroll journal: {journal.name}")
    if filled:
        safe_flush(db)
        body = "Payroll accounts set up:\n" + "\n".join(filled)
        if added:
            body += "\nAdded to the chart of accounts: " + ", ".join(added) + "."
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=row.id,
            company_id=company_id,
            actor_id=actor_id,
            body=body,
        )
    db.expire_all()
    return get_settings(db, company_id=company_id)
