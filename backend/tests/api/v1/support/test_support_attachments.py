"""Screenshot attachment upload for tickets/replies — reuses the same magic-byte
validation + storage pipeline as profile pictures (core/file_validation.py,
core/storage.py), just under its own subdir."""

from io import BytesIO

_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR"
    b"\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00"
    b"\x90wS\xde"
)


def test_upload_valid_png_returns_url(client, ticket_author):
    resp = client.post(
        "/support/attachments",
        headers=ticket_author["headers"],
        files={"file": ("screenshot.png", BytesIO(_PNG_BYTES), "image/png")},
    )
    assert resp.status_code == 200, resp.text
    url = resp.json()["url"]
    assert url.endswith(".png")
    assert "support_attachments" in url


def test_upload_rejects_non_image(client, ticket_author):
    resp = client.post(
        "/support/attachments",
        headers=ticket_author["headers"],
        files={"file": ("notes.pdf", BytesIO(b"%PDF-1.4\n"), "application/pdf")},
    )
    assert resp.status_code == 400
