import uuid

from api.v1.hr.models import Employee, EmploymentType
from api.v1.sop_tracker.models import (
    LatestDocumentReadStatus,
    Reading,
    SopReadingStatus,
    SopReadingStatusLabel,
    SopVersion,
    sop_reading_group_documents,
    sop_reading_group_employees,
)
from api.v1.users.models import User
from core.security import hash_password
from tests.api.v1.sop_tracker.conftest import grant_sop_group

# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────


def _current_user_id(client, headers) -> uuid.UUID:
    resp = client.get("/users/me", headers=headers)
    assert resp.status_code == 200, resp.text
    return uuid.UUID(resp.json()["id"])


def _set_user_pin(client, headers, pin: str = "1234"):
    resp = client.put(
        "/users/me/pin",
        headers=headers,
        json={"current_password": "TestPassword123!", "new_pin": pin},
    )
    assert resp.status_code in (200, 204), resp.text


def _create_type_via_api(client, headers):
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"AcrType {suffix}", "code_prefix": f"AC-{suffix}"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc_via_api(client, headers, type_id):
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"AcrDoc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_reading_group_via_api(client, headers, name=None):
    payload = {"name": name or f"AcrRG {uuid.uuid4().hex[:6]}"}
    r = client.post("/sop_tracker/reading_groups/", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _make_employee_with_user(db, seeded_company):
    suffix = uuid.uuid4().hex[:8]
    user = User(
        id=uuid.uuid4(),
        email=f"acr_user_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(user)
    db.flush()
    grant_sop_group(db, user.id)
    emp = Employee(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        first_name=f"Acr{suffix[:3]}",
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


def _valid_content() -> dict:
    return {
        "content": "Step 1: do the thing.",
        "definitions": "defs",
        "safety": "ppe",
        "equipment_and_materials": "stuff",
        "references": "ISO",
        "attachments_appendices": "A",
        "reason_for_change": "Initial draft.",
    }


def _create_version_via_api(client, headers, doc_id) -> dict:
    r = client.post(
        f"/sop_tracker/documents/{doc_id}/versions/",
        json=_valid_content(),
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _submit_version_via_api(client, headers, version_id, pin: str = "1234") -> dict:
    r = client.post(
        f"/sop_tracker/versions/{version_id}/submit",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": pin},
        headers=headers,
    )
    assert r.status_code in (200, 201), r.text
    return r.json()


def _approve_version_via_api(
    client, approver_headers, version_id, pin: str = "1234"
) -> dict:
    r = client.post(
        f"/sop_tracker/versions/{version_id}/approve",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": pin},
        headers=approver_headers,
    )
    assert r.status_code == 200, r.text
    return r.json()


def _attach_employees_to_group(db, group_id, emp_ids):
    db.execute(
        sop_reading_group_employees.insert(),
        [{"reading_group_id": group_id, "employee_id": e} for e in emp_ids],
    )
    db.commit()


def _attach_docs_to_group(db, group_id, doc_ids):
    db.execute(
        sop_reading_group_documents.insert(),
        [{"reading_group_id": group_id, "document_id": d} for d in doc_ids],
    )
    db.commit()


def _setup_pins(client, sop_admin_headers, sop_super_user_headers):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)


# ──────────────────────────────────────────────────────────────────────────────
# Tests
# ──────────────────────────────────────────────────────────────────────────────


def test_approve_creates_reading_for_each_group_employee(
    client, db, seeded_company, sop_admin_headers, sop_super_user_headers
):
    _setup_pins(client, sop_admin_headers, sop_super_user_headers)
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp1, user1 = _make_employee_with_user(db, seeded_company)
    emp2, user2 = _make_employee_with_user(db, seeded_company)
    emp3, user3 = _make_employee_with_user(db, seeded_company)
    _attach_employees_to_group(db, uuid.UUID(rg["id"]), [emp1.id, emp2.id, emp3.id])
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    v = _create_version_via_api(client, sop_admin_headers, doc["id"])
    _submit_version_via_api(client, sop_admin_headers, v["id"])
    _approve_version_via_api(client, sop_super_user_headers, v["id"])

    db.expire_all()
    readings = db.query(Reading).filter(Reading.version_id == uuid.UUID(v["id"])).all()
    assert len(readings) == 3
    assert {r.user_id for r in readings} == {user1.id, user2.id, user3.id}
    for r in readings:
        assert r.read_status == SopReadingStatus.unread
        assert r.status == SopReadingStatusLabel.new
        assert r.active is True


def test_approve_creates_readings_with_updated_status_for_rev_above_1(
    client, db, seeded_company, sop_admin_headers, sop_super_user_headers
):
    _setup_pins(client, sop_admin_headers, sop_super_user_headers)
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp, user = _make_employee_with_user(db, seeded_company)
    _attach_employees_to_group(db, uuid.UUID(rg["id"]), [emp.id])
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    # v1
    v1 = _create_version_via_api(client, sop_admin_headers, doc["id"])
    _submit_version_via_api(client, sop_admin_headers, v1["id"])
    _approve_version_via_api(client, sop_super_user_headers, v1["id"])

    db.expire_all()
    r1 = (
        db.query(Reading)
        .filter(
            Reading.version_id == uuid.UUID(v1["id"]),
            Reading.user_id == user.id,
        )
        .one()
    )
    # Mark v1 reading as read so the document is "previously read" by user.
    r1.read_status = SopReadingStatus.read
    r1.status = SopReadingStatusLabel.old
    db.commit()

    # v2 — should produce readings with updated/update status.
    v2 = _create_version_via_api(client, sop_admin_headers, doc["id"])
    _submit_version_via_api(client, sop_admin_headers, v2["id"])
    _approve_version_via_api(client, sop_super_user_headers, v2["id"])

    db.expire_all()
    r2 = (
        db.query(Reading)
        .filter(
            Reading.version_id == uuid.UUID(v2["id"]),
            Reading.user_id == user.id,
        )
        .one()
    )
    assert r2.read_status == SopReadingStatus.updated
    assert r2.status == SopReadingStatusLabel.update


def test_approve_skips_employees_without_user_id(
    client, db, seeded_company, sop_admin_headers, sop_super_user_headers
):
    _setup_pins(client, sop_admin_headers, sop_super_user_headers)
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp_linked, user_linked = _make_employee_with_user(db, seeded_company)
    emp_unlinked = _make_employee_no_user(db, seeded_company)
    _attach_employees_to_group(
        db, uuid.UUID(rg["id"]), [emp_linked.id, emp_unlinked.id]
    )
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    v = _create_version_via_api(client, sop_admin_headers, doc["id"])
    _submit_version_via_api(client, sop_admin_headers, v["id"])
    _approve_version_via_api(client, sop_super_user_headers, v["id"])

    db.expire_all()
    readings = db.query(Reading).filter(Reading.version_id == uuid.UUID(v["id"])).all()
    assert len(readings) == 1
    assert readings[0].user_id == user_linked.id


def test_approve_deduplicates_when_employee_in_multiple_groups(
    client, db, seeded_company, sop_admin_headers, sop_super_user_headers
):
    _setup_pins(client, sop_admin_headers, sop_super_user_headers)
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    rg1 = _create_reading_group_via_api(
        client, sop_admin_headers, name=f"DupRG1 {uuid.uuid4().hex[:6]}"
    )
    rg2 = _create_reading_group_via_api(
        client, sop_admin_headers, name=f"DupRG2 {uuid.uuid4().hex[:6]}"
    )
    emp, user = _make_employee_with_user(db, seeded_company)
    _attach_employees_to_group(db, uuid.UUID(rg1["id"]), [emp.id])
    _attach_employees_to_group(db, uuid.UUID(rg2["id"]), [emp.id])
    _attach_docs_to_group(db, uuid.UUID(rg1["id"]), [uuid.UUID(doc["id"])])
    _attach_docs_to_group(db, uuid.UUID(rg2["id"]), [uuid.UUID(doc["id"])])

    v = _create_version_via_api(client, sop_admin_headers, doc["id"])
    _submit_version_via_api(client, sop_admin_headers, v["id"])
    _approve_version_via_api(client, sop_super_user_headers, v["id"])

    db.expire_all()
    readings = (
        db.query(Reading)
        .filter(
            Reading.version_id == uuid.UUID(v["id"]),
            Reading.user_id == user.id,
        )
        .all()
    )
    assert len(readings) == 1


def test_approve_with_no_reading_groups_creates_no_readings(
    client, db, seeded_company, sop_admin_headers, sop_super_user_headers
):
    _setup_pins(client, sop_admin_headers, sop_super_user_headers)
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    v = _create_version_via_api(client, sop_admin_headers, doc["id"])
    _submit_version_via_api(client, sop_admin_headers, v["id"])
    _approve_version_via_api(client, sop_super_user_headers, v["id"])

    db.expire_all()
    readings = db.query(Reading).filter(Reading.version_id == uuid.UUID(v["id"])).all()
    assert readings == []


def test_approve_with_group_but_no_employees_creates_no_readings(
    client, db, seeded_company, sop_admin_headers, sop_super_user_headers
):
    _setup_pins(client, sop_admin_headers, sop_super_user_headers)
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    v = _create_version_via_api(client, sop_admin_headers, doc["id"])
    _submit_version_via_api(client, sop_admin_headers, v["id"])
    _approve_version_via_api(client, sop_super_user_headers, v["id"])

    db.expire_all()
    readings = db.query(Reading).filter(Reading.version_id == uuid.UUID(v["id"])).all()
    assert readings == []


def test_approve_upserts_latest_read_status(
    client, db, seeded_company, sop_admin_headers, sop_super_user_headers
):
    _setup_pins(client, sop_admin_headers, sop_super_user_headers)
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp, user = _make_employee_with_user(db, seeded_company)
    _attach_employees_to_group(db, uuid.UUID(rg["id"]), [emp.id])
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    v = _create_version_via_api(client, sop_admin_headers, doc["id"])
    _submit_version_via_api(client, sop_admin_headers, v["id"])
    _approve_version_via_api(client, sop_super_user_headers, v["id"])

    db.expire_all()
    reading = (
        db.query(Reading)
        .filter(
            Reading.version_id == uuid.UUID(v["id"]),
            Reading.user_id == user.id,
        )
        .one()
    )
    rows = (
        db.query(LatestDocumentReadStatus)
        .filter(
            LatestDocumentReadStatus.document_id == uuid.UUID(doc["id"]),
            LatestDocumentReadStatus.user_id == user.id,
        )
        .all()
    )
    assert len(rows) == 1
    assert rows[0].read_status == SopReadingStatus.unread
    assert rows[0].reading_id == reading.id


def test_approve_fans_out_reading_assigned_notifications(
    client, db, seeded_company, sop_admin_headers, sop_super_user_headers
):
    _setup_pins(client, sop_admin_headers, sop_super_user_headers)
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp1, user1 = _make_employee_with_user(db, seeded_company)
    emp2, user2 = _make_employee_with_user(db, seeded_company)
    _attach_employees_to_group(db, uuid.UUID(rg["id"]), [emp1.id, emp2.id])
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    v = _create_version_via_api(client, sop_admin_headers, doc["id"])
    _submit_version_via_api(client, sop_admin_headers, v["id"])
    _approve_version_via_api(client, sop_super_user_headers, v["id"])

    db.expire_all()
    # Reader-assignment notifications are posted to the document's chatter
    # thread, mentioning each reader.
    from tests.api.v1.sop_tracker.conftest import notified_users

    notified = notified_users(
        db, res_model="sop_documents", res_id=uuid.UUID(doc["id"])
    )
    assert {user1.id, user2.id} <= notified
    # The frontend opens My Readings for a notice that starts with these
    # words (lib/synapse.ts SOP_READING_NOTICE_PREFIX) — keep them in step.
    from tests.api.v1.sop_tracker.conftest import chatter_messages

    notices = chatter_messages(
        db,
        res_model="sop_documents",
        res_id=uuid.UUID(doc["id"]),
        body_contains="New SOP to read",
    )
    assert notices and all(m.body.startswith("New SOP to read: ") for m in notices)


def test_approve_is_idempotent_against_double_approve(
    client, db, seeded_company, sop_admin_headers, sop_super_user_headers
):
    """Re-running create_readings_for_approved_version against the same version
    must not create duplicate Reading rows (defended by the existing-user-ids
    check inside the helper). We bypass the API state-machine guard by directly
    invoking the service helper a second time."""
    from api.v1.sop_tracker.services.readings import (
        create_readings_for_approved_version,
    )

    _setup_pins(client, sop_admin_headers, sop_super_user_headers)
    type_ = _create_type_via_api(client, sop_admin_headers)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    rg = _create_reading_group_via_api(client, sop_admin_headers)
    emp1, _ = _make_employee_with_user(db, seeded_company)
    emp2, _ = _make_employee_with_user(db, seeded_company)
    _attach_employees_to_group(db, uuid.UUID(rg["id"]), [emp1.id, emp2.id])
    _attach_docs_to_group(db, uuid.UUID(rg["id"]), [uuid.UUID(doc["id"])])

    v = _create_version_via_api(client, sop_admin_headers, doc["id"])
    _submit_version_via_api(client, sop_admin_headers, v["id"])
    _approve_version_via_api(client, sop_super_user_headers, v["id"])

    db.expire_all()
    assert (
        db.query(Reading).filter(Reading.version_id == uuid.UUID(v["id"])).count() == 2
    )

    # Replay — should be a no-op (existing-user-ids filter).
    version_row = db.query(SopVersion).filter(SopVersion.id == uuid.UUID(v["id"])).one()
    summary = create_readings_for_approved_version(db, version=version_row)
    db.commit()
    assert summary["readings_created"] == 0
    assert (
        db.query(Reading).filter(Reading.version_id == uuid.UUID(v["id"])).count() == 2
    )
