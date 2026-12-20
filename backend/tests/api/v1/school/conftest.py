"""School test tenants and role users.

Every test gets its own company: academic years may not overlap within a
school and only one is current, so tests sharing a tenant would trip over
each other's calendars. Every role is a real security-group user, never an
admin (who bypasses every check and so proves nothing).
"""

import uuid
from datetime import date

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user

# The school calendar the tests build is fixed (2025/26 is the current year),
# so "today" is pinned inside it: Term 2 of 2025/26. Otherwise defaults that
# come from today (admission date, enrollment start) drift out of the year as
# the real calendar moves on.
TODAY = date(2026, 1, 15)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    from api.v1.school import bulk_import
    from api.v1.school.services import (
        closures,
        enrollments,
        id_cards,
        offline,
        profile,
        students,
        teachers,
        timetable,
        timetable_generate,
        year_end,
        years,
    )

    for module in (
        bulk_import,
        closures,
        enrollments,
        id_cards,
        offline,
        profile,
        students,
        teachers,
        timetable,
        timetable_generate,
        year_end,
        years,
    ):
        monkeypatch.setattr(module, "company_today", lambda db, company_id: TODAY)


@pytest.fixture
def school(db):
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company

    company = Company(
        id=uuid.uuid4(),
        company_name=f"School {uuid.uuid4().hex[:6]}",
        timezone="Africa/Accra",
        default_currency="GHS",
    )
    db.add(company)
    db.flush()
    seed_sequences_for_company(db, company.id)
    db.commit()
    db.refresh(company)
    return company


def make_user(db, company, group: str | None):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"sch_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, company_id=company.id)
    if group is not None:
        row = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == "school", SecurityGroup.name == group)
            .first()
        )
        assert row is not None, f"(school, {group}) should be synced at startup"
        db.add(UserGroup(user_id=user.id, group_id=row.id, company_id=company.id))
    db.commit()
    return {"headers": bearer_for_email(email), "id": str(user.id)}


@pytest.fixture
def manager(db, school):
    return make_user(db, school, "School Manager")


@pytest.fixture
def registrar(db, school):
    return make_user(db, school, "School User")


@pytest.fixture
def viewer(db, school):
    return make_user(db, school, "School Viewer")


@pytest.fixture
def outsider(db, school):
    """Same tenant, no school group at all."""
    return make_user(db, school, None)


@pytest.fixture
def employee(db, school):
    from api.v1.hr.models import Employee, EmploymentType

    def _make(first="Kwame", last="Asante"):
        emp = Employee(
            company_id=school.id,
            first_name=first,
            last_name=last,
            employment_type=EmploymentType.full_time,
            employee_number=f"E{uuid.uuid4().hex[:5]}",
        )
        db.add(emp)
        db.commit()
        db.refresh(emp)
        return emp

    return _make


# ── API shortcuts ─────────────────────────────────────────────────────────────

S = "/school"


def post(client, headers, path, body, status=201):
    r = client.post(f"{S}{path}", headers=headers, json=body)
    assert r.status_code == status, r.text
    return r.json() if r.content else None


@pytest.fixture
def setup(client, manager):
    """A current year 2025/26 with three terms, a next year, two grade levels,
    and one class in each year. Returns the ids by name."""

    def _year(name, start, end, current=False, terms=()):
        return post(
            client,
            manager["headers"],
            "/academic-years",
            {
                "name": name,
                "start_date": start,
                "end_date": end,
                "is_current": current,
                "terms": list(terms),
            },
        )

    this_year = _year(
        "2025/26",
        "2025-09-01",
        "2026-07-31",
        current=True,
        terms=[
            {
                "name": "Term 1",
                "sequence": 1,
                "start_date": "2025-09-01",
                "end_date": "2025-12-15",
            },
            {
                "name": "Term 2",
                "sequence": 2,
                "start_date": "2026-01-05",
                "end_date": "2026-04-01",
            },
            {
                "name": "Term 3",
                "sequence": 3,
                "start_date": "2026-04-20",
                "end_date": "2026-07-31",
            },
        ],
    )
    next_year = _year("2026/27", "2026-09-01", "2027-07-31")
    p3 = post(
        client,
        manager["headers"],
        "/grade-levels",
        {"name": "Primary 3", "sequence": 30},
    )
    p4 = post(
        client,
        manager["headers"],
        "/grade-levels",
        {"name": "Primary 4", "sequence": 40},
    )
    p3a = post(
        client,
        manager["headers"],
        "/classes",
        {
            "name": "Primary 3A",
            "academic_year_id": this_year["id"],
            "grade_level_id": p3["id"],
            "capacity": 3,
        },
    )
    p4a = post(
        client,
        manager["headers"],
        "/classes",
        {
            "name": "Primary 4A",
            "academic_year_id": next_year["id"],
            "grade_level_id": p4["id"],
        },
    )
    p3a_next = post(
        client,
        manager["headers"],
        "/classes",
        {
            "name": "Primary 3A",
            "academic_year_id": next_year["id"],
            "grade_level_id": p3["id"],
        },
    )
    return {
        "this_year": this_year,
        "next_year": next_year,
        "p3": p3,
        "p4": p4,
        "p3a": p3a,
        "p4a": p4a,
        "p3a_next": p3a_next,
    }


def new_student(client, headers, **overrides):
    body = {"first_name": "Ama", "last_name": f"Mensah{uuid.uuid4().hex[:4]}"}
    body.update(overrides)
    return post(client, headers, "/students", body)


def thread(client, headers, res_model, res_id):
    r = client.get(f"/chatter/{res_model}/{res_id}/messages", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    items = body["items"] if isinstance(body, dict) and "items" in body else body
    return (
        "\n".join(m.get("body") or "" for m in items)
        + "\n"
        + "\n".join(
            f"{t.get('field_label') or t.get('field')}: {t.get('old_value')} -> {t.get('new_value')}"
            for m in items
            for t in (m.get("tracking_values") or [])
        )
    )
