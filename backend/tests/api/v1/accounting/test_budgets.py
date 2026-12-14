"""Budgets and Budget vs actual.

Runs in a company of its own (budget names are unique per company, and the
report figures must not pick up another test's journal entries). Every role
is a real security-group user, apart from the one administrator who sets up
the chart of accounts.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from api.v1.accounting.models import (
    AccBudget,
    Account,
    AccountMove,
    AccountMoveLine,
    AccountType,
    Journal,
    JournalType,
    MoveState,
    MoveType,
)
from api.v1.chatter.models import Message
from tests.helpers.users import bearer_for_email, create_verified_user

B = "/accounting/budgets"


# ── Tenant, users, accounts ───────────────────────────────────────────────────


@pytest.fixture(scope="module")
def company(db):
    from api.v1.company.models import Company

    row = Company(id=uuid.uuid4(), company_name="Budget Test Co")
    db.add(row)
    db.commit()
    return row


def _user(db, company, grants: list[tuple[str, str]], *, is_admin=False) -> dict:
    """A user in ``company`` holding the given (app, group) grants, with the
    companions those grants bring."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.security_groups.services import sync_companion_groups
    from api.v1.users.models import User

    email = f"bud_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, company_id=company.id)
    user.is_admin = is_admin
    for app, group in grants:
        row = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == app, SecurityGroup.name == group)
            .first()
        )
        assert row is not None, f"({app}, {group}) should be synced at startup"
        db.add(UserGroup(user_id=user.id, group_id=row.id, company_id=company.id))
    db.flush()
    if grants:
        sync_companion_groups(db, db.get(User, user.id))
    db.commit()
    return bearer_for_email(email)


@pytest.fixture(scope="module")
def admin(db, company):
    return _user(db, company, [], is_admin=True)


@pytest.fixture(scope="module")
def budget_admin(db, company):
    return _user(db, company, [("budgets", "Budget Admin")])


@pytest.fixture(scope="module")
def manager(db, company):
    return _user(db, company, [("budgets", "Budget Manager")])


@pytest.fixture(scope="module")
def viewer(db, company):
    return _user(db, company, [("budgets", "Budget User")])


@pytest.fixture(scope="module")
def accountant(db, company):
    """An Accounting User: Budget User comes with it as a companion."""
    return _user(db, company, [("accounting", "Accounting User")])


@pytest.fixture(scope="module")
def outsider(db, company):
    return _user(db, company, [])


@pytest.fixture(scope="module")
def accts(db, company) -> dict[str, Account]:
    rows = {}
    for code, name, atype, active in (
        ("1000", "Cash", AccountType.asset, True),
        ("4000", "Tuition Fees", AccountType.income, True),
        ("4100", "Donations", AccountType.income, True),
        ("5000", "Salaries", AccountType.expense, True),
        ("5100", "Utilities", AccountType.expense, True),
        ("5900", "Old Expense", AccountType.expense, False),
    ):
        acc = Account(
            company_id=company.id, code=code, name=name, type=atype, is_active=active
        )
        db.add(acc)
        rows[code] = acc
    db.commit()
    return rows


@pytest.fixture(scope="module")
def journal(db, company, accts):
    row = Journal(
        company_id=company.id, name="Misc", code="MISC", type=JournalType.misc
    )
    db.add(row)
    db.commit()
    return row


def _aid(accts, code) -> str:
    return str(accts[code].id)


def _payload(accts, name, *, lines=None, **extra) -> dict:
    return {
        "name": name,
        "date_from": "2026-01-01",
        "date_to": "2026-12-31",
        "lines": lines
        if lines is not None
        else [
            {"account_id": _aid(accts, "4000"), "amount": "10000.00"},
            {"account_id": _aid(accts, "5000"), "amount": "6000.00", "note": "Staff"},
        ],
        **extra,
    }


def _create(client, headers, accts, name, **kw) -> dict:
    r = client.post(B, json=_payload(accts, name, **kw), headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _notes(db, budget_id) -> list[str]:
    db.expire_all()
    return [
        m.body
        for m in db.query(Message)
        .filter(Message.res_model == "acc_budgets", Message.res_id == budget_id)
        .order_by(Message.created_at, Message.id)
        .all()
        if m.body
    ]


def _fields(r) -> dict:
    return r.json().get("details", {}).get("fields", {})


# ── Create and read ───────────────────────────────────────────────────────────


def test_create_and_read_budget(client, db, manager, accts):
    body = _create(client, manager, accts, "  Operating   2026 ")
    assert body["name"] == "Operating 2026"  # trimmed, spaces collapsed
    assert body["state"] == "draft"
    assert body["line_count"] == 2
    assert Decimal(body["total_income"]) == Decimal("10000")
    assert Decimal(body["total_expense"]) == Decimal("6000")
    assert [line["account_code"] for line in body["lines"]] == ["4000", "5000"]
    assert body["lines"][1]["note"] == "Staff"

    r = client.get(f"{B}/{body['id']}", headers=manager)
    assert r.status_code == 200
    assert r.json()["id"] == body["id"]

    notes = _notes(db, uuid.UUID(body["id"]))
    assert any("Budget created" in n and "2 line(s)" in n for n in notes)
    msg = db.query(Message).filter(Message.res_id == uuid.UUID(body["id"])).first()
    assert msg.is_system is True  # an audit entry nobody may delete


def test_list_search_filter_sort_and_paginate(client, manager, accts):
    a = _create(client, manager, accts, "Listing Alpha")
    _create(client, manager, accts, "Listing Beta 100%", lines=[])
    r = client.post(f"{B}/{a['id']}/approve", headers=manager)
    assert r.status_code == 200

    r = client.get(B, params={"q": "listing"}, headers=manager)
    assert r.status_code == 200
    names = {row["name"] for row in r.json()["items"]}
    assert names == {"Listing Alpha", "Listing Beta 100%"}

    # % is a literal, not a wildcard (CB-15).
    r = client.get(B, params={"q": "100%"}, headers=manager)
    assert [row["name"] for row in r.json()["items"]] == ["Listing Beta 100%"]

    r = client.get(B, params={"q": "listing", "state": "approved"}, headers=manager)
    assert [row["name"] for row in r.json()["items"]] == ["Listing Alpha"]

    r = client.get(B, params={"q": "listing", "sort": "-name"}, headers=manager)
    assert [row["name"] for row in r.json()["items"]] == [
        "Listing Beta 100%",
        "Listing Alpha",
    ]
    r = client.get(B, params={"q": "listing", "sort": "total_income"}, headers=manager)
    rows = r.json()["items"]
    assert [row["name"] for row in rows] == ["Listing Beta 100%", "Listing Alpha"]
    assert rows[0]["line_count"] == 0 and Decimal(rows[0]["total_income"]) == 0

    r = client.get(B, params={"q": "listing", "size": 1, "page": 2}, headers=manager)
    page = r.json()
    assert page["total"] == 2 and page["pages"] == 2 and len(page["items"]) == 1


def test_options_list_every_budget(client, manager, viewer, outsider, accts):
    body = _create(client, manager, accts, "Options Budget")
    r = client.get(f"{B}/options", headers=viewer)
    assert r.status_code == 200
    row = next(o for o in r.json() if o["id"] == body["id"])
    assert row == {
        "id": body["id"],
        "name": "Options Budget",
        "date_from": "2026-01-01",
        "date_to": "2026-12-31",
        "state": "draft",
    }
    assert client.get(f"{B}/options", headers=outsider).status_code == 403


def test_unknown_budget_is_404(client, manager):
    r = client.get(f"{B}/{uuid.uuid4()}", headers=manager)
    assert r.status_code == 404


# ── Validation ────────────────────────────────────────────────────────────────


def test_name_is_unique_ignoring_case_and_spaces(client, manager, accts):
    _create(client, manager, accts, "Capital Plan")
    r = client.post(B, json=_payload(accts, "  capital   PLAN "), headers=manager)
    assert r.status_code == 409
    assert "already exists" in _fields(r)["name"]

    other = _create(client, manager, accts, "Capital Plan B")
    r = client.patch(
        f"{B}/{other['id']}", json={"name": "CAPITAL plan"}, headers=manager
    )
    assert r.status_code == 409
    assert "already exists" in _fields(r)["name"]


def test_name_required(client, manager, accts):
    r = client.post(B, json=_payload(accts, "   "), headers=manager)
    assert r.status_code == 422
    assert _fields(r)["name"] == "Name is required."


def test_end_date_before_start_refused_on_create_and_edit(client, manager, accts):
    r = client.post(
        B,
        json=_payload(accts, "Backwards", date_from="2026-06-01", date_to="2026-05-31"),
        headers=manager,
    )
    assert r.status_code == 422
    assert _fields(r)["date_to"] == "End date must be on or after Start date."

    body = _create(client, manager, accts, "Dates Edit")
    # Only one side sent: checked against the stored other side.
    r = client.patch(
        f"{B}/{body['id']}", json={"date_from": "2027-01-01"}, headers=manager
    )
    assert r.status_code == 422
    assert _fields(r)["date_to"] == "End date must be on or after Start date."

    # A one-day budget is fine.
    r = client.patch(
        f"{B}/{body['id']}",
        json={"date_from": "2026-12-31", "date_to": "2026-12-31"},
        headers=manager,
    )
    assert r.status_code == 200


def test_lines_need_income_or_expense_accounts(client, manager, accts):
    r = client.post(
        B,
        json=_payload(
            accts,
            "Asset Line",
            lines=[
                {"account_id": _aid(accts, "4000"), "amount": "1"},
                {"account_id": _aid(accts, "1000"), "amount": "1"},
            ],
        ),
        headers=manager,
    )
    assert r.status_code == 422
    assert "not an income or expense account" in _fields(r)["lines.1.account_id"]


def test_line_account_from_another_company_or_unknown(client, db, manager, accts):
    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name="Elsewhere Co")
    db.add(other)
    db.flush()
    foreign = Account(
        company_id=other.id, code="4000", name="Theirs", type=AccountType.income
    )
    db.add(foreign)
    db.commit()
    for account_id in (str(foreign.id), str(uuid.uuid4())):
        r = client.post(
            B,
            json=_payload(
                accts, "Foreign", lines=[{"account_id": account_id, "amount": "5"}]
            ),
            headers=manager,
        )
        assert r.status_code == 422
        assert "account not found" in _fields(r)["lines.0.account_id"]


def test_archived_account_refused_on_new_line(client, manager, accts):
    r = client.post(
        B,
        json=_payload(
            accts,
            "Archived",
            lines=[{"account_id": _aid(accts, "5900"), "amount": "5"}],
        ),
        headers=manager,
    )
    assert r.status_code == 422
    assert "archived" in _fields(r)["lines.0.account_id"]


def test_one_line_per_account(client, manager, accts):
    r = client.post(
        B,
        json=_payload(
            accts,
            "Twice",
            lines=[
                {"account_id": _aid(accts, "5000"), "amount": "1"},
                {"account_id": _aid(accts, "5000"), "amount": "2"},
            ],
        ),
        headers=manager,
    )
    assert r.status_code == 422
    assert "already on row 1" in _fields(r)["lines.1.account_id"]


@pytest.mark.parametrize(
    "amount,needle",
    [
        ("-1", "lines.0.amount"),
        ("10000000000.00", "lines.0.amount"),
        ("1.005", "lines.0.amount"),
        ("abc", "lines.0.amount"),
    ],
)
def test_amount_bounds(client, manager, accts, amount, needle):
    r = client.post(
        B,
        json=_payload(
            accts,
            "Bounds",
            lines=[{"account_id": _aid(accts, "5000"), "amount": amount}],
        ),
        headers=manager,
    )
    assert r.status_code == 422
    assert needle in _fields(r)


def test_text_lengths(client, manager, accts):
    r = client.post(B, json=_payload(accts, "N" * 129), headers=manager)
    assert r.status_code == 422 and "name" in _fields(r)
    r = client.post(
        B,
        json=_payload(
            accts,
            "Long note",
            lines=[
                {"account_id": _aid(accts, "5000"), "amount": "1", "note": "x" * 256}
            ],
        ),
        headers=manager,
    )
    assert r.status_code == 422 and "lines.0.note" in _fields(r)


# ── Editing and lifecycle ─────────────────────────────────────────────────────


def test_edit_lines_logs_each_change(client, db, manager, accts):
    body = _create(client, manager, accts, "Edit Lines")
    kept_id = body["lines"][0]["id"]  # 4000
    r = client.patch(
        f"{B}/{body['id']}",
        json={
            "lines": [
                {"account_id": _aid(accts, "4000"), "amount": "12000.00"},
                {
                    "account_id": _aid(accts, "5100"),
                    "amount": "800.00",
                    "note": "Power",
                },
            ]
        },
        headers=manager,
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert [line["account_code"] for line in out["lines"]] == ["4000", "5100"]
    assert out["lines"][0]["id"] == kept_id  # a kept account keeps its row
    assert Decimal(out["total_expense"]) == Decimal("800")

    notes = "\n".join(_notes(db, uuid.UUID(body["id"])))
    assert "Line changed: 4000 Tuition Fees. Amount: 10,000.00 → 12,000.00" in notes
    assert "Line added: 5100 Utilities, 800.00 (Power)" in notes
    assert "Line removed: 5000 Salaries, 6,000.00" in notes


def test_header_change_is_tracked(client, db, manager, accts):
    from api.v1.chatter.models import MessageTrackingValue

    body = _create(client, manager, accts, "Tracked Header")
    r = client.patch(
        f"{B}/{body['id']}", json={"name": "Tracked Header 2"}, headers=manager
    )
    assert r.status_code == 200
    db.expire_all()
    values = (
        db.query(MessageTrackingValue)
        .join(Message, MessageTrackingValue.message_id == Message.id)
        .filter(Message.res_id == uuid.UUID(body["id"]))
        .all()
    )
    assert any(
        v.old_value == "Tracked Header" and v.new_value == "Tracked Header 2"
        for v in values
    )


def test_approved_budget_is_locked(client, db, manager, budget_admin, accts):
    body = _create(client, manager, accts, "Locked")
    r = client.post(f"{B}/{body['id']}/approve", headers=manager)
    assert r.status_code == 200 and r.json()["state"] == "approved"

    r = client.patch(
        f"{B}/{body['id']}",
        json={"lines": [{"account_id": _aid(accts, "4000"), "amount": "1"}]},
        headers=manager,
    )
    assert r.status_code == 409
    r = client.patch(f"{B}/{body['id']}", json={"notes": "late"}, headers=manager)
    assert r.status_code == 409
    r = client.delete(f"{B}/{body['id']}", headers=budget_admin)
    assert r.status_code == 409
    r = client.post(f"{B}/{body['id']}/approve", headers=manager)
    assert r.status_code == 409
    assert any("approved" in n.lower() for n in _notes(db, uuid.UUID(body["id"])))


def test_empty_budget_cannot_be_approved(client, manager, accts):
    body = _create(client, manager, accts, "Empty", lines=[])
    r = client.post(f"{B}/{body['id']}/approve", headers=manager)
    assert r.status_code == 422
    assert "at least one line" in r.json()["message"]


def test_back_to_draft_needs_a_reason_and_logs_it(client, db, manager, accts):
    body = _create(client, manager, accts, "Reopen")
    client.post(f"{B}/{body['id']}/approve", headers=manager)

    r = client.post(f"{B}/{body['id']}/reset-to-draft", json={}, headers=manager)
    assert r.status_code == 422
    r = client.post(
        f"{B}/{body['id']}/reset-to-draft", json={"reason": "   "}, headers=manager
    )
    assert r.status_code == 422
    assert _fields(r)["reason"] == "Reason is required."

    r = client.post(
        f"{B}/{body['id']}/reset-to-draft",
        json={"reason": "Board cut the salary line"},
        headers=manager,
    )
    assert r.status_code == 200 and r.json()["state"] == "draft"
    assert any(
        "Approved → Draft" in n and "Board cut the salary line" in n
        for n in _notes(db, uuid.UUID(body["id"]))
    )
    # Editable again.
    r = client.patch(f"{B}/{body['id']}", json={"notes": "Revised"}, headers=manager)
    assert r.status_code == 200

    r = client.post(
        f"{B}/{body['id']}/reset-to-draft", json={"reason": "again"}, headers=manager
    )
    assert r.status_code == 409


def test_cancel_and_reopen(client, db, manager, accts):
    body = _create(client, manager, accts, "Cancel Me")
    r = client.post(f"{B}/{body['id']}/cancel", headers=manager)
    assert r.status_code == 200 and r.json()["state"] == "cancelled"
    r = client.post(f"{B}/{body['id']}/cancel", headers=manager)
    assert r.status_code == 409
    r = client.patch(f"{B}/{body['id']}", json={"notes": "x"}, headers=manager)
    assert r.status_code == 409
    r = client.post(f"{B}/{body['id']}/approve", headers=manager)
    assert r.status_code == 409
    r = client.post(
        f"{B}/{body['id']}/reset-to-draft", json={"reason": "Revived"}, headers=manager
    )
    assert r.status_code == 200 and r.json()["state"] == "draft"
    notes = _notes(db, uuid.UUID(body["id"]))
    assert any("Draft → Cancelled" in n for n in notes)
    assert any("Cancelled → Draft" in n and "Revived" in n for n in notes)


def test_duplicate_to_new_period(client, db, manager, accts):
    source = _create(client, manager, accts, "FY2026")
    client.post(f"{B}/{source['id']}/approve", headers=manager)
    r = client.post(
        f"{B}/{source['id']}/duplicate",
        json={"name": "FY2027", "date_from": "2027-01-01", "date_to": "2027-12-31"},
        headers=manager,
    )
    assert r.status_code == 201, r.text
    copy = r.json()
    assert copy["state"] == "draft" and copy["id"] != source["id"]
    assert copy["date_from"] == "2027-01-01"
    assert [(x["account_code"], x["amount"], x["note"]) for x in copy["lines"]] == [
        (x["account_code"], x["amount"], x["note"]) for x in source["lines"]
    ]
    assert any("copy of 'FY2026'" in n for n in _notes(db, uuid.UUID(copy["id"])))
    assert any(
        "Duplicated to 'FY2027'" in n for n in _notes(db, uuid.UUID(source["id"]))
    )

    # The name is the user's and must be free; the range must run forwards.
    r = client.post(
        f"{B}/{source['id']}/duplicate",
        json={"name": "fy2027", "date_from": "2027-01-01", "date_to": "2027-12-31"},
        headers=manager,
    )
    assert r.status_code == 409
    r = client.post(
        f"{B}/{source['id']}/duplicate",
        json={"name": "FY2028", "date_from": "2028-12-31", "date_to": "2028-01-01"},
        headers=manager,
    )
    assert r.status_code == 422 and "date_to" in _fields(r)


def test_delete_and_bulk_delete_only_drafts(client, db, budget_admin, manager, accts):
    one = _create(client, manager, accts, "Delete One")
    r = client.delete(f"{B}/{one['id']}", headers=budget_admin)
    assert r.status_code == 204
    assert client.get(f"{B}/{one['id']}", headers=manager).status_code == 404
    assert any("deleted" in n for n in _notes(db, uuid.UUID(one["id"])))

    d1 = _create(client, manager, accts, "Bulk Draft 1")
    d2 = _create(client, manager, accts, "Bulk Draft 2")
    ap = _create(client, manager, accts, "Bulk Approved")
    client.post(f"{B}/{ap['id']}/approve", headers=manager)
    r = client.post(
        f"{B}/bulk-delete",
        json={"ids": [d1["id"], d2["id"], ap["id"]]},
        headers=budget_admin,
    )
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["deleted"] == 2
    assert [f["label"] for f in result["failed"]] == ["Bulk Approved"]
    assert "only draft" in result["failed"][0]["reason"]
    assert client.get(f"{B}/{ap['id']}", headers=manager).status_code == 200


def test_account_on_a_budget_cannot_be_deleted(client, db, admin, manager, company):
    acc = Account(
        company_id=company.id, code="5555", name="Budgeted", type=AccountType.expense
    )
    db.add(acc)
    db.commit()
    r = client.post(
        B,
        json={
            "name": "Holds 5555",
            "date_from": "2026-01-01",
            "date_to": "2026-12-31",
            "lines": [{"account_id": str(acc.id), "amount": "1"}],
        },
        headers=manager,
    )
    assert r.status_code == 201
    r = client.delete(f"/accounting/accounts/{acc.id}", headers=admin)
    assert r.status_code == 409
    assert "used on 1 budget" in r.json()["message"]


# ── Permissions ───────────────────────────────────────────────────────────────


def test_permissions(
    client, accts, viewer, accountant, outsider, manager, budget_admin
):
    body = _create(client, manager, accts, "Perms")
    bid = body["id"]

    # Budget User and the companion Budget User of an accountant: read only.
    for headers in (viewer, accountant):
        assert client.get(B, headers=headers).status_code == 200
        assert client.get(f"{B}/{bid}", headers=headers).status_code == 200
        assert client.get(f"{B}/{bid}/report", headers=headers).status_code == 200
        assert (
            client.post(B, json=_payload(accts, "Nope"), headers=headers).status_code
            == 403
        )
        assert (
            client.patch(f"{B}/{bid}", json={"notes": "x"}, headers=headers).status_code
            == 403
        )
        assert client.post(f"{B}/{bid}/approve", headers=headers).status_code == 403
        assert client.post(f"{B}/{bid}/cancel", headers=headers).status_code == 403
        assert client.delete(f"{B}/{bid}", headers=headers).status_code == 403

    # No accounting grant at all: nothing.
    assert client.get(B, headers=outsider).status_code == 403
    assert client.get(f"{B}/{bid}/report", headers=outsider).status_code == 403

    # A Manager approves but never deletes.
    assert client.delete(f"{B}/{bid}", headers=manager).status_code == 403
    r = client.post(f"{B}/bulk-delete", json={"ids": [bid]}, headers=manager)
    assert r.status_code == 403
    # An Admin does everything.
    assert client.post(f"{B}/{bid}/approve", headers=budget_admin).status_code == 200
    r = client.post(
        f"{B}/{bid}/reset-to-draft", json={"reason": "fix"}, headers=budget_admin
    )
    assert r.status_code == 200
    assert client.delete(f"{B}/{bid}", headers=budget_admin).status_code == 204


def test_other_company_cannot_see_budget(client, db, manager, accts):
    from api.v1.company.models import Company

    body = _create(client, manager, accts, "Private")
    other = Company(id=uuid.uuid4(), company_name="Other Budget Co")
    db.add(other)
    db.commit()
    stranger = _user(db, other, [("budgets", "Budget Admin")])
    assert client.get(f"{B}/{body['id']}", headers=stranger).status_code == 404
    r = client.get(B, params={"q": "Private"}, headers=stranger)
    assert r.json()["total"] == 0


# ── Budget vs actual ──────────────────────────────────────────────────────────


def _post_move(db, company, journal, on: date, lines, *, state=MoveState.posted):
    move = AccountMove(
        company_id=company.id,
        journal_id=journal.id,
        date=on,
        state=state,
        move_type=MoveType.misc,
        name=f"T/{uuid.uuid4().hex[:6]}",
    )
    db.add(move)
    db.flush()
    for account, debit, credit in lines:
        db.add(
            AccountMoveLine(
                company_id=company.id,
                move_id=move.id,
                account_id=account.id,
                debit=Decimal(debit),
                credit=Decimal(credit),
            )
        )
    db.commit()


@pytest.fixture(scope="module")
def report_budget(client, db, company, journal, accts, manager):
    """A 2030 budget: income 4000 = 10,000, 4100 = 0; expense 5000 = 6,000,
    5100 = 1,000. Postings in 2030 (and one draft and one out of range)."""
    body = client.post(
        B,
        json={
            "name": "Report 2030",
            "date_from": "2030-01-01",
            "date_to": "2030-12-31",
            "lines": [
                {"account_id": _aid(accts, "4000"), "amount": "10000.00"},
                {"account_id": _aid(accts, "4100"), "amount": "0"},
                {"account_id": _aid(accts, "5000"), "amount": "6000.00"},
                {"account_id": _aid(accts, "5100"), "amount": "1000.00"},
            ],
        },
        headers=manager,
    )
    assert body.status_code == 201, body.text
    cash = accts["1000"]
    # March: fees 4,000 received; salaries 2,500 paid; a 100 salary refund.
    _post_move(
        db,
        company,
        journal,
        date(2030, 3, 15),
        [
            (cash, "4000", "0"),
            (accts["4000"], "0", "4000"),
        ],
    )
    _post_move(
        db,
        company,
        journal,
        date(2030, 3, 31),
        [
            (accts["5000"], "2500", "0"),
            (cash, "0", "2500"),
        ],
    )
    _post_move(
        db,
        company,
        journal,
        date(2030, 4, 2),
        [
            (cash, "100", "0"),
            (accts["5000"], "0", "100"),
        ],
    )
    # July: utilities 1,200 (over budget), a donation of 50.
    _post_move(
        db,
        company,
        journal,
        date(2030, 7, 1),
        [
            (accts["5100"], "1200", "0"),
            (cash, "0", "1200"),
        ],
    )
    _post_move(
        db,
        company,
        journal,
        date(2030, 7, 2),
        [
            (cash, "50", "0"),
            (accts["4100"], "0", "50"),
        ],
    )
    # Never counted: a draft, and postings outside the range.
    _post_move(
        db,
        company,
        journal,
        date(2030, 5, 1),
        [(accts["5000"], "999", "0"), (cash, "0", "999")],
        state=MoveState.draft,
    )
    _post_move(
        db,
        company,
        journal,
        date(2029, 12, 31),
        [(accts["5000"], "777", "0"), (cash, "0", "777")],
    )
    _post_move(
        db,
        company,
        journal,
        date(2031, 1, 1),
        [(cash, "555", "0"), (accts["4000"], "0", "555")],
    )
    return body.json()


def _line(section, code):
    return next(x for x in section["lines"] if x["account_code"] == code)


def test_budget_vs_actual_figures(client, manager, report_budget):
    r = client.get(f"{B}/{report_budget['id']}/report", headers=manager)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["as_of_date"] == "2030-12-31"

    inc, exp = rep["income"], rep["expense"]
    fees = _line(inc, "4000")
    assert Decimal(fees["budget"]) == Decimal("10000")
    assert Decimal(fees["actual"]) == Decimal("4000")  # credit - debit
    assert Decimal(fees["variance"]) == Decimal("-6000")
    assert Decimal(fees["pct_used"]) == Decimal("40.0")
    assert fees["favourable"] is False

    donations = _line(inc, "4100")
    assert Decimal(donations["actual"]) == Decimal("50")
    assert donations["pct_used"] is None  # nothing to measure against 0
    assert donations["favourable"] is True

    salaries = _line(exp, "5000")
    # 2,500 - 100 refund; the draft 999 and the 2029 777 are left out.
    assert Decimal(salaries["actual"]) == Decimal("2400")
    assert Decimal(salaries["variance"]) == Decimal("-3600")
    assert Decimal(salaries["pct_used"]) == Decimal("40.0")
    assert salaries["favourable"] is True

    utilities = _line(exp, "5100")
    assert Decimal(utilities["actual"]) == Decimal("1200")
    assert Decimal(utilities["variance"]) == Decimal("200")
    assert Decimal(utilities["pct_used"]) == Decimal("120.0")
    assert utilities["favourable"] is False

    assert Decimal(inc["budget"]) == Decimal("10000")
    assert Decimal(inc["actual"]) == Decimal("4050")
    assert Decimal(exp["budget"]) == Decimal("7000")
    assert Decimal(exp["actual"]) == Decimal("3600")
    assert Decimal(exp["pct_used"]) == Decimal("51.4")
    assert Decimal(rep["net_budget"]) == Decimal("3000")
    assert Decimal(rep["net_actual"]) == Decimal("450")
    assert Decimal(rep["net_variance"]) == Decimal("-2550")


def test_budget_vs_actual_as_of_date(client, manager, report_budget):
    r = client.get(
        f"{B}/{report_budget['id']}/report",
        params={"as_of_date": "2030-03-31"},
        headers=manager,
    )
    assert r.status_code == 200
    rep = r.json()
    assert rep["as_of_date"] == "2030-03-31"
    assert Decimal(_line(rep["expense"], "5000")["actual"]) == Decimal("2500")
    assert Decimal(_line(rep["expense"], "5100")["actual"]) == Decimal("0")
    assert Decimal(_line(rep["income"], "4100")["actual"]) == Decimal("0")

    for bad in ("2029-12-31", "2031-01-01"):
        r = client.get(
            f"{B}/{report_budget['id']}/report",
            params={"as_of_date": bad},
            headers=manager,
        )
        assert r.status_code == 422
        assert "as_of_date" in _fields(r)


def test_budget_vs_actual_counts_a_posted_entry_only_once_posted(
    client, db, company, journal, accts, manager
):
    body = _create(
        client,
        manager,
        accts,
        "Draft Then Post",
        date_from="2031-06-01",
        date_to="2031-06-30",
        lines=[{"account_id": _aid(accts, "5100"), "amount": "300.00"}],
    )
    _post_move(
        db,
        company,
        journal,
        date(2031, 6, 10),
        [(accts["5100"], "125.50", "0"), (accts["1000"], "0", "125.50")],
        state=MoveState.draft,
    )

    def actual():
        r = client.get(f"{B}/{body['id']}/report", headers=manager)
        return Decimal(_line(r.json()["expense"], "5100")["actual"])

    assert actual() == Decimal("0")
    move = (
        db.query(AccountMove)
        .filter(
            AccountMove.company_id == company.id, AccountMove.date == date(2031, 6, 10)
        )
        .one()
    )
    move.state = MoveState.posted
    db.commit()
    assert actual() == Decimal("125.50")


def test_budget_vs_actual_pdf(client, manager, report_budget):
    r = client.get(f"{B}/{report_budget['id']}/report/pdf", headers=manager)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content[:4] == b"%PDF"
    r = client.get(
        f"{B}/{report_budget['id']}/report/pdf",
        params={"inline": "false", "as_of_date": "2030-06-30"},
        headers=manager,
    )
    assert r.status_code == 200
    assert "budget-vs-actual-report-2030-2030-06-30.pdf" in r.headers.get(
        "content-disposition", ""
    )


def test_budget_vs_actual_template_renders_figures(db, company, report_budget):
    """The PDF's HTML, before it becomes a PDF: names, sections and totals."""
    from api.v1.accounting.report_contexts import budget_vs_actual_ctx
    from core.report_engine import _env

    ctx = budget_vs_actual_ctx(
        db, company_id=company.id, budget_id=uuid.UUID(report_budget["id"])
    )
    html = _env.get_template("accounting/budget_vs_actual.html").render(**ctx)
    assert "Report 2030" in html
    assert "Total income" in html and "Total expense" in html
    assert "120.0%" in html  # utilities
    assert "Net (income less expense)" in html


def test_budget_state_stored_as_enum(db, report_budget):
    row = db.get(AccBudget, uuid.UUID(report_budget["id"]))
    assert row.state.value == "draft"
