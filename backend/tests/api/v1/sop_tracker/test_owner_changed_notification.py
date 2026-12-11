"""Test that update_document emits sop.document.owner_changed."""

import uuid

from api.v1.users.models import User
from core.security import generate_otp
from tests.api.v1.sop_tracker.conftest import chatter_messages, notified_users


def _create_type(client, headers):
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"OwnerType {suffix}", "code_prefix": f"OT-{suffix}"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc(client, headers, type_id, name=None):
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": name or f"OwnerDoc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _make_tenant_user(client, db, seeded_company):
    """Register + verify a fresh user in the seeded tenant."""
    suffix = uuid.uuid4().hex[:8]
    email = f"newowner_{suffix}@test.com"
    client.post(
        "/auth/register",
        json={"email": email, "password": "TestPassword123!"},
    )
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = seeded_company.id
    db.commit()
    db.refresh(user)
    return user


def test_update_document_owner_change_notifies_new_owner(
    client, db, seeded_company, sop_admin_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    new_owner = _make_tenant_user(client, db, seeded_company)

    r = client.put(
        f"/sop_tracker/documents/{doc['id']}",
        json={"owner_id": str(new_owner.id)},
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["owner_id"] == str(new_owner.id)

    doc_id = uuid.UUID(doc["id"])
    assert new_owner.id in notified_users(db, res_model="sop_documents", res_id=doc_id)
    msgs = chatter_messages(
        db,
        res_model="sop_documents",
        res_id=doc_id,
        body_contains="owner changed from",
    )
    assert len(msgs) == 1
    previous_owner = (
        db.query(User).filter(User.id == uuid.UUID(doc["owner_id"])).first()
    )
    assert previous_owner.email in msgs[0].body
    assert new_owner.email in msgs[0].body
    # Authored by the transferring user (their name shows in the inbox)...
    transferrer_id = msgs[0].author_id
    assert transferrer_id is not None
    # ...but WITHOUT subscribing them to the document thread: otherwise they
    # would leak into every future follower fan-out on this document (reading
    # assignments, review-due reminders).
    from api.v1.chatter.models import Follower

    leaked = (
        db.query(Follower)
        .filter(
            Follower.res_model == "sop_documents",
            Follower.res_id == doc_id,
            Follower.user_id == transferrer_id,
        )
        .first()
    )
    assert leaked is None


def test_update_document_without_owner_change_emits_no_notification(
    client, db, seeded_company, sop_admin_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    r = client.put(
        f"/sop_tracker/documents/{doc['id']}",
        json={"name": f"Renamed {uuid.uuid4().hex[:6].capitalize()}"},
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text

    assert (
        chatter_messages(
            db,
            res_model="sop_documents",
            res_id=uuid.UUID(doc["id"]),
            body_contains="ownership transferred",
        )
        == []
    )


def test_update_document_same_owner_emits_no_notification(
    client, db, seeded_company, sop_admin_headers
):
    """PUT with owner_id equal to current owner_id should not emit."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    r = client.put(
        f"/sop_tracker/documents/{doc['id']}",
        json={"owner_id": doc["owner_id"]},  # same as current
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text

    assert (
        chatter_messages(
            db,
            res_model="sop_documents",
            res_id=uuid.UUID(doc["id"]),
            body_contains="ownership transferred",
        )
        == []
    )


def _me_id(client, headers) -> str:
    r = client.get("/users/me", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_document_user_cannot_reassign_the_owner(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    """Validation TS3-14: only an SOP administrator (Document Admin, or a
    platform admin) reassigns a document's owner. A Document User may save a
    document, even their own, but not hand it to someone else."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_user_headers, type_row["id"])
    assert doc["owner_id"] == _me_id(client, sop_user_headers)
    new_owner = _make_tenant_user(client, db, seeded_company)

    r = client.put(
        f"/sop_tracker/documents/{doc['id']}",
        json={"owner_id": str(new_owner.id)},
        headers=sop_user_headers,
    )
    assert r.status_code == 403, r.text
    assert (
        r.json()["message"] == "Only SOP administrators can change a document's owner"
    )

    # Re-sending the current owner is not a change, so it is allowed.
    r = client.put(
        f"/sop_tracker/documents/{doc['id']}",
        json={"owner_id": doc["owner_id"]},
        headers=sop_user_headers,
    )
    assert r.status_code == 200, r.text


def test_document_user_cannot_create_a_document_owned_by_someone_else(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    """The same rule at creation: the creator owns the document unless an SOP
    administrator names someone else."""
    type_row = _create_type(client, sop_admin_headers)
    other = _make_tenant_user(client, db, seeded_company)

    r = client.post(
        "/sop_tracker/documents/",
        json={
            "name": f"OwnerDoc {uuid.uuid4().hex[:6]}",
            "type_id": type_row["id"],
            "owner_id": str(other.id),
        },
        headers=sop_user_headers,
    )
    assert r.status_code == 403, r.text

    r = client.post(
        "/sop_tracker/documents/",
        json={
            "name": f"OwnerDoc {uuid.uuid4().hex[:6]}",
            "type_id": type_row["id"],
            "owner_id": str(other.id),
        },
        headers=sop_admin_headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["owner_id"] == str(other.id)
