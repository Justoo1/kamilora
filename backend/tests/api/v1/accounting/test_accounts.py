"""Tests for the Chart of Accounts (POST /accounting/accounts, GET /accounting/accounts)."""

import uuid


class TestAccountCreate:
    def test_admin_creates_account(self, client, acct_admin_headers):
        code = f"T{uuid.uuid4().hex[:4].upper()}"
        r = client.post(
            "/accounting/accounts",
            json={"code": code, "name": "Test Asset Account", "type": "asset"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 201
        body = r.json()
        assert body["code"] == code
        assert body["name"] == "Test Asset Account"
        assert body["type"] == "asset"
        assert body["is_reconcilable"] is False
        assert "id" in body
        assert "company_id" in body

    def test_all_account_types_accepted(self, client, acct_admin_headers):
        for acct_type in ("asset", "liability", "equity", "income", "expense"):
            code = f"TY{uuid.uuid4().hex[:4].upper()}"
            r = client.post(
                "/accounting/accounts",
                json={"code": code, "name": f"{acct_type} account", "type": acct_type},
                headers=acct_admin_headers,
            )
            assert r.status_code == 201, f"type={acct_type}: {r.text}"
            assert r.json()["type"] == acct_type

    def test_reconcilable_flag_stored(self, client, acct_admin_headers):
        code = f"RC{uuid.uuid4().hex[:4].upper()}"
        r = client.post(
            "/accounting/accounts",
            json={
                "code": code,
                "name": "Reconcilable AR",
                "type": "asset",
                "is_reconcilable": True,
            },
            headers=acct_admin_headers,
        )
        assert r.status_code == 201
        assert r.json()["is_reconcilable"] is True

    def test_notes_stored(self, client, acct_admin_headers):
        code = f"NT{uuid.uuid4().hex[:4].upper()}"
        r = client.post(
            "/accounting/accounts",
            json={
                "code": code,
                "name": "Noted Account",
                "type": "expense",
                "notes": "For rent only",
            },
            headers=acct_admin_headers,
        )
        assert r.status_code == 201
        assert r.json()["notes"] == "For rent only"

    def test_duplicate_code_rejected(self, client, acct_admin_headers):
        code = f"DUP{uuid.uuid4().hex[:3].upper()}"
        payload = {"code": code, "name": "First", "type": "asset"}
        client.post("/accounting/accounts", json=payload, headers=acct_admin_headers)

        r2 = client.post(
            "/accounting/accounts", json=payload, headers=acct_admin_headers
        )
        assert r2.status_code == 409
        assert "already exists" in r2.json()["message"]

    def test_non_admin_is_rejected(self, client, acct_user_headers):
        r = client.post(
            "/accounting/accounts",
            json={"code": "NOAUTH", "name": "Unauthorized", "type": "asset"},
            headers=acct_user_headers,
        )
        assert r.status_code == 403

    def test_unauthenticated_is_rejected(self, client):
        r = client.post(
            "/accounting/accounts",
            json={"code": "NOAUTH2", "name": "No auth", "type": "asset"},
        )
        assert r.status_code == 401

    def test_invalid_account_type_rejected(self, client, acct_admin_headers):
        r = client.post(
            "/accounting/accounts",
            json={"code": "BAD1", "name": "Bad Type", "type": "not_a_type"},
            headers=acct_admin_headers,
        )
        assert r.status_code == 422


class TestAccountList:
    def test_any_user_can_list(self, client, acct_user_headers, coa):
        r = client.get("/accounting/accounts", headers=acct_user_headers)
        assert r.status_code == 200
        accounts = r.json()
        assert isinstance(accounts, list)
        assert len(accounts) >= len(coa)

    def test_list_ordered_by_code(self, client, acct_user_headers):
        r = client.get("/accounting/accounts", headers=acct_user_headers)
        assert r.status_code == 200
        codes = [a["code"] for a in r.json()]
        assert codes == sorted(codes)

    def test_admin_can_list(self, client, acct_admin_headers, coa):
        r = client.get("/accounting/accounts", headers=acct_admin_headers)
        assert r.status_code == 200
        assert len(r.json()) >= len(coa)

    def test_unauthenticated_is_rejected(self, client):
        r = client.get("/accounting/accounts")
        assert r.status_code == 401

    def test_coa_accounts_present(self, client, acct_user_headers, coa):
        r = client.get("/accounting/accounts", headers=acct_user_headers)
        existing_codes = {a["code"] for a in r.json()}
        for code in coa:
            assert code in existing_codes, f"Account {code} missing from list"
