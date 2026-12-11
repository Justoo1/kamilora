"""The signing order (Nii, 2026-11-11): the submitter submits, the document's
owner signs as author, an approver approves. A version its document owner
submits is signed at submit and skips the owner step."""

import uuid

from api.v1.sop_tracker.models import Signature, SignatureKind, SopVersion

from .conftest import notified_users
from .test_versions_reviewer import (
    _create_doc,
    _create_type,
    _create_version,
    _set_user_pin,
    _sign_payload,
)


def _me(client, headers) -> dict:
    return client.get("/users/me", headers=headers).json()


def _author_signatures(db, version_id: str) -> list[Signature]:
    db.expire_all()
    return (
        db.query(Signature)
        .filter(
            Signature.version_id == uuid.UUID(version_id),
            Signature.kind == SignatureKind.submitter,
        )
        .all()
    )


def _doc_owned_by_admin_with_a_draft_by_user(client, admin_headers, user_headers):
    """The admin owns the document; a plain Document User raises a revision."""
    _set_user_pin(client, admin_headers)
    _set_user_pin(client, user_headers)
    type_row = _create_type(client, admin_headers)
    doc = _create_doc(client, admin_headers, type_row["id"])
    version = _create_version(client, user_headers, doc["id"])
    return doc, version


def _post(client, headers, version_id: str, action: str, json: dict):
    return client.post(
        f"/sop_tracker/versions/{version_id}/{action}", json=json, headers=headers
    )


def test_submitter_who_is_not_the_owner_submits_with_the_pin_only(
    client, db, sop_admin_headers, sop_user_headers
):
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )

    resp = _post(client, sop_user_headers, version["id"], "submit", {"pin": "1234"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["state"] == "awaiting_owner"
    assert body["submitter_signature_image"] is None
    # No author signature yet, and the version knows its document owner.
    assert _author_signatures(db, version["id"]) == []
    owner_id = _me(client, sop_admin_headers)["id"]
    assert body["document_owner_id"] == owner_id
    assert body["owner_id"] == _me(client, sop_user_headers)["id"]

    # The owner is told; the approval queue is not, nothing is ready for it.
    assert notified_users(
        db,
        res_model="sop_versions",
        res_id=uuid.UUID(version["id"]),
        body_contains="awaiting your signature",
    ) == {uuid.UUID(owner_id)}


def test_a_signature_sent_by_a_non_owner_submitter_is_not_kept(
    client, db, sop_admin_headers, sop_user_headers
):
    """One author signature per version, and it is the owner's."""
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    resp = _post(client, sop_user_headers, version["id"], "submit", _sign_payload())
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "awaiting_owner"
    assert _author_signatures(db, version["id"]) == []


def test_owner_signs_and_the_version_goes_to_the_approval_queue(
    client, db, sop_admin_headers, sop_user_headers
):
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    _post(client, sop_user_headers, version["id"], "submit", {"pin": "1234"})

    resp = _post(
        client, sop_admin_headers, version["id"], "owner-sign", _sign_payload()
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["state"] == "inqueue"
    assert body["submitter_signature_image"] == _sign_payload()["signature_image"]
    assert body["submitter_signed_at"]

    [sig] = _author_signatures(db, version["id"])
    owner_id = uuid.UUID(_me(client, sop_admin_headers)["id"])
    assert sig.signed_by_user_id == owner_id
    assert db.get(SopVersion, uuid.UUID(version["id"])).document_owner_id == owner_id


def test_only_the_document_owner_may_sign(
    client, db, sop_admin_headers, sop_user_headers, sop_super_user_headers
):
    """Not the submitter, and not a platform admin standing in."""
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    _set_user_pin(client, sop_super_user_headers)
    _post(client, sop_user_headers, version["id"], "submit", {"pin": "1234"})

    for headers in (sop_user_headers, sop_super_user_headers):
        resp = _post(client, headers, version["id"], "owner-sign", _sign_payload())
        assert resp.status_code == 403, resp.text
        assert resp.json()["message"] == "Only the document owner may sign this version"
    assert _author_signatures(db, version["id"]) == []
    assert (
        client.get(
            f"/sop_tracker/versions/{version['id']}", headers=sop_admin_headers
        ).json()["state"]
        == "awaiting_owner"
    )


def test_owner_sign_needs_the_right_pin_and_the_right_state(
    client, db, sop_admin_headers, sop_user_headers
):
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    # Still a draft: nothing to sign.
    early = _post(
        client, sop_admin_headers, version["id"], "owner-sign", _sign_payload()
    )
    assert early.status_code == 409, early.text

    _post(client, sop_user_headers, version["id"], "submit", {"pin": "1234"})
    wrong_pin = _post(
        client, sop_admin_headers, version["id"], "owner-sign", _sign_payload("9999")
    )
    assert wrong_pin.status_code in (400, 401, 403), wrong_pin.text
    assert _author_signatures(db, version["id"]) == []


def test_approval_is_not_possible_before_the_owner_signs(
    client, db, sop_admin_headers, sop_user_headers, sop_super_user_headers
):
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    _set_user_pin(client, sop_super_user_headers)
    _post(client, sop_user_headers, version["id"], "submit", {"pin": "1234"})

    early = _post(
        client, sop_super_user_headers, version["id"], "approve", _sign_payload()
    )
    assert early.status_code == 409, early.text

    _post(client, sop_admin_headers, version["id"], "owner-sign", _sign_payload())
    approved = _post(
        client, sop_super_user_headers, version["id"], "approve", _sign_payload()
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["state"] == "approved"


def test_owner_submitting_their_own_version_signs_at_submit(
    client, db, sop_admin_headers
):
    """No extra step: their signature at submit is the author signature."""
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    # The PIN alone is not enough for the owner: the signature is required.
    no_sig = _post(client, sop_admin_headers, version["id"], "submit", {"pin": "1234"})
    assert no_sig.status_code == 422, no_sig.text

    resp = _post(client, sop_admin_headers, version["id"], "submit", _sign_payload())
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "inqueue"
    [sig] = _author_signatures(db, version["id"])
    assert sig.signed_by_user_id == uuid.UUID(_me(client, sop_admin_headers)["id"])


def test_owner_can_send_it_back_instead_of_signing_and_signs_the_resubmission(
    client, db, sop_admin_headers, sop_user_headers
):
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    _post(client, sop_user_headers, version["id"], "submit", {"pin": "1234"})

    rejected = _post(
        client, sop_admin_headers, version["id"], "reject", {"reason": "Fix 4.1"}
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["state"] == "rejected"

    resubmitted = _post(client, sop_user_headers, version["id"], "resubmit", {})
    assert resubmitted.status_code == 200, resubmitted.text
    assert resubmitted.json()["state"] == "awaiting_owner"

    signed = _post(
        client, sop_admin_headers, version["id"], "owner-sign", _sign_payload()
    )
    assert signed.status_code == 200, signed.text
    assert signed.json()["state"] == "inqueue"


def test_a_rejected_version_is_signed_again_by_the_owner_on_resubmit(
    client, db, sop_admin_headers, sop_user_headers, sop_super_user_headers
):
    """The owner's signature was over the content that got rejected: the
    resubmission clears it and the owner signs what is there now."""
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    _set_user_pin(client, sop_super_user_headers)
    _post(client, sop_user_headers, version["id"], "submit", {"pin": "1234"})
    _post(client, sop_admin_headers, version["id"], "owner-sign", _sign_payload())
    _post(client, sop_super_user_headers, version["id"], "reject", {"reason": "Redo"})

    resubmitted = _post(client, sop_user_headers, version["id"], "resubmit", {})
    assert resubmitted.status_code == 200, resubmitted.text
    assert resubmitted.json()["state"] == "awaiting_owner"
    assert _author_signatures(db, version["id"]) == []


def test_owner_sign_goes_to_review_where_the_reviewer_step_is_on(
    client, db, sop_admin_headers, sop_user_headers, monkeypatch
):
    from core.config import config

    monkeypatch.setattr(config, "FEATURE_SOP_REVIEWER", True)
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    _post(client, sop_user_headers, version["id"], "submit", {"pin": "1234"})
    signed = _post(
        client, sop_admin_headers, version["id"], "owner-sign", _sign_payload()
    )
    assert signed.status_code == 200, signed.text
    assert signed.json()["state"] == "in_review"


# ── Update Document Owner (the version panel's button) ──────────────────────


def _change_owner(client, headers, version_id: str, new_owner_id: str):
    return client.post(
        f"/sop_tracker/versions/{version_id}/document-owner",
        json={"document_owner_id": new_owner_id},
        headers=headers,
    )


def test_update_document_owner_changes_the_document_owner_not_the_submitter(
    client, db, sop_admin_headers, sop_user_headers, sop_reviewer_headers
):
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    submitter_id = _me(client, sop_user_headers)["id"]
    new_owner_id = _me(client, sop_reviewer_headers)["id"]

    resp = _change_owner(client, sop_admin_headers, version["id"], new_owner_id)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["document_owner_id"] == new_owner_id
    assert body["owner_id"] == submitter_id
    # The document itself keeps its owner.
    assert (
        client.get(
            f"/sop_tracker/documents/{doc['id']}", headers=sop_admin_headers
        ).json()["owner_id"]
        == _me(client, sop_admin_headers)["id"]
    )
    assert notified_users(
        db,
        res_model="sop_versions",
        res_id=uuid.UUID(version["id"]),
        body_contains="You are now the document owner of a version",
    ) == {uuid.UUID(new_owner_id)}


def test_the_new_document_owner_is_the_one_who_signs(
    client, db, sop_admin_headers, sop_user_headers, sop_reviewer_headers
):
    """After the change the version waits for the new owner; the document's
    own owner can no longer sign it."""
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    _set_user_pin(client, sop_reviewer_headers)
    new_owner_id = _me(client, sop_reviewer_headers)["id"]
    _post(client, sop_user_headers, version["id"], "submit", {"pin": "1234"})

    changed = _change_owner(client, sop_admin_headers, version["id"], new_owner_id)
    assert changed.status_code == 200, changed.text
    assert changed.json()["state"] == "awaiting_owner"

    old = _post(client, sop_admin_headers, version["id"], "owner-sign", _sign_payload())
    assert old.status_code == 403, old.text
    signed = _post(
        client, sop_reviewer_headers, version["id"], "owner-sign", _sign_payload()
    )
    assert signed.status_code == 200, signed.text
    assert signed.json()["state"] == "inqueue"
    [sig] = _author_signatures(db, version["id"])
    assert sig.signed_by_user_id == uuid.UUID(new_owner_id)
    assert signed.json()["document_owner_id"] == new_owner_id


def test_a_submitter_named_document_owner_signs_at_submit(
    client, db, sop_admin_headers, sop_user_headers
):
    """Made the document owner of their own draft, the submitter signs at
    submit and there is no owner step."""
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    me = _me(client, sop_user_headers)["id"]
    assert (
        _change_owner(client, sop_admin_headers, version["id"], me).status_code == 200
    )
    resp = _post(client, sop_user_headers, version["id"], "submit", _sign_payload())
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "inqueue"


def test_document_owner_cannot_change_once_the_version_is_signed(
    client, db, sop_admin_headers, sop_user_headers, sop_reviewer_headers
):
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    new_owner_id = _me(client, sop_reviewer_headers)["id"]
    _post(client, sop_user_headers, version["id"], "submit", {"pin": "1234"})
    _post(client, sop_admin_headers, version["id"], "owner-sign", _sign_payload())

    resp = _change_owner(client, sop_admin_headers, version["id"], new_owner_id)
    assert resp.status_code == 409, resp.text
    assert db.get(SopVersion, uuid.UUID(version["id"])).document_owner_id == uuid.UUID(
        _me(client, sop_admin_headers)["id"]
    )


def test_only_owners_and_administrators_may_change_the_document_owner(
    client, db, sop_admin_headers, sop_user_headers, sop_reviewer_headers
):
    """The submitter cannot name the person who signs their own version."""
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    new_owner_id = _me(client, sop_reviewer_headers)["id"]
    resp = _change_owner(client, sop_user_headers, version["id"], new_owner_id)
    assert resp.status_code == 403, resp.text


def test_changing_the_owner_of_a_rejected_version_drops_the_old_signature(
    client, db, sop_admin_approver_headers, sop_reviewer_headers
):
    """The owner signed their own version at submit and it was rejected. A
    new document owner must not inherit that signature."""
    headers = sop_admin_approver_headers
    _set_user_pin(client, headers)
    type_row = _create_type(client, headers)
    doc = _create_doc(client, headers, type_row["id"])
    version = _create_version(client, headers, doc["id"])
    _post(client, headers, version["id"], "submit", _sign_payload())
    _post(client, headers, version["id"], "reject", {"reason": "Redo"})
    assert len(_author_signatures(db, version["id"])) == 1

    new_owner_id = _me(client, sop_reviewer_headers)["id"]
    resp = _change_owner(client, headers, version["id"], new_owner_id)
    assert resp.status_code == 200, resp.text
    assert _author_signatures(db, version["id"]) == []
    # Resubmitted, it waits for the new owner.
    resubmitted = _post(client, headers, version["id"], "resubmit", {})
    assert resubmitted.json()["state"] == "awaiting_owner"


def test_the_person_asked_to_sign_can_send_it_back(
    client, db, sop_admin_headers, sop_user_headers, sop_reviewer_headers
):
    doc, version = _doc_owned_by_admin_with_a_draft_by_user(
        client, sop_admin_headers, sop_user_headers
    )
    new_owner_id = _me(client, sop_reviewer_headers)["id"]
    _post(client, sop_user_headers, version["id"], "submit", {"pin": "1234"})
    _change_owner(client, sop_admin_headers, version["id"], new_owner_id)

    resp = _post(
        client, sop_reviewer_headers, version["id"], "reject", {"reason": "Not mine"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "rejected"
