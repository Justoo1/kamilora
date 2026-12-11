"""Tests for journal entry read endpoints:
GET /accounting/journal-entries        — list with move_type / state filters
GET /accounting/journal-entries/{id}   — retrieve with all debit/credit lines

Every posted document (invoice, bill, credit note, payment) must produce a
balanced journal entry — total_debit == total_credit.
"""

from decimal import Decimal

from tests.api.v1.accounting.conftest import make_bill_payload, make_invoice_payload

# ── Helpers ───────────────────────────────────────────────────────────────────


def _post_invoice(
    client, headers, coa, default_journals, default_partner, amount=200.0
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


def _post_bill(client, headers, coa, default_journals, default_partner, amount=150.0):
    payload = make_bill_payload(
        default_partner.id,
        default_journals["PURCH"]["id"],
        coa["5000"]["id"],
        amount=amount,
    )
    bill = client.post("/accounting/bills", json=payload, headers=headers).json()
    posted = client.post(f"/accounting/bills/{bill['id']}/post", headers=headers).json()
    return posted


def _assert_balanced(lines: list) -> None:
    total_debit = sum(Decimal(ln["debit"]) for ln in lines)
    total_credit = sum(Decimal(ln["credit"]) for ln in lines)
    assert total_debit == total_credit, (
        f"Unbalanced entry: DR={total_debit} CR={total_credit}"
    )


# ── List ──────────────────────────────────────────────────────────────────────


class TestJournalEntryList:
    def test_returns_paginated_response(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        _post_invoice(client, acct_user_headers, coa, default_journals, default_partner)
        r = client.get("/accounting/journal-entries", headers=acct_user_headers)
        assert r.status_code == 200
        body = r.json()
        assert "items" in body
        assert "total" in body
        assert body["total"] > 0

    def test_filter_by_move_type_out_invoice(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        _post_invoice(client, acct_user_headers, coa, default_journals, default_partner)
        r = client.get(
            "/accounting/journal-entries?move_type=out_invoice",
            headers=acct_user_headers,
        )
        assert r.status_code == 200
        for entry in r.json()["items"]:
            assert entry["move_type"] == "out_invoice"

    def test_filter_by_move_type_in_invoice(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        _post_bill(client, acct_user_headers, coa, default_journals, default_partner)
        r = client.get(
            "/accounting/journal-entries?move_type=in_invoice",
            headers=acct_user_headers,
        )
        assert r.status_code == 200
        for entry in r.json()["items"]:
            assert entry["move_type"] == "in_invoice"

    def test_filter_by_move_type_payment(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        client.post(
            "/accounting/payments",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["BNK"]["id"],
                "date": "2026-04-10",
                "amount": 50.0,
                "invoice_id": inv["id"],
            },
            headers=acct_user_headers,
        )

        r = client.get(
            "/accounting/journal-entries?move_type=payment", headers=acct_user_headers
        )
        assert r.status_code == 200
        for entry in r.json()["items"]:
            assert entry["move_type"] == "payment"

    def test_filter_by_state_posted(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        _post_invoice(client, acct_user_headers, coa, default_journals, default_partner)
        r = client.get(
            "/accounting/journal-entries?state=posted", headers=acct_user_headers
        )
        assert r.status_code == 200
        for entry in r.json()["items"]:
            assert entry["state"] == "posted"

    def test_unauthenticated_rejected(self, client):
        r = client.get("/accounting/journal-entries")
        assert r.status_code == 401


# ── Get ───────────────────────────────────────────────────────────────────────


class TestJournalEntryGet:
    def test_returns_entry_with_lines(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        r = client.get(
            f"/accounting/journal-entries/{inv['move_id']}", headers=acct_user_headers
        )
        assert r.status_code == 200
        move = r.json()
        assert move["id"] == inv["move_id"]
        assert len(move["lines"]) >= 2  # at least one DR and one CR

    def test_not_found_returns_404(self, client, acct_user_headers):
        import uuid

        r = client.get(
            f"/accounting/journal-entries/{uuid.uuid4()}", headers=acct_user_headers
        )
        assert r.status_code == 404

    def test_unauthenticated_rejected(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _post_invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        r = client.get(f"/accounting/journal-entries/{inv['move_id']}")
        assert r.status_code == 401


# ── Balance invariant ─────────────────────────────────────────────────────────


class TestJournalEntryBalance:
    """All accounting operations must produce balanced journal entries."""

    def test_invoice_entry_is_balanced(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _post_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=333.33,
        )
        move = client.get(
            f"/accounting/journal-entries/{inv['move_id']}", headers=acct_user_headers
        ).json()
        _assert_balanced(move["lines"])

    def test_bill_entry_is_balanced(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        bill = _post_bill(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=777.50,
        )
        move = client.get(
            f"/accounting/journal-entries/{bill['move_id']}", headers=acct_user_headers
        ).json()
        _assert_balanced(move["lines"])

    def test_payment_entry_is_balanced(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _post_invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=100.0,
        )
        pay = client.post(
            "/accounting/payments",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["BNK"]["id"],
                "date": "2026-04-10",
                "amount": 100.0,
                "invoice_id": inv["id"],
            },
            headers=acct_user_headers,
        ).json()

        move = client.get(
            f"/accounting/journal-entries/{pay['move_id']}", headers=acct_user_headers
        ).json()
        _assert_balanced(move["lines"])

    def test_credit_note_entry_is_balanced(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        cn_payload = {
            "partner_id": str(default_partner.id),
            "journal_id": default_journals["SAJ"]["id"],
            "date": "2026-04-15",
            "invoice_type": "out_refund",
            "lines": [
                {
                    "account_id": coa["4000"]["id"],
                    "description": "Refund",
                    "quantity": 1,
                    "price_unit": 200.0,
                }
            ],
        }
        cn = client.post(
            "/accounting/credit-notes", json=cn_payload, headers=acct_user_headers
        ).json()
        posted_cn = client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        ).json()

        move = client.get(
            f"/accounting/journal-entries/{posted_cn['move_id']}",
            headers=acct_user_headers,
        ).json()
        _assert_balanced(move["lines"])

    def test_multi_line_invoice_entry_is_balanced(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = {
            "partner_id": str(default_partner.id),
            "journal_id": default_journals["SAJ"]["id"],
            "date": "2026-04-20",
            "lines": [
                {
                    "account_id": coa["4000"]["id"],
                    "description": "Product A",
                    "quantity": 3,
                    "price_unit": 100.0,
                },
                {
                    "account_id": coa["4100"]["id"],
                    "description": "Service B",
                    "quantity": 5,
                    "price_unit": 40.0,
                },
                {
                    "account_id": coa["4000"]["id"],
                    "description": "Product C",
                    "quantity": 1,
                    "price_unit": 25.0,
                },
            ],
        }
        inv = client.post(
            "/accounting/invoices", json=payload, headers=acct_user_headers
        ).json()
        posted = client.post(
            f"/accounting/invoices/{inv['id']}/post", headers=acct_user_headers
        ).json()

        move = client.get(
            f"/accounting/journal-entries/{posted['move_id']}",
            headers=acct_user_headers,
        ).json()
        _assert_balanced(move["lines"])

        # Total = 3×100 + 5×40 + 1×25 = 300 + 200 + 25 = 525
        total_debit = sum(Decimal(ln["debit"]) for ln in move["lines"])
        assert total_debit == Decimal("525.000000")
