"""Tests for credit notes:
Customer Credit Note (out_refund): DR Revenue / CR AR
Vendor Credit Note   (in_refund):  DR AP      / CR Expense

Posting a credit note reduces the source document's amount_residual.
When residual reaches zero the source is marked as paid.
"""

from decimal import Decimal

from tests.api.v1.accounting.conftest import make_bill_payload, make_invoice_payload

# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_posted_invoice(
    client, headers, coa, default_journals, default_partner, amount=300.0
):
    payload = make_invoice_payload(
        default_partner.id,
        default_journals["SAJ"]["id"],
        coa["4000"]["id"],
        amount=amount,
    )
    inv = client.post("/accounting/invoices", json=payload, headers=headers).json()
    posted = client.post(
        f"/accounting/invoices/{inv['id']}/post", headers=headers
    ).json()
    return posted


def _make_posted_bill(
    client, headers, coa, default_journals, default_partner, amount=200.0
):
    payload = make_bill_payload(
        default_partner.id,
        default_journals["PURCH"]["id"],
        coa["5000"]["id"],
        amount=amount,
    )
    bill = client.post("/accounting/bills", json=payload, headers=headers).json()
    posted = client.post(f"/accounting/bills/{bill['id']}/post", headers=headers).json()
    return posted


def _cn_payload(partner_id, journal_id, account_id, cn_type, source_id=None):
    return {
        "partner_id": str(partner_id),
        "journal_id": journal_id,
        "date": "2026-04-01",
        "invoice_type": cn_type,
        "source_invoice_id": source_id,
        "lines": [
            {
                "account_id": account_id,
                "description": "Credit note line",
                "quantity": 1,
                "price_unit": 100.0,
            }
        ],
    }


# ── Create ────────────────────────────────────────────────────────────────────


class TestCreditNoteCreate:
    def test_create_customer_credit_note(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
        )
        r = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        )
        assert r.status_code == 201
        body = r.json()
        assert body["invoice_type"] == "out_refund"
        assert body["status"] == "draft"
        assert body["number"] == "/"

    def test_create_vendor_credit_note(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = _cn_payload(
            default_partner.id,
            default_journals["PURCH"]["id"],
            coa["5000"]["id"],
            "in_refund",
        )
        r = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        )
        assert r.status_code == 201
        assert r.json()["invoice_type"] == "in_refund"

    def test_create_with_source_invoice_id(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
            source_id=inv["id"],
        )
        r = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        )
        assert r.status_code == 201
        assert r.json()["source_invoice_id"] == inv["id"]

    def test_invalid_type_out_invoice_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_invoice",
        )
        r = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        )
        assert r.status_code == 422

    def test_invalid_type_in_invoice_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = _cn_payload(
            default_partner.id,
            default_journals["PURCH"]["id"],
            coa["5000"]["id"],
            "in_invoice",
        )
        r = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        )
        assert r.status_code == 422

    def test_nonexistent_source_invoice_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        import uuid

        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
            source_id=str(uuid.uuid4()),
        )
        r = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        )
        assert r.status_code == 404

    def test_unauthenticated_rejected(
        self, client, coa, default_journals, default_partner
    ):
        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
        )
        r = client.post("/accounting/credit-notes", json=payload)
        assert r.status_code == 401


# ── List ──────────────────────────────────────────────────────────────────────


class TestCreditNoteList:
    def test_returns_only_credit_note_types(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        # Create one of each type to ensure they appear
        client.post(
            "/accounting/credit-notes",
            json=_cn_payload(
                default_partner.id,
                default_journals["SAJ"]["id"],
                coa["4000"]["id"],
                "out_refund",
            ),
            headers=acct_user_headers,
        )
        client.post(
            "/accounting/credit-notes",
            json=_cn_payload(
                default_partner.id,
                default_journals["PURCH"]["id"],
                coa["5000"]["id"],
                "in_refund",
            ),
            headers=acct_user_headers,
        )

        r = client.get("/accounting/credit-notes", headers=acct_user_headers)
        assert r.status_code == 200
        for item in r.json()["items"]:
            assert item["invoice_type"] in ("out_refund", "in_refund")

    def test_filter_by_type(self, client, acct_user_headers):
        r = client.get(
            "/accounting/credit-notes?invoice_type=out_refund",
            headers=acct_user_headers,
        )
        assert r.status_code == 200
        for item in r.json()["items"]:
            assert item["invoice_type"] == "out_refund"

    def test_filter_by_status(self, client, acct_user_headers):
        r = client.get(
            "/accounting/credit-notes?status=draft", headers=acct_user_headers
        )
        assert r.status_code == 200
        for item in r.json()["items"]:
            assert item["status"] == "draft"


# ── Get ───────────────────────────────────────────────────────────────────────


class TestCreditNoteGet:
    def test_get_returns_lines(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
        )
        cn = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        ).json()
        r = client.get(
            f"/accounting/credit-notes/{cn['id']}", headers=acct_user_headers
        )
        assert r.status_code == 200
        assert r.json()["id"] == cn["id"]
        assert len(r.json()["lines"]) == 1

    def test_not_found_returns_404(self, client, acct_user_headers):
        import uuid

        r = client.get(
            f"/accounting/credit-notes/{uuid.uuid4()}", headers=acct_user_headers
        )
        assert r.status_code == 404

    def test_invoice_not_accessible_via_credit_note_endpoint(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _make_posted_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        r = client.get(
            f"/accounting/credit-notes/{inv['id']}", headers=acct_user_headers
        )
        assert r.status_code == 404


# ── Post customer credit note ─────────────────────────────────────────────────


class TestPostCustomerCreditNote:
    def test_posting_transitions_to_posted(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
        )
        cn = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        ).json()
        r = client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        )
        assert r.status_code == 200
        posted = r.json()
        assert posted["status"] == "posted"
        assert posted["number"].startswith("RINV/")
        assert posted["move_id"] is not None

    def test_journal_entry_is_revenue_dr_ar_cr(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
        )
        payload["lines"][0]["price_unit"] = 150.0
        cn = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        ).json()
        posted = client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        ).json()

        lines = client.get(
            f"/accounting/journal-entries/{posted['move_id']}",
            headers=acct_user_headers,
        ).json()["lines"]

        debit_lines = [ln for ln in lines if Decimal(ln["debit"]) > 0]
        credit_lines = [ln for ln in lines if Decimal(ln["credit"]) > 0]

        # DR Revenue (reversal of original CR)
        assert len(debit_lines) == 1
        assert debit_lines[0]["account_id"] == coa["4000"]["id"]

        # CR Accounts Receivable (reversal of original DR)
        assert len(credit_lines) == 1
        assert credit_lines[0]["account_id"] == coa["1100"]["id"]

    def test_reduces_source_invoice_residual(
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
        # Partial credit note for 200
        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
            source_id=inv["id"],
        )
        payload["lines"][0]["price_unit"] = 200.0
        cn = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        ).json()
        client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        )

        # Source invoice residual should decrease by 200
        updated = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_user_headers
        ).json()
        assert Decimal(updated["amount_residual"]) == Decimal("300.000000")
        assert updated["status"] == "posted"  # not fully settled

    def test_full_credit_marks_source_as_reversed(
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
        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
            source_id=inv["id"],
        )
        payload["lines"][0]["price_unit"] = 100.0  # full amount
        cn = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        ).json()
        client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        )

        updated = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_user_headers
        ).json()
        # Fully offset by a credit note → reversed (not paid by cash).
        assert updated["status"] == "reversed"
        assert Decimal(updated["amount_residual"]) == Decimal("0.000000")

    def test_full_credit_marks_already_paid_source_as_reversed(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        # Regression: an invoice that was paid first and *then* reversed must
        # read as "reversed", not "paid" — the reversal still flips the status
        # even though there was no outstanding balance to offset.
        inv = _make_posted_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=100.0,
        )
        # Settle the invoice in full by cash → status becomes paid.
        client.post(
            "/accounting/payments",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["CSH"]["id"],
                "invoice_id": inv["id"],
                "date": "2026-04-01",
                "amount": 100.0,
            },
            headers=acct_user_headers,
        )
        paid = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_user_headers
        ).json()
        assert paid["status"] == "paid"

        # Now reverse it with a full credit note.
        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
            source_id=inv["id"],
        )
        payload["lines"][0]["price_unit"] = 100.0  # full amount
        cn = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        ).json()
        client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        )

        updated = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_user_headers
        ).json()
        assert updated["status"] == "reversed"

    def test_posting_twice_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
        )
        cn = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        ).json()
        client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        )

        r2 = client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        )
        assert r2.status_code == 409


# ── Post vendor credit note ───────────────────────────────────────────────────


class TestPostVendorCreditNote:
    def test_posting_vendor_cn_transitions_to_posted(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = _cn_payload(
            default_partner.id,
            default_journals["PURCH"]["id"],
            coa["5000"]["id"],
            "in_refund",
        )
        cn = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        ).json()
        r = client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        )
        assert r.status_code == 200
        posted = r.json()
        assert posted["status"] == "posted"
        assert posted["number"].startswith("RBILL/")

    def test_journal_entry_is_ap_dr_expense_cr(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = _cn_payload(
            default_partner.id,
            default_journals["PURCH"]["id"],
            coa["5000"]["id"],
            "in_refund",
        )
        payload["lines"][0]["price_unit"] = 250.0
        cn = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        ).json()
        posted = client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        ).json()

        lines = client.get(
            f"/accounting/journal-entries/{posted['move_id']}",
            headers=acct_user_headers,
        ).json()["lines"]

        debit_lines = [ln for ln in lines if Decimal(ln["debit"]) > 0]
        credit_lines = [ln for ln in lines if Decimal(ln["credit"]) > 0]

        # DR Accounts Payable (reversal of original CR)
        assert len(debit_lines) == 1
        assert debit_lines[0]["account_id"] == coa["2000"]["id"]

        # CR Expense (reversal of original DR)
        assert len(credit_lines) == 1
        assert credit_lines[0]["account_id"] == coa["5000"]["id"]

    def test_reduces_source_bill_residual(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _make_posted_bill(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=300.0,
        )
        payload = _cn_payload(
            default_partner.id,
            default_journals["PURCH"]["id"],
            coa["5000"]["id"],
            "in_refund",
            source_id=bill["id"],
        )
        payload["lines"][0]["price_unit"] = 300.0  # full amount
        cn = client.post(
            "/accounting/credit-notes", json=payload, headers=acct_user_headers
        ).json()
        client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        )

        # Source bill, fully offset by a credit note, should now be reversed
        updated = client.get(
            f"/accounting/bills/{bill['id']}", headers=acct_user_headers
        ).json()
        assert updated["status"] == "reversed"


class TestReversalSourceNumber:
    """The journal entry of a reversal credit note exposes the original
    document number via `source_number`, regardless of the free-text ref."""

    def test_journal_entry_exposes_source_number(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        invoice = _make_posted_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )

        # Reverse with a custom free-text ref — source_number must still resolve
        # to the original invoice number, not the typed ref.
        reverse_r = client.post(
            f"/accounting/invoices/{invoice['id']}/reverse",
            json={"date": "2026-04-01", "ref": "REVV"},
            headers=acct_user_headers,
        )
        assert reverse_r.status_code == 201, reverse_r.text
        cn = reverse_r.json()
        assert cn["source_invoice_id"] == invoice["id"]

        posted = client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        ).json()

        move = client.get(
            f"/accounting/journal-entries/{posted['move_id']}",
            headers=acct_user_headers,
        ).json()
        assert move["ref"] == "REVV"
        assert move["source_number"] == invoice["number"]
        # The entry deep-links back to the credit note it belongs to.
        assert move["document_type"] == "credit_note"
        assert move["document_id"] == cn["id"]

    def test_non_reversal_entry_has_no_source_number(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        invoice = _make_posted_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        move = client.get(
            f"/accounting/journal-entries/{invoice['move_id']}",
            headers=acct_user_headers,
        ).json()
        assert move["source_number"] is None
        # The entry deep-links back to its own invoice.
        assert move["document_type"] == "invoice"
        assert move["document_id"] == invoice["id"]
