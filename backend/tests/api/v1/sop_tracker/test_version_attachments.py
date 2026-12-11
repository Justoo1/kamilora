"""Files attached to an SOP revision (Odoo: "Attached Files").

Covers the rules in services/attachments.py: who may add/remove and when, what
may be uploaded, who may download, carrying files forward to a new revision
without copying the bytes, and the audit entries on the document's thread.
"""

import io
import uuid
import zipfile

import pytest

from tests.api.v1.sop_tracker.conftest import chatter_messages

PDF_BYTES = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest.fixture(autouse=True)
def _local_storage(monkeypatch, tmp_path):
    """Never let a test write to a real R2 bucket, whatever the env says."""
    import core.storage as storage

    monkeypatch.setattr(storage, "_r2_configured", lambda: False)
    monkeypatch.setattr(storage, "UPLOAD_DIR", str(tmp_path))
    return tmp_path


def _create_type(client, headers) -> dict:
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"Doc Type {suffix}", "code_prefix": f"AT-{suffix}"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc(client, headers) -> dict:
    type_row = _create_type(client, headers)
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Doc {uuid.uuid4().hex[:6]}", "type_id": type_row["id"]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_version(client, headers, doc_id: str) -> dict:
    r = client.post(
        f"/sop_tracker/documents/{doc_id}/versions/",
        json={
            "content": "Step 1.",
            "definitions": "Defs.",
            "safety": "PPE.",
            "equipment_and_materials": "Gloves.",
            "references": "ISO.",
            "attachments_appendices": "Attachment 1 - Checklist.",
            "reason_for_change": "Initial draft.",
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _upload(client, headers, version_id, name="Checklist.pdf", data=PDF_BYTES):
    return client.post(
        f"/sop_tracker/versions/{version_id}/attachments",
        files={"file": (name, data, "application/octet-stream")},
        headers=headers,
    )


def _list(client, headers, version_id):
    r = client.get(f"/sop_tracker/versions/{version_id}/attachments", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _set_pin(client, headers):
    r = client.put(
        "/users/me/pin",
        json={"current_password": "TestPassword123!", "new_pin": "1234"},
        headers=headers,
    )
    assert r.status_code in (200, 204), r.text


def _sign():
    return {"signature_image": "data:image/png;base64,AAAA", "pin": "1234"}


def _submit_and_approve(client, headers, version_id):
    r = client.post(
        f"/sop_tracker/versions/{version_id}/submit", json=_sign(), headers=headers
    )
    assert r.status_code in (200, 201), r.text
    r = client.post(
        f"/sop_tracker/versions/{version_id}/approve", json=_sign(), headers=headers
    )
    assert r.status_code == 200, r.text


# ── Upload / list / download ────────────────────────────────────────────────


def test_owner_uploads_lists_and_downloads(client, db, sop_admin_headers):
    doc = _create_doc(client, sop_admin_headers)
    version = _create_version(client, sop_admin_headers, doc["id"])

    r = _upload(client, sop_admin_headers, version["id"], name="  Study  File.pdf ")
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["name"] == "Study File.pdf"
    assert created["mime_type"] == "application/pdf"
    assert created["size_bytes"] == len(PDF_BYTES)
    assert created["carried_forward"] is False
    assert created["uploaded_by_name"]

    rows = _list(client, sop_admin_headers, version["id"])
    assert [row["id"] for row in rows] == [created["id"]]

    download = client.get(
        f"/sop_tracker/attachments/{created['id']}/download", headers=sop_admin_headers
    )
    assert download.status_code == 200, download.text
    assert download.content == PDF_BYTES
    assert download.headers["content-type"] == "application/pdf"
    assert download.headers["content-disposition"].startswith("attachment;")

    assert chatter_messages(
        db,
        res_model="sop_documents",
        res_id=uuid.UUID(doc["id"]),
        body_contains="File attached to the revision in progress: Study File.pdf",
    )


def test_non_ascii_name_survives_the_header(client, sop_admin_headers):
    doc = _create_doc(client, sop_admin_headers)
    version = _create_version(client, sop_admin_headers, doc["id"])
    created = _upload(
        client, sop_admin_headers, version["id"], name="Prüfliste µL.pdf"
    ).json()

    r = client.get(
        f"/sop_tracker/attachments/{created['id']}/download", headers=sop_admin_headers
    )
    assert r.status_code == 200, r.text
    disposition = r.headers["content-disposition"]
    assert "filename*=UTF-8''Pr%C3%BCfliste%20%C2%B5L.pdf" in disposition
    assert 'filename="Pr_fliste _L.pdf"' in disposition


def test_content_disposition_cannot_be_broken_by_the_name():
    from api.v1.sop_tracker.services.attachments import content_disposition

    header = content_disposition('a"b\\c.pdf')
    assert header.startswith('attachment; filename="a_b_c.pdf"; ')
    assert header.endswith("filename*=UTF-8''a%22b%5Cc.pdf")


def test_disallowed_type_is_refused_with_a_field_error(client, sop_admin_headers):
    doc = _create_doc(client, sop_admin_headers)
    version = _create_version(client, sop_admin_headers, doc["id"])

    # An HTML page renamed to .pdf: the bytes decide, not the name.
    r = _upload(
        client,
        sop_admin_headers,
        version["id"],
        name="form.pdf",
        data=b"<!DOCTYPE html><html><script>alert(1)</script></html>",
    )
    assert r.status_code == 422, r.text
    message = r.json()["details"]["fields"]["file"]
    assert message.startswith("Only PDF files can be attached.")
    assert "name ends in .pdf, but its contents aren't a PDF" in message
    assert _list(client, sop_admin_headers, version["id"]) == []


def test_duplicate_name_ignoring_case_is_refused(client, sop_admin_headers):
    doc = _create_doc(client, sop_admin_headers)
    version = _create_version(client, sop_admin_headers, doc["id"])
    assert _upload(client, sop_admin_headers, version["id"]).status_code == 201

    r = _upload(client, sop_admin_headers, version["id"], name="CHECKLIST.PDF")
    assert r.status_code == 409, r.text
    assert "already attached" in r.json()["message"]


def test_oversize_file_is_refused(client, monkeypatch, sop_admin_headers):
    from api.v1.sop_tracker.services import attachments

    monkeypatch.setattr(attachments, "MAX_ATTACHMENT_BYTES", 10)
    doc = _create_doc(client, sop_admin_headers)
    version = _create_version(client, sop_admin_headers, doc["id"])

    r = _upload(client, sop_admin_headers, version["id"])
    assert r.status_code == 413, r.text
    assert "too large" in r.json()["details"]["fields"]["file"]


def test_empty_file_is_refused(client, sop_admin_headers):
    doc = _create_doc(client, sop_admin_headers)
    version = _create_version(client, sop_admin_headers, doc["id"])
    r = _upload(client, sop_admin_headers, version["id"], data=b"")
    assert r.status_code == 422, r.text


# ── Who and when ────────────────────────────────────────────────────────────


def test_non_owner_cannot_add_or_remove(client, sop_admin_headers, sop_user_headers):
    doc = _create_doc(client, sop_admin_headers)
    version = _create_version(client, sop_admin_headers, doc["id"])
    created = _upload(client, sop_admin_headers, version["id"]).json()

    # A Document User holds `submit` but does not own this revision.
    r = _upload(client, sop_user_headers, version["id"], name="other.pdf")
    assert r.status_code == 403, r.text
    r = client.delete(
        f"/sop_tracker/attachments/{created['id']}", headers=sop_user_headers
    )
    assert r.status_code == 403, r.text
    # ...but may read it: the document is visible to them.
    assert len(_list(client, sop_user_headers, version["id"])) == 1


def test_files_freeze_once_submitted(client, sop_admin_headers):
    _set_pin(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers)
    version = _create_version(client, sop_admin_headers, doc["id"])
    created = _upload(client, sop_admin_headers, version["id"]).json()

    r = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_sign(),
        headers=sop_admin_headers,
    )
    assert r.status_code in (200, 201), r.text

    r = _upload(client, sop_admin_headers, version["id"], name="late.pdf")
    assert r.status_code == 409, r.text
    assert "draft or in edit mode" in r.json()["message"]
    r = client.delete(
        f"/sop_tracker/attachments/{created['id']}", headers=sop_admin_headers
    )
    assert r.status_code == 409, r.text


def test_reader_who_cannot_see_the_document_gets_404(
    client, sop_admin_headers, sop_viewer_headers
):
    """An external reader not invited to this document must not be able to
    tell its files exist."""
    doc = _create_doc(client, sop_admin_headers)
    version = _create_version(client, sop_admin_headers, doc["id"])
    created = _upload(client, sop_admin_headers, version["id"]).json()

    r = client.get(
        f"/sop_tracker/versions/{version['id']}/attachments",
        headers=sop_viewer_headers,
    )
    assert r.status_code == 404, r.text
    r = client.get(
        f"/sop_tracker/attachments/{created['id']}/download",
        headers=sop_viewer_headers,
    )
    assert r.status_code == 404, r.text


# ── Carry forward ───────────────────────────────────────────────────────────


def test_new_revision_carries_files_forward_sharing_the_bytes(
    client, db, sop_admin_approver_headers, _local_storage
):
    from api.v1.sop_tracker.models import SopVersionAttachment

    _set_pin(client, sop_admin_approver_headers)
    doc = _create_doc(client, sop_admin_approver_headers)
    v1 = _create_version(client, sop_admin_approver_headers, doc["id"])
    original = _upload(client, sop_admin_approver_headers, v1["id"]).json()
    _submit_and_approve(client, sop_admin_approver_headers, v1["id"])

    v2 = _create_version(client, sop_admin_approver_headers, doc["id"])
    carried = _list(client, sop_admin_approver_headers, v2["id"])
    assert [c["name"] for c in carried] == ["Checklist.pdf"]
    assert carried[0]["carried_forward"] is True
    assert carried[0]["id"] != original["id"]

    rows = (
        db.query(SopVersionAttachment)
        .filter(SopVersionAttachment.id.in_([original["id"], carried[0]["id"]]))
        .all()
    )
    assert len({r.storage_key for r in rows}) == 1, "bytes are shared, not copied"
    stored = _local_storage / rows[0].storage_key

    assert chatter_messages(
        db,
        res_model="sop_documents",
        res_id=uuid.UUID(doc["id"]),
        body_contains="started with the previous revision's files",
    )

    # Dropping it from the draft must not take it away from the approved Rev.
    r = client.delete(
        f"/sop_tracker/attachments/{carried[0]['id']}",
        headers=sop_admin_approver_headers,
    )
    assert r.status_code == 204, r.text
    assert _list(client, sop_admin_approver_headers, v2["id"]) == []
    assert stored.is_file()
    r = client.get(
        f"/sop_tracker/attachments/{original['id']}/download",
        headers=sop_admin_approver_headers,
    )
    assert r.status_code == 200 and r.content == PDF_BYTES
    # The approved revision's own file can't be removed.
    r = client.delete(
        f"/sop_tracker/attachments/{original['id']}", headers=sop_admin_approver_headers
    )
    assert r.status_code == 409, r.text


def test_removing_a_file_only_this_revision_uses_deletes_the_bytes(
    client, db, sop_admin_headers, _local_storage
):
    from api.v1.sop_tracker.models import SopVersionAttachment

    doc = _create_doc(client, sop_admin_headers)
    version = _create_version(client, sop_admin_headers, doc["id"])
    created = _upload(client, sop_admin_headers, version["id"]).json()
    key = db.get(SopVersionAttachment, uuid.UUID(created["id"])).storage_key
    assert (_local_storage / key).is_file()

    r = client.delete(
        f"/sop_tracker/attachments/{created['id']}", headers=sop_admin_headers
    )
    assert r.status_code == 204, r.text
    assert not (_local_storage / key).exists()
    assert chatter_messages(
        db,
        res_model="sop_documents",
        res_id=uuid.UUID(doc["id"]),
        body_contains="File removed from the revision in progress: Checklist.pdf",
    )


# ── Type detection ──────────────────────────────────────────────────────────


def _zip(names: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in names:
            zf.writestr(name, "<x/>" * 50)
    return buf.getvalue()


def test_only_pdf_is_detected_as_allowed():
    from api.v1.sop_tracker.services.attachments import detect_file_type

    assert detect_file_type(PDF_BYTES, "x.bin") == ("application/pdf", "pdf")


@pytest.mark.parametrize(
    ("name", "data", "kind"),
    [
        (
            "EMPLOYEES MODULE USER GUIDE.docx",
            _zip(["[Content_Types].xml", "word/document.xml"]),
            "This is a .docx file.",
        ),
        ("Form.xlsx", _zip(["[Content_Types].xml", "xl/workbook.xml"]), ".xlsx file"),
        ("photo.png", b"\x89PNG\r\n\x1a\n" + b"\0" * 64, "This is a .png file."),
        ("notes.txt", b"plain words, nothing else\n" * 4, "This is a .txt file."),
        ("archive.zip", _zip(["a.txt"]), "This is a .zip file."),
    ],
    # Fixed ids: a zip's bytes carry the time it was built, so ids derived
    # from them differ between xdist workers and fail the whole run.
    ids=["docx", "xlsx", "png", "txt", "zip"],
)
def test_anything_but_pdf_is_refused_in_plain_words(
    client, sop_admin_headers, name, data, kind
):
    doc = _create_doc(client, sop_admin_headers)
    version = _create_version(client, sop_admin_headers, doc["id"])

    r = _upload(client, sop_admin_headers, version["id"], name=name, data=data)
    assert r.status_code == 422, r.text
    message = r.json()["details"]["fields"]["file"]
    assert message.startswith("Only PDF files can be attached.")
    assert kind in message
    assert "Save or export it as a PDF" in message
    assert _list(client, sop_admin_headers, version["id"]) == []
