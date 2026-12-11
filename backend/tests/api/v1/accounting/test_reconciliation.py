"""Reconciliation engine: pure pairing, the service, and matching codes."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from api.v1.accounting import outstanding, reconciliation
from api.v1.accounting.models import AccountMoveLine
from tests.api.v1.accounting.conftest import make_bill_payload, make_invoice_payload

# ── Pure layer ────────────────────────────────────────────────────────────────


def _line(id_suffix: int, balance: Decimal, d: date = date(2026, 1, 1)):
    return reconciliation.PairingLine(
        id=uuid.UUID(int=id_suffix), balance=balance, date_maturity=None, date=d
    )


class TestPairLines:
    def test_one_to_one_exact_match(self):
        lines = [_line(1, Decimal("100")), _line(2, Decimal("-100"))]
        partials = reconciliation.pair_lines(lines)
        assert len(partials) == 1
        assert partials[0].amount == Decimal("100")
        assert partials[0].debit_line_id == lines[0].id
        assert partials[0].credit_line_id == lines[1].id

    def test_one_debit_many_credits(self):
        lines = [
            _line(1, Decimal("100")),
            _line(2, Decimal("-40")),
            _line(3, Decimal("-60")),
        ]
        partials = reconciliation.pair_lines(lines)
        assert sum((p.amount for p in partials), Decimal("0")) == Decimal("100")
        assert len(partials) == 2

    def test_many_debits_one_credit(self):
        lines = [
            _line(1, Decimal("30")),
            _line(2, Decimal("70")),
            _line(3, Decimal("-100")),
        ]
        partials = reconciliation.pair_lines(lines)
        assert sum((p.amount for p in partials), Decimal("0")) == Decimal("100")
        assert len(partials) == 2

    def test_leftover_residual_stays_open(self):
        lines = [_line(1, Decimal("150")), _line(2, Decimal("-100"))]
        partials = reconciliation.pair_lines(lines)
        assert len(partials) == 1
        assert partials[0].amount == Decimal("100")

    def test_amount_limit_caps_total_applied(self):
        lines = [_line(1, Decimal("100")), _line(2, Decimal("-100"))]
        partials = reconciliation.pair_lines(lines, amount_limit=Decimal("30"))
        assert len(partials) == 1
        assert partials[0].amount == Decimal("30")

    def test_same_sign_lines_produce_nothing(self):
        lines = [_line(1, Decimal("50")), _line(2, Decimal("60"))]
        assert reconciliation.pair_lines(lines) == []

    def test_sort_tiebreak_is_the_id_not_insertion_order(self):
        # Two lines due the same day: the lower id sorts first regardless of
        # the order they're passed in (Odoo's own sort has no such tie-break).
        low = _line(1, Decimal("100"))
        high = _line(2, Decimal("-100"))
        partials_a = reconciliation.pair_lines([high, low])
        partials_b = reconciliation.pair_lines([low, high])
        assert partials_a == partials_b


# ── Service layer (needs real posted lines) ──────────────────────────────────


def _post_invoice(client, headers, coa, journals, partner, amount):
    payload = make_invoice_payload(
        partner.id, journals["SAJ"]["id"], coa["4000"]["id"], amount=amount
    )
    inv = client.post("/accounting/invoices", json=payload, headers=headers).json()
    return client.post(f"/accounting/invoices/{inv['id']}/post", headers=headers).json()


def _post_bill(client, headers, coa, journals, partner, amount):
    payload = make_bill_payload(
        partner.id, journals["PURCH"]["id"], coa["5000"]["id"], amount=amount
    )
    bill = client.post("/accounting/bills", json=payload, headers=headers).json()
    return client.post(f"/accounting/bills/{bill['id']}/post", headers=headers).json()


def _pay(client, headers, partner_id, journal_id, amount, invoice_id):
    return client.post(
        "/accounting/payments",
        json={
            "partner_id": str(partner_id),
            "journal_id": journal_id,
            "invoice_id": invoice_id,
            "date": "2026-04-01",
            "amount": amount,
            "currency": "USD",
        },
        headers=headers,
    ).json()


def _ar_line(db, invoice_id, company_id):
    from api.v1.accounting.models import Invoice

    # The test's own session never commits, so it never sees the request
    # session's writes unless its identity map is told its cached objects are
    # stale -- register_payment runs in a separate, request-scoped session.
    db.expire_all()
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    return (
        db.query(AccountMoveLine)
        .filter(AccountMoveLine.move_id == invoice.move_id)
        .filter(AccountMoveLine.company_id == company_id)
        .join(AccountMoveLine.account)
        .filter(AccountMoveLine.account.has(is_reconcilable=True))
        .first()
    )


class TestRegisterPaymentGetsAMatchingCode:
    def test_full_payment_is_reconciled_with_a_code(
        self,
        client,
        db,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 222.0
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            222.0,
            inv["id"],
        )
        line = _ar_line(db, inv["id"], acct_company.id)
        assert line is not None
        assert line.reconciled is True
        assert Decimal(str(line.amount_residual)) == Decimal("0")
        assert line.matching_number is not None
        assert line.matching_number.startswith("A")

    def test_partial_payment_is_marked_p(
        self,
        client,
        db,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 500.0
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            100.0,
            inv["id"],
        )
        line = _ar_line(db, inv["id"], acct_company.id)
        assert line.reconciled is False
        assert Decimal(str(line.amount_residual)) == Decimal("400")
        assert line.matching_number == "P"

    def test_two_separate_payments_complete_the_match(
        self,
        client,
        db,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 300.0
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            100.0,
            inv["id"],
        )
        line = _ar_line(db, inv["id"], acct_company.id)
        assert Decimal(str(line.amount_residual)) == Decimal("200")

        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            200.0,
            inv["id"],
        )
        line = _ar_line(db, inv["id"], acct_company.id)
        assert line.reconciled is True
        assert Decimal(str(line.amount_residual)) == Decimal("0")
        assert line.matching_number.startswith("A")

    def test_bill_payment_also_gets_a_matching_code(
        self,
        client,
        db,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        bill = _post_bill(
            client, acct_user_headers, coa, default_journals, default_partner, 150.0
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            150.0,
            bill["id"],
        )
        line = _ar_line(db, bill["id"], acct_company.id)
        assert line.reconciled is True
        assert line.matching_number.startswith("A")


class TestUnreconcile:
    def test_unreconcile_reopens_the_invoice_and_drops_the_code(
        self,
        client,
        db,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 180.0
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            180.0,
            inv["id"],
        )
        line = _ar_line(db, inv["id"], acct_company.id)
        assert line.reconciled is True

        reconciliation.unreconcile(
            db,
            company_id=acct_company.id,
            line_ids=[line.id],
            user_id=None,
            reason="test unwind",
        )
        db.expire_all()
        line = _ar_line(db, inv["id"], acct_company.id)
        assert line.reconciled is False
        assert line.matching_number is None
        assert Decimal(str(line.amount_residual)) == Decimal("180")

        from api.v1.accounting.models import Invoice

        invoice = db.query(Invoice).filter(Invoice.id == inv["id"]).first()
        assert invoice.status == "posted"
        assert Decimal(str(invoice.amount_residual)) == Decimal("180")

    def test_unreconcile_requires_a_reason(
        self,
        client,
        db,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 50.0
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            50.0,
            inv["id"],
        )
        line = _ar_line(db, inv["id"], acct_company.id)
        with pytest.raises(HTTPException) as exc_info:
            reconciliation.unreconcile(
                db,
                company_id=acct_company.id,
                line_ids=[line.id],
                user_id=None,
                reason="",
            )
        assert exc_info.value.status_code == 422


class TestOutstandingCredits:
    def _standalone_credit(
        self, client, acct_user_headers, coa, default_journals, default_partner, amount
    ):
        """An unapplied payment sitting open on AR, not linked to any invoice
        -- exactly like an overpayment would. Session-scoped fixtures are
        shared with every other test module, so other stray open credits for
        this same partner may exist; callers key off this payment's own
        move_id rather than assuming it is the only candidate offered."""
        pay_r = client.post(
            "/accounting/payments",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["BNK"]["id"],
                "date": "2026-04-01",
                "amount": amount,
                "currency": "USD",
                "credit_account_id": coa["1100"]["id"],
            },
            headers=acct_user_headers,
        )
        assert pay_r.status_code == 201
        return pay_r.json()

    def test_an_unapplied_payment_is_offered_against_another_invoice(
        self,
        client,
        db,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        payment = self._standalone_credit(
            client, acct_user_headers, coa, default_journals, default_partner, 75.0
        )
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 75.0
        )
        db.expire_all()
        candidates = outstanding.list_candidates(
            db, inv["id"], company_id=acct_company.id
        )
        mine = next(c for c in candidates if str(c["move_id"]) == payment["move_id"])
        assert mine["source"] == "payment"
        assert Decimal(str(mine["suggested_amount"])) == Decimal("75")

        updated = outstanding.apply(
            db,
            inv["id"],
            company_id=acct_company.id,
            line_ids=[mine["line_id"]],
            amount=None,
            user_id=None,
        )
        assert updated.status == "paid"
        assert Decimal(str(updated.amount_residual)) == Decimal("0")

    def test_applied_credit_shows_in_the_less_payment_panel(
        self,
        client,
        db,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        payment = self._standalone_credit(
            client, acct_user_headers, coa, default_journals, default_partner, 60.0
        )
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 60.0
        )
        db.expire_all()
        candidates = outstanding.list_candidates(
            db, inv["id"], company_id=acct_company.id
        )
        mine = next(c for c in candidates if str(c["move_id"]) == payment["move_id"])
        outstanding.apply(
            db,
            inv["id"],
            company_id=acct_company.id,
            line_ids=[mine["line_id"]],
            amount=None,
            user_id=None,
        )
        db.expire_all()
        applied = outstanding.list_applied(db, inv["id"], company_id=acct_company.id)
        assert len(applied) == 1
        assert Decimal(str(applied[0]["amount"])) == Decimal("60")
        assert applied[0]["matching_code"].startswith("A")


# ── HTTP surface ──────────────────────────────────────────────────────────────


class TestReconciliationAPI:
    def test_full_round_trip_through_the_endpoints(
        self,
        client,
        db,
        acct_user_headers,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        pay_r = client.post(
            "/accounting/payments",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["BNK"]["id"],
                "date": "2026-04-01",
                "amount": 90.0,
                "currency": "USD",
                "credit_account_id": coa["1100"]["id"],
            },
            headers=acct_user_headers,
        )
        assert pay_r.status_code == 201
        payment = pay_r.json()

        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 90.0
        )

        candidates_r = client.get(
            f"/accounting/invoices/{inv['id']}/outstanding", headers=acct_user_headers
        )
        assert candidates_r.status_code == 200
        candidates = candidates_r.json()
        mine = next(c for c in candidates if c["move_id"] == payment["move_id"])
        assert (
            mine["suggested_amount"] == "90.00"
            or float(mine["suggested_amount"]) == 90.0
        )

        # Applying and unreconciling are both permission-gated
        # (permissions.py) beyond plain authentication, unlike most of this
        # controller's other routes -- exercised here with admin rights.
        apply_r = client.post(
            f"/accounting/invoices/{inv['id']}/outstanding/apply",
            json={"line_ids": [mine["line_id"]]},
            headers=acct_admin_headers,
        )
        assert apply_r.status_code == 200, apply_r.text
        assert apply_r.json()["status"] == "paid"

        reconciled_r = client.get(
            f"/accounting/invoices/{inv['id']}/reconciled", headers=acct_user_headers
        )
        assert reconciled_r.status_code == 200
        applied = reconciled_r.json()
        assert len(applied) == 1
        code = applied[0]["matching_code"]
        assert code and code.startswith("A")

        match_r = client.get(f"/accounting/matching/{code}", headers=acct_user_headers)
        assert match_r.status_code == 200
        assert len(match_r.json()) == 2

        log_r = client.get("/accounting/reconciliation-log", headers=acct_user_headers)
        assert log_r.status_code == 200
        assert any(entry["matching_code"] == code for entry in log_r.json())

        unreconcile_r = client.post(
            "/accounting/unreconcile",
            json={"partial_ids": [applied[0]["partial_id"]], "reason": "test undo"},
            headers=acct_admin_headers,
        )
        assert unreconcile_r.status_code == 204

        reopened = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_user_headers
        ).json()
        assert reopened["status"] == "posted"
        assert Decimal(reopened["amount_residual"]) == Decimal("90")

    def test_unreconcile_without_reason_rejected(self, client, acct_admin_headers):
        r = client.post(
            "/accounting/unreconcile",
            json={"partial_ids": [str(uuid.uuid4())], "reason": ""},
            headers=acct_admin_headers,
        )
        assert r.status_code == 422

    def test_unreconcile_requires_manager_or_admin(self, client, acct_user_headers):
        r = client.post(
            "/accounting/unreconcile",
            json={"partial_ids": [str(uuid.uuid4())], "reason": "nope"},
            headers=acct_user_headers,
        )
        assert r.status_code == 403

    def test_unknown_matching_code_404(self, client, acct_user_headers):
        r = client.get("/accounting/matching/A999999999", headers=acct_user_headers)
        assert r.status_code == 404


class TestConsistencyCheck:
    def test_a_fully_reconciled_invoice_has_no_findings(
        self,
        client,
        db,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 40.0
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            40.0,
            inv["id"],
        )
        db.expire_all()
        findings = reconciliation.consistency_check(db, company_id=acct_company.id)
        assert findings == []

    def test_flags_a_matching_code_on_a_non_reconcilable_account(
        self, client, db, acct_user_headers, coa, default_journals, acct_company
    ):
        from api.v1.accounting.models import Account, AccountMove, MoveState, MoveType

        move = AccountMove(
            company_id=acct_company.id,
            journal_id=default_journals["SAJ"]["id"],
            partner_id=None,
            date=date(2026, 4, 1),
            state=MoveState.posted,
            move_type=MoveType.misc,
            name="MISC/1",
        )
        db.add(move)
        db.flush()
        stray = AccountMoveLine(
            company_id=acct_company.id,
            move_id=move.id,
            account_id=coa["4000"]["id"],  # Sales Revenue -- not reconcilable
            name="stray",
            debit=10,
            credit=0,
            amount_residual=10,
            matching_number="P",
        )
        db.add(stray)
        db.commit()

        account = db.query(Account).filter(Account.id == coa["4000"]["id"]).first()
        assert account.is_reconcilable is False

        findings = reconciliation.consistency_check(db, company_id=acct_company.id)
        kinds = {f["kind"] for f in findings}
        assert "matching_code_on_non_reconcilable_account" in kinds


class TestJournalItemsList:
    def test_a_fully_matched_pair_shows_the_code_and_zero_open_amount(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 123.0
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            123.0,
            inv["id"],
        )

        r = client.get(
            f"/accounting/journal-items?account_id={coa['1100']['id']}&matching=any"
            f"&q={inv['number']}",
            headers=acct_user_headers,
        )
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 1
        item = items[0]
        assert item["matching_number"].startswith("A")
        assert Decimal(item["amount_residual"]) == Decimal("0")
        assert item["reconciled"] is True
        assert item["account_code"] == "1100"
        assert item["partner_name"] is not None

    def test_unreconciled_filter_excludes_fully_matched_lines(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 55.0
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            55.0,
            inv["id"],
        )
        r = client.get(
            f"/accounting/journal-items?account_id={coa['1100']['id']}"
            f"&unreconciled=true&q={inv['number']}",
            headers=acct_user_headers,
        )
        assert r.status_code == 200
        assert r.json()["items"] == []

    def test_matching_group_endpoint_returns_both_sides(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 77.0
        )
        _pay(
            client,
            acct_user_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            77.0,
            inv["id"],
        )
        items = client.get(
            f"/accounting/journal-items?account_id={coa['1100']['id']}&q={inv['number']}",
            headers=acct_user_headers,
        ).json()["items"]
        line_id = items[0]["id"]

        r = client.get(
            f"/accounting/journal-items/{line_id}/matching-group",
            headers=acct_user_headers,
        )
        assert r.status_code == 200
        assert len(r.json()) == 2

    def test_get_single_journal_item(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner, 10.0
        )
        items = client.get(
            f"/accounting/journal-items?account_id={coa['1100']['id']}&q={inv['number']}",
            headers=acct_user_headers,
        ).json()["items"]
        line_id = items[0]["id"]

        r = client.get(
            f"/accounting/journal-items/{line_id}", headers=acct_user_headers
        )
        assert r.status_code == 200
        assert r.json()["id"] == line_id
        assert r.json()["journal_name"]
