import uuid
from datetime import UTC, datetime, timedelta

from api.v1.hr.models import Employee, EmploymentType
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


def _current_user_id(client, headers) -> uuid.UUID:
    resp = client.get("/users/me", headers=headers)
    assert resp.status_code == 200, resp.text
    return uuid.UUID(resp.json()["id"])


def _make_user(db, seeded_company, email_prefix="eu"):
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


def _make_doc_and_version(
    db,
    seeded_company,
    owner_id,
    *,
    rev_number=1,
    type_count=1,
    code_prefix=None,
    date_effective=None,
):
    suffix = uuid.uuid4().hex[:6]
    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"EuType {suffix}",
        code_prefix=code_prefix or f"EU-{suffix}",
        sequence_id=doc_type_sequence_id(
            db, seeded_company.id, code_prefix or f"EU-{suffix}"
        ),
    )
    db.add(dt)
    db.flush()
    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"EuDoc {suffix}",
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
        date_effective=date_effective,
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
    date_read=None,
    version_code=None,
):
    r = Reading(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        user_id=user_id,
        version_id=version.id,
        document_id=doc.id,
        version_code=version_code or f"EU:{version.rev_number:03d}",
        status=status,
        read_status=read_status,
        active=active,
        date_read=date_read,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def _make_employee(db, seeded_company, *, user_id=None):
    emp = Employee(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        first_name="Test",
        last_name="Employee",
        employment_type=EmploymentType.full_time,
        user_id=user_id,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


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

    email = f"other_eu_admin_{uuid.uuid4().hex[:8]}@test.com"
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


def test_unread_excludes_read_and_inactive(
    client, db, seeded_company, sop_admin_headers
):
    """Only active, not-yet-read rows show up — the inverse of the SOPs Read
    acknowledgment report, and distinct from Full History which keeps
    inactive/superseded rows for audit purposes."""
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)

    doc_unread, v_unread, _ = _make_doc_and_version(
        db, seeded_company, caller_id, rev_number=1
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc_unread,
        v_unread,
        read_status=SopReadingStatus.unread,
    )

    doc_updated, v_updated, _ = _make_doc_and_version(
        db, seeded_company, caller_id, rev_number=2
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc_updated,
        v_updated,
        read_status=SopReadingStatus.updated,
    )

    doc_read, v_read, _ = _make_doc_and_version(
        db, seeded_company, caller_id, rev_number=1
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc_read,
        v_read,
        read_status=SopReadingStatus.read,
        date_read=datetime.now(UTC),
    )

    doc_withdrawn, v_withdrawn, _ = _make_doc_and_version(
        db, seeded_company, caller_id, rev_number=1
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc_withdrawn,
        v_withdrawn,
        read_status=SopReadingStatus.unread,
        active=False,
    )

    resp = client.get(
        f"/sop_tracker/reports/employee-unread/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    document_ids = {item["document_id"] for item in items}
    assert document_ids == {str(doc_unread.id), str(doc_updated.id)}


def test_unread_includes_document_code_version_and_overdue(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)
    past_effective = datetime.now(UTC) - timedelta(days=10)
    # A unique prefix, not a fixed literal — a fixed one (e.g. the "QC" other
    # report tests use) collides on the shared seeded_company tenant's
    # (company_id, code_prefix) unique constraint when tests run in the same
    # session, which poisons that session for every test after it.
    prefix = f"QC{uuid.uuid4().hex[:4].upper()}"
    doc, v, _dt = _make_doc_and_version(
        db,
        seeded_company,
        caller_id,
        rev_number=3,
        type_count=1,
        code_prefix=prefix,
        date_effective=past_effective,
    )
    _make_reading(
        db, seeded_company, caller_id, doc, v, read_status=SopReadingStatus.unread
    )

    resp = client.get(
        f"/sop_tracker/reports/employee-unread/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["document_code"] == f"{prefix}:001:03"
    assert items[0]["version_id"] == str(v.id)
    assert items[0]["read_status"] == "unread"
    assert items[0]["days_overdue"] is not None
    assert items[0]["days_overdue"] >= 9


def test_unread_unlinked_employee_returns_empty(
    client, db, seeded_company, sop_admin_headers
):
    emp = _make_employee(db, seeded_company, user_id=None)
    resp = client.get(
        f"/sop_tracker/reports/employee-unread/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []


def test_unread_self_succeeds(client, db, seeded_company, sop_user_headers):
    caller_id = _current_user_id(client, sop_user_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)
    doc, v, _ = _make_doc_and_version(db, seeded_company, caller_id)
    _make_reading(
        db, seeded_company, caller_id, doc, v, read_status=SopReadingStatus.unread
    )

    resp = client.get(
        f"/sop_tracker/reports/employee-unread/{emp.id}", headers=sop_user_headers
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["items"]) == 1


def test_unread_non_self_non_admin_403(client, db, seeded_company, sop_user_headers):
    other = _make_user(db, seeded_company, email_prefix="eu_other_target")
    emp = _make_employee(db, seeded_company, user_id=other.id)

    resp = client.get(
        f"/sop_tracker/reports/employee-unread/{emp.id}", headers=sop_user_headers
    )
    assert resp.status_code == 403, resp.text
    assert "your own" in resp.text


def test_unread_admin_bypass(client, db, seeded_company, sop_admin_headers):
    other = _make_user(db, seeded_company, email_prefix="eu_bypass_target")
    emp = _make_employee(db, seeded_company, user_id=other.id)
    doc, v, _ = _make_doc_and_version(db, seeded_company, other.id)
    _make_reading(
        db, seeded_company, other.id, doc, v, read_status=SopReadingStatus.unread
    )

    resp = client.get(
        f"/sop_tracker/reports/employee-unread/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["items"]) == 1


def test_unread_cross_tenant_404(client, db, seeded_company, sop_admin_headers):
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)
    resp = client.get(
        f"/sop_tracker/reports/employee-unread/{emp.id}", headers=other_headers
    )
    assert resp.status_code == 404, resp.text
