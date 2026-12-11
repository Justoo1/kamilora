"""Tests for customer invoice lifecycle:
draft → posted (generates journal entry) → [paid via payment]
draft → posted → reversed (creates out_refund credit note)
"""

from decimal import Decimal

from tests.api.v1.accounting.conftest import make_invoice_payload

# ── Helpers ───────────────────────────────────────────────────────────────────


def _create_invoice(client, headers, coa, default_journals, default_partner, **extra):
    payload = make_invoice_payload(
        default_partner.id,
        default_journals["SAJ"]["id"],
        coa["4000"]["id"],
        **extra,
    )
    r = client.post("/accounting/invoices", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _post_invoice(client, headers, invoice_id):
    r = client.post(f"/accounting/invoices/{invoice_id}/post", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


# ── Create ────────────────────────────────────────────────────────────────────


class TestInvoiceCreate:
    def test_creates_draft(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        assert inv["status"] == "draft"
        assert inv["number"] == "/"
        assert inv["invoice_type"] == "out_invoice"
        assert inv["move_id"] is None
        assert len(inv["lines"]) == 1

    def test_amounts_computed_correctly(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = make_invoice_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            amount=250.0,
            qty=3.0,
        )
        # Add a second line manually
        payload["lines"].append(
            {
                "account_id": coa["4100"]["id"],
                "description": "Service fee",
                "quantity": 2.0,
                "price_unit": 50.0,
            }
        )
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 201
        body = r.json()
        # line1: 250 × 3 = 750, line2: 50 × 2 = 100 → total = 850
        assert Decimal(body["amount_total"]) == Decimal("850.000000")
        assert Decimal(body["amount_residual"]) == Decimal("850.000000")

    def test_due_date_before_invoice_date_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = make_invoice_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            date="2026-03-15",
        )
        payload["due_date"] = "2026-03-01"
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 422

    def test_invalid_journal_rejected(
        self, client, acct_user_headers, coa, default_partner
    ):
        import uuid

        payload = make_invoice_payload(
            default_partner.id, str(uuid.uuid4()), coa["4000"]["id"]
        )
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 404

    def test_unauthenticated_rejected(
        self, client, coa, default_journals, default_partner
    ):
        payload = make_invoice_payload(
            default_partner.id, default_journals["SAJ"]["id"], coa["4000"]["id"]
        )
        r = client.post("/accounting/invoices", json=payload)
        assert r.status_code == 401

    def test_empty_lines_rejected(
        self, client, acct_user_headers, default_journals, default_partner
    ):
        payload = {
            "partner_id": str(default_partner.id),
            "journal_id": default_journals["SAJ"]["id"],
            "date": "2026-03-01",
            "lines": [],
        }
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 422

    def test_negative_quantity_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = make_invoice_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            qty=-1.0,
        )
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 422


# ── List ──────────────────────────────────────────────────────────────────────


class TestInvoiceList:
    def test_returns_paginated_response(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        _create_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        r = client.get("/accounting/invoices", headers=acct_user_headers)
        assert r.status_code == 200
        body = r.json()
        assert "items" in body
        assert "total" in body

    def test_only_out_invoice_type_returned(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        r = client.get("/accounting/invoices", headers=acct_user_headers)
        assert r.status_code == 200
        for item in r.json()["items"]:
            assert item["invoice_type"] == "out_invoice"

    def test_filter_by_status(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        r = client.get("/accounting/invoices?status=draft", headers=acct_user_headers)
        assert r.status_code == 200
        for item in r.json()["items"]:
            assert item["status"] == "draft"

    def test_filter_by_partner(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        r = client.get(
            f"/accounting/invoices?partner_id={default_partner.id}",
            headers=acct_user_headers,
        )
        assert r.status_code == 200
        for item in r.json()["items"]:
            assert item["partner_id"] == str(default_partner.id)

    def test_unauthenticated_rejected(self, client):
        r = client.get("/accounting/invoices")
        assert r.status_code == 401


# ── Get ───────────────────────────────────────────────────────────────────────


class TestInvoiceGet:
    def test_returns_invoice_with_lines(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        r = client.get(f"/accounting/invoices/{inv['id']}", headers=acct_user_headers)
        assert r.status_code == 200
        body = r.json()
        assert body["id"] == inv["id"]
        assert len(body["lines"]) == 1
        assert body["lines"][0]["description"] == "Test Item"

    def test_not_found_returns_404(self, client, acct_user_headers):
        import uuid

        r = client.get(
            f"/accounting/invoices/{uuid.uuid4()}", headers=acct_user_headers
        )
        assert r.status_code == 404

    def test_unauthenticated_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        r = client.get(f"/accounting/invoices/{inv['id']}")
        assert r.status_code == 401


# ── Post ──────────────────────────────────────────────────────────────────────


class TestInvoicePost:
    def test_posting_transitions_to_posted(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=500.0,
        )
        posted = _post_invoice(client, acct_user_headers, inv["id"])

        assert posted["status"] == "posted"
        assert posted["number"] != "/" and posted["number"]  # assigned a real number
        assert posted["move_id"] is not None
        assert Decimal(posted["amount_residual"]) == Decimal("500.000000")

    def test_posting_generates_balanced_journal_entry(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=300.0,
        )
        posted = _post_invoice(client, acct_user_headers, inv["id"])

        move_r = client.get(
            f"/accounting/journal-entries/{posted['move_id']}",
            headers=acct_user_headers,
        )
        assert move_r.status_code == 200
        move = move_r.json()

        total_debit = sum(Decimal(ln["debit"]) for ln in move["lines"])
        total_credit = sum(Decimal(ln["credit"]) for ln in move["lines"])
        assert total_debit == total_credit == Decimal("300.000000")

    def test_posting_creates_ar_debit_and_revenue_credit(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=150.0,
        )
        posted = _post_invoice(client, acct_user_headers, inv["id"])

        move_r = client.get(
            f"/accounting/journal-entries/{posted['move_id']}",
            headers=acct_user_headers,
        )
        lines = move_r.json()["lines"]

        debit_lines = [ln for ln in lines if Decimal(ln["debit"]) > 0]
        credit_lines = [ln for ln in lines if Decimal(ln["credit"]) > 0]

        # DR Accounts Receivable
        assert len(debit_lines) == 1
        assert debit_lines[0]["account_id"] == coa["1100"]["id"]
        assert Decimal(debit_lines[0]["debit"]) == Decimal("150.000000")

        # CR Revenue
        assert len(credit_lines) == 1
        assert credit_lines[0]["account_id"] == coa["4000"]["id"]
        assert Decimal(credit_lines[0]["credit"]) == Decimal("150.000000")

    def test_posting_with_tax_balances_and_credits_tax_account(
        self,
        client,
        acct_admin_headers,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
    ):
        """A line with a 10% tax (dedicated tax account) posts a balanced entry:
        DR AR (gross) / CR Revenue (net) / CR Tax Payable."""
        # A sale tax that posts to a dedicated account.
        tax_r = client.post(
            "/accounting/taxes",
            json={
                "name": "VAT 10% (invoice test)",
                "type_tax_use": "sale",
                "amount_type": "percent",
                "amount": "10",
                "account_id": coa["2000"]["id"],
            },
            headers=acct_admin_headers,
        )
        assert tax_r.status_code == 201, tax_r.text
        tax_id = tax_r.json()["id"]

        payload = make_invoice_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            amount=1000.0,
        )
        payload["lines"][0]["tax_ids"] = [tax_id]
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 201, r.text
        inv = r.json()
        assert Decimal(inv["amount_untaxed"]) == Decimal("1000.000000")
        assert Decimal(inv["amount_tax"]) == Decimal("100.000000")
        assert Decimal(inv["amount_total"]) == Decimal("1100.000000")

        posted = _post_invoice(client, acct_user_headers, inv["id"])
        move_r = client.get(
            f"/accounting/journal-entries/{posted['move_id']}",
            headers=acct_user_headers,
        )
        lines = move_r.json()["lines"]

        total_debit = sum(Decimal(ln["debit"]) for ln in lines)
        total_credit = sum(Decimal(ln["credit"]) for ln in lines)
        assert total_debit == total_credit == Decimal("1100.000000")

        # DR Accounts Receivable for the gross amount.
        debit_lines = [ln for ln in lines if Decimal(ln["debit"]) > 0]
        assert len(debit_lines) == 1
        assert debit_lines[0]["account_id"] == coa["1100"]["id"]
        assert Decimal(debit_lines[0]["debit"]) == Decimal("1100.000000")

        # CR Revenue (net) + CR Tax Payable (tax).
        credit_by_acct = {
            ln["account_id"]: Decimal(ln["credit"])
            for ln in lines
            if Decimal(ln["credit"]) > 0
        }
        assert credit_by_acct[coa["4000"]["id"]] == Decimal("1000.000000")
        assert credit_by_acct[coa["2000"]["id"]] == Decimal("100.000000")

    def test_posting_twice_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        _post_invoice(client, acct_user_headers, inv["id"])

        r2 = client.post(
            f"/accounting/invoices/{inv['id']}/post", headers=acct_user_headers
        )
        assert r2.status_code == 409

    def test_posting_a_bill_via_invoice_endpoint_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        # Create a bill first, then try to post it via the wrong endpoint
        # payload = make_invoice_payload(
        #     default_partner.id, default_journals["PURCH"]["id"], coa["5000"]["id"]
        # )
        bill_r = client.post(
            "/accounting/bills",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["PURCH"]["id"],
                "date": "2026-03-01",
                "lines": [
                    {
                        "account_id": coa["5000"]["id"],
                        "description": "x",
                        "quantity": 1,
                        "price_unit": 50,
                    }
                ],
            },
            headers=acct_user_headers,
        )
        assert bill_r.status_code == 201
        bill_id = bill_r.json()["id"]

        r = client.post(
            f"/accounting/invoices/{bill_id}/post", headers=acct_user_headers
        )
        assert r.status_code == 409

    def test_not_found_returns_404(self, client, acct_user_headers):
        import uuid

        r = client.post(
            f"/accounting/invoices/{uuid.uuid4()}/post", headers=acct_user_headers
        )
        assert r.status_code == 404


# ── Reverse ───────────────────────────────────────────────────────────────────


class TestInvoiceReverse:
    def test_reverse_creates_out_refund(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=400.0,
        )
        _post_invoice(client, acct_user_headers, inv["id"])

        r = client.post(
            f"/accounting/invoices/{inv['id']}/reverse",
            json={"date": "2026-03-10"},
            headers=acct_user_headers,
        )
        assert r.status_code == 201
        cn = r.json()
        assert cn["invoice_type"] == "out_refund"
        assert cn["status"] == "draft"
        assert cn["source_invoice_id"] == inv["id"]
        assert len(cn["lines"]) == len(inv["lines"])

    def test_reverse_copies_lines_from_source(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=100.0,
        )
        _post_invoice(client, acct_user_headers, inv["id"])

        cn = client.post(
            f"/accounting/invoices/{inv['id']}/reverse",
            json={"date": "2026-03-11"},
            headers=acct_user_headers,
        ).json()

        # Amount should match the original
        assert Decimal(cn["amount_total"]) == Decimal(inv["amount_total"])

    def test_reverse_draft_invoice_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        # Do NOT post it — should not be reversible in draft state
        r = client.post(
            f"/accounting/invoices/{inv['id']}/reverse",
            json={"date": "2026-03-10"},
            headers=acct_user_headers,
        )
        assert r.status_code == 409

    def test_custom_journal_used_for_credit_note(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        _post_invoice(client, acct_user_headers, inv["id"])

        cn = client.post(
            f"/accounting/invoices/{inv['id']}/reverse",
            json={"date": "2026-03-12", "journal_id": default_journals["SAJ"]["id"]},
            headers=acct_user_headers,
        ).json()
        assert cn["journal_id"] == default_journals["SAJ"]["id"]


class TestInvoicePoAndStudyNumber:
    """P.O Number and Study Number — free-text fields shown on the printed
    invoice (sponsor's own PO reference, study it bills for); both optional."""

    def test_create_with_po_and_study_number(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            po_number="ATTS2409-091",
            study_number="2225-9237",
        )
        assert inv["po_number"] == "ATTS2409-091"
        assert inv["study_number"] == "2225-9237"

    def test_create_without_them_defaults_to_null(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        assert inv["po_number"] is None
        assert inv["study_number"] is None

    def test_update_sets_and_clears_them(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _create_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            po_number="PO-1",
            study_number="ST-1",
        )
        updated = client.patch(
            f"/accounting/invoices/{inv['id']}",
            json={"po_number": "PO-2", "study_number": None},
            headers=acct_user_headers,
        )
        assert updated.status_code == 200, updated.text
        body = updated.json()
        assert body["po_number"] == "PO-2"
        assert body["study_number"] is None
