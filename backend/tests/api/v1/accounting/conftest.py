"""Shared fixtures for accounting tests.

Dependency chain (all session-scoped for speed):

  acct_company
    ├── acct_admin_headers   (is_admin=True)
    ├── acct_user_headers    (regular authenticated user)
    ├── default_partner      (used as partner_id in all documents)
    ├── coa                  (chart of accounts, code→{id, ...})
    └── default_journals     (SAJ, PURCH, BNK, CSH — code→{id, ...})
"""

import uuid

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user

# ── Company ───────────────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def acct_company(db):
    """Get or create a company for accounting tests."""
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company

    existing = db.query(Company).first()
    if existing:
        # Commit only when rows were created — the session is shared.
        if seed_sequences_for_company(db, existing.id):
            db.commit()
        return existing

    company = Company(id=uuid.uuid4(), company_name="Accounting Test Co")
    db.add(company)
    db.commit()
    db.refresh(company)
    # Invoices, bills, payments and journal entries all number from these.
    seed_sequences_for_company(db, company.id)
    db.commit()
    return company


# ── Users ─────────────────────────────────────────────────────────────────────


def _make_user(client, db, company_id, *, is_admin: bool = False) -> dict:
    """Register, verify, and link a user to a company."""

    email = f"acct_{'admin' if is_admin else 'user'}_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)

    user.company_id = company_id
    user.is_admin = is_admin
    db.commit()
    return {"email": email, "password": password}


def _login(client, creds: dict) -> dict:
    return bearer_for_email(creds["email"])


@pytest.fixture(scope="session")
def acct_admin_creds(client, db, acct_company):
    return _make_user(client, db, acct_company.id, is_admin=True)


@pytest.fixture(scope="session")
def acct_admin_headers(client, acct_admin_creds):
    return _login(client, acct_admin_creds)


@pytest.fixture(scope="session")
def acct_user_creds(client, db, acct_company):
    return _make_user(client, db, acct_company.id, is_admin=False)


@pytest.fixture(scope="session")
def acct_user_headers(client, acct_user_creds):
    return _login(client, acct_user_creds)


# ── Partner ───────────────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def default_partner(db, acct_company):
    """A vendor/customer partner for use across all document tests."""
    from api.v1.partners.models import Partner

    partner = Partner(
        id=uuid.uuid4(),
        company_id=acct_company.id,
        name="Acme Accounting Partner",
        partner_type="company",
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


# ── Chart of Accounts ─────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def coa(client, db, acct_company, acct_admin_headers):
    """Get-or-create the minimum chart of accounts. Returns code→response dict."""
    from api.v1.accounting.models import Account

    needed = [
        ("1000", "Cash", "asset", True),
        ("1010", "Bank", "asset", True),
        ("1100", "Accounts Receivable", "asset", True),
        ("2000", "Accounts Payable", "liability", True),
        ("4000", "Sales Revenue", "income", False),
        ("4100", "Service Revenue", "income", False),
        ("5000", "Cost of Goods Sold", "expense", False),
        ("5100", "Salaries & Wages", "expense", False),
    ]

    accounts: dict[str, dict] = {}
    for code, name, atype, reconcilable in needed:
        existing = (
            db.query(Account)
            .filter(Account.company_id == acct_company.id, Account.code == code)
            .first()
        )
        if existing:
            accounts[code] = {
                "id": str(existing.id),
                "code": existing.code,
                "name": existing.name,
                "type": existing.type.value,
            }
        else:
            r = client.post(
                "/accounting/accounts",
                json={
                    "code": code,
                    "name": name,
                    "type": atype,
                    "is_reconcilable": reconcilable,
                },
                headers=acct_admin_headers,
            )
            assert r.status_code == 201, r.text
            accounts[code] = r.json()

    return accounts


# ── Journals ──────────────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def default_journals(client, db, acct_company, coa, acct_admin_headers):
    """Get-or-create the four standard journals. Returns code→response dict."""
    from api.v1.accounting.models import Journal

    needed = [
        ("Customer Invoices", "SAJ", "sales", "1100", "4000"),
        ("Vendor Bills", "PURCH", "purchase", "5000", "2000"),
        ("Bank", "BNK", "bank", "1010", "1010"),
        ("Cash", "CSH", "cash", "1000", "1000"),
    ]

    journals: dict[str, dict] = {}
    for name, code, jtype, debit_code, credit_code in needed:
        existing = (
            db.query(Journal)
            .filter(Journal.company_id == acct_company.id, Journal.code == code)
            .first()
        )
        if existing:
            journals[code] = {"id": str(existing.id), "code": existing.code}
        else:
            r = client.post(
                "/accounting/journals",
                json={
                    "name": name,
                    "code": code,
                    "type": jtype,
                    "default_debit_account_id": coa[debit_code]["id"],
                    "default_credit_account_id": coa[credit_code]["id"],
                },
                headers=acct_admin_headers,
            )
            assert r.status_code == 201, r.text
            journals[code] = r.json()

    return journals


# ── Document helpers ──────────────────────────────────────────────────────────


def make_invoice_payload(
    partner_id,
    journal_id,
    account_id,
    *,
    date: str = "2026-03-01",
    amount: float = 100.0,
    qty: float = 1.0,
    description: str = "Test Item",
    **extra,
) -> dict:
    return {
        "partner_id": str(partner_id),
        "journal_id": str(journal_id),
        "date": date,
        "lines": [
            {
                "account_id": str(account_id),
                "description": description,
                "quantity": qty,
                "price_unit": amount,
            }
        ],
        **extra,
    }


def make_bill_payload(
    partner_id, journal_id, account_id, *, amount: float = 200.0, **extra
) -> dict:
    return {
        "partner_id": str(partner_id),
        "journal_id": str(journal_id),
        "date": "2026-03-05",
        "lines": [
            {
                "account_id": str(account_id),
                "description": "Vendor Service",
                "quantity": 1.0,
                "price_unit": amount,
            }
        ],
        **extra,
    }
