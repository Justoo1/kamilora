import uuid
from datetime import UTC, datetime

from api.v1.sop_tracker.models import (
    Document,
    DocumentType,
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
        name=f"RdType {suffix}",
        code_prefix=f"RT-{suffix}",
        sequence_id=doc_type_sequence_id(db, seeded_company.id, f"RT-{suffix}"),
    )
    db.add(dt)
    db.flush()
    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"RdDoc {suffix}",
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
):
    r = Reading(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        user_id=user_id,
        version_id=version.id,
        document_id=doc.id,
        version_code=version_code or f"RD:{version.rev_number:03d}",
        status=status,
        read_status=read_status,
        active=active,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def _current_user_id(client, headers) -> uuid.UUID:
    resp = client.get("/users/me", headers=headers)
    assert resp.status_code == 200, resp.text
    return uuid.UUID(resp.json()["id"])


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

    email = f"other_rd_admin_{uuid.uuid4().hex[:8]}@test.com"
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
# LIST
# ---------------------------------------------------------------------------


def test_list_my_readings_returns_only_caller_rows(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    other = _make_user(db, seeded_company, email_prefix="rd_other")
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    _make_reading(db, seeded_company, caller_id, doc, v)
    # Use a different version to avoid unique constraint on (user, version)
    doc2, v2 = _make_doc_and_version(db, seeded_company, caller_id, rev_number=2)
    _make_reading(db, seeded_company, other.id, doc2, v2)

    resp = client.get("/sop_tracker/readings/me/", headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["user_id"] == str(caller_id)


def test_list_my_readings_filter_read_status(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=1)
    # 3 separate versions so all 3 readings can coexist for the same user
    _, v_unread = _make_doc_and_version(db, seeded_company, caller_id, rev_number=2)
    _, v_updated = _make_doc_and_version(db, seeded_company, caller_id, rev_number=3)
    _, v_read = _make_doc_and_version(db, seeded_company, caller_id, rev_number=4)
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v_unread,
        read_status=SopReadingStatus.unread,
        version_code="A",
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v_updated,
        read_status=SopReadingStatus.updated,
        version_code="B",
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v_read,
        read_status=SopReadingStatus.read,
        version_code="C",
    )

    resp = client.get(
        "/sop_tracker/readings/me/?read_status=unread", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["read_status"] == "unread"


def test_list_my_readings_filter_document_id(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    docA, vA = _make_doc_and_version(db, seeded_company, caller_id, rev_number=1)
    docB, vB = _make_doc_and_version(db, seeded_company, caller_id, rev_number=1)
    _make_reading(db, seeded_company, caller_id, docA, vA)
    _make_reading(db, seeded_company, caller_id, docB, vB)

    resp = client.get(
        f"/sop_tracker/readings/me/?document_id={docA.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["document_id"] == str(docA.id)


def test_list_my_readings_search_by_version_code_or_document_name(
    client, db, seeded_company, sop_admin_headers
):
    """My Readings' search box: a version code, part of one, or the document's
    name, case-insensitive; `%` is a literal character, not a wildcard."""
    caller_id = _current_user_id(client, sop_admin_headers)
    tag = uuid.uuid4().hex[:6].upper()
    docA, vA = _make_doc_and_version(db, seeded_company, caller_id)
    docB, vB = _make_doc_and_version(db, seeded_company, caller_id)
    docA.name = f"Necropsy {tag}"
    db.commit()
    _make_reading(
        db, seeded_company, caller_id, docA, vA, version_code=f"NX{tag}:001:01"
    )
    _make_reading(
        db, seeded_company, caller_id, docB, vB, version_code=f"VT{tag}:002:03"
    )

    def codes(q):
        resp = client.get(
            "/sop_tracker/readings/me/", params={"q": q}, headers=sop_admin_headers
        )
        assert resp.status_code == 200, resp.text
        return sorted(i["version_code"] for i in resp.json()["items"])

    assert codes(f"vt{tag}:002") == [f"VT{tag}:002:03"]
    assert codes(f"necropsy {tag.lower()}") == [f"NX{tag}:001:01"]
    assert codes(f"{tag}%") == []


def test_list_my_readings_filter_document_type(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    docA, vA = _make_doc_and_version(db, seeded_company, caller_id)
    docB, vB = _make_doc_and_version(db, seeded_company, caller_id)
    _make_reading(db, seeded_company, caller_id, docA, vA)
    _make_reading(db, seeded_company, caller_id, docB, vB)

    resp = client.get(
        "/sop_tracker/readings/me/",
        params={"type_id": str(docA.type_id)},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert [i["document_id"] for i in resp.json()["items"]] == [str(docA.id)]


def test_list_my_readings_active_default_excludes_inactive(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    docA, vA = _make_doc_and_version(db, seeded_company, caller_id, rev_number=1)
    docB, vB = _make_doc_and_version(db, seeded_company, caller_id, rev_number=1)
    r_active = _make_reading(db, seeded_company, caller_id, docA, vA, active=True)
    r_inactive = _make_reading(db, seeded_company, caller_id, docB, vB, active=False)

    # Default: only active
    resp = client.get("/sop_tracker/readings/me/", headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    ids = {it["id"] for it in items}
    assert str(r_active.id) in ids
    assert str(r_inactive.id) not in ids

    # active=false -> only inactive
    resp = client.get(
        "/sop_tracker/readings/me/?active=false", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    ids = {it["id"] for it in items}
    assert str(r_inactive.id) in ids
    assert str(r_active.id) not in ids


def test_list_my_readings_sort_order(client, db, seeded_company, sop_admin_headers):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=1)
    _, v_unread = _make_doc_and_version(db, seeded_company, caller_id, rev_number=2)
    _, v_updated = _make_doc_and_version(db, seeded_company, caller_id, rev_number=3)
    _, v_read = _make_doc_and_version(db, seeded_company, caller_id, rev_number=4)
    # Insert in non-priority order to prove the sort works.
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v_read,
        read_status=SopReadingStatus.read,
        version_code="A-read",
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v_updated,
        read_status=SopReadingStatus.updated,
        version_code="B-updated",
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v_unread,
        read_status=SopReadingStatus.unread,
        version_code="C-unread",
    )

    resp = client.get("/sop_tracker/readings/me/", headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert [it["read_status"] for it in items] == ["unread", "updated", "read"]


# ---------------------------------------------------------------------------
# DETAIL
# ---------------------------------------------------------------------------


def test_get_reading_detail_owner(client, db, seeded_company, sop_admin_headers):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(db, seeded_company, caller_id, doc, v)

    resp = client.get(f"/sop_tracker/readings/{r.id}", headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["id"] == str(r.id)


def test_get_reading_detail_non_owner_403(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    owner_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, owner_id)
    r = _make_reading(db, seeded_company, owner_id, doc, v)

    resp = client.get(f"/sop_tracker/readings/{r.id}", headers=sop_user_headers)
    assert resp.status_code == 403, resp.text
    assert "your own readings" in resp.text


def test_get_reading_detail_admin_bypass(
    client, db, seeded_company, sop_user_headers, sop_admin_headers
):
    # Reading belongs to the sop_user; sop_admin queries it.
    owner_id = _current_user_id(client, sop_user_headers)
    doc, v = _make_doc_and_version(db, seeded_company, owner_id)
    r = _make_reading(db, seeded_company, owner_id, doc, v)

    resp = client.get(f"/sop_tracker/readings/{r.id}", headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["id"] == str(r.id)


def test_get_reading_detail_cross_tenant_404(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(db, seeded_company, caller_id, doc, v)

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)
    resp = client.get(f"/sop_tracker/readings/{r.id}", headers=other_headers)
    assert resp.status_code == 404, resp.text


# ---------------------------------------------------------------------------
# MARK PRINTED
# ---------------------------------------------------------------------------


def test_mark_printed_happy_path(client, db, seeded_company, sop_admin_headers):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(db, seeded_company, caller_id, doc, v)

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-printed", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_printed"] is True

    db.expire_all()
    fresh = db.query(Reading).filter(Reading.id == r.id).one()
    assert fresh.is_printed is True


def test_mark_printed_non_owner_403(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    # Reading owned by sop_admin's user; sop_user tries to mark printed.
    owner_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, owner_id)
    r = _make_reading(db, seeded_company, owner_id, doc, v)

    resp = client.post(
        f"/sop_tracker/readings/{r.id}/mark-printed", headers=sop_user_headers
    )
    assert resp.status_code == 403, resp.text
    assert "assigned reader" in resp.text


def test_mark_printed_idempotent(client, db, seeded_company, sop_admin_headers):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id)
    r = _make_reading(db, seeded_company, caller_id, doc, v)

    resp1 = client.post(
        f"/sop_tracker/readings/{r.id}/mark-printed", headers=sop_admin_headers
    )
    assert resp1.status_code == 200, resp1.text
    assert resp1.json()["is_printed"] is True

    resp2 = client.post(
        f"/sop_tracker/readings/{r.id}/mark-printed", headers=sop_admin_headers
    )
    assert resp2.status_code == 200, resp2.text
    assert resp2.json()["is_printed"] is True
