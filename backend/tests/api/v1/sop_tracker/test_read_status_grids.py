import uuid
from datetime import UTC, datetime

from api.v1.hr.models import Employee, EmploymentType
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
from tests.api.v1.sop_tracker.conftest import grant_sop_group
from tests.conftest import doc_type_sequence_id


def _current_user_id(client, headers) -> uuid.UUID:
    resp = client.get("/users/me", headers=headers)
    assert resp.status_code == 200, resp.text
    return uuid.UUID(resp.json()["id"])


def _make_user(db, seeded_company, email_prefix="rs"):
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


def _make_doc_and_version(db, seeded_company, owner_id, *, rev_number=1, type_count=1):
    suffix = uuid.uuid4().hex[:6]
    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"RsType {suffix}",
        code_prefix=f"RS-{suffix}",
        sequence_id=doc_type_sequence_id(db, seeded_company.id, f"RS-{suffix}"),
    )
    db.add(dt)
    db.flush()
    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"RsDoc {suffix}",
        type_id=dt.id,
        owner_id=owner_id,
        type_count=type_count,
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
    db.refresh(dt)
    return doc, v, dt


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
        version_code=version_code or f"RS:{version.rev_number:03d}",
        status=status,
        read_status=read_status,
        active=active,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def _make_employee(
    db,
    seeded_company,
    *,
    user_id=None,
    first_name="Test",
    last_name="Employee",
    preferred_name=None,
):
    emp = Employee(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        first_name=first_name,
        last_name=last_name,
        preferred_name=preferred_name,
        employment_type=EmploymentType.full_time,
        user_id=user_id,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _make_latest_status(
    db,
    seeded_company,
    *,
    document_id,
    user_id,
    version_id,
    reading_id,
    read_status=SopReadingStatus.unread,
    date_read=None,
):
    row = LatestDocumentReadStatus(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=document_id,
        user_id=user_id,
        version_id=version_id,
        reading_id=reading_id,
        read_status=read_status,
        date_read=date_read,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _build_other_tenant_admin(client, db):
    from api.v1.company.models import Company
    from api.v1.users.models import User as UserModel
    from core.security import generate_otp

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()
    db.refresh(other_company)

    email = f"other_rs_admin_{uuid.uuid4().hex[:8]}@test.com"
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
# Employee grid
# ---------------------------------------------------------------------------


def test_employee_grid_self_succeeds(client, db, seeded_company, sop_admin_headers):
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)
    doc1, v1, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=1)
    doc2, v2, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=2)
    r1 = _make_reading(db, seeded_company, caller_id, doc1, v1)
    r2 = _make_reading(db, seeded_company, caller_id, doc2, v2)
    _make_latest_status(
        db,
        seeded_company,
        document_id=doc1.id,
        user_id=caller_id,
        version_id=v1.id,
        reading_id=r1.id,
    )
    _make_latest_status(
        db,
        seeded_company,
        document_id=doc2.id,
        user_id=caller_id,
        version_id=v2.id,
        reading_id=r2.id,
    )

    resp = client.get(
        f"/sop_tracker/employees/{emp.id}/read-status", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 2


def test_employee_grid_admin_succeeds_for_other_employee(
    client, db, seeded_company, sop_admin_headers
):
    other = _make_user(db, seeded_company, email_prefix="other_emp")
    emp = _make_employee(db, seeded_company, user_id=other.id)
    doc, v, _ = _make_doc_and_version(db, seeded_company, other.id)
    r = _make_reading(db, seeded_company, other.id, doc, v)
    _make_latest_status(
        db,
        seeded_company,
        document_id=doc.id,
        user_id=other.id,
        version_id=v.id,
        reading_id=r.id,
    )

    resp = client.get(
        f"/sop_tracker/employees/{emp.id}/read-status", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1


def test_employee_grid_non_self_non_admin_403(
    client, db, seeded_company, sop_user_headers
):
    other = _make_user(db, seeded_company, email_prefix="other_target")
    emp = _make_employee(db, seeded_company, user_id=other.id)

    resp = client.get(
        f"/sop_tracker/employees/{emp.id}/read-status", headers=sop_user_headers
    )
    assert resp.status_code == 403, resp.text
    assert "your own" in resp.text


def test_employee_grid_unlinked_employee_returns_empty(
    client, db, seeded_company, sop_admin_headers
):
    emp = _make_employee(db, seeded_company, user_id=None)

    resp = client.get(
        f"/sop_tracker/employees/{emp.id}/read-status", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert items == []


def test_employee_grid_cross_tenant_404(client, db, seeded_company, sop_admin_headers):
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)
    resp = client.get(
        f"/sop_tracker/employees/{emp.id}/read-status", headers=other_headers
    )
    assert resp.status_code == 404, resp.text


def test_employee_grid_response_includes_document_code(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)
    doc, v, dt = _make_doc_and_version(
        db, seeded_company, caller_id, rev_number=3, type_count=7
    )
    r = _make_reading(db, seeded_company, caller_id, doc, v)
    _make_latest_status(
        db,
        seeded_company,
        document_id=doc.id,
        user_id=caller_id,
        version_id=v.id,
        reading_id=r.id,
    )

    resp = client.get(
        f"/sop_tracker/employees/{emp.id}/read-status", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["document_code"] == f"{dt.code_prefix}:007:03"


# ---------------------------------------------------------------------------
# Document grid
# ---------------------------------------------------------------------------


def test_document_grid_owner_succeeds(client, db, seeded_company, sop_admin_headers):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v, _ = _make_doc_and_version(db, seeded_company, caller_id)
    u1 = _make_user(db, seeded_company, email_prefix="dg_u1")
    u2 = _make_user(db, seeded_company, email_prefix="dg_u2")
    r1 = _make_reading(db, seeded_company, u1.id, doc, v)
    r2 = _make_reading(db, seeded_company, u2.id, doc, v)
    _make_latest_status(
        db,
        seeded_company,
        document_id=doc.id,
        user_id=u1.id,
        version_id=v.id,
        reading_id=r1.id,
    )
    _make_latest_status(
        db,
        seeded_company,
        document_id=doc.id,
        user_id=u2.id,
        version_id=v.id,
        reading_id=r2.id,
    )

    resp = client.get(
        f"/sop_tracker/documents/{doc.id}/read-status", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 2


def test_document_grid_admin_non_owner_succeeds(
    client, db, seeded_company, sop_super_user_headers
):
    user_a = _make_user(db, seeded_company, email_prefix="owner_a")
    doc, v, _ = _make_doc_and_version(db, seeded_company, user_a.id)

    resp = client.get(
        f"/sop_tracker/documents/{doc.id}/read-status",
        headers=sop_super_user_headers,
    )
    assert resp.status_code == 200, resp.text


def test_document_grid_non_owner_non_admin_403(
    client, db, seeded_company, sop_user_headers
):
    user_a = _make_user(db, seeded_company, email_prefix="owner_a2")
    doc, _v, _ = _make_doc_and_version(db, seeded_company, user_a.id)

    resp = client.get(
        f"/sop_tracker/documents/{doc.id}/read-status", headers=sop_user_headers
    )
    assert resp.status_code == 403, resp.text
    assert "documents you own" in resp.text


def test_document_grid_returns_employee_display_name_when_linked(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v, _ = _make_doc_and_version(db, seeded_company, caller_id)
    target = _make_user(db, seeded_company, email_prefix="alice_user")
    _make_employee(
        db,
        seeded_company,
        user_id=target.id,
        first_name="Alice",
        last_name="Anderson",
        preferred_name="Alice",
    )
    r = _make_reading(db, seeded_company, target.id, doc, v)
    _make_latest_status(
        db,
        seeded_company,
        document_id=doc.id,
        user_id=target.id,
        version_id=v.id,
        reading_id=r.id,
    )

    resp = client.get(
        f"/sop_tracker/documents/{doc.id}/read-status", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["employee_display_name"] == "Alice"


def test_document_grid_returns_null_employee_for_unlinked_user(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, v, _ = _make_doc_and_version(db, seeded_company, caller_id)
    target = _make_user(db, seeded_company, email_prefix="no_emp")
    r = _make_reading(db, seeded_company, target.id, doc, v)
    _make_latest_status(
        db,
        seeded_company,
        document_id=doc.id,
        user_id=target.id,
        version_id=v.id,
        reading_id=r.id,
    )

    resp = client.get(
        f"/sop_tracker/documents/{doc.id}/read-status", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["employee_id"] is None
    assert items[0]["employee_display_name"] is None


def test_document_grid_cross_tenant_404(client, db, seeded_company, sop_admin_headers):
    caller_id = _current_user_id(client, sop_admin_headers)
    doc, _v, _ = _make_doc_and_version(db, seeded_company, caller_id)

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)
    resp = client.get(
        f"/sop_tracker/documents/{doc.id}/read-status", headers=other_headers
    )
    assert resp.status_code == 404, resp.text
