"""Documents: upload rules, immutable versions, the download/preview log,
lock, trash → restore → purge with the retention rule, search and bulk."""

import os
import shutil
from datetime import timedelta

import pytest

from api.v1.document_library.services import files

from .conftest import BASE, docx_bytes, pdf, upload, xlsx_bytes

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest.fixture
def team_setup(make_folder, make_user, make_team):
    """A folder where ``writer`` uploads, ``reader`` only reads and ``lead``
    manages — the shape of the Quality Assurance tree."""
    writers, readers, leads = make_team("W"), make_team("R"), make_team("L")
    folder = make_folder(
        grants=[(writers, "write"), (readers, "read"), (leads, "manage")]
    )
    return {
        "folder": folder,
        "writer": make_user(teams=[writers], full_name="Wren Writer"),
        "writer2": make_user(teams=[writers], full_name="Wade Writer"),
        "reader": make_user(teams=[readers], full_name="Rae Reader"),
        "lead": make_user(teams=[leads], full_name="Lee Lead"),
    }


def _detail(client, user, document_id):
    return client.get(f"{BASE}/documents/{document_id}", headers=user["headers"])


def _download(client, user, document_id, version_id, kind="download", **params):
    return client.get(
        f"{BASE}/documents/{document_id}/versions/{version_id}/{kind}",
        params=params,
        headers=user["headers"],
    )


# ── Upload ───────────────────────────────────────────────────────────────────


def test_upload_creates_version_one_and_a_history_note(client, team_setup):
    writer, folder = team_setup["writer"], team_setup["folder"]
    response = upload(
        client, writer["headers"], folder["id"], name="Protocol.pdf", content=PDF
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == "Protocol.pdf"
    assert body["mime_type"] == "application/pdf"
    assert body["version_no"] == 1
    assert body["owner"]["full_name"] == "Wren Writer"
    assert len(body["current_version"]["checksum_sha256"]) == 64

    messages = client.get(
        f"/chatter/dl_document/{body['id']}/messages", headers=writer["headers"]
    ).json()
    assert any("Document uploaded: Protocol.pdf" in (m["body"] or "") for m in messages)


def test_a_reader_cannot_upload(client, team_setup):
    response = upload(
        client, team_setup["reader"]["headers"], team_setup["folder"]["id"]
    )
    assert response.status_code == 403
    assert "write access" in response.json()["message"]


def test_two_live_documents_in_a_folder_cannot_share_a_name(client, team_setup):
    writer, folder = team_setup["writer"], team_setup["folder"]
    assert (
        upload(client, writer["headers"], folder["id"], name="SOP.pdf").status_code
        == 201
    )
    clash = upload(client, writer["headers"], folder["id"], name="sop.PDF")
    assert clash.status_code == 409
    assert "already exists" in clash.json()["details"]["fields"]["name"]


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("tool.exe", b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 200),
        ("page.html", b"<!DOCTYPE html><html><body><script>x()</script></body></html>"),
        ("evil.pdf", b"#!/bin/sh\nrm -rf /\n"),  # a script named .pdf
        ("notes.txt", b"Audit notes, plain text.\n"),
        ("weights.csv", b"animal,weight\n1,20.5\n"),
        ("photo.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 200),
    ],
    ids=["exe", "html", "script-named-pdf", "text", "csv", "png"],
)
def test_types_outside_the_allow_list_are_refused(client, team_setup, name, content):
    response = upload(
        client,
        team_setup["writer"]["headers"],
        team_setup["folder"]["id"],
        name=name,
        content=content,
    )
    assert response.status_code == 422, response.text
    assert "can't be stored" in response.json()["details"]["fields"]["file"]


def test_empty_and_oversize_files_are_refused(client, team_setup, monkeypatch):
    writer, folder = team_setup["writer"], team_setup["folder"]
    empty = upload(client, writer["headers"], folder["id"], name="e.pdf", content=b"")
    assert empty.status_code == 422
    assert "is empty" in empty.json()["details"]["fields"]["file"]

    monkeypatch.setattr(files, "MAX_FILE_BYTES", 10)
    big = upload(
        client, writer["headers"], folder["id"], name="b.pdf", content=b"x" * 11
    )
    assert big.status_code == 422
    assert "larger than 10 MB" in big.json()["details"]["fields"]["file"]


def test_the_real_limit_is_ten_megabytes():
    assert files.MAX_FILE_BYTES == 10 * 1024 * 1024


@pytest.mark.parametrize(
    ("name", "make", "mime"),
    [
        (
            "protocol.docx",
            docx_bytes,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            "weights.xlsx",
            xlsx_bytes,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
        ("report.pdf", pdf, "application/pdf"),
    ],
    ids=["word", "excel", "pdf"],
)
def test_word_excel_and_pdf_are_accepted(client, team_setup, name, make, mime):
    response = upload(
        client,
        team_setup["writer"]["headers"],
        team_setup["folder"]["id"],
        name=name,
        content=make(),
    )
    assert response.status_code == 201, response.text
    assert response.json()["mime_type"] == mime


# ── Versions ─────────────────────────────────────────────────────────────────


def test_a_new_version_needs_a_change_note_and_keeps_the_old_one(client, team_setup):
    writer, folder = team_setup["writer"], team_setup["folder"]
    doc = upload(
        client, writer["headers"], folder["id"], content=pdf(b"draft one")
    ).json()

    no_note = client.post(
        f"{BASE}/documents/{doc['id']}/versions",
        files={"file": ("report.pdf", pdf(b"draft two"), "application/pdf")},
        headers=writer["headers"],
    )
    assert no_note.status_code == 422
    assert "change_note" in no_note.json()["details"]["fields"]

    v2 = client.post(
        f"{BASE}/documents/{doc['id']}/versions",
        data={"change_note": "QA comments addressed"},
        files={"file": ("report.pdf", pdf(b"draft two"), "application/pdf")},
        headers=writer["headers"],
    )
    assert v2.status_code == 201, v2.text
    body = v2.json()
    assert body["version_no"] == 2
    assert [v["version_no"] for v in body["versions"]] == [2, 1]
    assert body["versions"][0]["change_note"] == "QA comments addressed"

    v1_id = body["versions"][1]["id"]
    old = _download(client, writer, doc["id"], v1_id)
    assert old.status_code == 200
    assert old.content == pdf(b"draft one")


# ── Download / preview log ───────────────────────────────────────────────────


def test_every_download_and_preview_is_logged(client, team_setup):
    writer, reader, lead = (
        team_setup["writer"],
        team_setup["reader"],
        team_setup["lead"],
    )
    doc = upload(
        client, writer["headers"], team_setup["folder"]["id"], name="r.pdf", content=PDF
    ).json()
    version_id = doc["current_version"]["id"]

    downloaded = _download(client, reader, doc["id"], version_id)
    assert downloaded.status_code == 200
    assert downloaded.content == PDF
    assert downloaded.headers["content-disposition"].startswith("attachment")

    previewed = _download(client, reader, doc["id"], version_id, kind="preview")
    assert previewed.status_code == 200
    assert previewed.headers["content-disposition"].startswith("inline")
    assert "sandbox" in previewed.headers["content-security-policy"]

    log = client.get(
        f"{BASE}/documents/{doc['id']}/access-log", headers=lead["headers"]
    )
    assert log.status_code == 200, log.text
    entries = log.json()["items"]
    assert [(e["action"], e["user"]["full_name"]) for e in entries] == [
        ("preview", "Rae Reader"),
        ("download", "Rae Reader"),
    ]
    assert all(e["version_no"] == 1 for e in entries)


def test_only_folder_managers_and_document_managers_see_the_access_log(
    client, team_setup, manager
):
    writer = team_setup["writer"]
    doc = upload(client, writer["headers"], team_setup["folder"]["id"]).json()
    url = f"{BASE}/documents/{doc['id']}/access-log"
    assert client.get(url, headers=writer["headers"]).status_code == 403
    assert client.get(url, headers=team_setup["lead"]["headers"]).status_code == 200
    assert client.get(url, headers=manager["headers"]).status_code == 200


def test_a_word_preview_is_a_pdf_made_once_and_kept(
    client, db, team_setup, monkeypatch
):
    """Word and Excel are shown as a PDF the server makes from the file — once:
    the next preview reuses it. Downloading still gives the original file."""
    from api.v1.document_library.models import DlVersionPreview
    from api.v1.document_library.services import preview

    calls = []

    def convert(data, ext, **_):
        calls.append(ext)
        return pdf(b"converted " + ext.encode())

    monkeypatch.setattr(preview, "office_to_pdf", convert)
    writer, lead = team_setup["writer"], team_setup["lead"]
    original = docx_bytes("Study plan")
    doc = upload(
        client,
        writer["headers"],
        team_setup["folder"]["id"],
        name="protocol.docx",
        content=original,
    ).json()
    version_id = doc["current_version"]["id"]

    first = _download(client, writer, doc["id"], version_id, kind="preview")
    assert first.status_code == 200, first.text
    assert first.headers["content-type"].startswith("application/pdf")
    assert first.content == pdf(b"converted docx")
    assert "protocol.pdf" in first.headers["content-disposition"]
    assert first.headers["content-disposition"].startswith("inline")

    second = _download(client, writer, doc["id"], version_id, kind="preview")
    assert second.content == first.content
    assert calls == ["docx"]  # converted once, then kept
    assert db.query(DlVersionPreview).filter_by(version_id=version_id).count() == 1

    download = _download(client, writer, doc["id"], version_id)
    assert download.content == original

    actions = [
        e["action"]
        for e in client.get(
            f"{BASE}/documents/{doc['id']}/access-log", headers=lead["headers"]
        ).json()["items"]
    ]
    assert actions == ["download", "preview", "preview"]


def test_without_libreoffice_an_excel_preview_is_refused_and_not_logged(
    client, team_setup, monkeypatch
):
    from api.v1.document_library.services import preview

    monkeypatch.setattr(preview, "soffice_path", lambda: None)
    writer, lead = team_setup["writer"], team_setup["lead"]
    doc = upload(
        client,
        writer["headers"],
        team_setup["folder"]["id"],
        name="weights.xlsx",
        content=xlsx_bytes(),
    ).json()
    refused = _download(
        client, writer, doc["id"], doc["current_version"]["id"], kind="preview"
    )
    assert refused.status_code == 503
    assert "Download the file" in refused.json()["message"]
    log = client.get(
        f"{BASE}/documents/{doc['id']}/access-log", headers=lead["headers"]
    )
    assert log.json()["items"] == []


@pytest.mark.skipif(
    shutil.which("soffice") is None, reason="LibreOffice is not installed here"
)
@pytest.mark.parametrize(
    ("name", "make"),
    [("protocol.docx", docx_bytes), ("weights.xlsx", xlsx_bytes)],
    ids=["word", "excel"],
)
def test_real_word_and_excel_previews(client, team_setup, name, make):
    """The real converter, where the server has it (the backend image installs
    LibreOffice Writer and Calc)."""
    writer = team_setup["writer"]
    doc = upload(
        client, writer["headers"], team_setup["folder"]["id"], name=name, content=make()
    ).json()
    shown = _download(
        client, writer, doc["id"], doc["current_version"]["id"], kind="preview"
    )
    assert shown.status_code == 200, shown.text
    assert shown.content.startswith(b"%PDF")


def test_a_tampered_file_is_not_served_and_not_logged(client, db, team_setup):
    from api.v1.document_library.models import DlDocumentVersion
    from core.config import UPLOAD_DIR

    writer, lead = team_setup["writer"], team_setup["lead"]
    doc = upload(client, writer["headers"], team_setup["folder"]["id"]).json()
    version = db.get(DlDocumentVersion, doc["current_version"]["id"])
    db.refresh(version)
    if version.storage_backend != "local":
        pytest.skip("tamper test writes to local storage")
    with open(os.path.join(UPLOAD_DIR, version.storage_key), "wb") as handle:
        handle.write(b"changed behind our back")

    response = _download(client, writer, doc["id"], version.id)
    assert response.status_code == 409
    assert "checksum" in response.json()["message"]
    log = client.get(
        f"{BASE}/documents/{doc['id']}/access-log", headers=lead["headers"]
    )
    assert log.json()["items"] == []


def test_no_folder_access_means_not_found(client, team_setup, make_user):
    doc = upload(
        client, team_setup["writer"]["headers"], team_setup["folder"]["id"]
    ).json()
    stranger = make_user()
    assert _detail(client, stranger, doc["id"]).status_code == 404
    assert (
        _download(client, stranger, doc["id"], doc["current_version"]["id"]).status_code
        == 404
    )


# ── Lock ─────────────────────────────────────────────────────────────────────


def test_a_locked_document_can_only_be_changed_by_its_holder(client, team_setup):
    w1, w2, lead = team_setup["writer"], team_setup["writer2"], team_setup["lead"]
    doc = upload(client, w1["headers"], team_setup["folder"]["id"]).json()

    locked = client.post(f"{BASE}/documents/{doc['id']}/lock", headers=w1["headers"])
    assert locked.json()["locked_by"]["full_name"] == "Wren Writer"

    rename = client.patch(
        f"{BASE}/documents/{doc['id']}", json={"name": "Other"}, headers=w2["headers"]
    )
    assert rename.status_code == 409
    assert "locked by Wren Writer" in rename.json()["message"]
    new_version = client.post(
        f"{BASE}/documents/{doc['id']}/versions",
        data={"change_note": "x"},
        files={"file": ("r.pdf", pdf(b"v2"), "application/pdf")},
        headers=w2["headers"],
    )
    assert new_version.status_code == 409
    assert (
        client.post(
            f"{BASE}/documents/{doc['id']}/unlock", headers=w2["headers"]
        ).status_code
        == 409
    )

    # A folder manager may break someone else's lock; it is logged.
    unlocked = client.post(
        f"{BASE}/documents/{doc['id']}/unlock", headers=lead["headers"]
    )
    assert unlocked.status_code == 200
    assert unlocked.json()["locked_by"] is None
    messages = client.get(
        f"/chatter/dl_document/{doc['id']}/messages", headers=lead["headers"]
    ).json()
    assert any("lock was held by Wren Writer" in (m["body"] or "") for m in messages)


# ── Trash, restore, purge ────────────────────────────────────────────────────


def _trash(client, user, document_id, reason="Uploaded to the wrong study"):
    return client.post(
        f"{BASE}/documents/{document_id}/trash",
        json={"reason": reason},
        headers=user["headers"],
    )


def test_trash_needs_a_reason_and_restore_needs_manage(client, team_setup):
    writer, lead, folder = (
        team_setup["writer"],
        team_setup["lead"],
        team_setup["folder"],
    )
    doc = upload(client, writer["headers"], folder["id"]).json()

    assert _trash(client, writer, doc["id"], reason="   ").status_code == 422
    trashed = _trash(client, writer, doc["id"])
    assert trashed.status_code == 200
    body = trashed.json()
    assert body["state"] == "trashed"
    assert body["trash_reason"] == "Uploaded to the wrong study"

    active = client.get(
        f"{BASE}/documents",
        params={"folder_id": folder["id"]},
        headers=writer["headers"],
    ).json()["items"]
    assert doc["id"] not in [d["id"] for d in active]
    in_trash = client.get(
        f"{BASE}/documents", params={"state": "trashed"}, headers=writer["headers"]
    ).json()["items"]
    assert doc["id"] in [d["id"] for d in in_trash]

    assert (
        client.post(
            f"{BASE}/documents/{doc['id']}/restore", headers=writer["headers"]
        ).status_code
        == 403
    )
    restored = client.post(
        f"{BASE}/documents/{doc['id']}/restore", headers=lead["headers"]
    )
    assert restored.status_code == 200
    assert restored.json()["state"] == "active"


def test_a_document_on_legal_hold_cannot_be_trashed(client, db, team_setup):
    from api.v1.document_library.models import DlDocument

    writer = team_setup["writer"]
    doc = upload(client, writer["headers"], team_setup["folder"]["id"]).json()
    row = db.get(DlDocument, doc["id"])
    row.legal_hold = True
    db.commit()
    response = _trash(client, writer, doc["id"])
    assert response.status_code == 409
    assert "legal hold" in response.json()["message"]


def test_a_non_study_document_is_purgeable_seven_days_after_trash(
    client, db, team_setup, doc_admin, manager
):
    from api.v1.document_library.models import DlDocument, DlDocumentVersion
    from core.config import UPLOAD_DIR

    writer = team_setup["writer"]
    doc = upload(client, writer["headers"], team_setup["folder"]["id"]).json()
    trashed = _trash(client, writer, doc["id"]).json()
    assert trashed["study_related"] is False
    assert trashed["purgeable_at"] is not None

    # A Document Manager may not purge at all; an Admin not before 7 days.
    assert (
        client.post(
            f"{BASE}/documents/{doc['id']}/purge", headers=manager["headers"]
        ).status_code
        == 403
    )
    early = client.post(
        f"{BASE}/documents/{doc['id']}/purge", headers=doc_admin["headers"]
    )
    assert early.status_code == 409
    assert "retention" in early.json()["message"]

    row = db.get(DlDocument, doc["id"])
    db.refresh(row)
    row.trashed_at = row.trashed_at - timedelta(days=7, minutes=1)
    db.commit()

    purged = client.post(
        f"{BASE}/documents/{doc['id']}/purge", headers=doc_admin["headers"]
    )
    assert purged.status_code == 204, purged.text

    db.expire_all()
    row = db.get(DlDocument, doc["id"])
    assert row.state == "purged"
    version = db.get(DlDocumentVersion, doc["current_version"]["id"])
    assert version.purged_at is not None
    if version.storage_backend == "local":
        assert not os.path.exists(os.path.join(UPLOAD_DIR, version.storage_key))
    # The record is gone from the library, its history kept.
    assert _detail(client, doc_admin, doc["id"]).status_code == 404
    messages = client.get(
        f"/chatter/dl_document/{doc['id']}/messages", headers=doc_admin["headers"]
    ).json()
    assert any("Purged" in (m["body"] or "") for m in messages)


# ── Edit, search, bulk ───────────────────────────────────────────────────────


def test_edits_are_written_to_the_history_with_old_and_new_values(
    client, team_setup, manager
):
    writer = team_setup["writer"]
    category_id = client.post(
        f"{BASE}/tag-categories",
        json={"name": f"Kind {os.urandom(3).hex()}"},
        headers=manager["headers"],
    ).json()["id"]
    tag = client.post(
        f"{BASE}/tags",
        json={"category_id": category_id, "name": f"Final {os.urandom(2).hex()}"},
        headers=manager["headers"],
    ).json()

    doc = upload(
        client, writer["headers"], team_setup["folder"]["id"], name="a.pdf"
    ).json()
    updated = client.patch(
        f"{BASE}/documents/{doc['id']}",
        json={"name": "Final report", "tag_ids": [tag["id"]]},
        headers=writer["headers"],
    )
    assert updated.status_code == 200, updated.text
    messages = client.get(
        f"/chatter/dl_document/{doc['id']}/messages", headers=writer["headers"]
    ).json()
    body = next(m["body"] for m in messages if "Document updated" in (m["body"] or ""))
    assert "Name: a.pdf → Final report" in body
    assert f"Tags: — → {tag['name']}" in body


def test_search_treats_percent_literally(client, team_setup):
    writer, folder = team_setup["writer"], team_setup["folder"]
    upload(client, writer["headers"], folder["id"], name="Yield 100% batch.pdf")
    upload(client, writer["headers"], folder["id"], name="Yield report.pdf")
    found = client.get(
        f"{BASE}/documents",
        params={"folder_id": folder["id"], "q": "%"},
        headers=writer["headers"],
    ).json()["items"]
    assert [d["name"] for d in found] == ["Yield 100% batch.pdf"]


def test_list_sorts_by_a_clicked_heading(client, team_setup):
    writer, folder = team_setup["writer"], team_setup["folder"]
    for name in ("b.pdf", "C.pdf", "a.pdf"):
        upload(client, writer["headers"], folder["id"], name=name)
    names = lambda sort: [  # noqa: E731
        d["name"]
        for d in client.get(
            f"{BASE}/documents",
            params={"folder_id": folder["id"], "sort": sort},
            headers=writer["headers"],
        ).json()["items"]
    ]
    assert names("name") == ["a.pdf", "b.pdf", "C.pdf"]
    assert names("-name") == ["C.pdf", "b.pdf", "a.pdf"]


def test_bulk_move_is_all_or_nothing(client, team_setup, make_folder, make_team):
    writer, folder = team_setup["writer"], team_setup["folder"]
    other = make_folder()  # the writer has no access to it
    docs = [
        upload(client, writer["headers"], folder["id"], name=f"{n}.pdf").json()["id"]
        for n in ("one", "two")
    ]
    refused = client.post(
        f"{BASE}/documents/bulk-move",
        json={"ids": docs, "folder_id": other["id"]},
        headers=writer["headers"],
    )
    assert refused.status_code == 404
    still_here = client.get(
        f"{BASE}/documents",
        params={"folder_id": folder["id"]},
        headers=writer["headers"],
    ).json()["items"]
    assert set(docs) <= {d["id"] for d in still_here}


def test_bulk_trash_trashes_every_selected_document(client, team_setup):
    writer, folder = team_setup["writer"], team_setup["folder"]
    docs = [
        upload(client, writer["headers"], folder["id"], name=f"{n}.pdf").json()["id"]
        for n in ("x", "y")
    ]
    response = client.post(
        f"{BASE}/documents/bulk-trash",
        json={"ids": docs, "reason": "Duplicates"},
        headers=writer["headers"],
    )
    assert response.status_code == 200
    assert response.json() == {"count": 2}


# ── Audit trail (CB-26) ──────────────────────────────────────────────────────


def test_the_audit_trail_cannot_be_deleted_but_a_comment_can(
    client, team_setup, doc_admin
):
    """The library's own entries are system audit records: neither the user
    they name nor an administrator can delete them. A person's own comment
    stays theirs to delete."""
    writer = team_setup["writer"]
    doc = upload(client, writer["headers"], team_setup["folder"]["id"]).json()
    trail = client.get(
        f"/chatter/dl_document/{doc['id']}/messages", headers=writer["headers"]
    ).json()
    entry = next(m for m in trail if "Document uploaded" in (m["body"] or ""))
    assert entry["is_system"] is True

    for user in (writer, doc_admin):
        refused = client.delete(
            f"/chatter/messages/{entry['id']}", headers=user["headers"]
        )
        assert refused.status_code == 422, refused.text

    comment = client.post(
        f"/chatter/dl_document/{doc['id']}/messages",
        json={"body": "Checked against the signed copy."},
        headers=writer["headers"],
    )
    assert comment.status_code in (200, 201), comment.text
    assert comment.json()["is_system"] is False
    assert (
        client.delete(
            f"/chatter/messages/{comment.json()['id']}", headers=writer["headers"]
        ).status_code
        == 204
    )
