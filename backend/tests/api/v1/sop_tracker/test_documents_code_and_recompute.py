"""Tests for the code derivation helper and the admin recompute endpoint."""

import uuid

from api.v1.sop_tracker.models import Document, DocumentType
from api.v1.sop_tracker.services.documents import compute_document_code


def _new_type_payload(prefix: str = "RC") -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {
        "name": f"Doc Type {suffix}",
        "code_prefix": f"{prefix}-{suffix}",
    }


def _create_type(client, headers, prefix: str = "RC") -> dict:
    response = client.post(
        "/sop_tracker/document_types/",
        json=_new_type_payload(prefix),
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_doc(client, headers, type_id: str, name: str) -> dict:
    response = client.post(
        "/sop_tracker/documents/",
        json={"name": name, "type_id": type_id},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_compute_code_basic():
    class _Stub:
        pass

    type_ = _Stub()
    type_.code_prefix = "PREFIX"
    doc = _Stub()
    doc.type_count = 1

    assert compute_document_code(doc, type_, latest_approved_rev=0) == "PREFIX:001:00"
    assert compute_document_code(doc, type_, latest_approved_rev=7) == "PREFIX:001:07"


def test_admin_recompute_is_idempotent(
    client, sop_admin_headers, sop_super_user_headers
):
    type_row = _create_type(client, sop_admin_headers)
    _create_doc(client, sop_admin_headers, type_row["id"], "Doc A")
    _create_doc(client, sop_admin_headers, type_row["id"], "Doc B")

    first = client.post(
        "/sop_tracker/admin/recompute-codes", headers=sop_super_user_headers
    )
    assert first.status_code == 200, first.text

    second = client.post(
        "/sop_tracker/admin/recompute-codes", headers=sop_super_user_headers
    )
    assert second.status_code == 200, second.text

    assert first.json() == second.json()


def test_admin_recompute_resets_type_count_after_active_change(
    client, db, sop_admin_headers, sop_super_user_headers
):
    type_row = _create_type(client, sop_admin_headers)
    type_id = type_row["id"]

    d1 = _create_doc(client, sop_admin_headers, type_id, "Doc 1")
    d2 = _create_doc(client, sop_admin_headers, type_id, "Doc 2")
    d3 = _create_doc(client, sop_admin_headers, type_id, "Doc 3")

    # Flip middle doc to inactive directly in the DB
    middle = db.query(Document).filter(Document.id == uuid.UUID(d2["id"])).first()
    assert middle is not None
    middle.active = False
    middle_old_type_count = middle.type_count
    db.commit()

    response = client.post(
        "/sop_tracker/admin/recompute-codes", headers=sop_super_user_headers
    )
    assert response.status_code == 200, response.text

    db.expire_all()
    doc1 = db.query(Document).filter(Document.id == uuid.UUID(d1["id"])).first()
    doc2 = db.query(Document).filter(Document.id == uuid.UUID(d2["id"])).first()
    doc3 = db.query(Document).filter(Document.id == uuid.UUID(d3["id"])).first()
    type_obj = (
        db.query(DocumentType).filter(DocumentType.id == uuid.UUID(type_id)).first()
    )

    assert doc1.type_count == 1
    assert doc3.type_count == 2
    # Inactive doc keeps its old type_count
    assert doc2.type_count == middle_old_type_count
    assert type_obj.last_type_count == 2


def test_admin_recompute_open_to_document_admin(
    client, sop_admin_headers, sop_super_user_headers
):
    # ``/admin/recompute-codes`` is gated by ``require_documents_delete`` —
    # both the Document Admin tier (held by sop_admin) and platform admins
    # qualify. The old super-user-only ``configure`` verb retired with the
    # single-app sop_tracker permission model.
    admin_resp = client.post(
        "/sop_tracker/admin/recompute-codes", headers=sop_admin_headers
    )
    assert admin_resp.status_code == 200, admin_resp.text

    super_resp = client.post(
        "/sop_tracker/admin/recompute-codes", headers=sop_super_user_headers
    )
    assert super_resp.status_code == 200, super_resp.text
