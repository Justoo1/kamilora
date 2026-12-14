"""Payroll test tenants, role users, employees and API shortcuts.

Every test gets its own company (Africa/Accra, GHS) with the default chart
of accounts and journals, so pay runs and their journal entries never meet
another test's. "Today" is pinned to 15 March 2026. Every role is a real
security-group user (never an admin, who bypasses every check).
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user

TODAY = date(2026, 3, 15)
P = "/payroll"


@pytest.fixture(autouse=True)
def fixed_payroll_today(monkeypatch):
    from api.v1.payroll.services import common

    monkeypatch.setattr(common, "company_today", lambda db, company_id: TODAY)


@pytest.fixture
def company(db):
    from api.v1.accounting.seed import _seed_company
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company

    row = Company(
        id=uuid.uuid4(),
        company_name=f"Payroll Co {uuid.uuid4().hex[:6]}",
        timezone="Africa/Accra",
        default_currency="GHS",
    )
    db.add(row)
    db.flush()
    seed_sequences_for_company(db, row.id)
    _seed_company(db, row.id, row.company_name)
    db.commit()
    db.refresh(row)
    return row


def make_pay_user(db, company, group: str | None):
    """A user in the Payroll group ``group`` (None: no payroll group)."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.security_groups.services import sync_companion_groups
    from api.v1.users.models import User

    email = f"pay_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, company_id=company.id)
    if group is not None:
        row = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == "hr_payroll", SecurityGroup.name == group)
            .first()
        )
        assert row is not None, f"(hr_payroll, {group}) should be synced at startup"
        db.add(UserGroup(user_id=user.id, group_id=row.id, company_id=company.id))
        db.flush()
        sync_companion_groups(db, db.get(User, user.id))
    db.commit()
    return {"headers": bearer_for_email(email), "id": str(user.id)}


@pytest.fixture
def pay_admin(db, company):
    return make_pay_user(db, company, "Payroll Admin")


@pytest.fixture
def pay_manager(db, company):
    return make_pay_user(db, company, "Payroll Manager")


@pytest.fixture
def pay_user(db, company):
    return make_pay_user(db, company, "Payroll User")


@pytest.fixture
def outsider(db, company):
    return make_pay_user(db, company, None)


@pytest.fixture
def employee(db, company):
    """``employee("Kwame", "Asante", work_email=...)`` → an HR employee."""
    from api.v1.hr.models import Employee, EmploymentType

    def _make(first="Kwame", last="Asante", **extra):
        emp = Employee(
            company_id=company.id,
            first_name=first,
            last_name=last,
            employment_type=EmploymentType.full_time,
            employee_number=f"E{uuid.uuid4().hex[:5]}",
            **extra,
        )
        db.add(emp)
        db.commit()
        db.refresh(emp)
        return emp

    return _make


# ── API shortcuts ─────────────────────────────────────────────────────────────


def call(client, method, headers, path, body=None, status=200, **kw):
    r = getattr(client, method)(f"{P}{path}", headers=headers, json=body, **kw)
    assert r.status_code == status, r.text
    return (
        r.json()
        if r.content
        and r.headers.get("content-type", "").startswith("application/json")
        else r
    )


def profile_body(employee_id, basic="3000.00", **extra):
    body = {
        "employee_id": str(employee_id),
        "basic_salary": basic,
        "tax_id": "GHA-123456789-0",
        "ssnit_number": "C123456789012",
        "payment_method": "bank",
        "bank_name": "GCB Bank",
        "bank_branch": "Accra Main",
        "bank_account_number": "1234567890",
        "components": [],
    }
    body.update(extra)
    return body


def new_profile(client, headers, employee_id, basic="3000.00", **extra):
    r = client.post(
        f"{P}/profiles", headers=headers, json=profile_body(employee_id, basic, **extra)
    )
    assert r.status_code == 201, r.text
    return r.json()


def setup_accounts(client, headers):
    r = client.post(f"{P}/settings/setup-accounts", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def new_run(client, headers, period="2026-02-01", pay_date="2026-02-27", status=201):
    r = client.post(
        f"{P}/runs", headers=headers, json={"period": period, "pay_date": pay_date}
    )
    assert r.status_code == status, r.text
    return r.json()


def run_action(client, headers, run_id, action, body=None, status=200):
    r = client.post(f"{P}/runs/{run_id}/{action}", headers=headers, json=body)
    assert r.status_code == status, r.text
    return r.json()


def thread(client, headers, res_model, res_id):
    r = client.get(f"/chatter/{res_model}/{res_id}/messages", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    items = body["items"] if isinstance(body, dict) and "items" in body else body
    return (
        "\n".join(m.get("body") or "" for m in items)
        + "\n"
        + "\n".join(
            f"{t.get('field_label') or t.get('field')}: {t.get('old_value')} -> "
            f"{t.get('new_value')}"
            for m in items
            for t in (m.get("tracking_values") or [])
        )
    )


def move_lines(db, move_id):
    """{account code: (debit, credit)} of a journal entry, summed by account."""
    from api.v1.accounting.models import Account, AccountMoveLine

    out: dict[str, tuple[Decimal, Decimal]] = {}
    for line, code in (
        db.query(AccountMoveLine, Account.code)
        .join(Account, Account.id == AccountMoveLine.account_id)
        .filter(AccountMoveLine.move_id == move_id)
    ):
        d, c = out.get(code, (Decimal("0"), Decimal("0")))
        out[code] = (
            d + Decimal(line.debit).quantize(Decimal("0.01")),
            c + Decimal(line.credit).quantize(Decimal("0.01")),
        )
    return out
