import uuid
from datetime import UTC, datetime

from api.v1.hr.models import Employee, EmploymentType
from api.v1.sop_tracker.models import (
    Reading,
    SopVersion,
    SopVersionState,
)
from api.v1.users.models import User
from core.security import hash_password
from tests.api.v1.sop_tracker.conftest import grant_sop_group
from tests.conftest import doc_type_sequence_id


def _create_type_via_api(client, headers):
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"MemType {suffix}", "code_prefix": f"MT-{suffix}"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc_via_api(client, headers, type_id):
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"MemDoc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_reading_group_via_api(client, headers, name=None):
    payload = {"name": name or f"MemRG {uuid.uuid4().hex[:6]}"}
    r = client.post("/sop_tracker/reading_groups/", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _make_employee_with_user(db, seeded_company):
    """Create an HR Employee linked to a fresh User. Returns (employee, user)."""
    suffix = uuid.uuid4().hex[:8]
    user = User(
        id=uuid.uuid4(),
        email=f"mem_user_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(user)
    db.flush()
    grant_sop_group(db, user.id)
    emp = Employee(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        first_name=f"Mem{suffix[:3]}",
        last_name="Tester",
        employment_type=EmploymentType.full_time,
        user_id=user.id,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    db.refresh(user)
    return emp, user


def _make_employee_no_user(db, seeded_company):
    """An Employee with no linked User account."""
    suffix = uuid.uuid4().hex[:8]
    emp = Employee(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        first_name=f"NoU{suffix[:3]}",
        last_name="Unlinked",
        employment_type=EmploymentType.full_time,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _insert_approved_version(db, seeded_company, document_id, owner_id, rev_number=1):
    """Insert an approved SopVersion directly via ORM."""
    v = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=document_id,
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


def _attach_docs_to_group(db, group_id, doc_ids):
    """Attach documents to a reading group via raw insert into the join table."""
    from api.v1.sop_tracker.models import sop_reading_group_documents

    db.execute(
        sop_reading_group_documents.insert(),
        [{"reading_group_id": group_id, "document_id": d} for d in doc_ids],
    )
    db.commit()


def _resolve_admin_user_id(db, seeded_company):
    """Find the sop_admin user used by sop_admin_headers for ownership."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User as UserModel

    return (
        db.query(UserModel.id)
        .join(UserGroup, UserGroup.user_id == UserModel.id)
        .join(SecurityGroup, SecurityGroup.id == UserGroup.group_id)
        .filter(
            SecurityGroup.app_name == "sop_tracker",
            SecurityGroup.name == "Document Admin",
            UserModel.company_id == seeded_company.id,
        )
        .first()[0]
    )


# ────────────────────────────────────────────────────────────────────────────


def test_add_employee_creates_readings_for_all_group_docs(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc1 = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    doc2 = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc1["id"]), owner_id, rev_number=1
    )
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc2["id"]), owner_id, rev_number=1
    )

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    _attach_docs_to_group(
        db, uuid.UUID(rg["id"]), [uuid.UUID(doc1["id"]), uuid.UUID(doc2["id"])]
    )

    emp, user = _make_employee_with_user(db, seeded_company)

    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    readings = db.query(Reading).filter(Reading.user_id == user.id).all()
    assert len(readings) == 2
    doc_ids = {str(r.document_id) for r in readings}
    assert doc_ids == {doc1["id"], doc2["id"]}
    for r in readings:
        assert r.active is True
        assert r.read_status.value == "unread"
        assert r.status.value == "new"


def test_add_employee_to_group_with_no_docs_creates_no_readings(
    client, db, seeded_company, sop_admin_headers
):
    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp, user = _make_employee_with_user(db, seeded_company)

    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    readings = db.query(Reading).filter(Reading.user_id == user.id).all()
    assert readings == []


def test_add_employee_to_group_skips_docs_with_no_approved_version(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    # Insert a DRAFT version (not approved)
    v = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=uuid.UUID(doc["id"]),
        state=SopVersionState.draft,
        owner_id=owner_id,
        rev_number=0,
        revision_count=0,
    )
    db.add(v)
    db.commit()

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    emp, user = _make_employee_with_user(db, seeded_company)
    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    readings = db.query(Reading).filter(Reading.user_id == user.id).all()
    assert readings == []


def test_add_employee_with_no_user_id_skips_silently_or_notifies(
    client, db, seeded_company, sop_admin_headers
):
    from tests.api.v1.sop_tracker.conftest import (
        chatter_messages,
        notified_users,
    )

    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=1
    )

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    emp = _make_employee_no_user(db, seeded_company)
    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    # No Reading rows for this employee (it has no user_id).
    readings = (
        db.query(Reading).filter(Reading.document_id == uuid.UUID(doc["id"])).all()
    )
    assert readings == []

    # A system note about the unlinked employee is posted to the reading
    # group's own chatter thread (mentioning a Reading Admin).
    msgs = chatter_messages(
        db,
        res_model="sop_reading_groups",
        res_id=uuid.UUID(rg["id"]),
        body_contains="no linked user account",
    )
    assert msgs
    # This alert MUST stay system-authored: the resolved Reading Admin can be
    # the acting admin themselves, and an actor-authored post would be
    # self-excluded from fan-out — silently swallowing the alert. Guard both
    # the authorship and that the recipient actually got notified.
    assert msgs[0].author_id is None
    assert notified_users(
        db,
        res_model="sop_reading_groups",
        res_id=uuid.UUID(rg["id"]),
        body_contains="no linked user account",
    )


def test_add_first_time_reader_gets_unread_status_even_for_rev_above_1(
    client, db, seeded_company, sop_admin_headers
):
    """A reader who has never read ANY version of this document before is
    "unread", regardless of the document's rev_number — bucketing is per-user
    history, not the version's global revision count."""
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=3
    )

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    emp, user = _make_employee_with_user(db, seeded_company)
    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    reading = db.query(Reading).filter(Reading.user_id == user.id).one()
    assert reading.status.value == "new"
    assert reading.read_status.value == "unread"


def test_add_document_replaces_unread_reading_from_earlier_version(
    client, db, seeded_company, sop_admin_headers
):
    """If a reader already has an unread pending reading for an older version
    of a document, attaching a newer version's reading group replaces it
    rather than leaving both pending rows active."""
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=1
    )

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    emp, user = _make_employee_with_user(db, seeded_company)
    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    v1_reading = db.query(Reading).filter(Reading.user_id == user.id).one()
    assert v1_reading.read_status.value == "unread"

    # A newer version is approved and attached to the same reading group
    # before the reader ever acts on v1.
    v2 = _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=2
    )
    rg2 = _create_reading_group_via_api(client, sop_admin_headers)
    _attach_docs_to_group(db, uuid.UUID(rg2["id"]), [uuid.UUID(doc["id"])])
    resp2 = client.post(
        f"/sop_tracker/reading_groups/{rg2['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    assert resp2.status_code == 200, resp2.text

    db.expire_all()
    active_readings = (
        db.query(Reading)
        .filter(Reading.user_id == user.id, Reading.active.is_(True))
        .all()
    )
    assert len(active_readings) == 1
    assert active_readings[0].version_id == v2.id
    assert active_readings[0].read_status.value == "unread"

    v1_reading_after = db.query(Reading).filter(Reading.id == v1_reading.id).one()
    assert v1_reading_after.active is False


def test_remove_employee_deactivates_reading_when_unique_to_group(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=1
    )

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    emp, user = _make_employee_with_user(db, seeded_company)
    # Add the employee.
    r1 = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    assert r1.status_code == 200, r1.text
    reading = db.query(Reading).filter(Reading.user_id == user.id).one()
    assert reading.active is True

    # Remove the employee.
    r2 = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": []},
        headers=sop_admin_headers,
    )
    assert r2.status_code == 200, r2.text

    db.expire_all()
    reading = db.query(Reading).filter(Reading.user_id == user.id).one()
    assert reading.active is False


def test_remove_employee_preserves_reading_when_in_another_group(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=1
    )

    rg1 = _create_reading_group_via_api(
        client, sop_admin_headers, name=f"RG1 {uuid.uuid4().hex[:6]}"
    )
    rg2 = _create_reading_group_via_api(
        client, sop_admin_headers, name=f"RG2 {uuid.uuid4().hex[:6]}"
    )
    _attach_docs_to_group(db, uuid.UUID(rg1["id"]), [uuid.UUID(doc["id"])])
    _attach_docs_to_group(db, uuid.UUID(rg2["id"]), [uuid.UUID(doc["id"])])

    emp, user = _make_employee_with_user(db, seeded_company)
    # Add to RG1 first (creates Reading)
    client.post(
        f"/sop_tracker/reading_groups/{rg1['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    # Add to RG2 (reading already exists; should remain active)
    client.post(
        f"/sop_tracker/reading_groups/{rg2['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )

    # Remove from RG2 — reading should stay active because RG1 still contains
    # the (employee, doc) pair.
    resp = client.post(
        f"/sop_tracker/reading_groups/{rg2['id']}/employees",
        json={"employee_ids": []},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    db.expire_all()
    reading = db.query(Reading).filter(Reading.user_id == user.id).one()
    assert reading.active is True


def test_add_employee_cross_tenant_422(client, db, seeded_company, sop_admin_headers):
    from api.v1.company.models import Company

    # Build a foreign tenant with an employee inside it.
    other_company = Company(
        id=uuid.uuid4(), company_name=f"Foreign Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()
    foreign_emp = Employee(
        id=uuid.uuid4(),
        company_id=other_company.id,
        first_name="For",
        last_name="Eign",
        employment_type=EmploymentType.full_time,
    )
    db.add(foreign_emp)
    db.commit()

    rg = _create_reading_group_via_api(client, sop_admin_headers)

    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(foreign_emp.id)]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "do not belong to this tenant" in resp.text


def test_set_employees_replace_semantics_partial(
    client, db, seeded_company, sop_admin_headers
):
    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp1, _ = _make_employee_with_user(db, seeded_company)
    emp2, _ = _make_employee_with_user(db, seeded_company)
    emp3, _ = _make_employee_with_user(db, seeded_company)

    r1 = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp1.id), str(emp2.id), str(emp3.id)]},
        headers=sop_admin_headers,
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["employee_count"] == 3

    # Keep only emp1 + emp2
    r2 = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp1.id), str(emp2.id)]},
        headers=sop_admin_headers,
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["employee_count"] == 2

    from api.v1.sop_tracker.models import ReadingGroup as RG

    db.expire_all()
    group = db.query(RG).filter(RG.id == uuid.UUID(rg["id"])).one()
    remaining_ids = {e.id for e in group.employees}
    assert remaining_ids == {emp1.id, emp2.id}
    assert emp3.id not in remaining_ids


def test_role_matrix_sop_user_403(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp, _ = _make_employee_with_user(db, seeded_company)

    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_user_headers,
    )
    assert resp.status_code == 403, resp.text


# ── SOP-401b: documents-side membership ─────────────────────────────────────


def _attach_employees_to_group(db, group_id, emp_ids):
    """Attach employees to a reading group via raw insert into the join table."""
    from api.v1.sop_tracker.models import sop_reading_group_employees

    db.execute(
        sop_reading_group_employees.insert(),
        [{"reading_group_id": group_id, "employee_id": e} for e in emp_ids],
    )
    db.commit()


def test_add_document_creates_readings_for_all_group_employees(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=1
    )

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp1, user1 = _make_employee_with_user(db, seeded_company)
    emp2, user2 = _make_employee_with_user(db, seeded_company)
    _attach_employees_to_group(db, uuid.UUID(rg["id"]), [emp1.id, emp2.id])

    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    readings = (
        db.query(Reading).filter(Reading.document_id == uuid.UUID(doc["id"])).all()
    )
    assert len(readings) == 2
    user_ids = {r.user_id for r in readings}
    assert user_ids == {user1.id, user2.id}


def test_add_document_to_group_with_no_employees_creates_no_readings(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=1
    )

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    readings = (
        db.query(Reading).filter(Reading.document_id == uuid.UUID(doc["id"])).all()
    )
    assert readings == []


def test_add_document_skips_doc_with_no_approved_version(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    # Draft only
    v = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=uuid.UUID(doc["id"]),
        state=SopVersionState.draft,
        owner_id=owner_id,
        rev_number=0,
        revision_count=0,
    )
    db.add(v)
    db.commit()

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp, user = _make_employee_with_user(db, seeded_company)
    _attach_employees_to_group(db, uuid.UUID(rg["id"]), [emp.id])

    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    readings = db.query(Reading).filter(Reading.user_id == user.id).all()
    assert readings == []


def test_add_document_cross_tenant_422(client, db, seeded_company, sop_admin_headers):
    from api.v1.company.models import Company
    from api.v1.sop_tracker.models import Document, DocumentType

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Foreign Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()
    owner_id = _resolve_admin_user_id(db, seeded_company)
    # Create a doc + type inside the foreign tenant directly.
    foreign_type = DocumentType(
        id=uuid.uuid4(),
        company_id=other_company.id,
        name=f"FT {uuid.uuid4().hex[:6]}",
        code_prefix=f"FT-{uuid.uuid4().hex[:4]}",
        sequence_id=doc_type_sequence_id(
            db, other_company.id, f"FT-{uuid.uuid4().hex[:4]}"
        ),
    )
    db.add(foreign_type)
    db.commit()
    foreign_doc = Document(
        id=uuid.uuid4(),
        company_id=other_company.id,
        name="Foreign Doc",
        type_id=foreign_type.id,
        owner_id=owner_id,
        type_count=1,
    )
    db.add(foreign_doc)
    db.commit()

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [str(foreign_doc.id)]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "do not belong to this tenant" in resp.text


def test_add_archived_document_422(client, db, seeded_company, sop_admin_headers):
    from api.v1.sop_tracker.models import Document

    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    # Soft-delete (archive)
    d = db.query(Document).filter(Document.id == uuid.UUID(doc["id"])).one()
    d.active = False
    db.commit()

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "Cannot attach archived documents" in resp.text


def test_remove_document_deactivates_reading_when_unique_to_group(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=1
    )

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp, user = _make_employee_with_user(db, seeded_company)
    _attach_employees_to_group(db, uuid.UUID(rg["id"]), [emp.id])

    # Add the doc → Reading created
    r1 = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_admin_headers,
    )
    assert r1.status_code == 200, r1.text
    reading = db.query(Reading).filter(Reading.user_id == user.id).one()
    assert reading.active is True

    # Remove the doc
    r2 = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": []},
        headers=sop_admin_headers,
    )
    assert r2.status_code == 200, r2.text

    db.expire_all()
    reading = db.query(Reading).filter(Reading.user_id == user.id).one()
    assert reading.active is False


def test_remove_document_preserves_reading_when_in_another_group(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=1
    )

    rg1 = _create_reading_group_via_api(
        client, sop_admin_headers, name=f"RG1 {uuid.uuid4().hex[:6]}"
    )
    rg2 = _create_reading_group_via_api(
        client, sop_admin_headers, name=f"RG2 {uuid.uuid4().hex[:6]}"
    )
    emp, user = _make_employee_with_user(db, seeded_company)
    _attach_employees_to_group(db, uuid.UUID(rg1["id"]), [emp.id])
    _attach_employees_to_group(db, uuid.UUID(rg2["id"]), [emp.id])

    # Add doc to RG1 → Reading created
    client.post(
        f"/sop_tracker/reading_groups/{rg1['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_admin_headers,
    )
    # Add doc to RG2 → Reading still active (idempotent)
    client.post(
        f"/sop_tracker/reading_groups/{rg2['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_admin_headers,
    )

    # Remove doc from RG2 → reading should still be active (RG1 holds it)
    resp = client.post(
        f"/sop_tracker/reading_groups/{rg2['id']}/documents",
        json={"document_ids": []},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    db.expire_all()
    reading = db.query(Reading).filter(Reading.user_id == user.id).one()
    assert reading.active is True


def test_set_documents_replace_semantics_partial(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc1 = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    doc2 = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    doc3 = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    r1 = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [doc1["id"], doc2["id"], doc3["id"]]},
        headers=sop_admin_headers,
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["document_count"] == 3

    # Keep only doc1 + doc2
    r2 = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [doc1["id"], doc2["id"]]},
        headers=sop_admin_headers,
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["document_count"] == 2

    from api.v1.sop_tracker.models import ReadingGroup as RG

    db.expire_all()
    group = db.query(RG).filter(RG.id == uuid.UUID(rg["id"])).one()
    remaining_ids = {d.id for d in group.documents}
    assert remaining_ids == {uuid.UUID(doc1["id"]), uuid.UUID(doc2["id"])}
    assert uuid.UUID(doc3["id"]) not in remaining_ids


def test_add_document_skips_employees_with_no_user_id(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=1
    )

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp_linked, user_linked = _make_employee_with_user(db, seeded_company)
    emp_unlinked = _make_employee_no_user(db, seeded_company)
    _attach_employees_to_group(
        db, uuid.UUID(rg["id"]), [emp_linked.id, emp_unlinked.id]
    )

    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    readings = (
        db.query(Reading).filter(Reading.document_id == uuid.UUID(doc["id"])).all()
    )
    assert len(readings) == 1
    assert readings[0].user_id == user_linked.id


def test_role_matrix_sop_user_403_for_documents_endpoint(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    rg = _create_reading_group_via_api(client, sop_admin_headers)

    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_user_headers,
    )
    assert resp.status_code == 403, resp.text


def _readers_tab_user_ids(client, headers, doc_id) -> set[str]:
    resp = client.get(f"/sop_tracker/documents/{doc_id}/read-status", headers=headers)
    assert resp.status_code == 200, resp.text
    return {item["user_id"] for item in resp.json()["items"]}


def test_add_document_lists_new_readers_on_the_readers_tab(
    client, db, seeded_company, sop_admin_headers
):
    """TS4-7: adding an approved document to a group puts each member on the
    document's Readers tab at once, as Unread. The tab reads the
    LatestDocumentReadStatus snapshot, which used to be written only on
    approval and on signing, so new readers stayed off it until they signed."""
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=1
    )
    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp, user = _make_employee_with_user(db, seeded_company)
    _attach_employees_to_group(db, uuid.UUID(rg["id"]), [emp.id])

    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    resp = client.get(
        f"/sop_tracker/documents/{doc['id']}/read-status", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = [i for i in resp.json()["items"] if i["user_id"] == str(user.id)]
    assert len(items) == 1
    assert items[0]["read_status"] == "unread"


def test_add_employee_lists_them_on_the_readers_tab(
    client, db, seeded_company, sop_admin_headers
):
    """TS4-7, the other order: the document is already in the group and the
    employee is added afterwards."""
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])
    owner_id = _resolve_admin_user_id(db, seeded_company)
    _insert_approved_version(
        db, seeded_company, uuid.UUID(doc["id"]), owner_id, rev_number=1
    )
    rg = _create_reading_group_via_api(client, sop_admin_headers)
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])
    emp, user = _make_employee_with_user(db, seeded_company)

    resp = client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    assert str(user.id) in _readers_tab_user_ids(client, sop_admin_headers, doc["id"])
