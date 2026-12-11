import uuid
from datetime import UTC, datetime

from api.v1.sop_tracker.models import (
    Document,
    DocumentType,
    LatestDocumentReadStatus,
    Reading,
    SopReadingStatus,
    SopReadingStatusLabel,
    SopVersion,
    SopVersionState,
)
from api.v1.users.models import User
from core.security import hash_password
from tests.conftest import doc_type_sequence_id


def _make_user(db, seeded_company, email_prefix="rd"):
    suffix = uuid.uuid4().hex[:8]
    u = User(
        id=uuid.uuid4(),
        email=f"{email_prefix}_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _make_doc_and_version(db, seeded_company, owner_id, *, rev_number=1):
    suffix = uuid.uuid4().hex[:6]
    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"MrType {suffix}",
        code_prefix=f"MR-{suffix}",
        sequence_id=doc_type_sequence_id(db, seeded_company.id, f"MR-{suffix}"),
    )
    db.add(dt)
    db.flush()
    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"MrDoc {suffix}",
        type_id=dt.id,
        owner_id=owner_id,
        type_count=1,
    )
    db.add(doc)
    db.flush()
    v = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=doc.id,
        state=SopVersionState.approved,
        owner_id=owner_id,
        rev_number=rev_number,
        revision_count=rev_number,
        datetime_approved=datetime.now(UTC),
    )
    db.add(v)
    db.commit()
    db.refresh(doc)
    db.refresh(v)
    return doc, v


def _make_version_for_doc(db, seeded_company, doc, owner_id, *, rev_number):
    v = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=doc.id,
        state=SopVersionState.approved,
        owner_id=owner_id,
        rev_number=rev_number,
        revision_count=rev_number,
        datetime_approved=datetime.now(UTC),
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


def _make_reading(
    db,
    seeded_company,
    user_id,
    doc,
    version,
    *,
    read_status=SopReadingStatus.unread,
    status=SopReadingStatusLabel.new,
    active=True,
    version_code=None,
    has_viewed=True,
):
    r = Reading(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        user_id=user_id,
        version_id=version.id,
        document_id=doc.id,
        version_code=version_code or f"MR:{version.rev_number:03d}",
        status=status,
        read_status=read_status,
        active=active,
        has_viewed=has_viewed,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def _current_user_id(client, headers) -> uuid.UUID:
    resp = client.get("/users/me", headers=headers)
    assert resp.status_code == 200, resp.text
    return uuid.UUID(resp.json()["id"])


def _set_user_pin(client, headers, pin="1234"):
    resp = client.put(
        "/users/me/pin",
        headers=headers,
        json={"current_password": "TestPassword123!", "new_pin": pin},
    )
    assert resp.status_code == 204, resp.text


def _build_other_tenant_admin(client, db):
    """Build a fresh tenant Company + sop_admin user for cross-tenant tests."""
    from api.v1.company.models import Company
    from api.v1.users.models import User as UserModel
    from core.security import generate_otp

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()
    db.refresh(other_company)

    email = f"other_mr_admin_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(UserModel).filter(UserModel.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = other_company.id

    user.is_admin = True
    db.commit()
    db.refresh(user)

    token = client.post(
        "/auth/token", data={"username": email, "password": password}
    ).json()["access_token"]
    return other_company, user, {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_mark_read_unread_requires_pin_and_signature(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v,
        read_status=SopReadingStatus.unread,
        status=SopReadingStatusLabel.new,
    )

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=sop_admin_headers,
        json={},
    )
    assert resp.status_code == 422, resp.text


def test_mark_read_unread_with_valid_pin_and_signature(
    client, db, seeded_company, sop_admin_headers
):
    _set_user_pin(client, sop_admin_headers, "1234")
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v,
        read_status=SopReadingStatus.unread,
        status=SopReadingStatusLabel.new,
    )

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=sop_admin_headers,
        json={
            "signature_image": "data:image/png;base64,AAAA",
            "pin": "1234",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["read_status"] == "read"
    assert body["status"] == "old"
    assert body["date_read"] is not None


def test_mark_read_unread_wrong_pin_401(client, db, seeded_company, sop_admin_headers):
    _set_user_pin(client, sop_admin_headers, "1234")
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v,
        read_status=SopReadingStatus.unread,
        status=SopReadingStatusLabel.new,
    )

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=sop_admin_headers,
        json={
            "signature_image": "data:image/png;base64,AAAA",
            "pin": "9999",
        },
    )
    assert resp.status_code == 401, resp.text


def test_mark_read_requires_document_to_have_been_viewed_409(
    client, db, seeded_company, sop_admin_headers
):
    _set_user_pin(client, sop_admin_headers, "1234")
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v,
        read_status=SopReadingStatus.unread,
        status=SopReadingStatusLabel.new,
        has_viewed=False,
    )

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=sop_admin_headers,
        json={
            "signature_image": "data:image/png;base64,AAAA",
            "pin": "1234",
        },
    )
    assert resp.status_code == 409, resp.text


def test_mark_read_updated_requires_pin_and_signature(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v,
        read_status=SopReadingStatus.updated,
        status=SopReadingStatusLabel.update,
    )

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=sop_admin_headers,
        json={},
    )
    assert resp.status_code == 422, resp.text


def test_mark_read_updated_with_valid_pin_and_signature(
    client, db, seeded_company, sop_admin_headers
):
    _set_user_pin(client, sop_admin_headers, "1234")
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v,
        read_status=SopReadingStatus.updated,
        status=SopReadingStatusLabel.update,
    )

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=sop_admin_headers,
        json={
            "signature_image": "data:image/png;base64,AAAA",
            "pin": "1234",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["read_status"] == "read"


def test_mark_read_updated_wrong_pin_401(client, db, seeded_company, sop_admin_headers):
    _set_user_pin(client, sop_admin_headers, "1234")
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v,
        read_status=SopReadingStatus.updated,
        status=SopReadingStatusLabel.update,
    )

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=sop_admin_headers,
        json={
            "signature_image": "data:image/png;base64,AAAA",
            "pin": "9999",
        },
    )
    assert resp.status_code == 401, resp.text


def test_mark_read_updated_no_pin_set_412(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v,
        read_status=SopReadingStatus.updated,
        status=SopReadingStatusLabel.update,
    )

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=sop_admin_headers,
        json={
            "signature_image": "data:image/png;base64,AAAA",
            "pin": "1234",
        },
    )
    assert resp.status_code == 412, resp.text


def test_mark_read_idempotent_for_already_read(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    original_date = datetime.now(UTC)
    r = Reading(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        user_id=caller_id,
        version_id=v.id,
        document_id=doc.id,
        version_code="MR:001",
        status=SopReadingStatusLabel.old,
        read_status=SopReadingStatus.read,
        active=True,
        date_read=original_date,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    saved_date = r.date_read

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=sop_admin_headers,
        json={
            "signature_image": "data:image/png;base64,AAAA",
            "pin": "1234",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["read_status"] == "read"

    db.expire_all()
    fresh = db.query(Reading).filter(Reading.id == r.id).one()
    assert fresh.read_status == SopReadingStatus.read
    assert fresh.date_read == saved_date


def test_mark_read_non_owner_403(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    # Reading owned by sop_user; sop_admin (has read perm but not owner) calls.
    owner_id = _current_user_id(client, sop_user_headers)
    doc, v = _make_doc_and_version(db, seeded_company, owner_id)
    r = _make_reading(db, seeded_company, owner_id, doc, v)

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=sop_admin_headers,
        json={
            "signature_image": "data:image/png;base64,AAAA",
            "pin": "1234",
        },
    )
    assert resp.status_code == 403, resp.text
    assert "assigned reader" in resp.text


def test_mark_read_upserts_latest_status(client, db, seeded_company, sop_admin_headers):
    _set_user_pin(client, sop_admin_headers, "1234")
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(db, seeded_company, caller_id, doc, v)

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=sop_admin_headers,
        json={
            "signature_image": "data:image/png;base64,AAAA",
            "pin": "1234",
        },
    )
    assert resp.status_code == 200, resp.text

    db.expire_all()
    rows = (
        db.query(LatestDocumentReadStatus)
        .filter(
            LatestDocumentReadStatus.document_id == doc.id,
            LatestDocumentReadStatus.user_id == caller_id,
        )
        .all()
    )
    assert len(rows) == 1
    assert rows[0].read_status == SopReadingStatus.read
    assert rows[0].reading_id == r.id


def test_mark_read_updates_latest_status_on_second_call(
    client, db, seeded_company, sop_admin_headers
):
    _set_user_pin(client, sop_admin_headers, "1234")
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, vA = _make_doc_and_version(db, seeded_company, caller_id, rev_number=1)

    # Reading A already marked read (so LatestStatus exists already).
    rA = Reading(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        user_id=caller_id,
        version_id=vA.id,
        document_id=doc.id,
        version_code="MR:001",
        status=SopReadingStatusLabel.old,
        read_status=SopReadingStatus.read,
        active=True,
        date_read=datetime.now(UTC),
    )
    db.add(rA)
    db.commit()
    db.refresh(rA)
    db.add(
        LatestDocumentReadStatus(
            company_id=seeded_company.id,
            document_id=doc.id,
            user_id=caller_id,
            version_id=vA.id,
            reading_id=rA.id,
            date_read=rA.date_read,
            read_status=SopReadingStatus.read,
        )
    )
    db.commit()

    # Newer version + reading-B in 'updated' state for same (user, document).
    vB = _make_version_for_doc(db, seeded_company, doc, caller_id, rev_number=2)
    rB = _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        vB,
        read_status=SopReadingStatus.updated,
        status=SopReadingStatusLabel.update,
        version_code="MR:002",
    )

    resp = client.post(
        f"/sop_tracker/readings/{rB.id}/mark-read",
        headers=sop_admin_headers,
        json={
            "signature_image": "data:image/png;base64,AAAA",
            "pin": "1234",
        },
    )
    assert resp.status_code == 200, resp.text

    db.expire_all()
    rows = (
        db.query(LatestDocumentReadStatus)
        .filter(
            LatestDocumentReadStatus.document_id == doc.id,
            LatestDocumentReadStatus.user_id == caller_id,
        )
        .all()
    )
    assert len(rows) == 1
    assert rows[0].version_id == vB.id
    assert rows[0].reading_id == rB.id
    assert rows[0].read_status == SopReadingStatus.read


def test_mark_read_cross_tenant_404(client, db, seeded_company, sop_admin_headers):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(db, seeded_company, caller_id, doc, v)

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)
    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-read",
        headers=other_headers,
        json={
            "signature_image": "data:image/png;base64,AAAA",
            "pin": "1234",
        },
    )
    assert resp.status_code == 404, resp.text


def test_mark_viewed_sets_has_viewed_and_timestamp(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(db, seeded_company, caller_id, doc, v, has_viewed=False)

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-viewed",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["has_viewed"] is True
    assert body["viewed_at"] is not None


def test_mark_viewed_idempotent_keeps_first_timestamp(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(db, seeded_company, caller_id, doc, v, has_viewed=False)

    first = client.post(
        f"/sop_tracker/readings/{r.id}/mark-viewed",
        headers=sop_admin_headers,
    )
    assert first.status_code == 200, first.text
    first_viewed_at = first.json()["viewed_at"]

    second = client.post(
        f"/sop_tracker/readings/{r.id}/mark-viewed",
        headers=sop_admin_headers,
    )
    assert second.status_code == 200, second.text
    assert second.json()["viewed_at"] == first_viewed_at


def test_mark_viewed_non_owner_403(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    owner_id = _current_user_id(client, sop_user_headers)
    doc, v = _make_doc_and_version(db, seeded_company, owner_id)
    r = _make_reading(db, seeded_company, owner_id, doc, v, has_viewed=False)

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-viewed",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 403, resp.text
