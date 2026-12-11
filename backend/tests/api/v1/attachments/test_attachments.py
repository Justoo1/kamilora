"""HTTP tests for the generic attachments API: a file attached to any
Chatter-registered record, permission-delegated to that record's own RBAC
(`employees`/`hr_employees` stands in for "any registered record" here)."""

import io
import uuid

from api.v1.attachments import services as attachments_services


def _emp_id(seeded_employee):
    return seeded_employee["id"]


def _upload(client, headers, *, res_model, res_id, name, content, content_type):
    return client.post(
        "/attachments",
        data={"res_model": res_model, "res_id": str(res_id)},
        files={"file": (name, io.BytesIO(content), content_type)},
        headers=headers,
    )


def test_upload_list_download_and_delete_roundtrip(client, hr_admin, seeded_employee):
    emp_id = _emp_id(seeded_employee)

    created = _upload(
        client,
        hr_admin["headers"],
        res_model="employees",
        res_id=emp_id,
        name="note.txt",
        content=b"hello world",
        content_type="text/plain",
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["file_name"] == "note.txt"
    assert body["mime_type"] == "text/plain"
    assert body["size_bytes"] == len(b"hello world")
    assert body["uploaded_by"]["id"] == str(hr_admin["id"])
    # "employees" registers with title_field="work_email" (hr/models.py) --
    # captured once at upload, not a live lookup.
    assert body["res_name"] == "ed.player@test.com"

    listed = client.get(
        "/attachments",
        params={"res_model": "employees", "res_id": str(emp_id)},
        headers=hr_admin["headers"],
    )
    assert listed.status_code == 200, listed.text
    assert [a["id"] for a in listed.json()] == [body["id"]]

    downloaded = client.get(
        f"/attachments/{body['id']}/download", headers=hr_admin["headers"]
    )
    assert downloaded.status_code == 200
    assert downloaded.content == b"hello world"
    assert "note.txt" in downloaded.headers["content-disposition"]

    deleted = client.delete(f"/attachments/{body['id']}", headers=hr_admin["headers"])
    assert deleted.status_code == 204

    listed_after = client.get(
        "/attachments",
        params={"res_model": "employees", "res_id": str(emp_id)},
        headers=hr_admin["headers"],
    )
    assert listed_after.json() == []


def test_upload_posts_a_chatter_note(client, hr_admin, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    _upload(
        client,
        hr_admin["headers"],
        res_model="employees",
        res_id=emp_id,
        name="note.txt",
        content=b"hi",
        content_type="text/plain",
    )
    messages = client.get(
        f"/chatter/employees/{emp_id}/messages", headers=hr_admin["headers"]
    ).json()
    assert any("Attached: note.txt" in (m["body"] or "") for m in messages)


def test_viewer_can_read_but_not_upload_or_delete(
    client, hr_admin, hr_viewer, seeded_employee
):
    emp_id = _emp_id(seeded_employee)
    created = _upload(
        client,
        hr_admin["headers"],
        res_model="employees",
        res_id=emp_id,
        name="note.txt",
        content=b"hi",
        content_type="text/plain",
    )
    attachment_id = created.json()["id"]

    listed = client.get(
        "/attachments",
        params={"res_model": "employees", "res_id": str(emp_id)},
        headers=hr_viewer["headers"],
    )
    assert listed.status_code == 200

    upload_attempt = _upload(
        client,
        hr_viewer["headers"],
        res_model="employees",
        res_id=emp_id,
        name="other.txt",
        content=b"hi",
        content_type="text/plain",
    )
    assert upload_attempt.status_code == 403

    delete_attempt = client.delete(
        f"/attachments/{attachment_id}", headers=hr_viewer["headers"]
    )
    assert delete_attempt.status_code == 403


def test_outsider_is_refused_entirely(client, outsider, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    listed = client.get(
        "/attachments",
        params={"res_model": "employees", "res_id": str(emp_id)},
        headers=outsider["headers"],
    )
    assert listed.status_code == 403

    upload_attempt = _upload(
        client,
        outsider["headers"],
        res_model="employees",
        res_id=emp_id,
        name="x.txt",
        content=b"hi",
        content_type="text/plain",
    )
    assert upload_attempt.status_code == 403


def test_unknown_res_model_is_404(client, hr_admin):
    resp = client.get(
        "/attachments",
        params={"res_model": "not_a_real_model", "res_id": str(uuid.uuid4())},
        headers=hr_admin["headers"],
    )
    assert resp.status_code == 404


def test_unknown_record_is_404(client, hr_admin):
    resp = client.get(
        "/attachments",
        params={"res_model": "employees", "res_id": str(uuid.uuid4())},
        headers=hr_admin["headers"],
    )
    assert resp.status_code == 404


def test_disallowed_file_type_is_rejected(client, hr_admin, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    resp = _upload(
        client,
        hr_admin["headers"],
        res_model="employees",
        res_id=emp_id,
        name="page.html",
        content=b"<html><body>not an allowed type</body></html>",
        content_type="text/html",
    )
    assert resp.status_code == 400


def test_oversize_file_is_rejected(client, hr_admin, seeded_employee, monkeypatch):
    monkeypatch.setattr(attachments_services, "MAX_ATTACHMENT_BYTES", 10)
    emp_id = _emp_id(seeded_employee)
    resp = _upload(
        client,
        hr_admin["headers"],
        res_model="employees",
        res_id=emp_id,
        name="big.txt",
        content=b"x" * 11,
        content_type="text/plain",
    )
    assert resp.status_code == 413


# ── Settings → Technical admin list ──────────────────────────────────────────


def test_admin_list_is_company_wide_and_platform_admin_only(
    client, hr_admin, platform_admin, seeded_employee
):
    emp_id = _emp_id(seeded_employee)
    _upload(
        client,
        hr_admin["headers"],
        res_model="employees",
        res_id=emp_id,
        name="cv.txt",
        content=b"resume",
        content_type="text/plain",
    )

    denied = client.get("/attachments/admin", headers=hr_admin["headers"])
    assert denied.status_code == 403

    listed = client.get("/attachments/admin", headers=platform_admin["headers"])
    assert listed.status_code == 200, listed.text
    body = listed.json()
    names = [a["file_name"] for a in body["items"]]
    assert "cv.txt" in names
    row = next(a for a in body["items"] if a["file_name"] == "cv.txt")
    assert row["res_model"] == "employees"
    assert row["res_name"] == "ed.player@test.com"


def test_admin_detail_shows_every_column(
    client, hr_admin, platform_admin, seeded_employee
):
    emp_id = _emp_id(seeded_employee)
    created = _upload(
        client,
        hr_admin["headers"],
        res_model="employees",
        res_id=emp_id,
        name="cv.txt",
        content=b"resume contents",
        content_type="text/plain",
    ).json()

    denied = client.get(
        f"/attachments/admin/{created['id']}", headers=hr_admin["headers"]
    )
    assert denied.status_code == 403

    detail = client.get(
        f"/attachments/admin/{created['id']}", headers=platform_admin["headers"]
    )
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["id"] == created["id"]
    assert body["file_name"] == "cv.txt"
    assert body["res_model"] == "employees"
    assert body["res_name"] == "ed.player@test.com"
    assert body["storage_backend"] in ("r2", "local")
    assert body["storage_key"]
    assert len(body["checksum_sha256"]) == 64
    assert body["updated_at"]
    assert body["uploaded_by"]["id"] == str(hr_admin["id"])


def test_admin_list_search_and_sort(client, hr_admin, platform_admin, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    first = _upload(
        client,
        hr_admin["headers"],
        res_model="employees",
        res_id=emp_id,
        name="alpha.txt",
        content=b"alpha file contents",
        content_type="text/plain",
    )
    second = _upload(
        client,
        hr_admin["headers"],
        res_model="employees",
        res_id=emp_id,
        name="beta.txt",
        content=b"beta file contents",
        content_type="text/plain",
    )
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text

    searched = client.get(
        "/attachments/admin",
        params={"q": "alpha"},
        headers=platform_admin["headers"],
    ).json()
    assert [a["file_name"] for a in searched["items"]] == ["alpha.txt"]

    ascending = client.get(
        "/attachments/admin",
        params={"sort": "file_name"},
        headers=platform_admin["headers"],
    ).json()
    names = [a["file_name"] for a in ascending["items"]]
    assert names.index("alpha.txt") < names.index("beta.txt")


def test_admin_bulk_delete(client, hr_admin, platform_admin, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    created = [
        _upload(
            client,
            hr_admin["headers"],
            res_model="employees",
            res_id=emp_id,
            name=f"file{i}.txt",
            content=b"some plain text content",
            content_type="text/plain",
        )
        for i in range(2)
    ]
    for resp in created:
        assert resp.status_code == 201, resp.text
    ids = [c.json()["id"] for c in created]

    denied = client.post(
        "/attachments/admin/bulk-delete",
        json={"ids": ids},
        headers=hr_admin["headers"],
    )
    assert denied.status_code == 403

    resp = client.post(
        "/attachments/admin/bulk-delete",
        json={"ids": [*ids, str(uuid.uuid4())]},  # one id already gone
        headers=platform_admin["headers"],
    )
    assert resp.status_code == 204

    remaining = client.get(
        "/attachments",
        params={"res_model": "employees", "res_id": str(emp_id)},
        headers=hr_admin["headers"],
    ).json()
    assert remaining == []
