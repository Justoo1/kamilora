import uuid
from datetime import UTC, datetime, timedelta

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
from tests.api.v1.sop_tracker.conftest import grant_sop_group
from tests.conftest import doc_type_sequence_id


def _make_user(db, seeded_company, email_prefix="rc"):
    suffix = uuid.uuid4().hex[:8]
    u = User(
        id=uuid.uuid4(),
        email=f"{email_prefix}_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(u)
    db.commit()
    grant_sop_group(db, u.id)
    db.refresh(u)
    return u


def _make_doc_and_version(
    db,
    seeded_company,
    owner_id,
    *,
    rev_number=1,
    date_effective=None,
    is_internal=False,
):
    suffix = uuid.uuid4().hex[:6]
    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"RCType {suffix}",
        code_prefix=f"RC-{suffix}",
        is_internal=is_internal,
        sequence_id=doc_type_sequence_id(db, seeded_company.id, f"RC-{suffix}"),
    )
    db.add(dt)
    db.flush()
    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"RCDoc {suffix}",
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
        date_effective=date_effective,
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
):
    r = Reading(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        user_id=user_id,
        version_id=version.id,
        document_id=doc.id,
        version_code=f"RC:{version.rev_number:03d}",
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


def _build_other_tenant_super_user(client, db):
    from api.v1.company.models import Company
    from api.v1.users.models import User as UserModel
    from core.security import generate_otp

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()
    db.refresh(other_company)

    email = f"other_rc_su_{uuid.uuid4().hex[:8]}@test.com"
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


ENDPOINT = "/sop_tracker/reports/reading-compliance"


def test_compliance_report_returns_overdue_unread_readings(
    client, db, seeded_company, sop_super_user_headers
):
    caller_id = _current_user_id(client, sop_super_user_headers)
    effective = datetime.now(UTC) - timedelta(days=5)
    doc, v = _make_doc_and_version(
        db, seeded_company, caller_id, date_effective=effective
    )
    r = _make_reading(db, seeded_company, caller_id, doc, v)

    resp = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    matching = [it for it in items if it["version_id"] == str(v.id)]
    assert len(matching) == 1
    assert matching[0]["days_overdue"] == 5
    assert matching[0]["user_id"] == str(caller_id)
    assert matching[0]["read_status"] == "unread"
    assert matching[0]["document_id"] == str(doc.id)
    # Suppress unused-var lint
    assert r.id is not None


def test_compliance_report_excludes_read_readings(
    client, db, seeded_company, sop_super_user_headers
):
    caller_id = _current_user_id(client, sop_super_user_headers)
    effective = datetime.now(UTC) - timedelta(days=10)
    doc, v = _make_doc_and_version(
        db, seeded_company, caller_id, date_effective=effective
    )
    _make_reading(
        db, seeded_company, caller_id, doc, v, read_status=SopReadingStatus.read
    )

    resp = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert not any(it["version_id"] == str(v.id) for it in items)


def test_compliance_report_excludes_not_yet_effective(
    client, db, seeded_company, sop_super_user_headers
):
    caller_id = _current_user_id(client, sop_super_user_headers)
    future = datetime.now(UTC) + timedelta(days=7)
    doc, v = _make_doc_and_version(db, seeded_company, caller_id, date_effective=future)
    _make_reading(db, seeded_company, caller_id, doc, v)

    resp = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert not any(it["version_id"] == str(v.id) for it in items)


def test_compliance_report_include_updated_flag(
    client, db, seeded_company, sop_super_user_headers
):
    caller_id = _current_user_id(client, sop_super_user_headers)
    effective = datetime.now(UTC) - timedelta(days=3)
    doc1, v_unread = _make_doc_and_version(
        db, seeded_company, caller_id, rev_number=1, date_effective=effective
    )
    doc2, v_updated = _make_doc_and_version(
        db, seeded_company, caller_id, rev_number=2, date_effective=effective
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc1,
        v_unread,
        read_status=SopReadingStatus.unread,
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc2,
        v_updated,
        read_status=SopReadingStatus.updated,
    )

    # Default: only unread
    resp = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    version_ids = {it["version_id"] for it in items}
    assert str(v_unread.id) in version_ids
    assert str(v_updated.id) not in version_ids

    # With include_updated: both
    resp = client.get(
        f"{ENDPOINT}?include_updated=true", headers=sop_super_user_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    version_ids = {it["version_id"] for it in items}
    assert str(v_unread.id) in version_ids
    assert str(v_updated.id) in version_ids


def test_compliance_report_filter_by_user_id(
    client, db, seeded_company, sop_super_user_headers
):
    user_a = _make_user(db, seeded_company, email_prefix="rc_a")
    user_b = _make_user(db, seeded_company, email_prefix="rc_b")
    effective = datetime.now(UTC) - timedelta(days=2)
    doc_a, v_a = _make_doc_and_version(
        db, seeded_company, user_a.id, rev_number=1, date_effective=effective
    )
    doc_b, v_b = _make_doc_and_version(
        db, seeded_company, user_b.id, rev_number=2, date_effective=effective
    )
    _make_reading(db, seeded_company, user_a.id, doc_a, v_a)
    _make_reading(db, seeded_company, user_b.id, doc_b, v_b)

    resp = client.get(f"{ENDPOINT}?user_id={user_a.id}", headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    user_ids = {it["user_id"] for it in items}
    assert user_ids == {str(user_a.id)}


def test_compliance_report_excludes_business_procedures_by_default(
    client, db, seeded_company, sop_super_user_headers
):
    caller_id = _current_user_id(client, sop_super_user_headers)
    effective = datetime.now(UTC) - timedelta(days=4)
    doc_internal, v_internal = _make_doc_and_version(
        db,
        seeded_company,
        caller_id,
        rev_number=1,
        date_effective=effective,
        is_internal=True,
    )
    doc_public, v_public = _make_doc_and_version(
        db,
        seeded_company,
        caller_id,
        rev_number=2,
        date_effective=effective,
        is_internal=False,
    )
    _make_reading(db, seeded_company, caller_id, doc_internal, v_internal)
    _make_reading(db, seeded_company, caller_id, doc_public, v_public)

    # Default: exclude internal
    resp = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    version_ids = {it["version_id"] for it in resp.json()["items"]}
    assert str(v_public.id) in version_ids
    assert str(v_internal.id) not in version_ids

    # include_business_procedures=true: both
    resp = client.get(
        f"{ENDPOINT}?include_business_procedures=true",
        headers=sop_super_user_headers,
    )
    assert resp.status_code == 200, resp.text
    version_ids = {it["version_id"] for it in resp.json()["items"]}
    assert str(v_public.id) in version_ids
    assert str(v_internal.id) in version_ids


def test_compliance_report_open_to_reading_tier(
    client, db, seeded_company, sop_admin_headers, sop_super_user_headers
):
    # Reports are gated by ``require_readings_read``; both Reading-tier users
    # and platform admins can read them. The old super-user-only gate retired
    # with the single-app sop_tracker permission model.
    resp_admin = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp_admin.status_code == 200, resp_admin.text

    resp_su = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp_su.status_code == 200, resp_su.text


def test_compliance_report_cross_tenant_isolation(
    client, db, seeded_company, sop_super_user_headers
):
    caller_id = _current_user_id(client, sop_super_user_headers)
    effective = datetime.now(UTC) - timedelta(days=6)
    doc, v = _make_doc_and_version(
        db, seeded_company, caller_id, date_effective=effective
    )
    _make_reading(db, seeded_company, caller_id, doc, v)

    _other_company, _other_user, other_headers = _build_other_tenant_super_user(
        client, db
    )
    resp = client.get(ENDPOINT, headers=other_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert not any(it["version_id"] == str(v.id) for it in items)
