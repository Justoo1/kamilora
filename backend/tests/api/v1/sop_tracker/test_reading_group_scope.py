"""Reading groups must not assign what the member cannot read.

Reading groups are employee-based and used to ignore SOP roles entirely, so an
external reviewer sitting in a group of business procedures was handed readings
for documents they can never open. Those rows are invisible to the reader and
grant nothing — but they are `active`, and the compliance report counts active
unread rows. The result is a FALSE AUDIT FINDING: someone reported as failing to
read an SOP they were never permitted to open.

So the guard is at creation, the skip is reported rather than silent, and both
audit surfaces filter defensively — the report is the artefact an auditor reads,
and it must not depend on every upstream path having behaved.
"""

import uuid

from api.v1.hr.models import Employee, EmploymentType
from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.sop_tracker.models import Reading, sop_reading_group_employees
from api.v1.users.models import User
from core.security import hash_password
from tests.api.v1.sop_tracker.conftest import chatter_messages
from tests.api.v1.sop_tracker.test_scoped_reader_access import (
    _approved_version,
    _create_doc,
    _create_type,
)


def _employee_with_role(db, company, role: str | None, slug: str):
    """An Employee whose linked user holds `role` (or no SOP group at all)."""
    suffix = uuid.uuid4().hex[:8]
    user = User(
        id=uuid.uuid4(),
        email=f"rgs_{slug}_{suffix}@test.com",
        password=hash_password("x"),
        company_id=company.id,
        email_verified=True,
        active=True,
    )
    db.add(user)
    db.flush()
    if role:
        g = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == "sop_tracker", SecurityGroup.name == role)
            .first()
        )
        assert g is not None, role
        db.add(UserGroup(user_id=user.id, group_id=g.id, company_id=company.id))
    emp = Employee(
        id=uuid.uuid4(),
        company_id=company.id,
        first_name=f"Rg{suffix[:3]}",
        last_name=slug.title(),
        employment_type=EmploymentType.full_time,
        user_id=user.id,
    )
    db.add(emp)
    db.commit()
    return emp, user


def _group(client, headers):
    r = client.post(
        "/sop_tracker/reading_groups/",
        json={"name": f"RGS {uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _attach_docs(client, headers, group_id, doc_ids):
    r = client.post(
        f"/sop_tracker/reading_groups/{group_id}/documents",
        json={"document_ids": doc_ids},
        headers=headers,
    )
    assert r.status_code == 200, r.text


def _attach_employees(client, headers, group_id, emp_ids):
    r = client.post(
        f"/sop_tracker/reading_groups/{group_id}/employees",
        json={"employee_ids": emp_ids},
        headers=headers,
    )
    assert r.status_code == 200, r.text


def _readings(db, user_id):
    return (
        db.query(Reading)
        .filter(Reading.user_id == user_id, Reading.active.is_(True))
        .all()
    )


# ── Adding a member ─────────────────────────────────────────────────────────


def test_adding_an_out_of_scope_member_assigns_nothing(
    client, db, seeded_company, sop_super_user_headers
):
    """The reported shape: an external reviewer in a group of business
    procedures. They can never open an internal document, so no reading."""
    internal_type = _create_type(client, sop_super_user_headers, is_internal=True)
    doc = _create_doc(client, sop_super_user_headers, internal_type["id"])
    _approved_version(client, sop_super_user_headers, doc["id"])

    group = _group(client, sop_super_user_headers)
    _attach_docs(client, sop_super_user_headers, group["id"], [doc["id"]])

    emp, user = _employee_with_role(
        db, seeded_company, "Document Reader External", "ext"
    )
    _attach_employees(client, sop_super_user_headers, group["id"], [str(emp.id)])

    assert _readings(db, user.id) == [], (
        "assigned a reading the member's role can never discharge"
    )


def test_the_skip_is_reported_on_the_group(
    client, db, seeded_company, sop_super_user_headers
):
    """Silent skipping would trade a false audit finding for an invisible one —
    the administrator would believe the group is fully covered."""
    internal_type = _create_type(client, sop_super_user_headers, is_internal=True)
    doc = _create_doc(client, sop_super_user_headers, internal_type["id"])
    _approved_version(client, sop_super_user_headers, doc["id"])

    group = _group(client, sop_super_user_headers)
    _attach_docs(client, sop_super_user_headers, group["id"], [doc["id"]])
    emp, _user = _employee_with_role(
        db, seeded_company, "Document Reader External", "ext2"
    )
    _attach_employees(client, sop_super_user_headers, group["id"], [str(emp.id)])

    notes = chatter_messages(
        db,
        res_model="sop_reading_groups",
        res_id=uuid.UUID(group["id"]),
        body_contains="not given readings",
    )
    assert notes, "nothing recorded which members were skipped"


def test_a_member_with_no_sop_role_is_reported_distinctly(
    client, db, seeded_company, sop_super_user_headers
):
    """Two reasons, kept apart: no SOP role at all is almost always an
    administrator's mistake, while a role that merely does not cover this
    document is legitimate in a mixed group."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _approved_version(client, sop_super_user_headers, doc["id"])

    group = _group(client, sop_super_user_headers)
    _attach_docs(client, sop_super_user_headers, group["id"], [doc["id"]])
    emp, user = _employee_with_role(db, seeded_company, None, "norole")
    _attach_employees(client, sop_super_user_headers, group["id"], [str(emp.id)])

    assert _readings(db, user.id) == []
    notes = chatter_messages(
        db,
        res_model="sop_reading_groups",
        res_id=uuid.UUID(group["id"]),
        body_contains="has no SOP role",
    )
    assert notes, "a member with no SOP role at all was skipped silently"


def test_an_in_scope_member_is_still_assigned(
    client, db, seeded_company, sop_super_user_headers
):
    """The guard must not stop reading groups doing their job."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=True)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    _approved_version(client, sop_super_user_headers, doc["id"])

    group = _group(client, sop_super_user_headers)
    _attach_docs(client, sop_super_user_headers, group["id"], [doc["id"]])
    emp, user = _employee_with_role(db, seeded_company, "Document User", "broad")
    _attach_employees(client, sop_super_user_headers, group["id"], [str(emp.id)])

    assert len(_readings(db, user.id)) == 1


# ── Adding a document ───────────────────────────────────────────────────────


def test_adding_a_document_skips_only_the_members_who_cannot_read_it(
    client, db, seeded_company, sop_super_user_headers
):
    """A mixed group is the normal case. Adding a document must serve the
    members who can read it rather than failing the whole request."""
    group = _group(client, sop_super_user_headers)
    broad_emp, broad_user = _employee_with_role(
        db, seeded_company, "Document User", "mixbroad"
    )
    ext_emp, ext_user = _employee_with_role(
        db, seeded_company, "Document Reader External", "mixext"
    )
    _attach_employees(
        client,
        sop_super_user_headers,
        group["id"],
        [str(broad_emp.id), str(ext_emp.id)],
    )

    internal_type = _create_type(client, sop_super_user_headers, is_internal=True)
    doc = _create_doc(client, sop_super_user_headers, internal_type["id"])
    _approved_version(client, sop_super_user_headers, doc["id"])
    _attach_docs(client, sop_super_user_headers, group["id"], [doc["id"]])

    assert len(_readings(db, broad_user.id)) == 1, "the broad reader lost their work"
    assert _readings(db, ext_user.id) == [], "the external reviewer was assigned it"


# ── Approval ────────────────────────────────────────────────────────────────


def test_approval_skips_group_members_who_cannot_read_the_document(
    client, db, seeded_company, sop_super_user_headers
):
    """The third creation path. Approval fans out to every group member, and
    only the external-users branch used to check anything."""
    internal_type = _create_type(client, sop_super_user_headers, is_internal=True)
    doc = _create_doc(client, sop_super_user_headers, internal_type["id"])

    group = _group(client, sop_super_user_headers)
    _attach_docs(client, sop_super_user_headers, group["id"], [doc["id"]])
    ext_emp, ext_user = _employee_with_role(
        db, seeded_company, "Document Reader External", "apprext"
    )
    broad_emp, broad_user = _employee_with_role(
        db, seeded_company, "Document User", "apprbroad"
    )
    db.execute(
        sop_reading_group_employees.insert(),
        [
            {"reading_group_id": uuid.UUID(group["id"]), "employee_id": ext_emp.id},
            {"reading_group_id": uuid.UUID(group["id"]), "employee_id": broad_emp.id},
        ],
    )
    db.commit()

    # Approving is what fans the readings out.
    _approved_version(client, sop_super_user_headers, doc["id"])

    assert _readings(db, ext_user.id) == []
    assert len(_readings(db, broad_user.id)) == 1


# ── The audit surfaces ──────────────────────────────────────────────────────


def test_compliance_report_never_counts_an_undischargeable_reading(
    client, db, seeded_company, sop_super_user_headers
):
    """The report is the audit artefact. Even if a stale row reaches the
    database by some path we have not hooked, it must not appear here — being
    reported as non-compliant with an SOP you may not open is a worse failure
    than omitting a row."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    version = _approved_version(client, sop_super_user_headers, doc["id"])
    _emp, user = _employee_with_role(
        db, seeded_company, "Document Reader External", "rep"
    )

    # Forced in directly, the way a legacy row exists.
    db.add(
        Reading(
            company_id=seeded_company.id,
            user_id=user.id,
            version_id=uuid.UUID(version["id"]),
            document_id=uuid.UUID(doc["id"]),
            version_code="Z:001:01",
            active=True,
        )
    )
    db.commit()

    r = client.get(
        "/sop_tracker/reports/reading-compliance", headers=sop_super_user_headers
    )
    assert r.status_code == 200, r.text
    assert user.id not in {uuid.UUID(i["user_id"]) for i in r.json()["items"]}, (
        "an undischargeable reading produced a false audit finding"
    )


def test_read_status_grid_never_lists_an_undischargeable_reader(
    client, db, seeded_company, sop_super_user_headers
):
    """Same reasoning: this grid is what an owner reads to see who still owes a
    signature."""
    type_ = _create_type(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc(client, sop_super_user_headers, type_["id"])
    version = _approved_version(client, sop_super_user_headers, doc["id"])
    _emp, user = _employee_with_role(
        db, seeded_company, "Document Reader External", "grid"
    )

    from api.v1.sop_tracker.models import LatestDocumentReadStatus, SopReadingStatus

    db.add(
        LatestDocumentReadStatus(
            company_id=seeded_company.id,
            user_id=user.id,
            document_id=uuid.UUID(doc["id"]),
            version_id=uuid.UUID(version["id"]),
            read_status=SopReadingStatus.unread,
        )
    )
    db.commit()

    r = client.get(
        f"/sop_tracker/documents/{doc['id']}/read-status",
        headers=sop_super_user_headers,
    )
    assert r.status_code == 200, r.text
    assert user.id not in {uuid.UUID(i["user_id"]) for i in r.json()["items"]}
