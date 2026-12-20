"""Tests for the /company endpoints."""

from io import BytesIO
from unittest.mock import patch

import pytest

# ── Minimal test fixtures for SEC-004 ─────────────────────────────────────────

# Minimal valid SVG. libmagic reports this as text/xml; our _detect_mime
# promotes it to image/svg+xml via the <svg marker check.
_SVG_BYTES = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1">'
    b"<rect width='1' height='1'/>"
    b"</svg>"
)

# Malicious SVG with an embedded <script> tag — the classic stored-XSS payload.
_XSS_SVG_BYTES = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1">'
    b"<script>alert('xss')</script>"
    b"</svg>"
)

# Fake PNG bytes returned by the mocked cairosvg so tests need no system libs.
_FAKE_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde"
)


@pytest.fixture
def admin_headers(admin_auth_headers):
    """Alias root conftest's admin_auth_headers for readability."""
    return admin_auth_headers


# ── GET /company/ ─────────────────────────────────────────────────────────────


class TestGetCompany:
    def test_authenticated_returns_company(self, client, admin_headers):
        response = client.get("/company/", headers=admin_headers)
        assert response.status_code == 200
        data = response.json()
        assert "id" in data
        assert data["company_name"] is not None

    def test_no_company_is_forbidden(self, client, auth_headers):
        """An account that belongs to no company has no company to read:
        there is no "first company" to fall back on (Phase 15)."""
        response = client.get("/company/", headers=auth_headers)
        assert response.status_code == 403

    def test_unauthenticated(self, client):
        response = client.get("/company/")
        assert response.status_code == 401

    def test_returns_non_null_name(self, client, admin_headers):
        response = client.get("/company/", headers=admin_headers)
        data = response.json()
        assert data["company_name"] is not None
        # Colors and currency fields are present (value may vary with test order)
        assert "primary_color" in data
        assert "default_currency" in data

    def test_response_shape(self, client, admin_headers):
        response = client.get("/company/", headers=admin_headers)
        data = response.json()
        expected_fields = {
            "id",
            "company_name",
            "tagline",
            "website",
            "email",
            "phone",
            "address_line1",
            "city",
            "state",
            "postal_code",
            "country",
            "default_currency",
            "fiscal_year_end",
            "default_terms_and_conditions",
            "expiration_duration",
            "primary_color",
            "secondary_color",
            "accent_color",
            "logo",
            "favicon",
            "created_at",
            "updated_at",
        }
        assert expected_fields.issubset(data.keys())


# ── PATCH /company/update ─────────────────────────────────────────────────────


class TestUpdateCompany:
    def test_admin_can_update_text_fields(self, client, admin_headers):
        response = client.patch(
            "/company/update",
            headers=admin_headers,
            data={
                "company_name": "Updated Corp",
                "tagline": "Science first",
                "city": "Boston",
                "primary_color": "#123456",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["company_name"] == "Updated Corp"
        assert data["tagline"] == "Science first"
        assert data["city"] == "Boston"
        assert data["primary_color"] == "#123456"

    def test_admin_can_set_default_terms_and_conditions(self, client, admin_headers):
        response = client.patch(
            "/company/update",
            headers=admin_headers,
            data={"default_terms_and_conditions": "Payment due within 30 days."},
        )
        assert response.status_code == 200
        assert (
            response.json()["default_terms_and_conditions"]
            == "Payment due within 30 days."
        )

    def test_admin_can_set_expiration_duration(self, client, admin_headers):
        response = client.patch(
            "/company/update",
            headers=admin_headers,
            data={"expiration_duration": 120},
        )
        assert response.status_code == 200
        assert response.json()["expiration_duration"] == 120

    def test_negative_expiration_duration_returns_422(self, client, admin_headers):
        response = client.patch(
            "/company/update",
            headers=admin_headers,
            data={"expiration_duration": -1},
        )
        assert response.status_code == 422

    def test_unauthenticated(self, client):
        response = client.patch("/company/update", data={"company_name": "Hack"})
        assert response.status_code == 401

    def test_non_admin_returns_403(self, client, auth_headers):
        """Regular authenticated user (is_admin=False) should be forbidden."""
        response = client.patch(
            "/company/update",
            headers=auth_headers,
            data={"company_name": "Should fail"},
        )
        assert response.status_code == 403

    def test_logo_upload_calls_r2(self, client, admin_headers):
        fake_url = "https://pub.r2.dev/company/logos/test.png"
        with patch("api.v1.company.services.save_company_file", return_value=fake_url):
            response = client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("logo.png", BytesIO(b"fake-png"), "image/png")},
            )
        assert response.status_code == 200
        assert response.json()["logo"] == fake_url

    def test_invalid_logo_type_rejected(self, client, admin_headers):
        """PDF bytes are rejected even when Content-Type claims image/png."""
        with patch("api.v1.company.utils._r2_client"):
            response = client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("bad.pdf", BytesIO(b"%PDF-1.4\n"), "application/pdf")},
            )
        assert response.status_code == 400

    def test_valid_png_magic_bytes_accepted(self, client, admin_headers):
        """Real PNG magic bytes pass validation and are forwarded to R2."""
        png_bytes = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR"
            b"\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00"
            b"\x90wS\xde"
        )
        with patch("api.v1.company.utils._r2_client") as mock_r2:
            mock_r2.return_value.upload_fileobj.return_value = None
            response = client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("logo.png", BytesIO(png_bytes), "image/png")},
            )
        assert response.status_code == 200
        # Extension must be derived from detected MIME, not the user-supplied name
        logo_url = response.json()["logo"]
        assert logo_url is not None
        assert logo_url.endswith(".png")

    def test_valid_jpeg_magic_bytes_accepted(self, client, admin_headers):
        """Real JPEG magic bytes pass validation and are forwarded to R2."""
        jpeg_bytes = (
            b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        )
        with patch("api.v1.company.utils._r2_client") as mock_r2:
            mock_r2.return_value.upload_fileobj.return_value = None
            response = client.patch(
                "/company/update",
                headers=admin_headers,
                files={"favicon": ("favicon.jpg", BytesIO(jpeg_bytes), "image/jpeg")},
            )
        assert response.status_code == 200
        assert response.json()["favicon"].endswith(".jpg")

    def test_php_disguised_as_png_rejected(self, client, admin_headers):
        """
        SEC-006 acceptance criterion: malware.php with spoofed image/png
        Content-Type is rejected because the bytes don't match PNG magic.
        """
        php_bytes = b"<?php system($_GET['cmd']); ?>"
        with patch("api.v1.company.utils._r2_client"):
            response = client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("malware.php", BytesIO(php_bytes), "image/png")},
            )
        assert response.status_code == 400

    def test_upload_error_detail_does_not_leak_path(self, client, admin_headers):
        """400 error detail must not reveal internal filesystem paths."""
        php_bytes = b"<?php echo 'pwned'; ?>"
        with patch("api.v1.company.utils._r2_client"):
            response = client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("shell.php", BytesIO(php_bytes), "image/jpeg")},
            )
        assert response.status_code == 400
        detail = response.json()["message"]
        assert "/app" not in detail
        assert "traceback" not in detail.lower()


# ── DELETE /company/logo ──────────────────────────────────────────────────────


class TestDeleteLogo:
    def test_admin_can_delete_logo(self, client, admin_headers):
        with patch("api.v1.company.services.delete_company_file"):
            response = client.delete("/company/logo", headers=admin_headers)
        assert response.status_code == 200
        assert response.json()["logo"] is None

    def test_unauthenticated(self, client):
        response = client.delete("/company/logo")
        assert response.status_code == 401

    def test_non_admin_returns_403(self, client, auth_headers):
        response = client.delete("/company/logo", headers=auth_headers)
        assert response.status_code == 403


# ── Field length validation ───────────────────────────────────────────────────


class TestCompanyFieldLengthValidation:
    def test_oversized_company_name_returns_422(self, client, admin_headers):
        """100 KB company_name must be rejected before reaching the database."""
        big_name = "x" * 102_400  # 100 KB
        response = client.patch(
            "/company/update",
            headers=admin_headers,
            data={"company_name": big_name},
        )
        assert response.status_code == 422

    def test_oversized_tax_id_returns_422(self, client, admin_headers):
        response = client.patch(
            "/company/update",
            headers=admin_headers,
            data={"tax_id": "T" * 65},
        )
        assert response.status_code == 422

    def test_oversized_city_returns_422(self, client, admin_headers):
        response = client.patch(
            "/company/update",
            headers=admin_headers,
            data={"city": "C" * 101},
        )
        assert response.status_code == 422

    def test_valid_length_fields_accepted(self, client, admin_headers):
        """Values at or below the limit must still be accepted."""
        response = client.patch(
            "/company/update",
            headers=admin_headers,
            data={"company_name": "A" * 200, "city": "B" * 100, "tax_id": "T" * 64},
        )
        assert response.status_code == 200


# ── DELETE /company/favicon ───────────────────────────────────────────────────


class TestDeleteFavicon:
    def test_admin_can_delete_favicon(self, client, admin_headers):
        with patch("api.v1.company.services.delete_company_file"):
            response = client.delete("/company/favicon", headers=admin_headers)
        assert response.status_code == 200
        assert response.json()["favicon"] is None

    def test_unauthenticated(self, client):
        response = client.delete("/company/favicon")
        assert response.status_code == 401


# ── SEC-004: SVG → PNG rasterisation ─────────────────────────────────────────


class TestSVGRasterisationSec004:
    """SVG uploads must be converted to PNG before reaching R2 or local disk."""

    def test_svg_logo_url_ends_with_png(self, client, admin_headers):
        """An SVG logo upload is accepted; the stored URL must end with .png."""
        with (
            patch("api.v1.company.utils.cairosvg") as mock_cairo,
            patch("api.v1.company.utils._r2_client") as mock_r2,
        ):
            mock_cairo.svg2png.return_value = _FAKE_PNG_BYTES
            mock_r2.return_value.upload_fileobj.return_value = None
            response = client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("logo.svg", BytesIO(_SVG_BYTES), "image/svg+xml")},
            )
        assert response.status_code == 200
        assert response.json()["logo"].endswith(".png"), (
            "SVG must be stored as PNG — raw SVG must never reach storage"
        )

    def test_cairosvg_called_for_svg_upload(self, client, admin_headers):
        """cairosvg.svg2png is invoked exactly once when an SVG is uploaded."""
        with (
            patch("api.v1.company.utils.cairosvg") as mock_cairo,
            patch("api.v1.company.utils._r2_client") as mock_r2,
        ):
            mock_cairo.svg2png.return_value = _FAKE_PNG_BYTES
            mock_r2.return_value.upload_fileobj.return_value = None
            client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("logo.svg", BytesIO(_SVG_BYTES), "image/svg+xml")},
            )
        mock_cairo.svg2png.assert_called_once()

    def test_malicious_svg_rasterised_raw_bytes_never_reach_r2(
        self, client, admin_headers
    ):
        """An SVG with an embedded <script> is rasterised; R2 receives PNG
        bytes, never the raw script-bearing SVG."""
        with (
            patch("api.v1.company.utils.cairosvg") as mock_cairo,
            patch("api.v1.company.utils._r2_client") as mock_r2,
            patch("api.v1.company.utils._r2_configured", return_value=True),
        ):
            mock_cairo.svg2png.return_value = _FAKE_PNG_BYTES
            mock_r2.return_value.upload_fileobj.return_value = None
            response = client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("evil.svg", BytesIO(_XSS_SVG_BYTES), "image/svg+xml")},
            )
        assert response.status_code == 200
        _, call_kwargs = mock_r2.return_value.upload_fileobj.call_args
        # R2 must receive image/png, not image/svg+xml
        assert call_kwargs["ExtraArgs"]["ContentType"] == "image/png"
        mock_cairo.svg2png.assert_called_once()

    def test_svg_r2_extra_args_content_type_and_disposition(
        self, client, admin_headers
    ):
        """When an SVG is converted, R2 ExtraArgs carry image/png ContentType
        and ContentDisposition=attachment."""
        with (
            patch("api.v1.company.utils.cairosvg") as mock_cairo,
            patch("api.v1.company.utils._r2_client") as mock_r2,
            patch("api.v1.company.utils._r2_configured", return_value=True),
        ):
            mock_cairo.svg2png.return_value = _FAKE_PNG_BYTES
            mock_r2.return_value.upload_fileobj.return_value = None
            client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("logo.svg", BytesIO(_SVG_BYTES), "image/svg+xml")},
            )
        _, call_kwargs = mock_r2.return_value.upload_fileobj.call_args
        assert call_kwargs["ExtraArgs"]["ContentType"] == "image/png"
        assert call_kwargs["ExtraArgs"]["ContentDisposition"] == "attachment"

    def test_svg_local_fallback_stored_as_png(
        self, client, admin_headers, tmp_path, monkeypatch
    ):
        """In the local-storage fallback (no R2), SVG is saved as a .png file."""
        monkeypatch.setattr("api.v1.company.utils._COMPANY_UPLOAD_DIR", str(tmp_path))
        with (
            patch("api.v1.company.utils.cairosvg") as mock_cairo,
            patch("api.v1.company.utils._r2_configured", return_value=False),
        ):
            mock_cairo.svg2png.return_value = _FAKE_PNG_BYTES
            response = client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("logo.svg", BytesIO(_SVG_BYTES), "image/svg+xml")},
            )
        assert response.status_code == 200
        assert response.json()["logo"].endswith(".png"), (
            "Local-storage path must also convert SVG to PNG"
        )

    def test_cairosvg_not_called_for_png_upload(self, client, admin_headers):
        """cairosvg is never invoked when the upload is already a PNG."""
        png_bytes = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde"
        )
        with (
            patch("api.v1.company.utils.cairosvg") as mock_cairo,
            patch("api.v1.company.utils._r2_client") as mock_r2,
        ):
            mock_r2.return_value.upload_fileobj.return_value = None
            client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("logo.png", BytesIO(png_bytes), "image/png")},
            )
        mock_cairo.svg2png.assert_not_called()


# ── SEC-004: Content-Disposition: attachment ──────────────────────────────────


class TestContentDispositionSec004:
    """Company upload paths must carry Content-Disposition: attachment."""

    def test_png_r2_upload_has_content_disposition_attachment(
        self, client, admin_headers
    ):
        """A plain PNG upload to R2 also gets ContentDisposition=attachment."""
        png_bytes = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde"
        )
        with (
            patch("api.v1.company.utils._r2_client") as mock_r2,
            patch("api.v1.company.utils._r2_configured", return_value=True),
        ):
            mock_r2.return_value.upload_fileobj.return_value = None
            client.patch(
                "/company/update",
                headers=admin_headers,
                files={"logo": ("logo.png", BytesIO(png_bytes), "image/png")},
            )
        _, call_kwargs = mock_r2.return_value.upload_fileobj.call_args
        assert call_kwargs["ExtraArgs"].get("ContentDisposition") == "attachment"

    def test_local_company_path_gets_attachment_header(self, client):
        """GET /uploads/company/... response includes Content-Disposition: attachment
        (injected by SecurityHeadersMiddleware even for 404 responses)."""
        response = client.get("/uploads/company/logos/nonexistent.png")
        assert response.headers.get("Content-Disposition") == "attachment"

    def test_non_company_upload_path_no_attachment_header(self, client):
        """Paths under /uploads/ that are NOT /uploads/company/ must NOT get
        Content-Disposition: attachment (regression guard)."""
        response = client.get("/uploads/profile_pictures/nonexistent.png")
        assert response.headers.get("Content-Disposition") != "attachment"
