"""Fees test tenants, role users, accounting set-up and a billed world.

The school calendar comes from the school tests' ``setup`` (2025/26 current,
three terms; Primary 3A this year). "Today" is pinned to Thursday,
15 Jan 2026, in Term 2, and can be moved (``clock``) to make bills overdue.
Every role is a real security-group user (never an admin, who bypasses every
check); the admin here only sets up the chart of accounts and journals, as
an accountant would before the bursar starts.
"""

import uuid
from datetime import date

import pytest

from tests.api.v1.school import conftest as school_conftest
from tests.helpers.users import bearer_for_email, create_verified_user

TODAY = school_conftest.TODAY
fixed_today = school_conftest.fixed_today
school = school_conftest.school
manager = school_conftest.manager
setup = school_conftest.setup
new_student = school_conftest.new_student
post = school_conftest.post
thread = school_conftest.thread
F = "/fees"


class Clock:
    def __init__(self):
        self.today = TODAY


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture(autouse=True)
def fixed_fees_today(monkeypatch, clock):
    from datetime import UTC, datetime, time

    from api.v1.fees.services import common, notices

    monkeypatch.setattr(common, "company_today", lambda db, company_id: clock.today)
    # Emails and reminders are stamped at 09:00 on the pinned day, so the
    # reminder schedule moves with the clock.
    monkeypatch.setattr(
        notices, "_now", lambda: datetime.combine(clock.today, time(9), tzinfo=UTC)
    )


def make_fee_user(db, company, group: str | None):
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.security_groups.services import sync_companion_groups
    from api.v1.users.models import User

    email = f"fee_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, company_id=company.id)
    if group is not None:
        row = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == "fees", SecurityGroup.name == group)
            .first()
        )
        assert row is not None, f"(fees, {group}) should be synced at startup"
        db.add(UserGroup(user_id=user.id, group_id=row.id, company_id=company.id))
        db.flush()
        sync_companion_groups(db, db.get(User, user.id))
    db.commit()
    return {"headers": bearer_for_email(email), "id": str(user.id)}


@pytest.fixture
def fee_manager(db, school):
    return make_fee_user(db, school, "Fees Manager")


@pytest.fixture
def bursar(db, school):
    return make_fee_user(db, school, "Fees User")


@pytest.fixture
def fee_viewer(db, school):
    return make_fee_user(db, school, "Fees Viewer")


@pytest.fixture
def fee_outsider(db, school):
    return make_fee_user(db, school, None)


# ── Accounting ────────────────────────────────────────────────────────────────


@pytest.fixture
def books(client, db, school):
    """The accountant's set-up: receivables, cash, bank, mobile money and
    three income accounts; a sales journal and three payment journals."""
    email = f"fee_admin_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, company_id=school.id)
    user.is_admin = True
    db.commit()
    h = bearer_for_email(email)

    def account(code, name, atype, reconcilable=False):
        r = client.post(
            "/accounting/accounts",
            headers=h,
            json={
                "code": code,
                "name": name,
                "type": atype,
                "is_reconcilable": reconcilable,
            },
        )
        assert r.status_code == 201, r.text
        return r.json()

    accounts = {
        "ar": account("1100", "Fees receivable", "asset", True),
        "cash": account("1000", "Cash", "asset"),
        "bank": account("1010", "Bank", "asset"),
        "momo": account("1020", "Mobile money", "asset"),
        "tuition": account("4000", "Tuition income", "income"),
        "feeding": account("4100", "Feeding income", "income"),
        "other": account("4200", "Other fee income", "income"),
        "expense": account("5000", "Supplies", "expense"),
    }

    def journal(name, code, jtype, debit, credit):
        r = client.post(
            "/accounting/journals",
            headers=h,
            json={
                "name": name,
                "code": code,
                "type": jtype,
                "default_debit_account_id": accounts[debit]["id"],
                "default_credit_account_id": accounts[credit]["id"],
            },
        )
        assert r.status_code == 201, r.text
        return r.json()

    journals = {
        "sales": journal("School fees", "FEES", "sales", "ar", "tuition"),
        "cash": journal("Cash", "CSH", "cash", "cash", "cash"),
        "bank": journal("Bank", "BNK", "bank", "bank", "bank"),
        "momo": journal("Mobile money", "MOMO", "bank", "momo", "momo"),
    }
    return {"accounts": accounts, "journals": journals, "admin": h}


@pytest.fixture
def configured(client, fee_manager, books):
    """Fees settings (sales journal, cash and mobile money offered) and four
    fee items."""
    h = fee_manager["headers"]
    j = books["journals"]
    r = client.put(
        f"{F}/settings",
        headers=h,
        json={
            "sales_journal_id": j["sales"]["id"],
            "payment_journal_ids": [j["cash"]["id"], j["momo"]["id"]],
            "due_days": 14,
        },
    )
    assert r.status_code == 200, r.text
    a = books["accounts"]
    items = {}
    for name, acc in (
        ("Tuition", "tuition"),
        ("Feeding", "feeding"),
        ("Transport", "other"),
        ("Admission", "other"),
        ("PTA levy", "other"),
    ):
        items[name] = fpost(
            client, h, "/items", {"name": name, "income_account_id": a[acc]["id"]}
        )
    return {"items": items, "settings": r.json(), **books}


@pytest.fixture
def structure(client, fee_manager, setup, configured):
    """Primary 3, 2025/26: Tuition 1,000 and Feeding 500 every term,
    Admission 300 for new students, Transport 200 optional, PTA levy 50 in
    Term 1 only."""
    items = configured["items"]
    terms = {t["name"]: t["id"] for t in setup["this_year"]["terms"]}
    return fpost(
        client,
        fee_manager["headers"],
        "/structures",
        {
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": setup["p3"]["id"],
            "lines": [
                {"fee_item_id": items["Tuition"]["id"], "amount": "1000"},
                {"fee_item_id": items["Feeding"]["id"], "amount": "500"},
                {
                    "fee_item_id": items["Admission"]["id"],
                    "amount": "300",
                    "new_students_only": True,
                },
                {
                    "fee_item_id": items["Transport"]["id"],
                    "amount": "200",
                    "is_optional": True,
                },
                {
                    "fee_item_id": items["PTA levy"]["id"],
                    "amount": "50",
                    "term_id": terms["Term 1"],
                },
            ],
        },
    )


def guardian(client, headers, student_id, name, email=None, primary=False):
    contact = {"name": name}
    if email:
        contact["email"] = email
    body = {"contact": contact}
    if primary:
        body["is_primary"] = True
    return post(client, headers, f"/students/{student_id}/guardians", body)


@pytest.fixture
def world(client, manager, setup, configured, structure):
    """Primary 3A (2025/26) with Kofi Mensah, Ama Owusu and Yaw Boateng since
    the first day of the year, each with a primary guardian (Yaw's has no
    email). Terms by name."""
    h = manager["headers"]
    class_id = setup["p3a"]["id"]
    r = client.patch(f"/school/classes/{class_id}", headers=h, json={"capacity": 40})
    assert r.status_code == 200, r.text
    kids = {}
    parents = {}
    for first, last, parent, email in (
        ("Kofi", "Mensah", "Kwame Mensah", "kwame@example.com"),
        ("Ama", "Owusu", "Efua Owusu", "efua@example.com"),
        ("Yaw", "Boateng", "Kojo Boateng", None),
    ):
        kids[first] = new_student(
            client,
            h,
            first_name=first,
            last_name=last,
            class_id=class_id,
            admission_date="2025-09-01",
        )
        links = guardian(client, h, kids[first]["id"], parent, email)
        parents[first] = links[0]
    terms = {t["name"]: t["id"] for t in setup["this_year"]["terms"]}
    return {
        "class_id": class_id,
        "kids": kids,
        "parents": parents,
        "terms": terms,
        "term": terms["Term 2"],
        "items": configured["items"],
        "journals": configured["journals"],
        "accounts": configured["accounts"],
        "structure": structure,
    }


# ── API shortcuts ─────────────────────────────────────────────────────────────


def fpost(client, headers, path, body, status=201):
    r = client.post(f"{F}{path}", headers=headers, json=body)
    assert r.status_code == status, r.text
    return r.json() if r.content else None


def fget(client, headers, path, status=200, **params):
    r = client.get(f"{F}{path}", headers=headers, params=params)
    assert r.status_code == status, r.text
    return r.json()


def run_billing(client, headers, term_id, status=200, **extra):
    return fpost(
        client, headers, "/billing/confirm", {"term_id": term_id, **extra}, status
    )


def pay(client, headers, student_id, amount, journal_id, status=201, **extra):
    body = {
        "student_id": student_id,
        "date": extra.pop("date", TODAY.isoformat()),
        "journal_id": journal_id,
        "amount": str(amount),
        **extra,
    }
    return fpost(client, headers, "/payments", body, status)


def bills_of(client, headers, student_id, **params):
    return fget(client, headers, "/bills", student_id=student_id, **params)["items"]


def invoice(db, invoice_id):
    from api.v1.accounting.models import Invoice

    db.expire_all()
    return db.get(Invoice, uuid.UUID(str(invoice_id)))


def day(text: str) -> date:
    return date.fromisoformat(text)
