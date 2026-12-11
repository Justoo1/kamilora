"""The internal reader authors revisions; both scoped readers see the activity log.

The external reader authored too until 2026-11-24; now they only read.

Two capabilities the reviewers asked for, and the two leaks that granting them
naively would have opened:

* `submit` alone would have let a reader revise ANY document in the tenant —
  create_version was tenant-scoped only, never row-scoped.
* widening chatter's read gate alone would have let a reader read the thread of
  any SOP by id, including internal ones they cannot open. Those threads carry
  document names, rejection reasons and archive reasons.
"""

import uuid

from tests.api.v1.sop_tracker.test_scoped_reader_access import (
    _approved_version,
    _create_doc,
    _create_type,
    _current_user_id,
    _invite,
    _set_user_pin,
    _valid_content,
)


def _new_revision(client, headers, doc_id, body="Revised step 1."):
    return client.post(
        f"/sop_tracker/documents/{doc_id}/versions/",
        json={**_valid_content(), "content": body},
        headers=headers,
    )


# ── Authoring a revision ─────────────────────────────────────────────────────


def test_external_reader_cannot_revise_a_document_they_were_invited_to(
    client, sop_super_user_headers, sop_viewer_headers
):
    """Read-only: no new revision, and nothing to do with one that exists,
    even on a document they can open. Reading it is covered in
    test_scoped_reader_access.py."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _invite(
        client,
        sop_super_user_headers,
        doc["id"],
        _current_user_id(client, sop_viewer_headers),
    )
    _approved_version(client, sop_super_user_headers, doc["id"])

    created = _new_revision(client, sop_viewer_headers, doc["id"])
    assert created.status_code == 403, created.text

    draft = _new_revision(client, sop_super_user_headers, doc["id"], "Staff draft.")
    assert draft.status_code == 201, draft.text
    version_id = draft.json()["id"]
    _set_user_pin(client, sop_viewer_headers, "4321")
    for method, url, body in [
        ("put", f"/sop_tracker/versions/{version_id}", {"content": "Mine now."}),
        (
            "post",
            f"/sop_tracker/versions/{version_id}/submit",
            {"signature_image": "data:image/png;base64,AAAA", "pin": "4321"},
        ),
        ("post", f"/sop_tracker/versions/{version_id}/enter_edit", None),
    ]:
        refused = client.request(method, url, json=body, headers=sop_viewer_headers)
        assert refused.status_code == 403, f"{url}: {refused.text}"


def test_internal_reader_can_revise_an_internal_procedure(
    client, sop_super_user_headers, sop_emp_headers
):
    type_ = _create_type(client, sop_super_user_headers, is_internal=True)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _approved_version(client, sop_super_user_headers, doc["id"])

    created = _new_revision(client, sop_emp_headers, doc["id"])
    assert created.status_code == 201, created.text


def test_a_reader_cannot_revise_a_document_they_cannot_see(
    client, sop_super_user_headers, sop_viewer_headers
):
    """The leak `submit` would have opened. create_version was tenant-scoped
    only, so an id was enough — including for internal documents."""
    external_type = _create_type(client, sop_super_user_headers, is_internal=False)
    uninvited = _create_doc(client, sop_super_user_headers, external_type["id"])
    _approved_version(client, sop_super_user_headers, uninvited["id"])

    internal_type = _create_type(client, sop_super_user_headers, is_internal=True)
    internal_doc = _create_doc(client, sop_super_user_headers, internal_type["id"])
    _approved_version(client, sop_super_user_headers, internal_doc["id"])

    for doc_id, label in [
        (uninvited["id"], "external doc they were not invited to"),
        (internal_doc["id"], "internal doc"),
    ]:
        blocked = _new_revision(client, sop_viewer_headers, doc_id)
        # Refused before the row rule is asked: they hold no `submit` at all.
        assert blocked.status_code == 403, f"{label}: {blocked.text}"


def test_a_reader_cannot_touch_someone_elses_draft(
    client, sop_super_user_headers, sop_viewer_headers
):
    """`submit` is scoped to the version OWNER everywhere behind it, so holding
    it does not make a reader an editor of other people's work."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _invite(
        client,
        sop_super_user_headers,
        doc["id"],
        _current_user_id(client, sop_viewer_headers),
    )
    _approved_version(client, sop_super_user_headers, doc["id"])

    # A draft owned by the admin.
    theirs = _new_revision(client, sop_super_user_headers, doc["id"], "Admin's draft.")
    assert theirs.status_code == 201, theirs.text

    edited = client.put(
        f"/sop_tracker/versions/{theirs.json()['id']}",
        json={"content": "Not mine to change."},
        headers=sop_viewer_headers,
    )
    assert edited.status_code == 403, edited.text


def test_readers_still_cannot_delete_or_configure(
    client, sop_super_user_headers, sop_viewer_headers, sop_emp_headers
):
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])

    for headers in (sop_viewer_headers, sop_emp_headers):
        assert (
            client.delete(
                f"/sop_tracker/documents/{doc['id']}", headers=headers
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/sop_tracker/document_types/",
                json={"name": "No", "code_prefix": f"NO-{uuid.uuid4().hex[:4]}"},
                headers=headers,
            ).status_code
            == 403
        )


# ── The activity log ─────────────────────────────────────────────────────────


def test_external_reader_can_read_the_activity_log_of_an_invited_document(
    client, sop_super_user_headers, sop_viewer_headers
):
    """The reported failure: the screen said they could not see activity logs.
    Chatter demanded `read`, which a scoped reader never holds."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _invite(
        client,
        sop_super_user_headers,
        doc["id"],
        _current_user_id(client, sop_viewer_headers),
    )
    version = _approved_version(client, sop_super_user_headers, doc["id"])

    thread = client.get(
        f"/chatter/sop_documents/{doc['id']}/messages", headers=sop_viewer_headers
    )
    assert thread.status_code == 200, thread.text

    followers = client.get(
        f"/chatter/sop_documents/{doc['id']}/followers", headers=sop_viewer_headers
    )
    assert followers.status_code == 200, followers.text

    # The version thread too — that is where submit/approve activity lands.
    vthread = client.get(
        f"/chatter/sop_versions/{version['id']}/messages", headers=sop_viewer_headers
    )
    assert vthread.status_code == 200, vthread.text


def test_internal_reader_can_read_the_activity_log_of_an_internal_procedure(
    client, sop_super_user_headers, sop_emp_headers
):
    type_ = _create_type(client, sop_super_user_headers, is_internal=True)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _approved_version(client, sop_super_user_headers, doc["id"])

    thread = client.get(
        f"/chatter/sop_documents/{doc['id']}/messages", headers=sop_emp_headers
    )
    assert thread.status_code == 200, thread.text


def test_a_reader_cannot_read_the_thread_of_a_document_they_cannot_see(
    client, sop_super_user_headers, sop_viewer_headers
):
    """The leak the widened read gate would have opened. Thread bodies carry
    document names, rejection reasons and archive reasons."""
    external_type = _create_type(client, sop_super_user_headers, is_internal=False)
    uninvited = _create_doc(client, sop_super_user_headers, external_type["id"])
    version = _approved_version(client, sop_super_user_headers, uninvited["id"])

    internal_type = _create_type(client, sop_super_user_headers, is_internal=True)
    internal_doc = _create_doc(client, sop_super_user_headers, internal_type["id"])

    for url, label in [
        (f"/chatter/sop_documents/{uninvited['id']}/messages", "uninvited doc"),
        (f"/chatter/sop_versions/{version['id']}/messages", "its version"),
        (f"/chatter/sop_documents/{internal_doc['id']}/messages", "internal doc"),
        (f"/chatter/sop_documents/{uninvited['id']}/followers", "its followers"),
    ]:
        blocked = client.get(url, headers=sop_viewer_headers)
        assert blocked.status_code == 404, f"{label}: {blocked.text}"


def test_reading_group_threads_stay_behind_manage_readings(
    client, sop_super_user_headers, sop_viewer_headers
):
    created = client.post(
        "/sop_tracker/reading_groups/",
        json={"name": f"RG {uuid.uuid4().hex[:6]}"},
        headers=sop_super_user_headers,
    )
    assert created.status_code == 201, created.text

    blocked = client.get(
        f"/chatter/sop_reading_groups/{created.json()['id']}/messages",
        headers=sop_viewer_headers,
    )
    assert blocked.status_code == 404, blocked.text


def test_a_broad_reader_still_reads_any_thread(
    client, sop_super_user_headers, sop_user_headers
):
    """Regression guard: the new per-record hook must not narrow anyone who
    already held broad `read`."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _approved_version(client, sop_super_user_headers, doc["id"])

    thread = client.get(
        f"/chatter/sop_documents/{doc['id']}/messages", headers=sop_user_headers
    )
    assert thread.status_code == 200, thread.text
