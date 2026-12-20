"""Settings → Apps (per-company installed apps) and invoice payment details."""

import pytest

from core.apps import CORE_APPS


@pytest.fixture
def admin_headers(admin_auth_headers):
    return admin_auth_headers


@pytest.fixture
def clean_company(db, seeded_company):
    """The test tenant with no app choice and no payment details, restored
    afterwards: the database session is shared across tests."""
    from api.v1.company.schemas import CompanyPaymentDetails

    fields = list(CompanyPaymentDetails.model_fields)
    saved = {"installed_apps": seeded_company.installed_apps}
    saved |= {name: getattr(seeded_company, name) for name in fields}
    seeded_company.installed_apps = None
    for name in fields:
        setattr(seeded_company, name, None)
    db.commit()
    yield seeded_company
    db.refresh(seeded_company)
    for name, value in saved.items():
        setattr(seeded_company, name, value)
    db.commit()


# ── Apps ──────────────────────────────────────────────────────────────────────


class TestCompanyApps:
    def test_default_is_every_offered_app(self, client, admin_headers, clean_company):
        resp = client.get("/company/apps", headers=admin_headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["installed_apps"] is None
        assert body["core_apps"] == list(CORE_APPS)

    def test_install_a_subset_keeps_core_apps(
        self, client, admin_headers, clean_company
    ):
        resp = client.put(
            "/company/apps",
            json={"installed_apps": ["accounting", "HR "]},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["installed_apps"] == sorted({"accounting", "hr", *CORE_APPS})

    def test_me_offers_only_installed_apps(
        self, client, admin_headers, clean_company, monkeypatch
    ):
        from core.config import config

        monkeypatch.setattr(config, "ENABLED_APPS", None)
        client.put(
            "/company/apps",
            json={"installed_apps": ["accounting"]},
            headers=admin_headers,
        )
        me = client.get("/users/me", headers=admin_headers).json()
        assert me["enabled_apps"] == sorted({"accounting", *CORE_APPS})

    def test_me_is_capped_by_the_deployment(
        self, client, admin_headers, clean_company, monkeypatch
    ):
        from core.config import config

        monkeypatch.setattr(config, "ENABLED_APPS", ["dashboard", "settings", "hr"])
        client.put(
            "/company/apps",
            json={"installed_apps": ["hr", "accounting"]},
            headers=admin_headers,
        )
        me = client.get("/users/me", headers=admin_headers).json()
        assert me["enabled_apps"] == ["dashboard", "settings", "hr"]
        offered = client.get("/company/apps", headers=admin_headers).json()
        assert offered["offered_apps"] == ["dashboard", "settings", "hr"]

    def test_null_restores_every_app(
        self, client, admin_headers, clean_company, monkeypatch
    ):
        from core.config import config

        monkeypatch.setattr(config, "ENABLED_APPS", None)
        client.put(
            "/company/apps", json={"installed_apps": ["hr"]}, headers=admin_headers
        )
        resp = client.put(
            "/company/apps", json={"installed_apps": None}, headers=admin_headers
        )
        assert resp.json()["installed_apps"] is None
        me = client.get("/users/me", headers=admin_headers).json()
        assert me["enabled_apps"] is None

    def test_a_bad_id_is_a_field_error(self, client, admin_headers, clean_company):
        resp = client.put(
            "/company/apps",
            json={"installed_apps": ["hr", "not an app"]},
            headers=admin_headers,
        )
        assert resp.status_code == 422
        assert "not an app id" in resp.json()["details"]["fields"]["installed_apps"]

    def test_non_admin_is_refused(self, client, auth_headers):
        assert client.get("/company/apps", headers=auth_headers).status_code == 403
        resp = client.put(
            "/company/apps", json={"installed_apps": ["hr"]}, headers=auth_headers
        )
        assert resp.status_code == 403


# ── Payment details ───────────────────────────────────────────────────────────


class TestPaymentDetails:
    def test_set_then_clear(self, client, admin_headers, clean_company):
        resp = client.put(
            "/company/payment-details",
            json={
                "bank_name": "  Example Bank ",
                "bank_account_name": "Example Org",
                "bank_account_number": "0012345678",
                "bank_branch_code": "030100",
                "bank_swift_code": "exmp ke nx",
                "payment_instructions": "Quote the invoice number.",
            },
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["bank_name"] == "Example Bank"
        assert body["bank_swift_code"] == "EXMPKENX"

        # A replace: what is left out or blank is cleared.
        cleared = client.put(
            "/company/payment-details",
            json={"bank_name": "Example Bank", "bank_account_number": "   "},
            headers=admin_headers,
        ).json()
        assert cleared["bank_name"] == "Example Bank"
        assert cleared["bank_account_number"] is None
        assert cleared["payment_instructions"] is None

    def test_too_long_is_a_field_error(self, client, admin_headers, clean_company):
        resp = client.put(
            "/company/payment-details",
            json={"bank_swift_code": "X" * 17},
            headers=admin_headers,
        )
        assert resp.status_code == 422

    def test_report_shows_its_own_company_not_another(self, db, clean_company):
        """Each report prints the company that owns the document. It once took
        whichever company the database returned first, so another tenant's
        name and bank details could end up on an invoice."""
        import uuid

        from api.v1.accounting.report_contexts import _company_ctx
        from api.v1.company.models import Company

        other = Company(
            id=uuid.uuid4(),
            company_name=f"Other {uuid.uuid4().hex[:6]}",
            bank_name="Other Bank",
            bank_account_number="9999999999",
        )
        db.add(other)
        db.commit()
        try:
            ctx = _company_ctx(db, clean_company.id)
            assert ctx["name"] == (clean_company.company_name or "Company")
            assert ctx["payment"] == {}
            assert _company_ctx(db, other.id)["payment"]["bank_name"] == "Other Bank"
        finally:
            db.delete(other)
            db.commit()

    def test_not_on_the_public_company_record(
        self, client, admin_headers, auth_headers, clean_company
    ):
        client.put(
            "/company/payment-details",
            json={"bank_account_number": "0012345678"},
            headers=admin_headers,
        )
        public = client.get("/company/", headers=admin_headers).json()
        assert "bank_account_number" not in public

    def test_non_admin_is_refused(self, client, auth_headers):
        resp = client.get("/company/payment-details", headers=auth_headers)
        assert resp.status_code == 403

    def test_reaches_the_report_context(self, client, db, admin_headers, clean_company):
        from api.v1.accounting.report_contexts import _company_ctx

        client.put(
            "/company/payment-details",
            json={"bank_name": "Example Bank", "bank_account_number": "0012345678"},
            headers=admin_headers,
        )
        db.expire_all()
        payment = _company_ctx(db, clean_company.id)["payment"]
        assert payment == {
            "bank_name": "Example Bank",
            "bank_account_number": "0012345678",
        }


# ── Working with no connection ────────────────────────────────────────────────


class TestOfflineSettings:
    @pytest.fixture
    def restore(self, db, seeded_company):
        saved = (seeded_company.offline_allowed, seeded_company.offline_max_days)
        seeded_company.offline_allowed, seeded_company.offline_max_days = True, 14
        db.commit()
        yield
        db.refresh(seeded_company)
        seeded_company.offline_allowed, seeded_company.offline_max_days = saved
        db.commit()

    def test_any_user_reads_but_cannot_change(
        self, client, db, seeded_company, restore
    ):
        import uuid

        from tests.helpers.users import bearer_for_email, create_verified_user

        email = f"offline_{uuid.uuid4().hex[:8]}@test.com"
        create_verified_user(db, email=email, company_id=seeded_company.id)
        db.commit()
        auth_headers = bearer_for_email(email)
        resp = client.get("/company/offline-settings", headers=auth_headers)
        assert resp.status_code == 200, resp.text
        assert resp.json() == {"offline_allowed": True, "offline_max_days": 14}
        resp = client.put(
            "/company/offline-settings",
            json={"offline_allowed": False, "offline_max_days": 7},
            headers=auth_headers,
        )
        assert resp.status_code == 403, resp.text
        assert client.get("/company/offline-settings", headers=auth_headers).json() == {
            "offline_allowed": True,
            "offline_max_days": 14,
        }

    def test_admin_changes(self, client, admin_headers, restore):
        body = {"offline_allowed": False, "offline_max_days": 7}
        resp = client.put("/company/offline-settings", json=body, headers=admin_headers)
        assert resp.status_code == 200, resp.text
        assert resp.json() == body
        resp = client.get("/company/offline-settings", headers=admin_headers)
        assert resp.json() == body

    @pytest.mark.parametrize("days", [0, -1, 91])
    def test_days_are_bounded(self, client, admin_headers, restore, days):
        resp = client.put(
            "/company/offline-settings",
            json={"offline_allowed": True, "offline_max_days": days},
            headers=admin_headers,
        )
        assert resp.status_code == 422, resp.text
        message = resp.json()["details"]["fields"]["offline_max_days"]
        # The settings page's own label, not "Offline max days".
        assert message.startswith("Days a device may go without syncing must be")
