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


def _make_user(db, seeded_company, email_prefix="er"):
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
    db, seeded_company, owner_id, *, rev_number=1, type_count=1, code_prefix=None
):
    suffix = uuid.uuid4().hex[:6]
    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"ErType {suffix}",
        code_prefix=code_prefix or f"ER-{suffix}",
        sequence_id=doc_type_sequence_id(
            db, seeded_company.id, code_prefix or f"ER-{suffix}"
        ),
    )
    db.add(dt)
    db.flush()
    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"ErDoc {suffix}",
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
    read_status=SopReadingStatus.read,
    status=SopReadingStatusLabel.new,
    active=True,
    date_read=None,
    is_printed=False,
    version_code=None,
):
    r = Reading(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        user_id=user_id,
        version_id=version.id,
        document_id=doc.id,
        version_code=version_code or f"ER:{version.rev_number:03d}",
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

    email = f"other_er_admin_{uuid.uuid4().hex[:8]}@test.com"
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
# SOP-704 tests
# ---------------------------------------------------------------------------


def test_employee_readings_lists_only_dated_readings(
    client, db, seeded_company, sop_admin_headers
):
    """The Employee Record report's READ SOPs table lists readings with a
    read date only (2026-10-26) — screen and PDF alike. Unread and updated
    readings have none (the "Not Read" view lists them), and neither does a
    read Odoo's historical back-fill marked without a date."""
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)
    doc1, v1, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=1)
    doc2, v2, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=2)
    doc3, v3, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=3)
    doc4, v4, _ = _make_doc_and_version(db, seeded_company, caller_id, rev_number=4)
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc1,
        v1,
        read_status=SopReadingStatus.read,
        date_read=datetime.now(UTC),
    )
    _make_reading(
        db, seeded_company, caller_id, doc2, v2, read_status=SopReadingStatus.unread
    )
    _make_reading(
        db, seeded_company, caller_id, doc3, v3, read_status=SopReadingStatus.updated
    )
    # Read, but no date (Odoo back-fill).
    _make_reading(
        db, seeded_company, caller_id, doc4, v4, read_status=SopReadingStatus.read
    )

    resp = client.get(
        f"/sop_tracker/reports/employee-readings/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert [item["document_id"] for item in items] == [str(doc1.id)]
    assert items[0]["date_read"] is not None


def test_sop_read_report_leaves_out_read_without_date(db, seeded_company):
    """The "SOPs Read" acknowledgment report lists completed readings that
    carry a date; a read with no date (Odoo back-fill) is left out."""
    from api.v1.sop_tracker.services.reports import employee_sop_read_report

    user = _make_user(db, seeded_company)
    emp = _make_employee(db, seeded_company, user_id=user.id)
    dated_doc, dated_v, _ = _make_doc_and_version(db, seeded_company, user.id)
    undated_doc, undated_v, _ = _make_doc_and_version(db, seeded_company, user.id)
    _make_reading(
        db, seeded_company, user.id, dated_doc, dated_v, date_read=datetime.now(UTC)
    )
    _make_reading(db, seeded_company, user.id, undated_doc, undated_v)

    items = employee_sop_read_report(db, employee=emp, company_id=seeded_company.id)
    assert [i["document_id"] for i in items] == [dated_doc.id]


def test_employee_readings_includes_document_code_and_version(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)
    doc, v, _dt = _make_doc_and_version(
        db,
        seeded_company,
        caller_id,
        rev_number=2,
        type_count=1,
        code_prefix="QC",
    )
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v,
        read_status=SopReadingStatus.read,
        date_read=datetime.now(UTC),
    )

    resp = client.get(
        f"/sop_tracker/reports/employee-readings/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["document_code"] == "QC:001:02"
    assert items[0]["version_id"] == str(v.id)


def test_employee_readings_unlinked_employee_returns_empty(
    client, db, seeded_company, sop_admin_headers
):
    emp = _make_employee(db, seeded_company, user_id=None)
    resp = client.get(
        f"/sop_tracker/reports/employee-readings/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []


def test_employee_readings_self_succeeds(client, db, seeded_company, sop_user_headers):
    caller_id = _current_user_id(client, sop_user_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)
    doc, v, _ = _make_doc_and_version(db, seeded_company, caller_id)
    _make_reading(
        db,
        seeded_company,
        caller_id,
        doc,
        v,
        read_status=SopReadingStatus.read,
        date_read=datetime.now(UTC),
    )

    resp = client.get(
        f"/sop_tracker/reports/employee-readings/{emp.id}", headers=sop_user_headers
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["items"]) == 1


def test_employee_readings_non_self_non_admin_403(
    client, db, seeded_company, sop_user_headers
):
    other = _make_user(db, seeded_company, email_prefix="other_target")
    emp = _make_employee(db, seeded_company, user_id=other.id)

    resp = client.get(
        f"/sop_tracker/reports/employee-readings/{emp.id}", headers=sop_user_headers
    )
    assert resp.status_code == 403, resp.text
    assert "your own" in resp.text


def test_employee_readings_admin_bypass(client, db, seeded_company, sop_admin_headers):
    other = _make_user(db, seeded_company, email_prefix="bypass_target")
    emp = _make_employee(db, seeded_company, user_id=other.id)
    doc, v, _ = _make_doc_and_version(db, seeded_company, other.id)
    _make_reading(
        db,
        seeded_company,
        other.id,
        doc,
        v,
        read_status=SopReadingStatus.read,
        date_read=datetime.now(UTC),
    )

    resp = client.get(
        f"/sop_tracker/reports/employee-readings/{emp.id}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["items"]) == 1


def test_employee_readings_cross_tenant_404(
    client, db, seeded_company, sop_admin_headers
):
    caller_id = _current_user_id(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company, user_id=caller_id)

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)
    resp = client.get(
        f"/sop_tracker/reports/employee-readings/{emp.id}", headers=other_headers
    )
    assert resp.status_code == 404, resp.text
