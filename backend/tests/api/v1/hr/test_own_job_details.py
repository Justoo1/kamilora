"""Nobody edits the Job & Position tab on their own employee record.

Job title, position, department, manager, employment type, status, work
contact, scheduling limits and the job description are the organisation's
record of the employee — HR changes them, never the employee, whatever HR
permissions that employee happens to hold. Their own personal details stay
editable, and the edit form (which sends every field) still saves as long as
the locked fields are unchanged.
"""

import uuid

import pytest

from .test_handson_crud import _register_training_user


@pytest.fixture
def hr_user_with_own_record(client, db, seeded_company):
    """An HR user holding every employee/training write role, who is also an
    employee themselves. Returns (headers, employee)."""
    headers, _user, employee = _register_training_user(
        client,
        db,
        seeded_company,
        "Training Admin",
        link_employee=True,
        extra_groups=[("hr_employees", "Employee Admin")],
    )
    employee.job_title = "Technician"
    db.commit()
    return headers, employee


def _put(client, headers, employee_id, body):
    return client.put(f"/hr/employees/{employee_id}", json=body, headers=headers)


@pytest.mark.parametrize(
    "field,value",
    [
        ("job_title", "Study Director"),
        ("work_phone", "555-0100"),
        ("employment_type", "contractor"),
        ("max_daily_hours", 4),
    ],
)
def test_cannot_change_own_job_details(client, hr_user_with_own_record, field, value):
    headers, employee = hr_user_with_own_record
    resp = _put(client, headers, employee.id, {field: value})
    assert resp.status_code == 403, resp.text
    assert "Ask HR" in resp.text


def test_cannot_change_own_position_or_department(
    client, db, hr_user_with_own_record, seeded_company
):
    from api.v1.hr.models import Department, JobPosition

    headers, employee = hr_user_with_own_record
    position = JobPosition(
        company_id=seeded_company.id, name=f"Pos {uuid.uuid4().hex[:6]}"
    )
    department = Department(
        company_id=seeded_company.id, name=f"Dept {uuid.uuid4().hex[:6]}"
    )
    db.add_all([position, department])
    db.commit()

    for body in (
        {"job_position_id": str(position.id)},
        {"department_id": str(department.id)},
    ):
        resp = _put(client, headers, employee.id, body)
        assert resp.status_code == 403, resp.text


def test_own_personal_details_still_save_with_the_full_form(
    client, hr_user_with_own_record
):
    """The page sends every field on save; unchanged job fields are fine."""
    headers, employee = hr_user_with_own_record
    resp = _put(
        client,
        headers,
        employee.id,
        {
            "first_name": employee.first_name,
            "last_name": employee.last_name,
            "job_title": "Technician",
            "employment_type": "full_time",
            "status": "active",
            "work_phone": None,
            "notes": "Updated my own summary.",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["notes"] == "Updated my own summary."


def test_hr_can_still_change_someone_elses_job_details(
    client, db, hr_user_with_own_record, seeded_company
):
    from .test_handson_crud import _employee

    headers, _own = hr_user_with_own_record
    colleague = _employee(db, seeded_company.id)
    resp = _put(client, headers, colleague.id, {"job_title": "Study Director"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["job_title"] == "Study Director"


def test_cannot_edit_own_job_description(client, hr_user_with_own_record):
    headers, employee = hr_user_with_own_record
    resp = client.put(
        f"/hr/employees/{employee.id}/job-description",
        json={"job_description": "I wrote my own."},
        headers=headers,
    )
    assert resp.status_code == 403, resp.text
