"""Regression tests for the QA "common bugs" fixed in Accounting.

BUG-42 / CB-06 negatives, CB-01 date order, CB-07/09 numeric bounds and
decimals, BUG-47 / CB-13 near-duplicate names, CB-15 search wildcards, list
sorting, CB-24 audit trail, CB-27 read-only / archived records, CB-28 in-use
deletes.
"""

import uuid
from decimal import Decimal

import pytest

from tests.api.v1.accounting.conftest import make_invoice_payload

# ── Helpers ───────────────────────────────────────────────────────────────────


def _invoice(client, headers, coa, journals, partner, **extra):
    payload = make_invoice_payload(
        partner.id, journals["SAJ"]["id"], coa["4000"]["id"], **extra
    )
    r = client.post("/accounting/invoices", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _post(client, headers, invoice_id):
    r = client.post(f"/accounting/invoices/{invoice_id}/post", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _fields(r) -> dict:
    return (r.json().get("details") or {}).get("fields") or {}


def _messages(db, res_id):
    from api.v1.chatter.models import Message

    db.expire_all()
    return (
        db.query(Message)
        .filter(Message.res_model == "invoices", Message.res_id == uuid.UUID(res_id))
        .order_by(Message.created_at)
        .all()
    )


# ── BUG-42 / CB-06 / CB-07: negatives and bounds on document lines ─────────────


class TestLineAmounts:
    @pytest.mark.parametrize(
        ("field", "value", "message"),
        [
            ("price_unit", -10, "can't be negative"),
            ("quantity", -1, "greater than zero"),
            ("quantity", 0, "greater than zero"),
            ("discount", -5, "can't be negative"),
            ("discount", 101, "100 or less"),
            ("price_unit", "99999999999999", "or less"),
        ],
    )
    def test_invalid_line_value_is_refused_under_its_field(
        self,
        client,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
        field,
        value,
        message,
    ):
        payload = make_invoice_payload(
            default_partner.id, default_journals["SAJ"]["id"], coa["4000"]["id"]
        )
        payload["lines"][0][field] = value
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 422, r.text
        assert message in _fields(r)[f"lines.0.{field}"]

    def test_negative_price_refused_on_bill_and_credit_note(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        line = {
            "account_id": coa["5000"]["id"],
            "description": "x",
            "quantity": 1,
            "price_unit": -1,
        }
        bill = client.post(
            "/accounting/bills",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["PURCH"]["id"],
                "date": "2026-03-05",
                "lines": [line],
            },
            headers=acct_user_headers,
        )
        assert bill.status_code == 422
        cn = client.post(
            "/accounting/credit-notes",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["PURCH"]["id"],
                "date": "2026-03-05",
                "invoice_type": "in_refund",
                "lines": [line],
            },
            headers=acct_user_headers,
        )
        assert cn.status_code == 422

    def test_line_total_too_large_is_422_not_500(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = make_invoice_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            amount=9_000_000_000,
            qty=9_000_000,
        )
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 422
        assert "too large" in _fields(r)["lines.0.price_unit"]

    def test_full_discount_gives_zero_total_never_negative(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = make_invoice_payload(
            default_partner.id, default_journals["SAJ"]["id"], coa["4000"]["id"]
        )
        payload["lines"][0]["discount"] = 100
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 201
        assert Decimal(r.json()["amount_total"]) == 0

    def test_blank_line_description_refused(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = make_invoice_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            description="<p>   </p>",
        )
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 422
        assert "Description is required" in _fields(r)["lines.0.description"]

    def test_payment_amount_more_than_two_decimals_refused(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        _post(client, acct_user_headers, inv["id"])
        r = client.post(
            "/accounting/payments",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["BNK"]["id"],
                "invoice_id": inv["id"],
                "date": "2026-03-10",
                "amount": "10.123",
            },
            headers=acct_user_headers,
        )
        assert r.status_code == 422
        assert "decimal places" in _fields(r)["amount"]

    def test_manual_entry_negative_debit_refused(
        self, client, acct_admin_headers, coa, default_journals
    ):
        r = client.post(
            "/accounting/journal-entries",
            json={
                "journal_id": default_journals["CSH"]["id"],
                "date": "2026-03-01",
                "lines": [
                    {"account_id": coa["1000"]["id"], "debit": "-50"},
                    {"account_id": coa["4000"]["id"], "credit": "-50"},
                ],
            },
            headers=acct_admin_headers,
        )
        assert r.status_code == 422
        assert "can't be negative" in _fields(r)["lines.0.debit"]


# ── CB-01: end before start ────────────────────────────────────────────────────


class TestDateOrder:
    def test_due_before_date_on_create_is_a_field_error(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        payload = make_invoice_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            date="2026-03-15",
            due_date="2026-03-01",
        )
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 422
        assert _fields(r)["due_date"] == ("Due date must be on or after Invoice date.")

    def test_patch_compares_merged_dates(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            date="2026-03-01",
            due_date="2026-03-31",
        )
        # Only the invoice date moves — past the stored due date.
        r = client.patch(
            f"/accounting/invoices/{inv['id']}",
            json={"date": "2026-04-15"},
            headers=acct_user_headers,
        )
        assert r.status_code == 422
        assert "Due date must be on or after" in _fields(r)["due_date"]

    @pytest.mark.parametrize(
        "path",
        [
            "/accounting/reports/trial-balance",
            "/accounting/reports/general-ledger",
            "/accounting/reports/profit-and-loss",
            "/accounting/reports/cash-flow",
            "/accounting/reports/partner-ledger",
            "/accounting/invoices",
            "/accounting/bills",
            "/accounting/credit-notes",
            "/accounting/payments",
        ],
    )
    def test_reversed_range_refused(self, client, acct_admin_headers, path):
        r = client.get(
            path,
            params={"date_from": "2026-06-30", "date_to": "2026-01-01"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 422, r.text
        assert _fields(r)["date_to"] == "To date must be on or after From date."

    def test_ageing_from_after_as_of_refused(self, client, acct_admin_headers):
        r = client.get(
            "/accounting/reports/partner-ageing",
            params={"as_of_date": "2026-01-01", "date_from": "2026-06-30"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 422
        assert "as_of_date" in _fields(r)


# ── BUG-47 / CB-13: near-duplicate config names ────────────────────────────────


class TestNearDuplicates:
    def test_tax_name_differing_by_case_and_spaces_is_a_duplicate(
        self, client, acct_admin_headers
    ):
        name = f"QA VAT {uuid.uuid4().hex[:6]}"
        first = client.post(
            "/accounting/taxes",
            json={"name": name, "type_tax_use": "sale", "amount": "5"},
            headers=acct_admin_headers,
        )
        assert first.status_code == 201, first.text
        dup = client.post(
            "/accounting/taxes",
            json={
                "name": f"  {name.lower().replace(' ', '   ')}  ",
                "type_tax_use": "sale",
                "amount": "5",
            },
            headers=acct_admin_headers,
        )
        assert dup.status_code == 409
        assert "already exists" in _fields(dup)["name"]

    def test_same_tax_name_allowed_for_purchase_use(self, client, acct_admin_headers):
        name = f"QA GST {uuid.uuid4().hex[:6]}"
        for use in ("sale", "purchase"):
            r = client.post(
                "/accounting/taxes",
                json={"name": name, "type_tax_use": use, "amount": "5"},
                headers=acct_admin_headers,
            )
            assert r.status_code == 201, r.text

    def test_tax_rename_into_duplicate_refused(self, client, acct_admin_headers):
        a = f"QA A {uuid.uuid4().hex[:6]}"
        b = f"QA B {uuid.uuid4().hex[:6]}"
        client.post(
            "/accounting/taxes",
            json={"name": a, "amount": "1"},
            headers=acct_admin_headers,
        )
        tb = client.post(
            "/accounting/taxes",
            json={"name": b, "amount": "1"},
            headers=acct_admin_headers,
        ).json()
        r = client.patch(
            f"/accounting/taxes/{tb['id']}",
            json={"name": a.upper()},
            headers=acct_admin_headers,
        )
        assert r.status_code == 409

    def test_tax_name_stored_normalised(self, client, acct_admin_headers):
        r = client.post(
            "/accounting/taxes",
            json={"name": f"  QA   Spaced {uuid.uuid4().hex[:4]} ", "amount": "1"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 201
        assert "  " not in r.json()["name"]
        assert r.json()["name"] == r.json()["name"].strip()

    def test_percent_tax_over_100_refused(self, client, acct_admin_headers):
        r = client.post(
            "/accounting/taxes",
            json={"name": f"QA {uuid.uuid4().hex[:6]}", "amount": "150"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 422
        assert "100 or less" in _fields(r)["amount"]

    def test_whitespace_only_tax_name_refused(self, client, acct_admin_headers):
        r = client.post(
            "/accounting/taxes",
            json={"name": "   ", "amount": "1"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 422
        assert _fields(r)["name"] == "Name is required."

    def test_tax_group_near_duplicate_refused(self, client, acct_admin_headers):
        name = f"QA Group {uuid.uuid4().hex[:6]}"
        assert (
            client.post(
                "/accounting/tax-groups",
                json={"name": name},
                headers=acct_admin_headers,
            ).status_code
            == 201
        )
        r = client.post(
            "/accounting/tax-groups",
            json={"name": name.upper()},
            headers=acct_admin_headers,
        )
        assert r.status_code == 409
        assert "already exists" in _fields(r)["name"]

    def test_journal_code_case_insensitive_and_name_unique(
        self, client, acct_admin_headers
    ):
        code = f"Q{uuid.uuid4().hex[:4].upper()}"
        name = f"QA Journal {uuid.uuid4().hex[:6]}"
        r = client.post(
            "/accounting/journals",
            json={"name": name, "code": code.lower(), "type": "cash"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 201
        assert r.json()["code"] == code  # stored upper-case
        same_code = client.post(
            "/accounting/journals",
            json={"name": "Other", "code": code, "type": "cash"},
            headers=acct_admin_headers,
        )
        assert same_code.status_code == 409
        same_name = client.post(
            "/accounting/journals",
            json={
                "name": f" {name.lower()} ",
                "code": f"Z{uuid.uuid4().hex[:4].upper()}",
                "type": "cash",
            },
            headers=acct_admin_headers,
        )
        assert same_name.status_code == 409
        assert "already exists" in _fields(same_name)["name"]

    def test_journal_code_with_spaces_refused(self, client, acct_admin_headers):
        r = client.post(
            "/accounting/journals",
            json={"name": f"QA {uuid.uuid4().hex[:6]}", "code": "A B", "type": "cash"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 422
        assert "code" in _fields(r)

    def test_account_code_case_insensitive_and_dots_allowed(
        self, client, acct_admin_headers
    ):
        code = f"qa{uuid.uuid4().hex[:4]}.01"
        r = client.post(
            "/accounting/accounts",
            json={"code": code, "name": "QA Sub-account", "type": "asset"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 201, r.text
        assert r.json()["code"] == code.upper()
        dup = client.post(
            "/accounting/accounts",
            json={"code": f" {code.upper()} ", "name": "Again", "type": "asset"},
            headers=acct_admin_headers,
        )
        assert dup.status_code == 409
        assert "already exists" in _fields(dup)["code"]


# ── CB-15 search, list sorting, partner names ──────────────────────────────────


class TestSearchAndSort:
    def test_percent_and_underscore_are_literal(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        tag = uuid.uuid4().hex[:6]
        with_pct = _invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            ref=f"QA-{tag} 100% off",
        )
        _invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            ref=f"QA-{tag} plain",
        )
        r = client.get(
            "/accounting/invoices",
            params={"q": f"{tag} 100%", "size": 100},
            headers=acct_user_headers,
        )
        assert r.status_code == 200
        assert [i["id"] for i in r.json()["items"]] == [with_pct["id"]]

        under = client.get(
            "/accounting/invoices",
            params={"q": f"QA_{tag}", "size": 100},
            headers=acct_user_headers,
        )
        assert under.json()["items"] == []

    def test_quick_search_escapes_wildcards(self, client, acct_admin_headers):
        r = client.get(
            "/accounting/search",
            params={"q": "%_%_%_%_%_%_%_%"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 200
        assert r.json()["results"] == []

    def test_search_by_partner_name_and_partner_name_returned(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        _invoice(client, acct_user_headers, coa, default_journals, default_partner)
        r = client.get(
            "/accounting/invoices",
            params={"q": default_partner.name.upper(), "size": 5},
            headers=acct_user_headers,
        )
        items = r.json()["items"]
        assert items
        assert all(i["partner_name"] == default_partner.name for i in items)

    @pytest.mark.parametrize(
        "path",
        [
            "/accounting/invoices",
            "/accounting/bills",
            "/accounting/credit-notes",
            "/accounting/payments",
            "/accounting/journal-entries",
            "/accounting/bank-statements",
        ],
    )
    def test_unknown_sort_key_falls_back(self, client, acct_admin_headers, path):
        r = client.get(path, params={"sort": "-nope"}, headers=acct_admin_headers)
        assert r.status_code == 200

    def test_sort_by_total_both_directions(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        tag = uuid.uuid4().hex[:6]
        for amount in (30, 10, 20):
            _invoice(
                client,
                acct_user_headers,
                coa,
                default_journals,
                default_partner,
                amount=amount,
                ref=f"SORT-{tag}",
            )
        asc = client.get(
            "/accounting/invoices",
            params={"q": f"SORT-{tag}", "sort": "amount_total"},
            headers=acct_user_headers,
        ).json()["items"]
        desc = client.get(
            "/accounting/invoices",
            params={"q": f"SORT-{tag}", "sort": "-amount_total"},
            headers=acct_user_headers,
        ).json()["items"]
        totals = [Decimal(i["amount_total"]) for i in asc]
        assert totals == sorted(totals) and len(totals) == 3
        assert [i["id"] for i in desc] == [i["id"] for i in reversed(asc)]

    def test_payment_and_entry_search(
        self,
        client,
        acct_user_headers,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
    ):
        inv = _invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        _post(client, acct_user_headers, inv["id"])
        memo = f"MEMO-{uuid.uuid4().hex[:6]}"
        pay = client.post(
            "/accounting/payments",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["BNK"]["id"],
                "invoice_id": inv["id"],
                "date": "2026-03-10",
                "amount": "10.00",
                "ref": memo,
            },
            headers=acct_user_headers,
        )
        assert pay.status_code == 201, pay.text
        r = client.get(
            "/accounting/payments", params={"q": memo}, headers=acct_user_headers
        )
        assert [p["id"] for p in r.json()["items"]] == [pay.json()["id"]]
        assert r.json()["items"][0]["partner_name"] == default_partner.name
        entries = client.get(
            "/accounting/journal-entries",
            params={"q": memo, "sort": "name"},
            headers=acct_admin_headers,
        )
        assert entries.json()["total"] == 1

    def test_config_lists_search(self, client, acct_admin_headers, coa):
        r = client.get(
            "/accounting/accounts",
            params={"q": "receivable"},
            headers=acct_admin_headers,
        )
        assert any(a["code"] == "1100" for a in r.json())
        assert all("receivable" in a["name"].lower() for a in r.json())
        j = client.get(
            "/accounting/journals", params={"q": "%"}, headers=acct_admin_headers
        )
        assert j.json() == []


# ── CB-24: audit trail ────────────────────────────────────────────────────────


class TestAuditTrail:
    def test_create_lines_and_status_are_logged(
        self, client, db, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _invoice(
            client,
            acct_user_headers,
            coa,
            default_journals,
            default_partner,
            amount=100,
        )
        created = _messages(db, inv["id"])
        assert any("Invoice created with 1 line(s)" in (m.body or "") for m in created)

        payload = make_invoice_payload(
            default_partner.id,
            default_journals["SAJ"]["id"],
            coa["4000"]["id"],
            amount=120,
            qty=2,
        )
        payload["lines"].append(
            {
                "account_id": coa["4100"]["id"],
                "description": "Extra",
                "quantity": 1,
                "price_unit": 5,
            }
        )
        r = client.patch(
            f"/accounting/invoices/{inv['id']}",
            json={"lines": payload["lines"]},
            headers=acct_user_headers,
        )
        assert r.status_code == 200, r.text
        bodies = "\n".join(m.body or "" for m in _messages(db, inv["id"]))
        assert "Quantity: 1 → 2" in bodies
        assert "Unit price: 100.00 → 120.00" in bodies
        assert "Line 2 added: Extra" in bodies
        assert "Total: 100.00 USD → 245.00 USD" in bodies

        _post(client, acct_user_headers, inv["id"])
        tracked = [
            tv
            for m in _messages(db, inv["id"])
            for tv in m.tracking_values
            if tv.field_name == "status"
        ]
        assert [(t.old_value, t.new_value) for t in tracked] == [("Draft", "Posted")]

    def test_field_edit_is_tracked_old_to_new(
        self, client, db, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _invoice(
            client, acct_user_headers, coa, default_journals, default_partner, ref="OLD"
        )
        r = client.patch(
            f"/accounting/invoices/{inv['id']}",
            json={"ref": "NEW"},
            headers=acct_user_headers,
        )
        assert r.status_code == 200
        values = [
            (tv.field_label, tv.old_value, tv.new_value)
            for m in _messages(db, inv["id"])
            for tv in m.tracking_values
        ]
        assert ("Reference", "OLD", "NEW") in values

    def test_payment_logged_on_invoice(
        self, client, db, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        _post(client, acct_user_headers, inv["id"])
        client.post(
            "/accounting/payments",
            json={
                "partner_id": str(default_partner.id),
                "journal_id": default_journals["BNK"]["id"],
                "invoice_id": inv["id"],
                "date": "2026-03-10",
                "amount": "40",
            },
            headers=acct_user_headers,
        )
        assert any(
            "of 40.00 USD registered" in (m.body or "")
            for m in _messages(db, inv["id"])
        )


# ── CB-27 / CB-28: lifecycle and in-use records ────────────────────────────────


class TestLifecycle:
    def test_posted_invoice_cannot_be_edited_or_deleted(
        self, client, acct_admin_headers, coa, default_journals, default_partner
    ):
        inv = _invoice(
            client, acct_admin_headers, coa, default_journals, default_partner
        )
        _post(client, acct_admin_headers, inv["id"])
        r = client.patch(
            f"/accounting/invoices/{inv['id']}",
            json={"ref": "changed"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 409
        d = client.delete(
            f"/accounting/invoices/{inv['id']}", headers=acct_admin_headers
        )
        assert d.status_code == 409

    def test_archived_account_refused_on_new_lines(
        self,
        client,
        acct_admin_headers,
        acct_user_headers,
        default_journals,
        default_partner,
    ):
        acct = client.post(
            "/accounting/accounts",
            json={
                "code": f"QA{uuid.uuid4().hex[:4].upper()}",
                "name": "QA archived income",
                "type": "income",
            },
            headers=acct_admin_headers,
        ).json()
        client.patch(
            f"/accounting/accounts/{acct['id']}",
            json={"is_active": False},
            headers=acct_admin_headers,
        )
        payload = make_invoice_payload(
            default_partner.id, default_journals["SAJ"]["id"], acct["id"]
        )
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 422
        assert "archived" in _fields(r)["lines.0.account_id"]

    def test_archived_partner_refused(
        self, client, db, acct_user_headers, acct_company, coa, default_journals
    ):
        from api.v1.partners.models import Partner

        partner = Partner(
            id=uuid.uuid4(),
            company_id=acct_company.id,
            name=f"QA Archived {uuid.uuid4().hex[:4]}",
            partner_type="company",
            is_active=False,
        )
        db.add(partner)
        db.commit()
        payload = make_invoice_payload(
            partner.id, default_journals["SAJ"]["id"], coa["4000"]["id"]
        )
        r = client.post("/accounting/invoices", json=payload, headers=acct_user_headers)
        assert r.status_code == 422
        assert "archived" in _fields(r)["partner_id"]

    def test_fully_reversed_invoice_cannot_be_reversed_again(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        inv = _invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        _post(client, acct_user_headers, inv["id"])
        cn = client.post(
            f"/accounting/invoices/{inv['id']}/reverse",
            json={"date": "2026-03-10"},
            headers=acct_user_headers,
        ).json()
        posted = client.post(
            f"/accounting/credit-notes/{cn['id']}/post", headers=acct_user_headers
        )
        assert posted.status_code == 200, posted.text
        again = client.post(
            f"/accounting/invoices/{inv['id']}/reverse",
            json={"date": "2026-03-11"},
            headers=acct_user_headers,
        )
        assert again.status_code == 409
        assert "already been fully reversed" in again.json()["message"]

    def test_credit_note_against_draft_or_wrong_type_refused(
        self, client, acct_user_headers, coa, default_journals, default_partner
    ):
        draft = _invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        body = {
            "partner_id": str(default_partner.id),
            "journal_id": default_journals["SAJ"]["id"],
            "date": "2026-04-01",
            "invoice_type": "out_refund",
            "source_invoice_id": draft["id"],
            "lines": [
                {
                    "account_id": coa["4000"]["id"],
                    "description": "x",
                    "quantity": 1,
                    "price_unit": 1,
                }
            ],
        }
        r = client.post(
            "/accounting/credit-notes", json=body, headers=acct_user_headers
        )
        assert r.status_code == 409
        assert "source_invoice_id" in _fields(r)

        _post(client, acct_user_headers, draft["id"])
        body["invoice_type"] = "in_refund"
        body["lines"][0]["account_id"] = coa["5000"]["id"]
        wrong = client.post(
            "/accounting/credit-notes", json=body, headers=acct_user_headers
        )
        assert wrong.status_code == 422
        assert "vendor bill" in _fields(wrong)["source_invoice_id"]

    def test_account_with_journal_items_delete_names_the_use(
        self,
        client,
        acct_admin_headers,
        acct_user_headers,
        coa,
        default_journals,
        default_partner,
    ):
        inv = _invoice(
            client, acct_user_headers, coa, default_journals, default_partner
        )
        _post(client, acct_user_headers, inv["id"])
        r = client.delete(
            f"/accounting/accounts/{coa['4000']['id']}", headers=acct_admin_headers
        )
        assert r.status_code == 409
        assert "journal item" in r.json()["message"]

    def test_manual_entry_to_archived_account_refused(
        self, client, acct_admin_headers, coa, default_journals
    ):
        acct = client.post(
            "/accounting/accounts",
            json={
                "code": f"QJ{uuid.uuid4().hex[:4].upper()}",
                "name": "QA archived asset",
                "type": "asset",
            },
            headers=acct_admin_headers,
        ).json()
        client.patch(
            f"/accounting/accounts/{acct['id']}",
            json={"is_active": False},
            headers=acct_admin_headers,
        )
        r = client.post(
            "/accounting/journal-entries",
            json={
                "journal_id": default_journals["CSH"]["id"],
                "date": "2026-03-01",
                "lines": [
                    {"account_id": acct["id"], "debit": "5"},
                    {"account_id": coa["1000"]["id"], "credit": "5"},
                ],
            },
            headers=acct_admin_headers,
        )
        assert r.status_code == 422
        assert "archived" in _fields(r)["lines.0.account_id"]

    def test_validated_statement_is_read_only(
        self, client, acct_admin_headers, default_journals
    ):
        stmt = client.post(
            "/accounting/bank-statements",
            json={
                "journal_id": default_journals["BNK"]["id"],
                "date": "2026-03-31",
                "name": f"QA-STM-{uuid.uuid4().hex[:6]}",
            },
            headers=acct_admin_headers,
        )
        assert stmt.status_code == 201, stmt.text
        sid = stmt.json()["id"]
        v = client.post(
            f"/accounting/bank-statements/{sid}/validate", headers=acct_admin_headers
        )
        assert v.status_code == 200, v.text
        add = client.post(
            f"/accounting/bank-statements/{sid}/lines",
            json={"date": "2026-03-31", "amount": "10"},
            headers=acct_admin_headers,
        )
        assert add.status_code == 409
        again = client.post(
            f"/accounting/bank-statements/{sid}/validate", headers=acct_admin_headers
        )
        assert again.status_code == 409
