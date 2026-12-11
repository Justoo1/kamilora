"""Tests for journal management (POST /accounting/journals, GET /accounting/journals)."""

import uuid


class TestJournalCreate:
    def test_admin_creates_journal_no_accounts(self, client, acct_admin_headers):
        code = f"J{uuid.uuid4().hex[:5].upper()}"
        r = client.post(
            "/accounting/journals",
            json={
                "name": "Misc Journal",
                "code": code,
                "type": "misc" if False else "cash",
            },
            headers=acct_admin_headers,
        )
        # journals don't require accounts — FK is nullable
        assert r.status_code == 201
        body = r.json()
        assert body["code"] == code
        assert body["default_debit_account_id"] is None
        assert body["default_credit_account_id"] is None

    def test_admin_creates_journal_with_accounts(self, client, acct_admin_headers, coa):
        code = f"J{uuid.uuid4().hex[:5].upper()}"
        r = client.post(
            "/accounting/journals",
            json={
                "name": "Test Sales Journal",
                "code": code,
                "type": "sales",
                "default_debit_account_id": coa["1100"]["id"],
                "default_credit_account_id": coa["4000"]["id"],
            },
            headers=acct_admin_headers,
        )
        assert r.status_code == 201
        body = r.json()
        assert body["default_debit_account_id"] == coa["1100"]["id"]
        assert body["default_credit_account_id"] == coa["4000"]["id"]

    def test_all_journal_types_accepted(self, client, acct_admin_headers):
        for jtype in ("sales", "purchase", "cash", "bank"):
            code = f"JT{uuid.uuid4().hex[:4].upper()}"
            r = client.post(
                "/accounting/journals",
                json={"name": f"{jtype} journal", "code": code, "type": jtype},
                headers=acct_admin_headers,
            )
            assert r.status_code == 201, f"type={jtype}: {r.text}"

    def test_duplicate_code_rejected(self, client, acct_admin_headers):
        code = f"DJP{uuid.uuid4().hex[:3].upper()}"
        client.post(
            "/accounting/journals",
            json={"name": "First", "code": code, "type": "cash"},
            headers=acct_admin_headers,
        )
        r2 = client.post(
            "/accounting/journals",
            json={"name": "Duplicate Code", "code": code, "type": "bank"},
            headers=acct_admin_headers,
        )
        assert r2.status_code == 409
        assert "already exists" in r2.json()["message"]

    def test_invalid_account_reference_rejected(self, client, acct_admin_headers):
        code = f"JB{uuid.uuid4().hex[:4].upper()}"
        fake_id = str(uuid.uuid4())
        r = client.post(
            "/accounting/journals",
            json={
                "name": "Bad Acct Journal",
                "code": code,
                "type": "sales",
                "default_debit_account_id": fake_id,
            },
            headers=acct_admin_headers,
        )
        assert r.status_code == 404

    def test_non_admin_rejected(self, client, acct_user_headers):
        r = client.post(
            "/accounting/journals",
            json={"name": "Not Allowed", "code": "NOPE", "type": "cash"},
            headers=acct_user_headers,
        )
        assert r.status_code == 403

    def test_unauthenticated_rejected(self, client):
        r = client.post(
            "/accounting/journals",
            json={"name": "No Auth", "code": "NOAUTH", "type": "cash"},
        )
        assert r.status_code == 401


class TestJournalList:
    def test_any_user_can_list(self, client, acct_user_headers, default_journals):
        r = client.get("/accounting/journals", headers=acct_user_headers)
        assert r.status_code == 200
        journals = r.json()
        assert isinstance(journals, list)
        assert len(journals) >= len(default_journals)

    def test_standard_journals_present(
        self, client, acct_user_headers, default_journals
    ):
        r = client.get("/accounting/journals", headers=acct_user_headers)
        codes = {j["code"] for j in r.json()}
        for code in default_journals:
            assert code in codes

    def test_unauthenticated_rejected(self, client):
        r = client.get("/accounting/journals")
        assert r.status_code == 401
