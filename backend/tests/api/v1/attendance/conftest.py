"""Attendance test tenants, role users and a class with students.

The school calendar comes from the school tests' ``setup`` (2025/26 current,
three terms; Primary 3A this year), and "today" is pinned to the same
Thursday, 15 Jan 2026, in Term 2. Every role is a real security-group user
whose school companion group is synced the way an administrator's grant
would sync it, never an admin.
"""

import uuid

import pytest

from tests.api.v1.school import conftest as school_conftest
from tests.helpers.users import bearer_for_email, create_verified_user

# The school tests' tenant, calendar and pinned "today", shared as fixtures.
TODAY = school_conftest.TODAY
fixed_today = school_conftest.fixed_today
school = school_conftest.school
manager = school_conftest.manager
setup = school_conftest.setup
new_student = school_conftest.new_student
post = school_conftest.post
thread = school_conftest.thread
A = "/attendance"


@pytest.fixture(autouse=True)
def fixed_attendance_today(monkeypatch):
    from api.v1.attendance.services import common

    monkeypatch.setattr(common, "company_today", lambda db, company_id: TODAY)


def make_att_user(db, company, group: str | None, teacher_of: str | None = None):
    """A user in ``group``; with ``teacher_of`` ("Efua Sarpong") also an HR
    employee of that name on their sign-in and a School teacher record."""
    from api.v1.hr.models import Employee, EmploymentType
    from api.v1.school.models import SchTeacher
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.security_groups.services import sync_companion_groups
    from api.v1.users.models import User

    email = f"att_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, company_id=company.id)
    if group is not None:
        row = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == "attendance", SecurityGroup.name == group)
            .first()
        )
        assert row is not None, f"(attendance, {group}) should be synced at startup"
        db.add(UserGroup(user_id=user.id, group_id=row.id, company_id=company.id))
        db.flush()
        sync_companion_groups(db, db.get(User, user.id))
    out = {"headers": bearer_for_email(email), "id": str(user.id), "teacher_id": None}
    if teacher_of is not None:
        first, _, last = teacher_of.partition(" ")
        emp = Employee(
            company_id=company.id,
            first_name=first,
            last_name=last or "Teacher",
            employment_type=EmploymentType.full_time,
            employee_number=f"E{uuid.uuid4().hex[:6]}",
            user_id=user.id,
        )
        db.add(emp)
        db.flush()
        row = SchTeacher(company_id=company.id, employee_id=emp.id)
        db.add(row)
        db.flush()
        out["teacher_id"] = str(row.id)
    db.commit()
    return out


@pytest.fixture
def att_manager(db, school):
    return make_att_user(db, school, "Attendance Manager")


@pytest.fixture
def teacher(db, school):
    return make_att_user(db, school, "Attendance User")


@pytest.fixture
def att_viewer(db, school):
    return make_att_user(db, school, "Attendance Viewer")


@pytest.fixture
def att_outsider(db, school):
    """Same tenant, no attendance group (and so no school companion)."""
    return make_att_user(db, school, None)


@pytest.fixture
def p3a(client, manager, setup):
    """Primary 3A (this year) with room for everyone, and three students in
    it since the first day of the year: Kofi Mensah, Ama Owusu, Yaw Boateng."""
    h = manager["headers"]
    class_id = setup["p3a"]["id"]
    r = client.patch(f"/school/classes/{class_id}", headers=h, json={"capacity": 40})
    assert r.status_code == 200, r.text
    kids = {}
    for first, last in (("Kofi", "Mensah"), ("Ama", "Owusu"), ("Yaw", "Boateng")):
        kids[first] = new_student(
            client,
            h,
            first_name=first,
            last_name=last,
            class_id=class_id,
            admission_date="2025-09-01",
        )
    return {"id": class_id, "kids": kids}


@pytest.fixture
def p3b(client, manager, setup):
    return post(
        client,
        manager["headers"],
        "/classes",
        {
            "name": "Primary 3B",
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": setup["p3"]["id"],
        },
    )


# ── API shortcuts ─────────────────────────────────────────────────────────────


def get_sheet(client, headers, class_id, day, status=200):
    r = client.get(
        f"{A}/sheet", headers=headers, params={"class_id": class_id, "date": day}
    )
    assert r.status_code == status, r.text
    return r.json()


def save_sheet(client, headers, class_id, day, lines, notes=None, status=200):
    body = {"lines": lines}
    if notes is not None:
        body["notes"] = notes
    r = client.put(
        f"{A}/sheet",
        headers=headers,
        params={"class_id": class_id, "date": day},
        json=body,
    )
    assert r.status_code == status, r.text
    return r.json()


def marks(kids, **statuses):
    """Lines for every kid: ``marks(kids, Kofi="absent")``; a value may be a
    dict of extra line fields with ``status``."""
    lines = []
    for first, kid in kids.items():
        value = statuses.get(first, "present")
        line = {"student_id": kid["id"]}
        line.update(value if isinstance(value, dict) else {"status": value})
        lines.append(line)
    return lines
