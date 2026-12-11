"""Tests for the generic /app_guides/{app_name} endpoints.

Piloted against `sop_tracker`, whose `configure` verb (already used to gate
Document Types / Word Exceptions) doubles as "may manage this app's guide" —
the same verb any other app opts in with, rather than a bespoke permission
per app.
"""

import uuid
from io import BytesIO
from unittest.mock import patch

import pytest

from core.security import generate_otp

# A real one-page PDF, so libmagic's magic-byte check passes.
_PDF_BYTES = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
)


def _make_grouped_user(client, db, seeded_company, *, groups: list[tuple[str, str]]):
    """Register a verified user, attach them to `seeded_company`, and grant
    every (app_name, group_name) SecurityGroup in `groups`."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"guide_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()

    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)

    user.company_id = seeded_company.id

    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name, SecurityGroup.name == group_name
            )
            .first()
        )
        assert group is not None, (
            f"({app_name}, {group_name}) should be auto-synced at startup"
        )
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id)
        )

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password}


def _login(client, creds):
    response = client.post(
        "/auth/token",
        data={"username": creds["email"], "password": creds["password"]},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def sop_admin_headers(client, db, seeded_company):
    """A Document Admin — holds sop_tracker's `configure` verb."""
    creds = _make_grouped_user(
        client, db, seeded_company, groups=[("sop_tracker", "Document Admin")]
    )
    return _login(client, creds)


@pytest.fixture
def sop_user_headers(client, db, seeded_company):
    """A Document User — a real sop_tracker group, but without `configure`."""
    creds = _make_grouped_user(
        client, db, seeded_company, groups=[("sop_tracker", "Document User")]
    )
    return _login(client, creds)


class TestGetGuide:
    def test_returns_empty_metadata_when_none_uploaded(self, client, sop_user_headers):
        # A never-before-seen app_name — the GET endpoint doesn't require any
        # sop_tracker-specific right, so any authenticated user can probe it.
        app_name = f"probe_{uuid.uuid4().hex[:8]}"
        response = client.get(f"/app_guides/{app_name}", headers=sop_user_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["app_name"] == app_name
        assert data["file_name"] is None

    def test_unauthenticated(self, client):
        response = client.get("/app_guides/sop_tracker")
        assert response.status_code == 401


class TestUploadGuide:
    def test_app_admin_can_upload(self, client, sop_admin_headers):
        response = client.patch(
            "/app_guides/sop_tracker",
            headers=sop_admin_headers,
            files={"file": ("guide.pdf", BytesIO(_PDF_BYTES), "application/pdf")},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["file_name"] == "guide.pdf"
        assert data["uploaded_at"] is not None

    def test_platform_admin_bypasses(self, client, admin_auth_headers):
        """A platform system admin may manage any app's guide, with no
        sop_tracker group membership at all."""
        response = client.patch(
            "/app_guides/sop_tracker",
            headers=admin_auth_headers,
            files={"file": ("guide.pdf", BytesIO(_PDF_BYTES), "application/pdf")},
        )
        assert response.status_code == 200

    def test_plain_app_user_forbidden(self, client, sop_user_headers):
        """Holding a real sop_tracker group isn't enough — `configure`
        specifically is required, mirroring Document Types / Word
        Exceptions."""
        response = client.patch(
            "/app_guides/sop_tracker",
            headers=sop_user_headers,
            files={"file": ("guide.pdf", BytesIO(_PDF_BYTES), "application/pdf")},
        )
        assert response.status_code == 403

    def test_unauthenticated(self, client):
        response = client.patch(
            "/app_guides/sop_tracker",
            files={"file": ("guide.pdf", BytesIO(_PDF_BYTES), "application/pdf")},
        )
        assert response.status_code == 401

    def test_non_pdf_rejected(self, client, sop_admin_headers):
        response = client.patch(
            "/app_guides/sop_tracker",
            headers=sop_admin_headers,
            files={"file": ("guide.pdf", BytesIO(b"not a pdf"), "application/pdf")},
        )
        assert response.status_code == 400

    def test_oversized_upload_rejected(self, client, sop_admin_headers, monkeypatch):
        monkeypatch.setattr("api.v1.app_guides.services._GUIDE_MAX_BYTES", 10)
        response = client.patch(
            "/app_guides/sop_tracker",
            headers=sop_admin_headers,
            files={"file": ("guide.pdf", BytesIO(_PDF_BYTES), "application/pdf")},
        )
        assert response.status_code == 413

    def test_different_apps_do_not_leak_into_each_other(
        self, client, sop_admin_headers
    ):
        """sop_tracker's guide and some other app's guide are independent
        rows — uploading one must not affect the other."""
        other_app = f"other_{uuid.uuid4().hex[:8]}"
        upload = client.patch(
            "/app_guides/sop_tracker",
            headers=sop_admin_headers,
            files={"file": ("sop-guide.pdf", BytesIO(_PDF_BYTES), "application/pdf")},
        )
        assert upload.status_code == 200

        other = client.get(f"/app_guides/{other_app}", headers=sop_admin_headers)
        assert other.status_code == 200
        assert other.json()["file_name"] is None

    def test_replacing_it_drops_the_old_bytes(self, client, sop_admin_headers):
        from api.v1.app_guides import services

        real_store_upload = services.store_upload
        captured: dict = {}

        def _capture(*args, **kwargs):
            result = real_store_upload(*args, **kwargs)
            captured.setdefault("first", result[:2])
            return result

        with patch("api.v1.app_guides.services.store_upload", side_effect=_capture):
            first = client.patch(
                "/app_guides/sop_tracker",
                headers=sop_admin_headers,
                files={"file": ("old.pdf", BytesIO(_PDF_BYTES), "application/pdf")},
            )
        assert first.status_code == 200
        prev_backend, prev_key = captured["first"]

        with patch("api.v1.app_guides.services.delete_stored") as mock_delete:
            second = client.patch(
                "/app_guides/sop_tracker",
                headers=sop_admin_headers,
                files={"file": ("new.pdf", BytesIO(_PDF_BYTES), "application/pdf")},
            )
        assert second.status_code == 200
        assert second.json()["file_name"] == "new.pdf"
        mock_delete.assert_called_once_with(prev_backend, prev_key)


class TestGetGuidePdf:
    def test_404_when_none_uploaded(self, client, sop_user_headers):
        app_name = f"probe_{uuid.uuid4().hex[:8]}"
        response = client.get(f"/app_guides/{app_name}/pdf", headers=sop_user_headers)
        assert response.status_code == 404

    def test_unauthenticated(self, client):
        response = client.get("/app_guides/sop_tracker/pdf")
        assert response.status_code == 401

    def test_any_authenticated_user_can_view_after_upload(
        self, client, sop_admin_headers, sop_user_headers
    ):
        upload = client.patch(
            "/app_guides/sop_tracker",
            headers=sop_admin_headers,
            files={"file": ("guide.pdf", BytesIO(_PDF_BYTES), "application/pdf")},
        )
        assert upload.status_code == 200

        response = client.get("/app_guides/sop_tracker/pdf", headers=sop_user_headers)
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.content == _PDF_BYTES


class TestDeleteGuide:
    def test_app_admin_can_delete(self, client, sop_admin_headers):
        client.patch(
            "/app_guides/sop_tracker",
            headers=sop_admin_headers,
            files={"file": ("guide.pdf", BytesIO(_PDF_BYTES), "application/pdf")},
        )
        response = client.delete("/app_guides/sop_tracker", headers=sop_admin_headers)
        assert response.status_code == 204

        after = client.get("/app_guides/sop_tracker", headers=sop_admin_headers)
        assert after.json()["file_name"] is None

    def test_plain_app_user_forbidden(self, client, sop_user_headers):
        response = client.delete("/app_guides/sop_tracker", headers=sop_user_headers)
        assert response.status_code == 403

    def test_unauthenticated(self, client):
        response = client.delete("/app_guides/sop_tracker")
        assert response.status_code == 401
