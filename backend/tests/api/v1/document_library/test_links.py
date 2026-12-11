"""Links from a document to a record: the record's own permissions decide
who may see and change them, a record reader may read (never change) the
linked document, and a closed record freezes its links."""

import uuid

import pytest

from .conftest import BASE, pdf, upload


@pytest.fixture
def linked(client, make_folder, make_user, make_team, link_target, employee):
    """A document in a QA-style folder, linked to an employee record."""
    writers = make_team("W")
    folder = make_folder(grants=[(writers, "write")])
    # Writes the library folder and edits the record (hr update).
    editor = make_user(teams=[writers], hr="Employee Admin", full_name="Eli Editor")
    doc = upload(client, editor["headers"], folder["id"], name="evidence.pdf").json()
    link = client.post(
        f"{BASE}/links",
        json={
            "document_id": doc["id"],
            "res_model": "employees",
            "res_id": employee["id"],
        },
        headers=editor["headers"],
    )
    assert link.status_code == 201, link.text
    return {
        "doc": doc,
        "link": link.json(),
        "editor": editor,
        "employee": employee,
        "state": link_target,
    }


def test_linking_is_noted_on_both_threads(client, linked):
    editor, doc, employee = linked["editor"], linked["doc"], linked["employee"]
    on_document = client.get(
        f"/chatter/dl_document/{doc['id']}/messages", headers=editor["headers"]
    ).json()
    assert any("Linked to" in (m["body"] or "") for m in on_document)
    on_record = client.get(
        f"/chatter/employees/{employee['id']}/messages", headers=editor["headers"]
    ).json()
    assert any(
        "Document linked: evidence.pdf (version 1)" in (m["body"] or "")
        for m in on_record
    )


def test_a_record_reader_reads_the_linked_document_but_cannot_change_it(
    client, make_user, linked
):
    doc, employee = linked["doc"], linked["employee"]
    # Reads employees, has the library open, but no access to the folder.
    record_reader = make_user(hr="Employee User", full_name="Ray Record")

    panel = client.get(
        f"{BASE}/links",
        params={"res_model": "employees", "res_id": employee["id"]},
        headers=record_reader["headers"],
    )
    assert panel.status_code == 200, panel.text
    body = panel.json()
    assert [row["document_id"] for row in body["documents"]] == [doc["id"]]
    assert body["can_edit"] is False  # Employee User holds no `update`

    detail = client.get(
        f"{BASE}/documents/{doc['id']}", headers=record_reader["headers"]
    )
    assert detail.status_code == 200
    assert detail.json()["level"] == "read"
    assert detail.json()["path"] == []  # the folder tree stays hidden

    download = client.get(
        f"{BASE}/documents/{doc['id']}/versions/{doc['current_version']['id']}/download",
        params={"via_res_model": "employees", "via_res_id": employee["id"]},
        headers=record_reader["headers"],
    )
    assert download.status_code == 200
    assert download.content == pdf()

    rename = client.patch(
        f"{BASE}/documents/{doc['id']}",
        json={"name": "Nope"},
        headers=record_reader["headers"],
    )
    assert rename.status_code == 403
    # Not listed in the library: reached from the record only.
    listed = client.get(f"{BASE}/documents", headers=record_reader["headers"]).json()
    assert doc["id"] not in [d["id"] for d in listed["items"]]
    # Nor may they unlink (Employee User has no `update`).
    assert (
        client.delete(
            f"{BASE}/links/{linked['link']['id']}", headers=record_reader["headers"]
        ).status_code
        == 403
    )

    log = client.get(
        f"{BASE}/documents/{doc['id']}/access-log", headers=linked["editor"]["headers"]
    )
    # The editor only writes the folder — the access log is for its managers.
    assert log.status_code == 403


def test_the_access_log_records_which_record_it_was_opened_from(
    client, make_user, manager, linked
):
    doc, employee = linked["doc"], linked["employee"]
    record_reader = make_user(hr="Employee User")
    client.get(
        f"{BASE}/documents/{doc['id']}/versions/{doc['current_version']['id']}/download",
        params={"via_res_model": "employees", "via_res_id": employee["id"]},
        headers=record_reader["headers"],
    )
    entries = client.get(
        f"{BASE}/documents/{doc['id']}/access-log", headers=manager["headers"]
    ).json()["items"]
    assert entries[0]["via_res_model"] == "employees"
    # Named for people: the record type and the record ("Employee …").
    assert employee["work_email"] in entries[0]["via_label"]
    assert entries[0]["via_res_id"] == employee["id"]


def test_someone_who_cannot_read_the_record_sees_nothing(client, make_user, linked):
    stranger = make_user()
    panel = client.get(
        f"{BASE}/links",
        params={"res_model": "employees", "res_id": linked["employee"]["id"]},
        headers=stranger["headers"],
    )
    assert panel.status_code == 404
    assert (
        client.get(
            f"{BASE}/documents/{linked['doc']['id']}", headers=stranger["headers"]
        ).status_code
        == 404
    )


def test_only_registered_record_types_take_links(client, linked):
    response = client.post(
        f"{BASE}/links",
        json={
            "document_id": linked["doc"]["id"],
            "res_model": "partners",
            "res_id": str(uuid.uuid4()),
        },
        headers=linked["editor"]["headers"],
    )
    assert response.status_code == 404
    assert "can't be linked" in response.json()["message"]


def test_a_document_is_linked_to_a_record_once(client, linked):
    again = client.post(
        f"{BASE}/links",
        json={
            "document_id": linked["doc"]["id"],
            "res_model": "employees",
            "res_id": linked["employee"]["id"],
        },
        headers=linked["editor"]["headers"],
    )
    assert again.status_code == 409


def test_a_closed_record_freezes_its_links_and_its_documents(client, linked):
    linked["state"]["locked"] = "closed"
    editor, doc = linked["editor"], linked["doc"]

    unlink = client.delete(
        f"{BASE}/links/{linked['link']['id']}", headers=editor["headers"]
    )
    assert unlink.status_code == 409
    assert "closed" in unlink.json()["message"]

    trash = client.post(
        f"{BASE}/documents/{doc['id']}/trash",
        json={"reason": "No longer needed"},
        headers=editor["headers"],
    )
    assert trash.status_code == 409
    assert "closed" in trash.json()["message"]


def test_a_document_linked_to_a_study_record_waits_for_the_study(
    client, doc_admin, linked
):
    linked["state"]["study"] = uuid.uuid4()
    editor, doc = linked["editor"], linked["doc"]
    trashed = client.post(
        f"{BASE}/documents/{doc['id']}/trash",
        json={"reason": "Superseded"},
        headers=editor["headers"],
    ).json()
    assert trashed["study_related"] is True
    assert trashed["purgeable_at"] is None
    refused = client.post(
        f"{BASE}/documents/{doc['id']}/purge", headers=doc_admin["headers"]
    )
    assert refused.status_code == 409
    assert "released for destruction" in refused.json()["message"]


def test_unlinking_removes_the_row_and_notes_it(client, linked):
    editor, employee = linked["editor"], linked["employee"]
    response = client.delete(
        f"{BASE}/links/{linked['link']['id']}", headers=editor["headers"]
    )
    assert response.status_code == 204
    panel = client.get(
        f"{BASE}/links",
        params={"res_model": "employees", "res_id": employee["id"]},
        headers=editor["headers"],
    ).json()
    assert panel["documents"] == []
    assert panel["can_edit"] is True
    on_record = client.get(
        f"/chatter/employees/{employee['id']}/messages", headers=editor["headers"]
    ).json()
    assert any(
        "Document unlinked: evidence.pdf" in (m["body"] or "") for m in on_record
    )
