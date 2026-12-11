"""Exams test tenants, role users, and a class with subjects and students.

The school calendar comes from the school tests' ``setup`` (2025/26 current,
three terms; Primary 3A this year), and "today" is pinned to Thursday,
15 Jan 2026, in Term 2. Every role is a real security-group user (never an
admin, who bypasses every check). A teacher is an Exams User whose sign-in
is linked to an HR employee who is a school teacher, so the "own subjects"
rule can be tried.
"""

import uuid

import pytest

from tests.api.v1.school import conftest as school_conftest
from tests.helpers.users import bearer_for_email, create_verified_user

TODAY = school_conftest.TODAY
fixed_today = school_conftest.fixed_today
school = school_conftest.school
manager = school_conftest.manager
setup = school_conftest.setup
new_student = school_conftest.new_student
post = school_conftest.post
thread = school_conftest.thread
E = "/exams"


@pytest.fixture(autouse=True)
def fixed_exams_today(monkeypatch):
    from api.v1.exams.services import common

    monkeypatch.setattr(common, "company_today", lambda db, company_id: TODAY)


def make_exm_user(db, company, group: str | None, *, teacher_of=None):
    """A user in the Exams group ``group`` (None: no exams group). With
    ``teacher_of`` (a name), the user is also an HR employee who is a
    school teacher; returns its teacher id as ``teacher_id``."""
    from api.v1.hr.models import Employee, EmploymentType
    from api.v1.school.models import SchTeacher
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.security_groups.services import sync_companion_groups
    from api.v1.users.models import User

    email = f"exm_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, company_id=company.id)
    if group is not None:
        row = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == "exams", SecurityGroup.name == group)
            .first()
        )
        assert row is not None, f"(exams, {group}) should be synced at startup"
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
        teacher = SchTeacher(company_id=company.id, employee_id=emp.id)
        db.add(teacher)
        db.flush()
        out["teacher_id"] = str(teacher.id)
    db.commit()
    return out


@pytest.fixture
def exm_manager(db, school):
    return make_exm_user(db, school, "Exams Manager")


@pytest.fixture
def exm_viewer(db, school):
    return make_exm_user(db, school, "Exams Viewer")


@pytest.fixture
def maths_teacher(db, school):
    return make_exm_user(db, school, "Exams User", teacher_of="Kwame Asante")


@pytest.fixture
def english_teacher(db, school):
    return make_exm_user(db, school, "Exams User", teacher_of="Efua Sarpong")


@pytest.fixture
def exm_outsider(db, school):
    return make_exm_user(db, school, None)


def subject(client, headers, name, code, is_core=True):
    return post(
        client, headers, "/subjects", {"name": name, "code": code, "is_core": is_core}
    )


@pytest.fixture
def world(client, manager, setup, maths_teacher, english_teacher):
    """Primary 3A (2025/26) teaching Mathematics (maths_teacher), English
    (english_teacher) and French (an elective, no teacher), with Kofi Mensah,
    Ama Owusu and Yaw Boateng since the first day of the year. Ama takes
    French. Term 1 and Term 2 of 2025/26 by name."""
    h = manager["headers"]
    class_id = setup["p3a"]["id"]
    r = client.patch(f"/school/classes/{class_id}", headers=h, json={"capacity": 40})
    assert r.status_code == 200, r.text
    maths = subject(client, h, "Mathematics", "MATH")
    english = subject(client, h, "English", "ENG")
    french = subject(client, h, "French", "FRE", is_core=False)
    r = client.put(
        f"/school/classes/{class_id}/subjects",
        headers=h,
        json=[
            {"subject_id": maths["id"], "teacher_id": maths_teacher["teacher_id"]},
            {"subject_id": english["id"], "teacher_id": english_teacher["teacher_id"]},
            {"subject_id": french["id"]},
        ],
    )
    assert r.status_code == 200, r.text
    cs = {row["subject"]["name"]: row["id"] for row in r.json()["subjects"]}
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
    r = client.put(
        f"/school/classes/{class_id}/electives/{cs['French']}",
        headers=h,
        json={"student_ids": [kids["Ama"]["id"]]},
    )
    assert r.status_code == 200, r.text
    terms = {t["name"]: t["id"] for t in setup["this_year"]["terms"]}
    return {
        "class_id": class_id,
        "cs": cs,
        "subjects": {"Mathematics": maths, "English": english, "French": french},
        "kids": kids,
        "terms": terms,
        "term": terms["Term 2"],
    }


# ── API shortcuts ─────────────────────────────────────────────────────────────


def types(client, headers):
    r = client.get(f"{E}/assessment-types", headers=headers)
    assert r.status_code == 200, r.text
    return {t["name"]: t["id"] for t in r.json()}


def new_assessment(
    client, headers, cs_id, term_id, type_name, name, max_marks=100, status=201, **extra
):
    body = {
        "class_subject_id": cs_id,
        "term_id": term_id,
        "type_id": types(client, headers)[type_name],
        "name": name,
        "max_marks": max_marks,
        **extra,
    }
    r = client.post(f"{E}/assessments", headers=headers, json=body)
    assert r.status_code == status, r.text
    return r.json()


def save_scores(client, headers, cs_id, term_id, scores, status=200):
    r = client.put(
        f"{E}/sheet",
        headers=headers,
        params={"class_subject_id": cs_id, "term_id": term_id},
        json={"scores": scores},
    )
    assert r.status_code == status, r.text
    return r.json()


def get_sheet(client, headers, cs_id, term_id, status=200):
    r = client.get(
        f"{E}/sheet",
        headers=headers,
        params={"class_subject_id": cs_id, "term_id": term_id},
    )
    assert r.status_code == status, r.text
    return r.json()


def mark(assessment, student, score=None, status="scored", remark=None):
    """One score cell: ``mark(a, kid, 14)``, ``mark(a, kid, status="absent")``,
    ``mark(a, kid, status=None)`` to clear."""
    return {
        "assessment_id": assessment["id"],
        "student_id": student["id"],
        "status": status,
        "score": score if status == "scored" else None,
        "remark": remark,
    }


def broadsheet(client, headers, class_id, term_id, status=200):
    r = client.get(
        f"{E}/results/class",
        headers=headers,
        params={"class_id": class_id, "term_id": term_id},
    )
    assert r.status_code == status, r.text
    return r.json()


def fill_term(client, headers, world, cls_marks=None, exam_marks=None):
    """A class test (/20) and an end-of-term exam (/100) for Maths and
    English, French too (only Ama takes it), every score entered."""
    cls_marks = cls_marks or {"Kofi": 15, "Ama": 18, "Yaw": 10}
    exam_marks = exam_marks or {"Kofi": 60, "Ama": 80, "Yaw": 40}
    out = {}
    for subj in ("Mathematics", "English", "French"):
        cs = world["cs"][subj]
        t = new_assessment(
            client, headers, cs, world["term"], "Class test", "Test 1", 20
        )
        x = new_assessment(
            client, headers, cs, world["term"], "End of term exam", "Exam", 100
        )
        takers = ["Ama"] if subj == "French" else ["Kofi", "Ama", "Yaw"]
        cells = []
        for first in takers:
            kid = world["kids"][first]
            cells.append(mark(t, kid, cls_marks[first]))
            cells.append(mark(x, kid, exam_marks[first]))
        save_scores(client, headers, cs, world["term"], cells)
        out[subj] = {"test": t, "exam": x}
    return out
