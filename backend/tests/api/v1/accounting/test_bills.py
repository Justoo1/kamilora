"""Tests for vendor bill lifecycle:
draft → posted (DR Expense / CR Accounts Payable) → [paid via payment]
draft → posted → reversed (creates in_refund credit note)
"""

from decimal import Decimal

from tests.api.v1.accounting.conftest import make_bill_payload

# ── Helpers ───────────────────────────────────────────────────────────────────


def _create_bill(client, headers, coa, default_journals, default_partner, **extra):
    payload = make_bill_payload(
        default_partner.id,
        default_journals["PURCH"]["id"],
        coa["5000"]["id"],
        **extra,
    )
    r = client.post("/accounting/bills", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _post_bill(client, headers, bill_id):
    r = client.post(f"/accounting/bills/{bill_id}/post", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


# ── Create ────────────────────────────────────────────────────────────────────


class TestBillCreate:
    def test_creates_draft_bill(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _create_bill(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        assert bill["status"] == "draft"
        assert bill["number"] == "/"
        assert bill["invoice_type"] == "in_invoice"
        assert bill["move_id"] is None

    def test_bill_amount_computed(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _create_bill(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=350.0,
        )
        assert Decimal(bill["amount_total"]) == Decimal("350.000000")
        assert Decimal(bill["amount_residual"]) == Decimal("350.000000")

    def test_multiple_lines_summed(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = {
            "partner_id": str(default_partner.id),
            "journal_id": default_journals["PURCH"]["id"],
            "date": "2026-03-05",
            "lines": [
                {
                    "account_id": coa["5000"]["id"],
                    "description": "Materials",
                    "quantity": 2,
                    "price_unit": 100,
                },
                {
                    "account_id": coa["5100"]["id"],
                    "description": "Labour",
                    "quantity": 8,
                    "price_unit": 25,
                },
            ],
        }
        r = client.post("/accounting/bills", json=payload, headers=acct_user_headers)
        assert r.status_code == 201
        body = r.json()
        # 2×100 + 8×25 = 200 + 200 = 400
        assert Decimal(body["amount_total"]) == Decimal("400.000000")

    def test_due_date_before_date_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = make_bill_payload(
            default_partner.id, default_journals["PURCH"]["id"], coa["5000"]["id"]
        )
        payload["due_date"] = "2026-01-01"  # before bill date 2026-03-05
        r = client.post("/accounting/bills", json=payload, headers=acct_user_headers)
        assert r.status_code == 422

    def test_unauthenticated_rejected(
        self, client, coa, default_journals, default_partner
    ):
        payload = make_bill_payload(
            default_partner.id, default_journals["PURCH"]["id"], coa["5000"]["id"]
        )
        r = client.post("/accounting/bills", json=payload)
        assert r.status_code == 401


# ── List ──────────────────────────────────────────────────────────────────────


class TestBillList:
    def test_returns_only_in_invoice_type(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        _create_bill(client, acct_user_headers, coa, default_journals, default_partner)
        r = client.get("/accounting/bills", headers=acct_user_headers)
        assert r.status_code == 200
        for item in r.json()["items"]:
            assert item["invoice_type"] == "in_invoice"

    def test_filter_by_status(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        r = client.get("/accounting/bills?status=draft", headers=acct_user_headers)
        assert r.status_code == 200
        for item in r.json()["items"]:
            assert item["status"] == "draft"

    def test_unauthenticated_rejected(self, client):
        r = client.get("/accounting/bills")
        assert r.status_code == 401


# ── Get ───────────────────────────────────────────────────────────────────────


class TestBillGet:
    def test_returns_bill_with_lines(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _create_bill(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        r = client.get(f"/accounting/bills/{bill['id']}", headers=acct_user_headers)
        assert r.status_code == 200
        assert r.json()["id"] == bill["id"]
        assert len(r.json()["lines"]) == 1

    def test_invoice_id_not_accessible_via_bills_endpoint(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        # Customer invoice should NOT be retrievable via /bills/{id}
        inv_payload = {
            "partner_id": str(default_partner.id),
            "journal_id": default_journals["SAJ"]["id"],
            "date": "2026-03-01",
            "lines": [
                {
                    "account_id": coa["4000"]["id"],
                    "description": "x",
                    "quantity": 1,
                    "price_unit": 10,
                }
            ],
        }
        inv_r = client.post(
            "/accounting/invoices", json=inv_payload, headers=acct_user_headers
        )
        invoice_id = inv_r.json()["id"]

        r = client.get(f"/accounting/bills/{invoice_id}", headers=acct_user_headers)
        assert r.status_code == 404

    def test_not_found_returns_404(self, client, acct_user_headers):
        import uuid

        r = client.get(f"/accounting/bills/{uuid.uuid4()}", headers=acct_user_headers)
        assert r.status_code == 404


# ── Post ──────────────────────────────────────────────────────────────────────


class TestBillPost:
    def test_posting_transitions_to_posted(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _create_bill(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=600.0,
        )
        posted = _post_bill(client, acct_user_headers, bill["id"])

        assert posted["status"] == "posted"
        assert posted["number"].startswith("BILL/")
        assert posted["move_id"] is not None

    def test_posting_generates_expense_debit_ap_credit(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _create_bill(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=400.0,
        )
        posted = _post_bill(client, acct_user_headers, bill["id"])

        move_r = client.get(
            f"/accounting/journal-entries/{posted['move_id']}",
            headers=acct_user_headers,
        )
        lines = move_r.json()["lines"]

        debit_lines = [ln for ln in lines if Decimal(ln["debit"]) > 0]
        credit_lines = [ln for ln in lines if Decimal(ln["credit"]) > 0]

        # DR Expense (COGS)
        assert len(debit_lines) == 1
        assert debit_lines[0]["account_id"] == coa["5000"]["id"]
        assert Decimal(debit_lines[0]["debit"]) == Decimal("400.000000")

        # CR Accounts Payable
        assert len(credit_lines) == 1
        assert credit_lines[0]["account_id"] == coa["2000"]["id"]
        assert Decimal(credit_lines[0]["credit"]) == Decimal("400.000000")

    def test_journal_entry_is_balanced(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _create_bill(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=175.0,
        )
        posted = _post_bill(client, acct_user_headers, bill["id"])

        move_r = client.get(
            f"/accounting/journal-entries/{posted['move_id']}",
            headers=acct_user_headers,
        )
        lines = move_r.json()["lines"]
        total_debit = sum(Decimal(ln["debit"]) for ln in lines)
        total_credit = sum(Decimal(ln["credit"]) for ln in lines)
        assert total_debit == total_credit

    def test_posting_twice_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _create_bill(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        _post_bill(client, acct_user_headers, bill["id"])

        r2 = client.post(
            f"/accounting/bills/{bill['id']}/post", headers=acct_user_headers
        )
        assert r2.status_code == 409

    def test_posting_bill_number_sequence(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill1 = _create_bill(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        bill2 = _create_bill(
            client, acct_user_headers, coa, default_journals, default_partner
        )

        p1 = _post_bill(client, acct_user_headers, bill1["id"])
        p2 = _post_bill(client, acct_user_headers, bill2["id"])

        # Both should be BILL/year/NNNNN — verify they differ
        assert p1["number"] != p2["number"]
        assert p1["number"].startswith("BILL/")
        assert p2["number"].startswith("BILL/")


# ── Reverse ───────────────────────────────────────────────────────────────────


class TestBillReverse:
    def test_reverse_creates_in_refund(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _create_bill(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=500.0,
        )
        _post_bill(client, acct_user_headers, bill["id"])

        r = client.post(
            f"/accounting/bills/{bill['id']}/reverse",
            json={"date": "2026-03-15"},
            headers=acct_user_headers,
        )
        assert r.status_code == 201
        cn = r.json()
        assert cn["invoice_type"] == "in_refund"
        assert cn["status"] == "draft"
        assert cn["source_invoice_id"] == bill["id"]

    def test_reverse_draft_bill_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _create_bill(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        r = client.post(
            f"/accounting/bills/{bill['id']}/reverse",
            json={"date": "2026-03-15"},
            headers=acct_user_headers,
        )
        assert r.status_code == 409
