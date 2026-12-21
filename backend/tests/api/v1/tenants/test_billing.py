"""Phase 15d: invoices from the billing company's Accounting, payments that
extend a school's cover, plan changes from the next period, and paying
online (the ``subscription`` purpose)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from api.v1.accounting import services as accounting
from api.v1.accounting.models import Invoice, InvoiceStatus
from api.v1.accounting.schemas import PaymentCreate, ResetOrCancelInput
from api.v1.company.models import Company
from api.v1.online_payments.services.common import get_settings_row as opay_settings
from api.v1.sequences.seed import seed_sequences_for_company
from api.v1.tenants import accounts, billing, closing, lifecycle
from api.v1.tenants.models import AccountState, TntEvent, TntInvoice, TntPlan
from tests.helpers.users import bearer_for_email, create_verified_user

from .conftest import put_on


@pytest.fixture
def books(client, db):
    """A billing company with receivables, a bank, subscription income, a
    sales journal and a bank journal (used as the online journal)."""
    company = Company(
        company_name=f"Operator Co {uuid.uuid4().hex[:6]}", default_currency="GHS"
    )
    db.add(company)
    db.commit()
    seed_sequences_for_company(db, company.id)
    db.commit()
    email = f"op_admin_{uuid.uuid4().hex[:8]}@test.com"
    create_verified_user(db, email=email, company_id=company.id, is_admin=True)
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
        return r.json()["id"]

    ar = account("1100", "Receivable", "asset", True)
    bank = account("1010", "Bank", "asset")
    income = account("4190", "Subscriptions", "income")

    def journal(name, code, jtype, debit, credit):
        r = client.post(
            "/accounting/journals",
            headers=h,
            json={
                "name": name,
                "code": code,
                "type": jtype,
                "default_debit_account_id": debit,
                "default_credit_account_id": credit,
            },
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    sales = journal("Subscriptions", "SUB", "sales", ar, income)
    bank_journal = journal("Bank", "BNK", "bank", bank, bank)

    settings = accounts.get_settings(db)
    before = (
        settings.billing_company_id,
        settings.income_account_id,
        settings.journal_id,
        settings.invoice_days_before,
    )
    settings.billing_company_id = company.id
    settings.income_account_id = uuid.UUID(income)
    settings.journal_id = uuid.UUID(sales)
    settings.invoice_days_before = 14
    db.commit()
    yield SimpleNamespace(
        company=company, headers=h, bank=uuid.UUID(bank_journal), sales=uuid.UUID(sales)
    )
    db.rollback()
    settings = accounts.get_settings(db)
    (
        settings.billing_company_id,
        settings.income_account_id,
        settings.journal_id,
        settings.invoice_days_before,
    ) = before
    db.commit()


@pytest.fixture(autouse=True)
def no_invoice_emails():
    with patch("api.v1.tenants.billing.queue_email") as queued:
        yield queued


def _today(db, school):
    return accounts.today_for(db, school.id)


def _rows(db, account):
    db.expire_all()
    return (
        db.query(TntInvoice)
        .filter(TntInvoice.account_id == account.id)
        .order_by(TntInvoice.period_start)
        .all()
    )


def _pay(db, books, row, amount=None):
    invoice = db.get(Invoice, row.invoice_id)
    accounting.register_payment(
        db,
        PaymentCreate(
            partner_id=invoice.partner_id,
            journal_id=books.bank,
            invoice_id=invoice.id,
            date=invoice.date,
            amount=amount if amount is not None else invoice.amount_residual,
            currency=invoice.currency,
            ref=f"bank {uuid.uuid4().hex[:6]}",
        ),
        company_id=books.company.id,
    )


# ── Issuing ───────────────────────────────────────────────────────────────────


def test_no_invoice_until_the_window(db, school, plan, books):
    account = put_on(
        db, school, plan, covered_until=_today(db, school) + timedelta(days=40)
    )
    lifecycle.run(db, account_ids=[account.id])
    assert _rows(db, account) == []


def test_the_invoice_is_issued_once_in_the_window(
    db, school, plan, books, monkeypatch, no_invoice_emails
):
    monkeypatch.setattr(
        "api.v1.tenants.limits.count_students", lambda db, school_id: 12
    )
    today = _today(db, school)
    account = put_on(
        db,
        school,
        plan,
        state=AccountState.trial,
        covered_until=today + timedelta(days=10),
    )
    lifecycle.run(db, account_ids=[account.id])
    lifecycle.run(db, account_ids=[account.id])
    rows = _rows(db, account)
    assert len(rows) == 1
    row = rows[0]
    invoice = db.get(Invoice, row.invoice_id)
    assert invoice.company_id == books.company.id
    assert invoice.status == InvoiceStatus.posted
    # 100 base + 12 students × 5
    assert invoice.amount_total == Decimal("160.00")
    assert row.students == 12
    assert row.period_start == today + timedelta(days=11)
    assert invoice.due_date == today + timedelta(days=10)
    assert no_invoice_emails.call_count == 1
    db.refresh(account)
    assert account.customer_partner_id == invoice.partner_id
    events = [
        e.kind for e in db.query(TntEvent).filter(TntEvent.account_id == account.id)
    ]
    assert "invoice" in events


def test_free_plans_and_held_schools_get_no_invoice(db, school, plan, books):
    today = _today(db, school)
    held = put_on(db, school, plan, covered_until=today + timedelta(days=3))
    held.held = True
    db.commit()
    lifecycle.run(db, account_ids=[held.id])
    assert _rows(db, held) == []
    held.held = False
    plan.base_price = 0
    plan.per_student_price = 0
    db.commit()
    lifecycle.run(db, account_ids=[held.id])
    assert _rows(db, held) == []


def test_nothing_is_issued_while_billing_isnt_set_up(db, school, plan, books):
    settings = accounts.get_settings(db)
    settings.journal_id = None
    db.commit()
    account = put_on(
        db, school, plan, covered_until=_today(db, school) + timedelta(days=3)
    )
    lifecycle.run(db, account_ids=[account.id])
    assert _rows(db, account) == []
    assert any("sales journal" in p for p in billing.billing_problems(db))


def test_a_cancelled_invoice_is_issued_again(db, school, plan, books):
    account = put_on(
        db, school, plan, covered_until=_today(db, school) + timedelta(days=3)
    )
    lifecycle.run(db, account_ids=[account.id])
    [row] = _rows(db, account)
    accounting.cancel_invoice(
        db,
        row.invoice_id,
        ResetOrCancelInput(reason="Wrong count."),
        company_id=books.company.id,
    )
    lifecycle.run(db, account_ids=[account.id])
    rows = _rows(db, account)
    assert len(rows) == 1 and rows[0].invoice_id != row.invoice_id


# ── Paying ────────────────────────────────────────────────────────────────────


def test_paying_extends_the_cover_and_ends_the_trial(db, school, plan, books):
    today = _today(db, school)
    account = put_on(
        db,
        school,
        plan,
        state=AccountState.trial,
        covered_until=today + timedelta(days=5),
    )
    lifecycle.run(db, account_ids=[account.id])
    [row] = _rows(db, account)
    _pay(db, books, row, amount=Decimal("40.00"))
    lifecycle.run(db, account_ids=[account.id])
    db.refresh(account)
    assert account.covered_until == today + timedelta(days=5), (
        "partly paid: nothing yet"
    )
    [row] = _rows(db, account)
    _pay(db, books, row)
    lifecycle.run(db, account_ids=[account.id])
    db.refresh(account)
    [row] = _rows(db, account)
    assert row.applied_at is not None
    assert account.covered_until == row.period_end
    assert account.state == AccountState.active


def test_a_read_only_school_works_again_when_paid(db, school, plan, books):
    today = _today(db, school)
    account = put_on(
        db,
        school,
        plan,
        state=AccountState.trial,
        covered_until=today - timedelta(days=3),
    )
    lifecycle.run(db, account_ids=[account.id])
    db.refresh(account)
    assert account.state == AccountState.read_only
    [row] = _rows(db, account)
    assert row.period_start == today, "a lapsed trial's first period starts today"
    _pay(db, books, row)
    lifecycle.run(db, account_ids=[account.id])
    db.refresh(account)
    assert account.state == AccountState.active
    assert account.covered_until == row.period_end


def test_closing_keeps_unpaid_invoices_for_a_return(db, school, plan, books, operator):
    """Closing never cancels an invoice (decided 2026-12-21): it stays open in
    the billing company's books, a payment made while closed waits, and
    reopening applies it."""
    user, _ = operator
    today = _today(db, school)
    account = put_on(
        db,
        school,
        plan,
        state=AccountState.trial,
        covered_until=today + timedelta(days=5),
    )
    lifecycle.run(db, account_ids=[account.id])
    [row] = _rows(db, account)
    closing.close(db, account, reason="Leaving.", actor_id=user.id)
    db.expire_all()
    assert db.get(Invoice, row.invoice_id).status == InvoiceStatus.posted
    assert billing.is_paid(db.get(Invoice, row.invoice_id)) is False

    _pay(db, books, row)
    lifecycle.run(db, account_ids=[account.id])
    [row] = _rows(db, account)
    assert row.applied_at is None, "a closed school is left alone"

    account = db.get(type(account), account.id)
    closing.reopen(db, account, reason="Back.", actor_id=user.id)
    db.refresh(account)
    [row] = _rows(db, account)
    assert row.applied_at is not None
    assert account.covered_until == row.period_end
    assert account.state == AccountState.active


def test_operator_issue_now_and_check(client, db, school, plan, books, operator):
    _, headers = operator
    account = put_on(
        db, school, plan, covered_until=_today(db, school) + timedelta(days=200)
    )
    r = client.post(f"/tenants/operator/schools/{account.id}/invoice", headers=headers)
    assert r.status_code == 200, r.text
    detail = r.json()
    assert len(detail["invoices"]) == 1 and detail["invoices"][0]["status"] == "open"
    again = client.post(
        f"/tenants/operator/schools/{account.id}/invoice", headers=headers
    )
    assert again.status_code == 409
    pdf = client.get(
        f"/tenants/operator/schools/{account.id}/invoices/{detail['invoices'][0]['id']}/pdf",
        headers=headers,
    )
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"


# ── The school's side ─────────────────────────────────────────────────────────


def test_the_school_sees_its_invoices_and_bank_details(
    client, db, school, school_admin, plan, books
):
    _, headers = school_admin
    books.company.bank_name = "Ecobank"
    books.company.bank_account_number = "0012345"
    db.commit()
    account = put_on(
        db, school, plan, covered_until=_today(db, school) + timedelta(days=3)
    )
    lifecycle.run(db, account_ids=[account.id])
    body = client.get("/tenants/my", headers=headers).json()
    assert [i["status"] for i in body["invoices"]] == ["open"]
    assert body["invoices"][0]["can_pay"] is False, "no gateway set up"
    assert body["can_pay_online"] is False
    assert body["bank_details"]["bank_name"] == "Ecobank"
    pdf = client.get(
        f"/tenants/my/invoices/{body['invoices'][0]['id']}/pdf", headers=headers
    )
    assert pdf.status_code == 200
    pay = client.post(
        f"/tenants/my/invoices/{body['invoices'][0]['id']}/pay", headers=headers
    )
    assert pay.status_code == 409


def test_another_schools_invoice_is_not_found(client, db, school, plan, books):
    account = put_on(
        db, school, plan, covered_until=_today(db, school) + timedelta(days=3)
    )
    lifecycle.run(db, account_ids=[account.id])
    [row] = _rows(db, account)
    other = Company(company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.commit()
    accounts.account_for(db, other.id)
    stranger = create_verified_user(db, company_id=other.id, is_admin=True)
    r = client.get(
        f"/tenants/my/invoices/{row.id}/pdf", headers=bearer_for_email(stranger.email)
    )
    assert r.status_code == 404


def test_a_plan_change_waits_for_the_next_period_and_reissues(
    client, db, school, school_admin, plan, books
):
    _, headers = school_admin
    bigger = TntPlan(
        code=f"B{uuid.uuid4().hex[:6]}",
        name="Bigger",
        period_months=12,
        trial_days=0,
        base_price=300,
        public=True,
    )
    hidden = TntPlan(
        code=f"H{uuid.uuid4().hex[:6]}",
        name="Hidden",
        period_months=12,
        trial_days=0,
        base_price=1,
    )
    db.add_all([bigger, hidden])
    db.commit()
    try:
        today = _today(db, school)
        account = put_on(db, school, plan, covered_until=today + timedelta(days=3))
        lifecycle.run(db, account_ids=[account.id])
        [old] = _rows(db, account)
        old_invoice_id = old.invoice_id

        r = client.put(
            "/tenants/my/plan", headers=headers, json={"plan_id": str(hidden.id)}
        )
        assert r.status_code == 422
        r = client.put(
            "/tenants/my/plan", headers=headers, json={"plan_id": str(bigger.id)}
        )
        assert r.status_code == 200, r.text
        assert r.json()["next_plan"]["id"] == str(bigger.id)
        assert r.json()["plan"]["id"] == str(plan.id)
        db.expire_all()
        assert db.get(Invoice, old_invoice_id).status == InvoiceStatus.cancelled

        lifecycle.run(db, account_ids=[account.id])
        [new] = _rows(db, account)
        assert new.plan_id == bigger.id
        assert db.get(Invoice, new.invoice_id).amount_total == Decimal("300.00")
        _pay(db, books, new)
        lifecycle.run(db, account_ids=[account.id])
        db.refresh(account)
        assert account.plan_id == plan.id, "the paid period hasn't started yet"

        with patch("api.v1.tenants.lifecycle.today_for", return_value=new.period_start):
            lifecycle.run(db, account_ids=[account.id])
        db.refresh(account)
        assert account.plan_id == bigger.id and account.next_plan_id is None
    finally:
        db.rollback()
        db.query(TntInvoice).filter(
            TntInvoice.plan_id.in_([bigger.id, hidden.id])
        ).update({TntInvoice.plan_id: None})
        from api.v1.tenants.models import TntAccount

        db.query(TntAccount).filter(
            TntAccount.plan_id.in_([bigger.id, hidden.id])
        ).update({TntAccount.plan_id: plan.id})
        db.query(TntAccount).filter(
            TntAccount.next_plan_id.in_([bigger.id, hidden.id])
        ).update({TntAccount.next_plan_id: None})
        db.query(TntPlan).filter(TntPlan.id.in_([bigger.id, hidden.id])).delete()
        db.commit()


def test_on_trial_a_plan_change_is_at_once(
    client, db, school, school_admin, plan, books
):
    _, headers = school_admin
    other = TntPlan(
        code=f"O{uuid.uuid4().hex[:6]}",
        name="Other",
        period_months=6,
        trial_days=0,
        base_price=50,
        public=True,
    )
    db.add(other)
    db.commit()
    try:
        put_on(
            db,
            school,
            plan,
            state=AccountState.trial,
            covered_until=_today(db, school) + timedelta(days=20),
        )
        r = client.put(
            "/tenants/my/plan", headers=headers, json={"plan_id": str(other.id)}
        )
        assert r.status_code == 200, r.text
        assert r.json()["plan"]["id"] == str(other.id) and r.json()["next_plan"] is None
    finally:
        from api.v1.tenants.models import TntAccount

        db.rollback()
        db.query(TntAccount).filter(TntAccount.plan_id == other.id).update(
            {TntAccount.plan_id: plan.id}
        )
        db.query(TntPlan).filter(TntPlan.id == other.id).delete()
        db.commit()


# ── Online ────────────────────────────────────────────────────────────────────


def _txn(account, row, amount, company_id, reference=None):
    return SimpleNamespace(
        id=uuid.uuid4(),
        company_id=company_id,
        amount=Decimal(amount),
        currency="GHS",
        reference=reference or f"SUB{uuid.uuid4().hex[:8].upper()}",
        paid_at=datetime.now(UTC),
        context={"account_id": str(account.id), "tnt_invoice_id": str(row.id)},
        credit_payment_id=None,
        refund_amount=None,
        credit_amount=None,
    )


def test_an_online_payment_pays_the_invoice_and_holds_the_rest(db, school, plan, books):
    opay = opay_settings(db, books.company.id)
    opay.journal_id = books.bank
    db.commit()
    today = _today(db, school)
    account = put_on(
        db,
        school,
        plan,
        state=AccountState.trial,
        covered_until=today + timedelta(days=5),
    )
    lifecycle.run(db, account_ids=[account.id])
    [row] = _rows(db, account)
    owed = db.get(Invoice, row.invoice_id).amount_residual

    txn = _txn(account, row, owed + Decimal("10.00"), books.company.id)
    booking = billing.book_subscription_payment(db, txn)
    assert booking.credit_amount == Decimal("10.00")
    assert booking.credit_payment_id is not None
    db.expire_all()
    assert billing.is_paid(db.get(Invoice, row.invoice_id))
    db.refresh(account)
    assert account.state == AccountState.active
    assert account.covered_until == row.period_end

    # The same transaction booked again (a retry) pays nothing twice.
    again = billing.book_subscription_payment(db, txn)
    assert again.credit_amount == Decimal("10.00")


def test_subscription_is_a_registered_purpose():
    from api.v1.online_payments.purposes import get_purpose

    assert get_purpose("subscription") is not None


def test_settings_offer_the_billing_companys_accounts(client, db, operator, books):
    _, headers = operator
    body = client.get("/tenants/operator/settings", headers=headers).json()
    assert str(books.sales) in [j["id"] for j in body["sales_journals"]]
    assert body["billing_problems"] == []
    r = client.put(
        "/tenants/operator/settings",
        headers=headers,
        json={
            **{
                k: body[k]
                for k in (
                    "billing_company_id",
                    "signup_enabled",
                    "default_plan_id",
                    "grace_days",
                    "read_only_days",
                    "delete_after_days",
                    "invoice_days_before",
                    "income_account_id",
                )
            },
            "journal_id": str(uuid.uuid4()),
        },
    )
    assert r.status_code == 422
    assert "journal_id" in r.json()["details"]["fields"]


def test_the_billing_company_is_locked_once_invoices_exist(
    client, db, school, plan, books, operator
):
    _, headers = operator
    account = put_on(
        db, school, plan, covered_until=_today(db, school) + timedelta(days=3)
    )
    lifecycle.run(db, account_ids=[account.id])
    assert _rows(db, account)
    body = client.get("/tenants/operator/settings", headers=headers).json()
    assert body["billing_company_locked"] is True
    other = Company(company_name=f"Other Co {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.commit()
    keys = (
        "signup_enabled",
        "default_plan_id",
        "grace_days",
        "read_only_days",
        "delete_after_days",
        "invoice_days_before",
    )
    r = client.put(
        "/tenants/operator/settings",
        headers=headers,
        json={
            **{k: body[k] for k in keys},
            "billing_company_id": str(other.id),
            "income_account_id": None,
            "journal_id": None,
        },
    )
    assert r.status_code == 422
    assert "billing_company_id" in r.json()["details"]["fields"]
    # The same company saves as before.
    r = client.put(
        "/tenants/operator/settings",
        headers=headers,
        json={
            **{k: body[k] for k in keys},
            "billing_company_id": body["billing_company_id"],
            "income_account_id": body["income_account_id"],
            "journal_id": body["journal_id"],
        },
    )
    assert r.status_code == 200, r.text


def test_choosing_the_current_plan_again_drops_the_change(
    client, db, school, school_admin, plan
):
    _, headers = school_admin
    bigger = TntPlan(
        code=f"B{uuid.uuid4().hex[:6]}",
        name="Bigger",
        period_months=12,
        trial_days=0,
        base_price=300,
        public=True,
    )
    db.add(bigger)
    db.commit()
    try:
        account = put_on(
            db, school, plan, covered_until=_today(db, school) + timedelta(days=60)
        )
        r = client.put(
            "/tenants/my/plan", headers=headers, json={"plan_id": str(bigger.id)}
        )
        assert r.json()["next_plan"]["id"] == str(bigger.id)
        r = client.put(
            "/tenants/my/plan", headers=headers, json={"plan_id": str(plan.id)}
        )
        assert r.status_code == 200, r.text
        assert r.json()["next_plan"] is None
        assert any(
            e["body"] == f"The plan stays {plan.name}: the change to Bigger is off."
            for e in r.json()["events"]
        )
        db.refresh(account)
        assert account.next_plan_id is None
    finally:
        db.rollback()
        from api.v1.tenants.models import TntAccount

        db.query(TntAccount).filter(TntAccount.next_plan_id == bigger.id).update(
            {TntAccount.next_plan_id: None}
        )
        db.query(TntPlan).filter(TntPlan.id == bigger.id).delete()
        db.commit()


def test_the_invoice_email_carries_the_pdf(
    db, school, school_admin, plan, books, no_invoice_emails
):
    account = put_on(
        db, school, plan, covered_until=_today(db, school) + timedelta(days=3)
    )
    lifecycle.run(db, account_ids=[account.id])
    [row] = _rows(db, account)
    with patch("core.mail_engines.send_email") as send:
        sent = billing.send_invoice_email(db, row.id)
    assert sent == 1
    kwargs = send.call_args.kwargs
    assert kwargs["attachments"][0]["filename"].endswith(".pdf")
    assert "invoice" in kwargs["subject"].lower()
    with patch("core.mail_engines.send_email") as send:
        assert billing.send_invoice_email(db, row.id) == 0, "sent once"
