"""Tests for payment registration:

Invoice payment (out_invoice):  DR Cash/Bank / CR Accounts Receivable
Bill payment    (in_invoice):   DR Accounts Payable / CR Cash/Bank

Partial payment → invoice stays 'posted'
Full payment    → invoice becomes 'paid'
"""

import uuid
from decimal import Decimal

import pytest

from tests.api.v1.accounting.conftest import make_bill_payload, make_invoice_payload
from tests.helpers.users import bearer_for_email, create_verified_user

# ── Helpers ───────────────────────────────────────────────────────────────────


@pytest.fixture
def acct_only_user_headers(db, acct_company):
    """A user holding exactly ('accounting', 'Accounting User') -- no admin
    bypass, no other grant -- so a test against it proves the permission
    gate is this specific right, not just "any authenticated user"."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"acct_restricted_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, password="TestPassword123!")
    user.company_id = acct_company.id

    group = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "accounting",
            SecurityGroup.name == "Accounting User",
        )
        .first()
    )
    assert group is not None, "('accounting', 'Accounting User') should be auto-synced"
    db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=acct_company.id))
    db.commit()
    return bearer_for_email(email)


def _make_posted_invoice(
    client, headers, coa, default_journals, default_partner, amount=500.0
):
    payload = make_invoice_payload(
        default_partner.id,
        default_journals["SAJ"]["id"],
        coa["4000"]["id"],
        amount=amount,
    )
    inv = client.post("/accounting/invoices", json=payload, headers=headers).json()
    return client.post(f"/accounting/invoices/{inv['id']}/post", headers=headers).json()


def _make_posted_bill(
    client, headers, coa, default_journals, default_partner, amount=300.0
):
    payload = make_bill_payload(
        default_partner.id,
        default_journals["PURCH"]["id"],
        coa["5000"]["id"],
        amount=amount,
    )
    bill = client.post("/accounting/bills", json=payload, headers=headers).json()
    return client.post(f"/accounting/bills/{bill['id']}/post", headers=headers).json()


def _pay(
    client,
    headers,
    partner_id,
    journal_id,
    amount,
    invoice_id=None,
    credit_account_id=None,
):
    payload = {
        "partner_id": str(partner_id),
        "journal_id": journal_id,
        "date": "2026-04-01",
        "amount": amount,
        "currency": "USD",
    }
    if invoice_id:
        payload["invoice_id"] = invoice_id
    if credit_account_id:
        payload["credit_account_id"] = credit_account_id
    r = client.post("/accounting/payments", json=payload, headers=headers)
    return r


# ── Invoice payments ──────────────────────────────────────────────────────────


class TestInvoicePayment:
    def test_full_payment_marks_invoice_paid(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=500.0,
        )
        r = _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            500.0,
            invoice_id=inv["id"],
        )
        assert r.status_code == 201

        updated = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_user_headers
        ).json()
        assert updated["status"] == "paid"
        assert Decimal(updated["amount_residual"]) == Decimal("0.000000")

    def test_partial_payment_keeps_invoice_posted(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=600.0,
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            200.0,
            invoice_id=inv["id"],
        )

        updated = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_user_headers
        ).json()
        assert updated["status"] == "posted"
        assert Decimal(updated["amount_residual"]) == Decimal("400.000000")

    def test_payment_journal_entry_dr_bank_cr_ar(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=250.0,
        )
        pay_r = _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            250.0,
            invoice_id=inv["id"],
        )
        assert pay_r.status_code == 201
        payment = pay_r.json()

        lines = client.get(
            f"/accounting/journal-entries/{payment['move_id']}",
            headers=acct_user_headers,
        ).json()["lines"]

        debit_lines = [ln for ln in lines if Decimal(ln["debit"]) > 0]
        credit_lines = [ln for ln in lines if Decimal(ln["credit"]) > 0]

        # DR Bank
        assert len(debit_lines) == 1
        assert debit_lines[0]["account_id"] == coa["1010"]["id"]

        # CR Accounts Receivable
        assert len(credit_lines) == 1
        assert credit_lines[0]["account_id"] == coa["1100"]["id"]

    def test_multiple_partial_payments_accumulate(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=300.0,
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            100.0,
            invoice_id=inv["id"],
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            100.0,
            invoice_id=inv["id"],
        )

        updated = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_user_headers
        ).json()
        assert Decimal(updated["amount_residual"]) == Decimal("100.000000")
        assert updated["status"] == "posted"

    def test_payment_amount_stored(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        r = _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            123.45,
            invoice_id=inv["id"],
        )
        assert r.status_code == 201
        assert Decimal(r.json()["amount"]) == Decimal("123.45")

    def test_payment_state_is_posted(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        r = _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        )
        assert r.json()["state"] == "posted"


# ── Bill payments ─────────────────────────────────────────────────────────────


class TestBillPayment:
    def test_full_bill_payment_marks_paid(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _make_posted_bill(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=400.0,
        )
        r = _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            400.0,
            invoice_id=bill["id"],
        )
        assert r.status_code == 201

        updated = client.get(
            f"/accounting/bills/{bill['id']}", headers=acct_user_headers
        ).json()
        assert updated["status"] == "paid"
        assert Decimal(updated["amount_residual"]) == Decimal("0.000000")

    def test_bill_payment_journal_entry_dr_ap_cr_bank(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _make_posted_bill(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=350.0,
        )
        pay_r = _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            350.0,
            invoice_id=bill["id"],
        )
        assert pay_r.status_code == 201
        payment = pay_r.json()

        lines = client.get(
            f"/accounting/journal-entries/{payment['move_id']}",
            headers=acct_user_headers,
        ).json()["lines"]

        debit_lines = [ln for ln in lines if Decimal(ln["debit"]) > 0]
        credit_lines = [ln for ln in lines if Decimal(ln["credit"]) > 0]

        # DR Accounts Payable
        assert len(debit_lines) == 1
        assert debit_lines[0]["account_id"] == coa["2000"]["id"]

        # CR Bank
        assert len(credit_lines) == 1
        assert credit_lines[0]["account_id"] == coa["1010"]["id"]

    def test_partial_bill_payment_keeps_posted(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _make_posted_bill(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=500.0,
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            200.0,
            invoice_id=bill["id"],
        )

        updated = client.get(
            f"/accounting/bills/{bill['id']}", headers=acct_user_headers
        ).json()
        assert updated["status"] == "posted"
        assert Decimal(updated["amount_residual"]) == Decimal("300.000000")


# ── Standalone payment (no invoice) ──────────────────────────────────────────


class TestStandalonePayment:
    def test_standalone_payment_with_explicit_credit_account(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        r = _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            75.0,
            credit_account_id=coa["1100"]["id"],
        )
        assert r.status_code == 201
        assert r.json()["invoice_id"] is None
        assert r.json()["state"] == "posted"

    def test_standalone_payment_without_credit_account_rejected(
        self, client, acct_user_headers, default_journals, default_partner
    ):
        r = _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            75.0,
        )
        # No invoice_id and no credit_account_id — must fail
        assert r.status_code == 422


# ── Validation errors ─────────────────────────────────────────────────────────


class TestPaymentValidation:
    def test_pay_draft_invoice_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = make_invoice_payload(
            default_partner.id, default_journals["SAJ"]["id"], coa["4000"]["id"]
        )
        draft = client.post(
            "/accounting/invoices", json=payload, headers=acct_user_headers
        ).json()

        r = _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            100.0,
            invoice_id=draft["id"],
        )
        assert r.status_code == 409

    def test_partner_mismatch_rejected(
        self,
        client,
        db,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        from api.v1.partners.models import Partner

        other = Partner(
            id=uuid.uuid4(),
            company_id=acct_company.id,
            name="Other Partner",
            partner_type="company",
        )
        db.add(other)
        db.commit()

        inv = _make_posted_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        r = _pay(
            client,
            acct_user_headers,
            other.id,
            default_journals["BNK"]["id"],
            100.0,
            invoice_id=inv["id"],
        )
        assert r.status_code == 422
        assert "partner" in r.json()["message"].lower()

    def test_pay_fully_paid_invoice_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=100.0,
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            100.0,
            invoice_id=inv["id"],
        )

        r2 = _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            1.0,
            invoice_id=inv["id"],
        )
        assert r2.status_code == 409

    def test_zero_amount_rejected(
        self, client, acct_user_headers, default_journals, default_partner
    ):
        r = client.post(
            "/accounting/payments",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["BNK"]["id"],
                "date": "2026-04-01",
                "amount": 0,
            },
            headers=acct_user_headers,
        )
        assert r.status_code == 422

    def test_nonexistent_journal_rejected(
        self, client, acct_user_headers, default_partner
    ):
        r = client.post(
            "/accounting/payments",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": str(uuid.uuid4()),
                "date": "2026-04-01",
                "amount": 100.0,
            },
            headers=acct_user_headers,
        )
        assert r.status_code == 404

    def test_unauthenticated_rejected(self, client, default_journals, default_partner):
        r = client.post(
            "/accounting/payments",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["BNK"]["id"],
                "date": "2026-04-01",
                "amount": 50.0,
            },
        )
        assert r.status_code == 401


# ── Payment list & get ────────────────────────────────────────────────────────


class TestPaymentListGet:
    def test_list_returns_paginated(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        r = client.get("/accounting/payments", headers=acct_user_headers)
        assert r.status_code == 200
        body = r.json()
        assert "items" in body
        assert "total" in body

    def test_filter_by_partner(self, client, acct_user_headers, default_partner):
        r = client.get(
            f"/accounting/payments?partner_id={default_partner.id}",
            headers=acct_user_headers,
        )
        assert r.status_code == 200
        for item in r.json()["items"]:
            assert item["partner_id"] == str(default_partner.id)

    def test_get_payment_by_id(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        pay = _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()

        r = client.get(f"/accounting/payments/{pay['id']}", headers=acct_user_headers)
        assert r.status_code == 200
        assert r.json()["id"] == pay["id"]

    def test_get_nonexistent_payment_404(self, client, acct_user_headers):
        r = client.get(
            f"/accounting/payments/{uuid.uuid4()}", headers=acct_user_headers
        )
        assert r.status_code == 404


# ── Cancel payment ────────────────────────────────────────────────────────────


class TestCancelPayment:
    def test_cancelling_a_full_payment_reopens_the_invoice(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client,
            acct_admin_headers,
            coa,
            default_journals,
            default_partner,
            amount=500.0,
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            500.0,
            invoice_id=inv["id"],
        ).json()

        paid = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_admin_headers
        ).json()
        assert paid["status"] == "paid"

        r = client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": "Bounced check."},
            headers=acct_admin_headers,
        )
        assert r.status_code == 200, r.text
        cancelled = r.json()
        assert cancelled["state"] == "cancelled"
        assert cancelled["move_id"] is None

        reopened = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_admin_headers
        ).json()
        assert reopened["status"] == "posted"
        assert Decimal(reopened["amount_residual"]) == Decimal("500.000000")

    def test_cancelling_a_partial_payment_restores_the_remaining_balance(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client,
            acct_admin_headers,
            coa,
            default_journals,
            default_partner,
            amount=600.0,
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            200.0,
            invoice_id=inv["id"],
        ).json()

        r = client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": "Entered against the wrong invoice."},
            headers=acct_admin_headers,
        )
        assert r.status_code == 200, r.text

        reopened = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_admin_headers
        ).json()
        assert reopened["status"] == "posted"
        assert Decimal(reopened["amount_residual"]) == Decimal("600.000000")

    def test_cannot_cancel_an_already_cancelled_payment(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()

        first = client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": "Mistake."},
            headers=acct_admin_headers,
        )
        assert first.status_code == 200, first.text

        second = client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": "Mistake, again."},
            headers=acct_admin_headers,
        )
        assert second.status_code == 409

    def test_cancel_requires_a_reason(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()

        r = client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": ""},
            headers=acct_admin_headers,
        )
        assert r.status_code == 422

    def test_cancelling_a_standalone_payment_needs_no_invoice(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            75.0,
            credit_account_id=coa["4000"]["id"],
        ).json()

        r = client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": "Duplicate entry."},
            headers=acct_admin_headers,
        )
        assert r.status_code == 200, r.text
        assert r.json()["state"] == "cancelled"

    def test_cancel_requires_delete_permission(
        self,
        client,
        acct_admin_headers,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
    ):
        inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()

        r = client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": "Not allowed."},
            headers=acct_user_headers,
        )
        assert r.status_code == 403


# ── Delete payment ────────────────────────────────────────────────────────────


class TestDeletePayment:
    def test_cannot_delete_a_posted_payment(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()

        r = client.delete(
            f"/accounting/payments/{pay['id']}", headers=acct_admin_headers
        )
        assert r.status_code == 409

    def test_deleting_a_cancelled_payment_removes_it(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()
        client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": "Wrong amount."},
            headers=acct_admin_headers,
        )

        r = client.delete(
            f"/accounting/payments/{pay['id']}", headers=acct_admin_headers
        )
        assert r.status_code == 204, r.text

        gone = client.get(
            f"/accounting/payments/{pay['id']}", headers=acct_admin_headers
        )
        assert gone.status_code == 404

    def test_deleting_a_standalone_cancelled_payment_needs_no_invoice(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            75.0,
            credit_account_id=coa["4000"]["id"],
        ).json()
        client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": "Duplicate entry."},
            headers=acct_admin_headers,
        )

        r = client.delete(
            f"/accounting/payments/{pay['id']}", headers=acct_admin_headers
        )
        assert r.status_code == 204, r.text

    def test_delete_requires_delete_permission(
        self,
        client,
        acct_admin_headers,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
    ):
        inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()
        client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": "Mistake."},
            headers=acct_admin_headers,
        )

        r = client.delete(
            f"/accounting/payments/{pay['id']}", headers=acct_user_headers
        )
        assert r.status_code == 403

    def test_delete_nonexistent_payment_404(self, client, acct_admin_headers):
        r = client.delete(
            f"/accounting/payments/{uuid.uuid4()}", headers=acct_admin_headers
        )
        assert r.status_code == 404


# ── Unreconcile payment ───────────────────────────────────────────────────────


class TestUnreconcilePayment:
    def test_registering_against_an_invoice_marks_it_reconciled(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()
        assert pay["is_reconciled"] is True

    def test_standalone_payment_is_not_reconciled(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            75.0,
            credit_account_id=coa["4000"]["id"],
        ).json()
        assert pay["is_reconciled"] is False

    def test_unreconciling_reopens_the_invoice_and_frees_the_payment(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client,
            acct_admin_headers,
            coa,
            default_journals,
            default_partner,
            amount=500.0,
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            500.0,
            invoice_id=inv["id"],
        ).json()

        paid = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_admin_headers
        ).json()
        assert paid["status"] == "paid"

        r = client.post(
            f"/accounting/payments/{pay['id']}/unreconcile",
            json={"reason": "Applied to the wrong invoice."},
            headers=acct_admin_headers,
        )
        assert r.status_code == 200, r.text
        freed = r.json()
        assert freed["state"] == "posted"
        assert freed["is_reconciled"] is False
        assert freed["invoice_id"] is None
        assert freed["move_id"] is not None  # the entry stays; only the match goes

        reopened = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_admin_headers
        ).json()
        assert reopened["status"] == "posted"
        assert Decimal(reopened["amount_residual"]) == Decimal("500.000000")

    def test_unreconciled_payment_can_be_applied_to_a_different_invoice(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        first_inv = _make_posted_invoice(
            client,
            acct_admin_headers,
            coa,
            default_journals,
            default_partner,
            amount=200.0,
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            200.0,
            invoice_id=first_inv["id"],
        ).json()
        client.post(
            f"/accounting/payments/{pay['id']}/unreconcile",
            json={"reason": "Wrong invoice."},
            headers=acct_admin_headers,
        )

        second_inv = _make_posted_invoice(
            client,
            acct_admin_headers,
            coa,
            default_journals,
            default_partner,
            amount=200.0,
        )
        candidates = client.get(
            f"/accounting/invoices/{second_inv['id']}/outstanding",
            headers=acct_admin_headers,
        ).json()
        mine = next(c for c in candidates if c["move_id"] == pay["move_id"])

        applied = client.post(
            f"/accounting/invoices/{second_inv['id']}/outstanding/apply",
            json={"line_ids": [mine["line_id"]]},
            headers=acct_admin_headers,
        )
        assert applied.status_code == 200, applied.text
        assert applied.json()["status"] == "paid"

    def test_cannot_unreconcile_a_payment_that_isnt_reconciled(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            75.0,
            credit_account_id=coa["4000"]["id"],
        ).json()

        r = client.post(
            f"/accounting/payments/{pay['id']}/unreconcile",
            json={"reason": "Nothing to undo."},
            headers=acct_admin_headers,
        )
        assert r.status_code == 409

    def test_cannot_unreconcile_a_cancelled_payment(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()
        client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": "Mistake."},
            headers=acct_admin_headers,
        )

        r = client.post(
            f"/accounting/payments/{pay['id']}/unreconcile",
            json={"reason": "Can't undo a cancelled one."},
            headers=acct_admin_headers,
        )
        assert r.status_code == 409

    def test_unreconcile_requires_a_reason(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()

        r = client.post(
            f"/accounting/payments/{pay['id']}/unreconcile",
            json={"reason": ""},
            headers=acct_admin_headers,
        )
        assert r.status_code == 422

    def test_unreconcile_requires_permission(
        self,
        client,
        acct_admin_headers,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
    ):
        inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()

        r = client.post(
            f"/accounting/payments/{pay['id']}/unreconcile",
            json={"reason": "Not allowed."},
            headers=acct_user_headers,
        )
        assert r.status_code == 403


# ── Reconcile payment ─────────────────────────────────────────────────────────


class TestReconcilePayment:
    def test_reconciling_a_freed_payment_against_the_same_invoice(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client,
            acct_admin_headers,
            coa,
            default_journals,
            default_partner,
            amount=500.0,
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            500.0,
            invoice_id=inv["id"],
        ).json()
        client.post(
            f"/accounting/payments/{pay['id']}/unreconcile",
            json={"reason": "Testing the round trip."},
            headers=acct_admin_headers,
        )

        r = client.post(
            f"/accounting/payments/{pay['id']}/reconcile",
            json={"invoice_id": inv["id"]},
            headers=acct_admin_headers,
        )
        assert r.status_code == 200, r.text
        reconciled = r.json()
        assert reconciled["is_reconciled"] is True
        assert reconciled["invoice_id"] == inv["id"]
        assert reconciled["state"] == "posted"

        paid = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_admin_headers
        ).json()
        assert paid["status"] == "paid"

    def test_reconciling_a_freed_payment_against_a_different_invoice(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        first_inv = _make_posted_invoice(
            client,
            acct_admin_headers,
            coa,
            default_journals,
            default_partner,
            amount=200.0,
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            200.0,
            invoice_id=first_inv["id"],
        ).json()
        client.post(
            f"/accounting/payments/{pay['id']}/unreconcile",
            json={"reason": "Wrong invoice."},
            headers=acct_admin_headers,
        )

        second_inv = _make_posted_invoice(
            client,
            acct_admin_headers,
            coa,
            default_journals,
            default_partner,
            amount=200.0,
        )
        r = client.post(
            f"/accounting/payments/{pay['id']}/reconcile",
            json={"invoice_id": second_inv["id"]},
            headers=acct_admin_headers,
        )
        assert r.status_code == 200, r.text
        assert r.json()["invoice_id"] == second_inv["id"]

        reopened_first = client.get(
            f"/accounting/invoices/{first_inv['id']}", headers=acct_admin_headers
        ).json()
        assert reopened_first["status"] == "posted"

        settled_second = client.get(
            f"/accounting/invoices/{second_inv['id']}", headers=acct_admin_headers
        ).json()
        assert settled_second["status"] == "paid"

    def test_a_standalone_payment_can_be_reconciled_directly(
        self,
        client,
        acct_admin_headers,
        acct_only_user_headers,
        coa,
        default_journals,
        default_partner,
    ):
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            75.0,
            credit_account_id=coa["1100"]["id"],
        ).json()
        assert pay["is_reconciled"] is False

        inv = _make_posted_invoice(
            client,
            acct_admin_headers,
            coa,
            default_journals,
            default_partner,
            amount=75.0,
        )

        # A plain "Accounting User" grant -- apply_outstanding only, no
        # unreconcile/delete -- proves reconcile is deliberately gated no
        # tighter than the invoice's own Outstanding Credits panel.
        r = client.post(
            f"/accounting/payments/{pay['id']}/reconcile",
            json={"invoice_id": inv["id"]},
            headers=acct_only_user_headers,
        )
        assert r.status_code == 200, r.text
        assert r.json()["is_reconciled"] is True

    def test_cannot_reconcile_an_already_reconciled_payment(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        first_inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 50.0
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=first_inv["id"],
        ).json()

        second_inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 50.0
        )
        r = client.post(
            f"/accounting/payments/{pay['id']}/reconcile",
            json={"invoice_id": second_inv["id"]},
            headers=acct_admin_headers,
        )
        assert r.status_code == 409

    def test_cannot_reconcile_a_cancelled_payment(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 50.0
        )
        pay = _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            invoice_id=inv["id"],
        ).json()
        client.post(
            f"/accounting/payments/{pay['id']}/cancel",
            json={"reason": "Mistake."},
            headers=acct_admin_headers,
        )

        other_inv = _make_posted_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 50.0
        )
        r = client.post(
            f"/accounting/payments/{pay['id']}/reconcile",
            json={"invoice_id": other_inv["id"]},
            headers=acct_admin_headers,
        )
        assert r.status_code == 409
