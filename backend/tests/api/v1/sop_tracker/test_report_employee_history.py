import uuid
from datetime import UTC, datetime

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


def _make_user(db, seeded_company, email_prefix="eh"):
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


def _make_doc_and_version(db, seeded_company, owner_id, *, rev_number=1, type_count=1):
    suffix = uuid.uuid4().hex[:6]
    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"EhType {suffix}",
        code_prefix=f"EH-{suffix}",
        sequence_id=doc_type_sequence_id(db, seeded_company.id, f"EH-{suffix}"),
    )
    db.add(dt)
    db.flush()
    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"EhDoc {suffix}",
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
    date_read=None,
    is_printed=False,
):
    r = Reading(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        user_id=user_id,
        version_id=version.id,
        document_id=doc.id,
        version_code=f"EH:{version.rev_number:03d}",
        status=status,
        read_status=read_status,
        active=active,
        date_read=date_read,
        is_printed=is_printed,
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

    email = f"other_eh_admin_{uuid.uuid4().hex[:8]}@test.com"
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
# SOP-705 tests
# ---------------------------------------------------------------------------


def test_employee_history_includes_all_statuses(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)
    doc1, v1, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=1)
    doc2, v2, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=2)
    doc3, v3, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=3)
    doc4, v4, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=4)
    _make_reading(
        db, seeded_company, caller_id, doc1, v1, read_status=SopReadingStatus.unread
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc2,
        v2,
        read_status=SopReadingStatus.updated,
        status=SopReadingStatusLabel.update,
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc3,
        v3,
        read_status=SopReadingStatus.read,
        date_read=datetime.now(UTC),
    )
    # Old/superseded reading (inactive + status=old)
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc4,
        v4,
        read_status=SopReadingStatus.read,
        status=SopReadingStatusLabel.old,
        active=False,
        date_read=datetime.now(UTC),
    )

    resp = client.get(
        f"/sop_tracker/reports/employee-history/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 4
    statuses = {i["status"] for i in items}
    assert "old" in statuses


def test_employee_history_includes_status_and_read_status_fields(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)
    doc, v, _ = _make_doc_and_version(db, seeded_company, caller_id)
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v,
        read_status=SopReadingStatus.updated,
        status=SopReadingStatusLabel.update,
    )

    resp = client.get(
        f"/sop_tracker/reports/employee-history/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["status"] == "update"
    assert items[0]["read_status"] == "updated"


def test_employee_history_unlinked_employee_returns_empty(
    client, db, seeded_company, sop_admin_headers
):
    emp = _make_employee(db, seeded_company, user_id=None)
    resp = client.get(
        f"/sop_tracker/reports/employee-history/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []


def test_employee_history_self_succeeds(client, db, seeded_company, sop_user_headers):
    caller_id = _current_user_id(client, sop_user_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)
    doc, v, _ = _make_doc_and_version(db, seeded_company, caller_id)
    _make_reading(db, seeded_company, caller_id, doc, v)

    resp = client.get(
        f"/sop_tracker/reports/employee-history/{emp.id}", headers=sop_user_headers
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["items"]) == 1


def test_employee_history_non_self_non_admin_403(
    client, db, seeded_company, sop_user_headers
):
    other = _make_user(db, seeded_company, email_prefix="other_eh_target")
    emp = _make_employee(db, seeded_company, user_id=other.id)

    resp = client.get(
        f"/sop_tracker/reports/employee-history/{emp.id}", headers=sop_user_headers
    )
    assert resp.status_code == 403, resp.text
    assert "your own" in resp.text


def test_employee_history_admin_bypass(client, db, seeded_company, sop_admin_headers):
    other = _make_user(db, seeded_company, email_prefix="eh_bypass")
    emp = _make_employee(db, seeded_company, user_id=other.id)
    doc, v, _ = _make_doc_and_version(db, seeded_company, other.id)
    _make_reading(db, seeded_company, other.id, doc, v)

    resp = client.get(
        f"/sop_tracker/reports/employee-history/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["items"]) == 1


def test_employee_history_cross_tenant_404(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)
    resp = client.get(
        f"/sop_tracker/reports/employee-history/{emp.id}", headers=other_headers
    )
    assert resp.status_code == 404, resp.text
