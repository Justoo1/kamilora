"""The three add-on roles, exercised the way they are actually granted.

Each of these started as a bug report:

* `Reading Admin` was granted on its own and could not manage reading groups.
  It held `manage_readings` and nothing else, so the document picker on the
  reading-group screen came back empty — the row rule is fail-closed, and
  without `read` the holder sees zero documents. It could open the screen and
  attach nothing.
* There was no way to let anyone but the document owner approve, so a QA lead
  could not sign off work they had not authored. `SOP Approver` is that role.
* Both scoped readers were shown document tabs that could only ever 403.
"""

import uuid

import pytest

from tests.api.v1.sop_tracker.conftest import _login, _make_sop_user


def _type(client, headers, *, is_internal=False):
    s = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={
            "name": f"AddonT {s}",
            "code_prefix": f"AT-{s}",
            "is_internal": is_internal,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _doc(client, headers, type_id):
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"AddonDoc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _set_pin(client, headers, pin="1234"):
    r = client.put(
        "/users/me/pin",
        headers=headers,
        json={"current_password": "TestPassword123!", "new_pin": pin},
    )
    assert r.status_code in (200, 204), r.text


def _submitted_version(client, headers, doc_id, pin="1234"):
    """Author a version and submit it, leaving it in `inqueue`."""
    _set_pin(client, headers, pin)
    v = client.post(
        f"/sop_tracker/documents/{doc_id}/versions/",
        json={
            "content": "Step 1: do the thing.",
            "definitions": "d",
            "safety": "s",
            "equipment_and_materials": "e",
            "references": "r",
            "attachments_appendices": "a",
            "reason_for_change": "Initial draft.",
        },
        headers=headers,
    )
    assert v.status_code == 201, v.text
    vid = v.json()["id"]
    s = client.post(
        f"/sop_tracker/versions/{vid}/submit",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": pin},
        headers=headers,
    )
    assert s.status_code in (200, 201), s.text
    return v.json()


# ── Reading Admin, granted on its own ────────────────────────────────────────


@pytest.fixture
def reading_admin_only(client, db, seeded_company):
    return _login(
        client,
        _make_sop_user(
            client,
            db,
            seeded_company,
            fixture_slug="ra_solo",
            groups=[("sop_tracker", "Reading Admin")],
        ),
    )


def test_reading_admin_alone_can_run_a_reading_group_end_to_end(
    client, sop_admin_headers, reading_admin_only
):
    """The actual reported failure: creating the group was never the hard part —
    attaching a document to it was, because the picker read zero documents."""
    type_ = _type(client, sop_admin_headers)
    doc = _doc(client, sop_admin_headers, type_["id"])

    created = client.post(
        "/sop_tracker/reading_groups/",
        json={"name": f"RG {uuid.uuid4().hex[:6]}"},
        headers=reading_admin_only,
    )
    assert created.status_code == 201, created.text
    rg_id = created.json()["id"]

    # The document picker on the reading-group screen.
    listing = client.get("/sop_tracker/documents/", headers=reading_admin_only)
    assert listing.status_code == 200, listing.text
    visible = {d["id"] for d in listing.json()["items"]}
    assert doc["id"] in visible, (
        "Reading Admin sees no documents, so the reading-group picker is empty"
    )

    attached = client.post(
        f"/sop_tracker/reading_groups/{rg_id}/documents",
        json={"document_ids": [doc["id"]]},
        headers=reading_admin_only,
    )
    assert attached.status_code == 200, attached.text


def test_reading_admin_alone_still_cannot_author_or_configure(
    client, sop_admin_headers, reading_admin_only
):
    """`read` makes the duty usable; it must not become an authoring role."""
    type_ = _type(client, sop_admin_headers)

    created = client.post(
        "/sop_tracker/documents/",
        json={"name": "Nope", "type_id": type_["id"]},
        headers=reading_admin_only,
    )
    assert created.status_code == 403, created.text

    configured = client.post(
        "/sop_tracker/document_types/",
        json={"name": "Nope", "code_prefix": f"NO-{uuid.uuid4().hex[:4]}"},
        headers=reading_admin_only,
    )
    assert configured.status_code == 403, configured.text


# ── SOP Approver ─────────────────────────────────────────────────────────────


@pytest.fixture
def sop_approver_headers(client, db, seeded_company):
    return _login(
        client,
        _make_sop_user(
            client,
            db,
            seeded_company,
            fixture_slug="approver",
            groups=[("sop_tracker", "SOP Approver")],
        ),
    )


def test_approver_can_approve_a_document_it_does_not_own(
    client, sop_admin_headers, sop_approver_headers
):
    type_ = _type(client, sop_admin_headers)
    doc = _doc(client, sop_admin_headers, type_["id"])  # owned by sop_admin
    version = _submitted_version(client, sop_admin_headers, doc["id"])

    _set_pin(client, sop_approver_headers, "4321")
    approved = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": "4321"},
        headers=sop_approver_headers,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["state"] == "approved"


def test_approver_can_reject_a_document_it_does_not_own(
    client, sop_admin_headers, sop_approver_headers
):
    type_ = _type(client, sop_admin_headers)
    doc = _doc(client, sop_admin_headers, type_["id"])
    version = _submitted_version(client, sop_admin_headers, doc["id"])

    rejected = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Needs a safety section."},
        headers=sop_approver_headers,
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["state"] == "rejected"


def test_a_plain_document_user_still_cannot_approve_someone_elses_work(
    client, sop_admin_headers, sop_user_headers
):
    """The guard is the `approve` verb, not merely holding a SOP group."""
    type_ = _type(client, sop_admin_headers)
    doc = _doc(client, sop_admin_headers, type_["id"])
    version = _submitted_version(client, sop_admin_headers, doc["id"])

    _set_pin(client, sop_user_headers, "9999")
    r = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": "9999"},
        headers=sop_user_headers,
    )
    assert r.status_code == 403, r.text


def test_approver_cannot_author_delete_or_reassign_owners(
    client, sop_admin_headers, sop_approver_headers
):
    """An approver decides work; it does not do the work or take custody of it.

    Lock/unlock and owner reassignment deliberately did NOT opt into the
    approver override — passing that flag there would turn a review role into a
    custodial one.
    """
    type_ = _type(client, sop_admin_headers)
    doc = _doc(client, sop_admin_headers, type_["id"])
    version = _submitted_version(client, sop_admin_headers, doc["id"])

    authored = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json={"content": "Mine now.", "reason_for_change": "x"},
        headers=sop_approver_headers,
    )
    assert authored.status_code == 403, authored.text

    deleted = client.delete(
        f"/sop_tracker/documents/{doc['id']}", headers=sop_approver_headers
    )
    assert deleted.status_code == 403, deleted.text

    approver_id = client.get("/users/me", headers=sop_approver_headers).json()["id"]
    reassigned = client.post(
        f"/sop_tracker/versions/{version['id']}/owner",
        json={"owner_id": approver_id},
        headers=sop_approver_headers,
    )
    assert reassigned.status_code == 403, reassigned.text


# ── Scoped readers: the tabs that could only ever 403 ────────────────────────


@pytest.mark.parametrize("reader", ["sop_viewer_headers", "sop_emp_headers"])
def test_scoped_readers_are_refused_the_two_admin_grids(
    client, request, sop_admin_headers, reader
):
    """Pins the backend rule the UI now matches by hiding both tabs.

    Read-status needs owner-or-manage_readings; archive history needs broad
    `read`. Neither scoped reader has either, so the tabs were guaranteed
    errors and are now hidden instead.
    """
    headers = request.getfixturevalue(reader)
    type_ = _type(client, sop_admin_headers, is_internal=(reader == "sop_emp_headers"))
    doc = _doc(client, sop_admin_headers, type_["id"])

    grid = client.get(
        f"/sop_tracker/documents/{doc['id']}/read-status", headers=headers
    )
    assert grid.status_code == 403, grid.text

    history = client.get(
        f"/sop_tracker/documents/{doc['id']}/archive-history", headers=headers
    )
    assert history.status_code == 403, history.text


def test_approver_is_notified_when_a_version_is_submitted(
    client, db, sop_admin_headers, sop_approver_headers
):
    """The role is useless if nothing tells it there is work.

    Submit used to mention the document owner only, so an approver would have
    had to browse the corpus hunting for `inqueue`.
    """
    from tests.api.v1.sop_tracker.conftest import notified_users

    approver_id = uuid.UUID(
        client.get("/users/me", headers=sop_approver_headers).json()["id"]
    )
    type_ = _type(client, sop_admin_headers)
    doc = _doc(client, sop_admin_headers, type_["id"])
    version = _submitted_version(client, sop_admin_headers, doc["id"])

    told = notified_users(db, res_model="sop_versions", res_id=uuid.UUID(version["id"]))
    assert approver_id in told, "approver was not told a version needs deciding"


def test_approver_without_a_pin_gets_a_clear_412(
    client, sop_admin_headers, sop_approver_headers
):
    """First approval attempt by a brand-new approver. The signature PIN is a
    separate setup step from the group grant, and the failure has to say so
    rather than looking like a permission problem."""
    type_ = _type(client, sop_admin_headers)
    doc = _doc(client, sop_admin_headers, type_["id"])
    version = _submitted_version(client, sop_admin_headers, doc["id"])

    # No _set_pin for the approver here — that is the point.
    r = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": "0000"},
        headers=sop_approver_headers,
    )
    assert r.status_code == 412, r.text
    assert "PIN" in r.json()["message"]


def test_reject_does_not_need_a_pin(client, sop_admin_headers, sop_approver_headers):
    """Rejecting is not a signature, so it must not demand one — otherwise a
    new approver cannot even send work back."""
    type_ = _type(client, sop_admin_headers)
    doc = _doc(client, sop_admin_headers, type_["id"])
    version = _submitted_version(client, sop_admin_headers, doc["id"])

    r = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Missing safety section."},
        headers=sop_approver_headers,
    )
    assert r.status_code == 200, r.text
