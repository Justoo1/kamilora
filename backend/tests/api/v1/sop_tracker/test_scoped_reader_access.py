"""What the two scoped reader roles can actually DO, end to end.

Before the collapse both were half-built. They held a `sop_documents` group and
nothing else, so every `/versions/*` and `/procedures/*` route 403'd them: they
could list a document and open its shell, but never read the SOP itself and
therefore never print it. Handing them the old `sop_versions` read grant was
not an option either — version reads were tenant-scoped only, so it would have
shown them every version in the tenant.

Both halves are fixed here: version/procedure reads now run through the
document row rule, and an invited external reviewer gets a Reading row so
"mark as read" has something to act on.

    Odoo: Non Employee SOP Reviewer (PDF only)  -> Document Reader External
          Internal Business Procedure User      -> Document Reader Internal
"""

import uuid

# ── Helpers ───────────────────────────────────────────────────────────────────


def _current_user_id(client, headers) -> uuid.UUID:
    r = client.get("/users/me", headers=headers)
    assert r.status_code == 200, r.text
    return uuid.UUID(r.json()["id"])


def _set_user_pin(client, headers, pin: str = "1234"):
    r = client.put(
        "/users/me/pin",
        headers=headers,
        json={"current_password": "TestPassword123!", "new_pin": pin},
    )
    assert r.status_code in (200, 204), r.text


def _create_type(client, headers, *, is_internal: bool):
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={
            "name": f"ScopedType {suffix}",
            "code_prefix": f"SC-{suffix}",
            "is_internal": is_internal,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc(client, headers, type_id):
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"ScopedDoc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _valid_content() -> dict:
    return {
        "content": "Step 1: do the thing.",
        "definitions": "defs",
        "safety": "ppe",
        "equipment_and_materials": "stuff",
        "references": "ISO",
        "attachments_appendices": "A",
        "reason_for_change": "Initial draft.",
    }


def _create_version(client, headers, doc_id):
    r = client.post(
        f"/sop_tracker/documents/{doc_id}/versions/",
        json=_valid_content(),
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _approved_version(client, headers, doc_id, pin: str = "1234"):
    """Create → submit → approve. `headers` must be a platform admin, which
    bypasses the document-owner check on approve."""
    _set_user_pin(client, headers, pin)
    version = _create_version(client, headers, doc_id)
    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": pin},
        headers=headers,
    )
    assert submit.status_code in (200, 201), submit.text
    approve = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": pin},
        headers=headers,
    )
    assert approve.status_code == 200, approve.text
    return approve.json()


def _invite(client, admin_headers, doc_id, user_id):
    r = client.post(
        f"/sop_tracker/documents/{doc_id}/external_users",
        json={"user_ids": [str(user_id)]},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text


# ── Reading the SOP itself (the PDF path) ─────────────────────────────────────


def test_invited_external_reader_can_read_the_version_and_procedures(
    client, sop_super_user_headers, sop_viewer_headers
):
    """The print view renders from the version plus its procedure tree, so
    these two 200s ARE "can print to PDF" — printing itself is client-side."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    version = _approved_version(client, sop_super_user_headers, doc["id"])
    _invite(
        client,
        sop_super_user_headers,
        doc["id"],
        _current_user_id(client, sop_viewer_headers),
    )

    listing = client.get(
        f"/sop_tracker/documents/{doc['id']}/versions/", headers=sop_viewer_headers
    )
    assert listing.status_code == 200, listing.text

    detail = client.get(
        f"/sop_tracker/versions/{version['id']}", headers=sop_viewer_headers
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["content"] == "Step 1: do the thing."

    procedures = client.get(
        f"/sop_tracker/versions/{version['id']}/procedures/", headers=sop_viewer_headers
    )
    assert procedures.status_code == 200, procedures.text


def test_uninvited_external_reader_cannot_read_the_version(
    client, sop_super_user_headers, sop_viewer_headers
):
    """The leak this guards: version reads were tenant-scoped only, so any
    module grant read every version in the tenant."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    version = _approved_version(client, sop_super_user_headers, doc["id"])

    detail = client.get(
        f"/sop_tracker/versions/{version['id']}", headers=sop_viewer_headers
    )
    assert detail.status_code == 404, detail.text

    procedures = client.get(
        f"/sop_tracker/versions/{version['id']}/procedures/", headers=sop_viewer_headers
    )
    assert procedures.status_code == 404, procedures.text


def test_internal_reader_can_read_internal_versions_but_not_external_ones(
    client, sop_super_user_headers, sop_emp_headers
):
    internal_type = _create_type(client, sop_super_user_headers, is_internal=True)
    internal_doc = _create_doc(client, sop_super_user_headers, internal_type["id"])
    internal_version = _approved_version(
        client, sop_super_user_headers, internal_doc["id"]
    )

    external_type = _create_type(client, sop_super_user_headers, is_internal=False)
    external_doc = _create_doc(client, sop_super_user_headers, external_type["id"])
    external_version = _approved_version(
        client, sop_super_user_headers, external_doc["id"]
    )

    ok = client.get(
        f"/sop_tracker/versions/{internal_version['id']}", headers=sop_emp_headers
    )
    assert ok.status_code == 200, ok.text

    denied = client.get(
        f"/sop_tracker/versions/{external_version['id']}", headers=sop_emp_headers
    )
    assert denied.status_code == 404, denied.text


def test_signatures_are_scoped_the_same_way_as_the_version(
    client, sop_super_user_headers, sop_viewer_headers
):
    """Signature images carry the approver's handwriting — the same row rule
    has to cover them, not just the content."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    version = _approved_version(client, sop_super_user_headers, doc["id"])

    denied = client.get(
        f"/sop_tracker/versions/{version['id']}/signatures", headers=sop_viewer_headers
    )
    assert denied.status_code == 404, denied.text

    _invite(
        client,
        sop_super_user_headers,
        doc["id"],
        _current_user_id(client, sop_viewer_headers),
    )
    allowed = client.get(
        f"/sop_tracker/versions/{version['id']}/signatures", headers=sop_viewer_headers
    )
    assert allowed.status_code == 200, allowed.text


# ── Acknowledging the SOP (mark as read) ──────────────────────────────────────


def test_external_reader_invited_before_approval_gets_a_reading(
    client, sop_super_user_headers, sop_viewer_headers
):
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _invite(
        client,
        sop_super_user_headers,
        doc["id"],
        _current_user_id(client, sop_viewer_headers),
    )
    _approved_version(client, sop_super_user_headers, doc["id"])

    mine = client.get("/sop_tracker/readings/me/", headers=sop_viewer_headers)
    assert mine.status_code == 200, mine.text
    doc_ids = {item["document_id"] for item in mine.json()["items"]}
    assert doc["id"] in doc_ids, "invited reviewer got no reading on approval"


def test_external_reader_invited_after_approval_gets_a_reading(
    client, sop_super_user_headers, sop_viewer_headers
):
    """The common case: the SOP is already live and a reviewer is invited to
    it. Reading-group membership backfills the same way."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _approved_version(client, sop_super_user_headers, doc["id"])
    _invite(
        client,
        sop_super_user_headers,
        doc["id"],
        _current_user_id(client, sop_viewer_headers),
    )

    mine = client.get("/sop_tracker/readings/me/", headers=sop_viewer_headers)
    assert mine.status_code == 200, mine.text
    doc_ids = {item["document_id"] for item in mine.json()["items"]}
    assert doc["id"] in doc_ids, "invitation did not backfill a reading"


def test_external_reader_can_mark_their_reading_read(
    client, sop_super_user_headers, sop_viewer_headers
):
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _invite(
        client,
        sop_super_user_headers,
        doc["id"],
        _current_user_id(client, sop_viewer_headers),
    )
    _approved_version(client, sop_super_user_headers, doc["id"])

    mine = client.get("/sop_tracker/readings/me/", headers=sop_viewer_headers)
    reading = next(i for i in mine.json()["items"] if i["document_id"] == doc["id"])

    viewed = client.post(
        f"/sop_tracker/readings/{reading['id']}/mark-viewed",
        headers=sop_viewer_headers,
    )
    assert viewed.status_code == 200, viewed.text

    _set_user_pin(client, sop_viewer_headers, "1234")
    marked = client.post(
        f"/sop_tracker/readings/{reading['id']}/mark-read",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": "1234"},
        headers=sop_viewer_headers,
    )
    assert marked.status_code == 200, marked.text
    assert marked.json()["read_status"] == "read"


def test_internal_document_never_creates_external_readings(
    client, sop_super_user_headers, sop_viewer_headers
):
    """An external reviewer cannot SEE an internal-type document, so giving
    them a reading for one would be an obligation they could never discharge."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=True)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _invite(
        client,
        sop_super_user_headers,
        doc["id"],
        _current_user_id(client, sop_viewer_headers),
    )
    _approved_version(client, sop_super_user_headers, doc["id"])

    mine = client.get("/sop_tracker/readings/me/", headers=sop_viewer_headers)
    assert mine.status_code == 200, mine.text
    doc_ids = {item["document_id"] for item in mine.json()["items"]}
    assert doc["id"] not in doc_ids


def test_withdrawing_the_invitation_retires_the_reading(
    client, sop_super_user_headers, sop_viewer_headers
):
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    viewer_id = _current_user_id(client, sop_viewer_headers)
    _invite(client, sop_super_user_headers, doc["id"], viewer_id)
    _approved_version(client, sop_super_user_headers, doc["id"])

    removed = client.delete(
        f"/sop_tracker/documents/{doc['id']}/external_users/{viewer_id}",
        headers=sop_super_user_headers,
    )
    assert removed.status_code == 204, removed.text

    mine = client.get("/sop_tracker/readings/me/", headers=sop_viewer_headers)
    assert mine.status_code == 200, mine.text
    doc_ids = {item["document_id"] for item in mine.json()["items"]}
    assert doc["id"] not in doc_ids


# ── What they still cannot do ─────────────────────────────────────────────────


def test_scoped_readers_cannot_author_on_documents_they_cannot_see(
    client, sop_super_user_headers, sop_viewer_headers, sop_emp_headers
):
    """The internal reader may propose a revision — but only on an SOP they
    can actually see. The external reader authors nothing. Neither configures.

    This document is external-facing with nobody invited, so it is invisible to
    the external reviewer (not invited) and to the internal reader (wrong side
    of is_internal). Authoring on a document they CAN see is covered in
    test_reader_revisions_and_chatter.py.
    """
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])

    for headers, refusal in ((sop_viewer_headers, 403), (sop_emp_headers, 404)):
        authored = client.post(
            f"/sop_tracker/documents/{doc['id']}/versions/",
            json=_valid_content(),
            headers=headers,
        )
        assert authored.status_code == refusal, authored.text

        configured = client.post(
            "/sop_tracker/document_types/",
            json={"name": "Nope", "code_prefix": f"NO-{uuid.uuid4().hex[:4]}"},
            headers=headers,
        )
        assert configured.status_code == 403, configured.text


# ── An assignment you cannot discharge ───────────────────────────────────────
#
# QA hit this on live data: My Readings listed an SOP whose name rendered as the
# literal word "Document", and opening it said the document could not be found.
# Both symptoms were one cause — GET /documents/{id} refused a document the
# reader had a Reading for, and the page swallowed that 404 while resolving the
# name. A Reading is the assignment, so it now grants the document.


def test_a_reading_is_withdrawn_when_its_type_is_switched_to_internal(
    client, sop_super_user_headers, sop_viewer_headers
):
    """DELIBERATE REVERSAL of the behaviour this test used to assert.

    It previously required that the reviewer keep reading a document whose type
    had been flipped to internal — the reading granted access, so an assignment
    could never be undischargeable. That grant outlived the role it was made
    under, which is the bug the reporter hit from the other direction: a reader
    moved external → internal kept reading their old external-facing SOPs.

    Access now follows the CURRENT role, and a reading that falls out of scope is
    withdrawn instead. So the document closes, and the row leaves My Readings
    rather than sitting there unopenable.

    See test_reading_scope_reconciliation.py for the full rule.
    """
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _invite(
        client,
        sop_super_user_headers,
        doc["id"],
        _current_user_id(client, sop_viewer_headers),
    )
    version = _approved_version(client, sop_super_user_headers, doc["id"])

    # In scope beforehand.
    assert (
        client.get(
            f"/sop_tracker/documents/{doc['id']}", headers=sop_viewer_headers
        ).status_code
        == 200
    )

    flipped = client.put(
        f"/sop_tracker/document_types/{type_['id']}",
        json={"is_internal": True},
        headers=sop_super_user_headers,
    )
    assert flipped.status_code == 200, flipped.text

    # The document is now internal; an external reviewer's role does not cover
    # it, so both the document and its content close.
    assert (
        client.get(
            f"/sop_tracker/documents/{doc['id']}", headers=sop_viewer_headers
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/sop_tracker/versions/{version['id']}", headers=sop_viewer_headers
        ).status_code
        == 404
    )

    # And nothing unopenable is left listed — the board and My Readings agree.
    listed = client.get("/sop_tracker/documents/", headers=sop_viewer_headers)
    assert doc["id"] not in {d["id"] for d in listed.json()["items"]}

    mine = client.get("/sop_tracker/readings/me/", headers=sop_viewer_headers)
    assert doc["id"] not in {i["document_id"] for i in mine.json()["items"]}


def test_withdrawing_the_assignment_also_withdraws_access(
    client, sop_super_user_headers, sop_viewer_headers
):
    """The boundary. A reading grants the document only while it is ACTIVE —
    removing the invitation deactivates it, and access goes with it. Otherwise
    an ex-reviewer would keep a document forever."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    viewer_id = _current_user_id(client, sop_viewer_headers)
    _invite(client, sop_super_user_headers, doc["id"], viewer_id)
    _approved_version(client, sop_super_user_headers, doc["id"])

    removed = client.delete(
        f"/sop_tracker/documents/{doc['id']}/external_users/{viewer_id}",
        headers=sop_super_user_headers,
    )
    assert removed.status_code == 204, removed.text

    gone = client.get(f"/sop_tracker/documents/{doc['id']}", headers=sop_viewer_headers)
    assert gone.status_code == 404, gone.text


def test_a_reading_grants_one_document_not_the_corpus(
    client, sop_super_user_headers, sop_viewer_headers
):
    """The grant is per-row. Holding a reading for one SOP must not reveal
    another."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    assigned = _create_doc(client, sop_super_user_headers, type_["id"])
    unrelated = _create_doc(client, sop_super_user_headers, type_["id"])
    _invite(
        client,
        sop_super_user_headers,
        assigned["id"],
        _current_user_id(client, sop_viewer_headers),
    )
    _approved_version(client, sop_super_user_headers, assigned["id"])
    _approved_version(client, sop_super_user_headers, unrelated["id"])

    internal_type = _create_type(client, sop_super_user_headers, is_internal=True)
    internal_doc = _create_doc(client, sop_super_user_headers, internal_type["id"])
    _approved_version(client, sop_super_user_headers, internal_doc["id"])

    assert (
        client.get(
            f"/sop_tracker/documents/{assigned['id']}", headers=sop_viewer_headers
        ).status_code
        == 200
    )
    # Uninvited external-facing doc: still refused.
    assert (
        client.get(
            f"/sop_tracker/documents/{unrelated['id']}", headers=sop_viewer_headers
        ).status_code
        == 404
    )
    # Internal doc they were never assigned: still refused.
    assert (
        client.get(
            f"/sop_tracker/documents/{internal_doc['id']}", headers=sop_viewer_headers
        ).status_code
        == 404
    )


def test_my_readings_carries_the_document_name(
    client, sop_super_user_headers, sop_viewer_headers
):
    """The other half of QA's report. The name comes from the list itself, so a
    row can never render as the bare word "Document"."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _invite(
        client,
        sop_super_user_headers,
        doc["id"],
        _current_user_id(client, sop_viewer_headers),
    )
    _approved_version(client, sop_super_user_headers, doc["id"])

    mine = client.get("/sop_tracker/readings/me/", headers=sop_viewer_headers)
    assert mine.status_code == 200, mine.text
    row = next(i for i in mine.json()["items"] if i["document_id"] == doc["id"])
    assert row["document_name"] == doc["name"], row
