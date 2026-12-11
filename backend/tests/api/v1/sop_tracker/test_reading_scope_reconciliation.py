"""A reading follows the reader's CURRENT role, not the one it was created under.

The reported scenario: someone was a Document Reader External and was
legitimately assigned an external-facing SOP — correctly in scope at the time.
An administrator then moved them to Document Reader Internal, correctly. The old
reading stayed in My Readings and still opened, so they kept reading a document
their new role does not cover. The same happens in the other direction.

The obligation is now withdrawn instead of outliving the role: the reading is
deactivated, which removes both the row and the access, and a note lands on the
document so a compliance obligation is never dropped silently.
"""

import uuid

from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.sop_tracker.models import Reading
from tests.api.v1.sop_tracker.test_scoped_reader_access import (
    _approved_version,
    _create_doc,
    _create_type,
    _current_user_id,
    _invite,
)


def _set_sop_group(db, user_id, group_name, company_id):
    """Replace the caller's sop_tracker groups with exactly `group_name` —
    what an administrator does when changing someone's reader role."""
    db.query(UserGroup).filter(
        UserGroup.user_id == user_id,
        UserGroup.group_id.in_(
            db.query(SecurityGroup.id).filter(SecurityGroup.app_name == "sop_tracker")
        ),
    ).delete(synchronize_session=False)
    g = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "sop_tracker", SecurityGroup.name == group_name
        )
        .first()
    )
    assert g is not None, group_name
    db.add(UserGroup(user_id=user_id, group_id=g.id, company_id=company_id))
    db.commit()


def _reconcile(db, user_id):
    from api.v1.sop_tracker.services.reading_scope import (
        reconcile_readings_for_user,
    )

    return reconcile_readings_for_user(db, user_id=user_id)


def _my_reading_doc_ids(client, headers):
    r = client.get("/sop_tracker/readings/me/", headers=headers)
    assert r.status_code == 200, r.text
    return {i["document_id"] for i in r.json()["items"]}


# ── The reported scenario ────────────────────────────────────────────────────


def test_external_to_internal_withdraws_the_external_reading(
    client, db, seeded_company, sop_super_user_headers, sop_viewer_headers
):
    """Assigned as an external reader, then moved to internal. The
    external-facing SOP must leave My Readings and stop opening."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    viewer_id = _current_user_id(client, sop_viewer_headers)
    _invite(client, sop_super_user_headers, doc["id"], viewer_id)
    _approved_version(client, sop_super_user_headers, doc["id"])

    # In scope at assignment time.
    assert doc["id"] in _my_reading_doc_ids(client, sop_viewer_headers)
    assert (
        client.get(
            f"/sop_tracker/documents/{doc['id']}", headers=sop_viewer_headers
        ).status_code
        == 200
    )

    # The administrator changes the role.
    _set_sop_group(db, viewer_id, "Document Reader Internal", seeded_company.id)
    assert _reconcile(db, viewer_id) == 1

    assert doc["id"] not in _my_reading_doc_ids(client, sop_viewer_headers)
    assert (
        client.get(
            f"/sop_tracker/documents/{doc['id']}", headers=sop_viewer_headers
        ).status_code
        == 404
    ), "the withdrawn reading is still granting access"


def test_internal_to_external_withdraws_the_internal_reading(
    client, db, seeded_company, sop_super_user_headers, sop_emp_headers
):
    """The mirror direction, which the reporter asked about explicitly."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=True)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    emp_id = _current_user_id(client, sop_emp_headers)
    _approved_version(client, sop_super_user_headers, doc["id"])

    # Give them the reading the way a reading group would: directly.
    db.add(
        Reading(
            company_id=seeded_company.id,
            user_id=emp_id,
            version_id=uuid.UUID(
                client.get(
                    f"/sop_tracker/documents/{doc['id']}/versions/",
                    headers=sop_super_user_headers,
                ).json()["items"][0]["id"]
            ),
            document_id=uuid.UUID(doc["id"]),
            version_code="X:001:01",
            active=True,
        )
    )
    db.commit()
    assert doc["id"] in _my_reading_doc_ids(client, sop_emp_headers)

    _set_sop_group(db, emp_id, "Document Reader External", seeded_company.id)
    assert _reconcile(db, emp_id) == 1

    assert doc["id"] not in _my_reading_doc_ids(client, sop_emp_headers)
    assert (
        client.get(
            f"/sop_tracker/documents/{doc['id']}", headers=sop_emp_headers
        ).status_code
        == 404
    )


def test_withdrawal_deactivates_rather_than_deletes(
    client, db, seeded_company, sop_super_user_headers, sop_viewer_headers
):
    """The row is the audit trail of what was assigned and whether it was read,
    and the reading-group paths reactivate an existing row rather than inserting
    a duplicate."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    viewer_id = _current_user_id(client, sop_viewer_headers)
    _invite(client, sop_super_user_headers, doc["id"], viewer_id)
    _approved_version(client, sop_super_user_headers, doc["id"])

    _set_sop_group(db, viewer_id, "Document Reader Internal", seeded_company.id)
    _reconcile(db, viewer_id)

    row = (
        db.query(Reading)
        .filter(
            Reading.user_id == viewer_id, Reading.document_id == uuid.UUID(doc["id"])
        )
        .first()
    )
    assert row is not None, "the reading was deleted, losing the audit trail"
    assert row.active is False


def test_withdrawal_posts_a_note_on_the_document(
    client, db, seeded_company, sop_super_user_headers, sop_viewer_headers
):
    """A compliance obligation must not be dropped without a trace."""
    from tests.api.v1.sop_tracker.conftest import chatter_messages

    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    viewer_id = _current_user_id(client, sop_viewer_headers)
    _invite(client, sop_super_user_headers, doc["id"], viewer_id)
    _approved_version(client, sop_super_user_headers, doc["id"])

    _set_sop_group(db, viewer_id, "Document Reader Internal", seeded_company.id)
    _reconcile(db, viewer_id)

    notes = chatter_messages(
        db,
        res_model="sop_documents",
        res_id=uuid.UUID(doc["id"]),
        body_contains="Withdrawn automatically",
    )
    assert notes, "no note recorded the withdrawal"
    # Whose reading, on which revision, and how far they had got.
    viewer = client.get("/users/me", headers=sop_viewer_headers).json()
    reader_name = (viewer.get("profile") or {}).get("full_name") or viewer["email"]
    assert f"Reader: {reader_name} (Rev 1)" in notes[0].body
    assert "Status when withdrawn: Unread" in notes[0].body


# ── A role change that does NOT put the document out of scope ───────────────


def test_a_reading_still_in_scope_is_left_alone(
    client, db, seeded_company, sop_super_user_headers, sop_viewer_headers
):
    """Reconciliation withdraws only what has fallen out of scope. Promoting a
    reviewer to a broad reader must not cost them their reading."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    viewer_id = _current_user_id(client, sop_viewer_headers)
    _invite(client, sop_super_user_headers, doc["id"], viewer_id)
    _approved_version(client, sop_super_user_headers, doc["id"])

    _set_sop_group(db, viewer_id, "Document User", seeded_company.id)
    assert _reconcile(db, viewer_id) == 0

    assert doc["id"] in _my_reading_doc_ids(client, sop_viewer_headers)


# ── Document type change (the second cause) ─────────────────────────────────


def test_flipping_the_document_type_withdraws_out_of_scope_readings(
    client, db, seeded_company, sop_super_user_headers, sop_viewer_headers
):
    """The reader never moved; the DOCUMENT did. Same principle, and this is the
    case that used to be honoured by the reading grant."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    viewer_id = _current_user_id(client, sop_viewer_headers)
    _invite(client, sop_super_user_headers, doc["id"], viewer_id)
    _approved_version(client, sop_super_user_headers, doc["id"])
    assert doc["id"] in _my_reading_doc_ids(client, sop_viewer_headers)

    flipped = client.put(
        f"/sop_tracker/document_types/{type_['id']}",
        json={"is_internal": True},
        headers=sop_super_user_headers,
    )
    assert flipped.status_code == 200, flipped.text

    # No explicit reconcile call — updating the type does it.
    assert doc["id"] not in _my_reading_doc_ids(client, sop_viewer_headers)
    assert (
        client.get(
            f"/sop_tracker/documents/{doc['id']}", headers=sop_viewer_headers
        ).status_code
        == 404
    )


def test_flipping_a_type_leaves_broad_readers_alone(
    client, db, seeded_company, sop_super_user_headers, sop_user_headers
):
    """A Document User reads the whole corpus, so no type change can put a
    document out of their scope."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    user_id = _current_user_id(client, sop_user_headers)
    _approved_version(client, sop_super_user_headers, doc["id"])

    db.add(
        Reading(
            company_id=seeded_company.id,
            user_id=user_id,
            version_id=uuid.UUID(
                client.get(
                    f"/sop_tracker/documents/{doc['id']}/versions/",
                    headers=sop_super_user_headers,
                ).json()["items"][0]["id"]
            ),
            document_id=uuid.UUID(doc["id"]),
            version_code="Y:001:01",
            active=True,
        )
    )
    db.commit()

    client.put(
        f"/sop_tracker/document_types/{type_['id']}",
        json={"is_internal": True},
        headers=sop_super_user_headers,
    )
    assert doc["id"] in _my_reading_doc_ids(client, sop_user_headers)
