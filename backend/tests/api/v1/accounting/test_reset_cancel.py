"""Reset to Draft / Cancel for invoices, bills and credit notes.

Odoo 17's account.move (addons/account/models/account_move.py):
  button_draft:  posted/cancel -> draft. Unreconciles the move's lines first
                 (remove_move_reconcile), keeps `name`.
  button_cancel: resets to draft first if posted, then flips to cancel.
"""

import uuid
from decimal import Decimal

from api.v1.accounting.models import AccountMoveLine
from tests.api.v1.accounting.conftest import make_bill_payload, make_invoice_payload

# ── Helpers ───────────────────────────────────────────────────────────────────


def _post_invoice(client, headers, coa, journals, partner, amount=300.0):
    payload = make_invoice_payload(
        partner.id, journals["SAJ"]["id"], coa["4000"]["id"], amount=amount
    )
    inv = client.post("/accounting/invoices", json=payload, headers=headers).json()
    return client.post(f"/accounting/invoices/{inv['id']}/post", headers=headers).json()


def _post_bill(client, headers, coa, journals, partner, amount=200.0, po_id=None):
    payload = make_bill_payload(
        partner.id, journals["PURCH"]["id"], coa["5000"]["id"], amount=amount
    )
    if po_id:
        payload["purchase_order_id"] = str(po_id)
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


def _cn_payload(partner_id, journal_id, account_id, cn_type, source_id, amount):
    return {
        "partner_id": str(partner_id),
        "journal_id": journal_id,
        "date": "2026-04-01",
        "invoice_type": cn_type,
        "source_invoice_id": str(source_id),
        "lines": [
            {
                "account_id": account_id,
                "description": "Credit note line",
                "quantity": 1,
                "price_unit": amount,
            }
        ],
    }


def _ar_line(db, invoice_id, company_id):
    from api.v1.accounting.models import Invoice

    db.expire_all()
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if invoice.move_id is None:
        return None
    return (
        db.query(AccountMoveLine)
        .join(AccountMoveLine.account)
        .filter(
            AccountMoveLine.move_id == invoice.move_id,
            AccountMoveLine.company_id == company_id,
        )
        .filter(AccountMoveLine.account.has(is_reconcilable=True))
        .first()
    )


# ── Reset to draft ────────────────────────────────────────────────────────────


class TestResetToDraft:
    def test_reset_an_unpaid_invoice_clears_the_move_and_keeps_the_number(
        self,
        client,
        db,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        inv = _post_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 150.0
        )
        number = inv["number"]
        assert number != "/"

        r = client.post(
            f"/accounting/invoices/{inv['id']}/reset-to-draft",
            json={"reason": "wrong amount"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 200, r.text
        updated = r.json()
        assert updated["status"] == "draft"
        assert updated["number"] == number
        assert Decimal(updated["amount_residual"]) == Decimal("0")

        # Re-posting reuses the same number rather than drawing a new one.
        reposted = client.post(
            f"/accounting/invoices/{inv['id']}/post", headers=acct_admin_headers
        ).json()
        assert reposted["number"] == number

    def test_reset_unreconciles_a_paid_invoice(
        self,
        client,
        db,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        inv = _post_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 90.0
        )
        _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            90.0,
            inv["id"],
        )

        reopened = client.post(
            f"/accounting/invoices/{inv['id']}/reset-to-draft",
            json={"reason": "voiding to redo"},
            headers=acct_admin_headers,
        ).json()
        assert reopened["status"] == "draft"

        # Nothing left reconciled anywhere for this company on that account.
        line = _ar_line(db, inv["id"], acct_company.id)
        assert line is None  # the move itself is gone

    def test_cannot_reset_an_already_draft_document(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        payload = make_invoice_payload(
            default_partner.id, default_journals["SAJ"]["id"], coa["4000"]["id"]
        )
        draft = client.post(
            "/accounting/invoices", json=payload, headers=acct_admin_headers
        ).json()
        r = client.post(
            f"/accounting/invoices/{draft['id']}/reset-to-draft",
            json={"reason": "x"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 409

    def test_reason_is_required(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _post_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 10.0
        )
        r = client.post(
            f"/accounting/invoices/{inv['id']}/reset-to-draft",
            json={"reason": ""},
            headers=acct_admin_headers,
        )
        assert r.status_code == 422

    def test_requires_update_permission(
        self,
        client,
        acct_user_headers,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
    ):
        inv = _post_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 10.0
        )
        r = client.post(
            f"/accounting/invoices/{inv['id']}/reset-to-draft",
            json={"reason": "x"},
            headers=acct_user_headers,
        )
        assert r.status_code == 403

    def test_resetting_a_reversed_invoice_reopens_the_credit_note_too(
        self,
        client,
        db,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        inv = _post_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 100.0
        )
        cn_payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
            inv["id"],
            100.0,
        )
        cn = client.post(
            "/accounting/credit-notes", json=cn_payload, headers=acct_admin_headers
        ).json()
        cn = client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_admin_headers
        ).json()

        source = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_admin_headers
        ).json()
        assert source["status"] == "reversed"
        assert cn["status"] == "posted"
        assert Decimal(cn["amount_residual"]) == Decimal("0")

        # Reset the SOURCE invoice -- the credit note's own pairing with it
        # must be undone too, reopening the credit note's residual.
        client.post(
            f"/accounting/invoices/{inv['id']}/reset-to-draft",
            json={"reason": "redo"},
            headers=acct_admin_headers,
        )
        cn_after = client.get(
            f"/accounting/credit-notes/{cn['id']}", headers=acct_admin_headers
        ).json()
        assert cn_after["status"] == "posted"
        assert Decimal(cn_after["amount_residual"]) == Decimal("100")

    def test_resetting_the_credit_note_reopens_the_source(
        self,
        client,
        db,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        inv = _post_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 60.0
        )
        cn_payload = _cn_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            "out_refund",
            inv["id"],
            60.0,
        )
        cn = client.post(
            "/accounting/credit-notes", json=cn_payload, headers=acct_admin_headers
        ).json()
        cn = client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_admin_headers
        ).json()

        client.post(
            f"/accounting/credit-notes/{cn['id']}/reset-to-draft",
            json={"reason": "redo"},
            headers=acct_admin_headers,
        )
        source_after = client.get(
            f"/accounting/invoices/{inv['id']}", headers=acct_admin_headers
        ).json()
        assert source_after["status"] == "posted"
        assert Decimal(source_after["amount_residual"]) == Decimal("60")


# ── Cancel ────────────────────────────────────────────────────────────────────


class TestCancel:
    def test_cancel_a_draft_invoice_directly(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        payload = make_invoice_payload(
            default_partner.id, default_journals["SAJ"]["id"], coa["4000"]["id"]
        )
        draft = client.post(
            "/accounting/invoices", json=payload, headers=acct_admin_headers
        ).json()
        r = client.post(
            f"/accounting/invoices/{draft['id']}/cancel",
            json={"reason": "no longer needed"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 200
        assert r.json()["status"] == "cancelled"

    def test_cancel_a_posted_invoice_unreconciles_and_voids(
        self,
        client,
        db,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        inv = _post_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 75.0
        )
        _pay(
            client,
            acct_admin_headers,
            default_partner.id,
            default_journals["BNK"]["id"],
            75.0,
            inv["id"],
        )

        r = client.post(
            f"/accounting/invoices/{inv['id']}/cancel",
            json={"reason": "duplicate invoice"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 200, r.text
        updated = r.json()
        assert updated["status"] == "cancelled"
        assert Decimal(updated["amount_residual"]) == Decimal("0")
        assert updated["number"] != "/"

    def test_cannot_cancel_twice(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _post_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 20.0
        )
        client.post(
            f"/accounting/invoices/{inv['id']}/cancel",
            json={"reason": "x"},
            headers=acct_admin_headers,
        )
        r = client.post(
            f"/accounting/invoices/{inv['id']}/cancel",
            json={"reason": "x"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 409

    def test_requires_delete_permission(
        self,
        client,
        acct_user_headers,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
    ):
        inv = _post_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 20.0
        )
        r = client.post(
            f"/accounting/invoices/{inv['id']}/cancel",
            json={"reason": "x"},
            headers=acct_user_headers,
        )
        assert r.status_code == 403

    def test_cancelled_bill_frees_its_purchase_order(
        self,
        client,
        db,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        acct_company,
    ):
        from datetime import date

        from api.v1.purchase.models import PurchaseOrder, PurchaseOrderState

        po = PurchaseOrder(
            id=uuid.uuid4(),
            company_id=acct_company.id,
            vendor_id=default_partner.id,
            state=PurchaseOrderState.purchase,
            name=f"PO-{uuid.uuid4().hex[:8]}",
            date_order=date(2026, 4, 1),
        )
        db.add(po)
        db.commit()

        bill = _post_bill(
            client,
            acct_admin_headers,
            coa,
            default_journals,
            default_partner,
            50.0,
            po_id=po.id,
        )

        # A second bill against the same PO is blocked while the first is live.
        dup_payload = make_bill_payload(
            default_partner.id,
            default_journals["PURCH"]["id"],
            coa["5000"]["id"],
            amount=50.0,
        )
        dup_payload["purchase_order_id"] = str(po.id)
        dup = client.post(
            "/accounting/bills", json=dup_payload, headers=acct_admin_headers
        )
        assert dup.status_code in (409, 422)

        client.post(
            f"/accounting/bills/{bill['id']}/cancel",
            json={"reason": "wrong PO"},
            headers=acct_admin_headers,
        )

        # Now it's free again.
        dup2_payload = make_bill_payload(
            default_partner.id,
            default_journals["PURCH"]["id"],
            coa["5000"]["id"],
            amount=50.0,
        )
        dup2_payload["purchase_order_id"] = str(po.id)
        dup2 = client.post(
            "/accounting/bills", json=dup2_payload, headers=acct_admin_headers
        )
        assert dup2.status_code == 201


# ── Audit trail ───────────────────────────────────────────────────────────────


class TestAudit:
    def test_reset_and_cancel_write_a_reasoned_chatter_note(
        self, client, db, acct_admin_headers, coa, default_journals, default_partner
    ):
        from api.v1.chatter.models import Message

        inv = _post_invoice(
            client, acct_admin_headers, coa, default_journals, default_partner, 15.0
        )
        client.post(
            f"/accounting/invoices/{inv['id']}/reset-to-draft",
            json={"reason": "audit check reset"},
            headers=acct_admin_headers,
        )
        client.post(
            f"/accounting/invoices/{inv['id']}/cancel",
            json={"reason": "audit check cancel"},
            headers=acct_admin_headers,
        )
        db.expire_all()
        bodies = [
            m.body or ""
            for m in db.query(Message)
            .filter(Message.res_model == "invoices", Message.res_id == inv["id"])
            .all()
        ]
        joined = "\n".join(bodies)
        assert "audit check reset" in joined
        assert "audit check cancel" in joined
