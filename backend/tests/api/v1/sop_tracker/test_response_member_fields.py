"""Detail responses expose member id lists so the frontend can pre-populate
assignment editors:

- ``ReadingGroupResponse`` returns ``employee_ids`` / ``document_ids``.
- ``DocumentResponse`` returns ``external_users``.
"""

import uuid

from api.v1.hr.models import Employee, EmploymentType
from api.v1.users.models import User
from core.security import hash_password


def _create_type(client, headers):
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"RespType {suffix}", "code_prefix": f"RT-{suffix}"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc(client, headers, type_id):
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"RespDoc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_group(client, headers):
    r = client.post(
        "/sop_tracker/reading_groups/",
        json={"name": f"RespRG {uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _make_employee_with_user(db, seeded_company):
    suffix = uuid.uuid4().hex[:8]
    user = User(
        id=uuid.uuid4(),
        email=f"resp_user_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(user)
    db.flush()
    emp = Employee(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        first_name=f"Resp{suffix[:3]}",
        last_name="Member",
        employment_type=EmploymentType.full_time,
        user_id=user.id,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    db.refresh(user)
    return emp, user


def test_reading_group_detail_exposes_member_ids(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_["id"])
    emp, _user = _make_employee_with_user(db, seeded_company)
    rg = _create_group(client, sop_admin_headers)

    client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    client.post(
        f"/sop_tracker/reading_groups/{rg['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_admin_headers,
    )

    resp = client.get(
        f"/sop_tracker/reading_groups/{rg['id']}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["employee_ids"] == [str(emp.id)]
    assert body["document_ids"] == [doc["id"]]
    assert body["employee_count"] == 1
    assert body["document_count"] == 1


def test_document_detail_exposes_external_users(
    client, db, seeded_company, sop_admin_headers
):
    type_ = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_["id"])
    _emp, user = _make_employee_with_user(db, seeded_company)

    # No external users initially.
    r0 = client.get(f"/sop_tracker/documents/{doc['id']}", headers=sop_admin_headers)
    assert r0.status_code == 200, r0.text
    assert r0.json()["external_users"] == []

    # Assign one external reader, then re-fetch the document detail.
    r1 = client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": [str(user.id)]},
        headers=sop_admin_headers,
    )
    assert r1.status_code == 200, r1.text

    r2 = client.get(f"/sop_tracker/documents/{doc['id']}", headers=sop_admin_headers)
    assert r2.status_code == 200, r2.text
    external = r2.json()["external_users"]
    assert [u["id"] for u in external] == [str(user.id)]
    assert external[0]["email"] == user.email
