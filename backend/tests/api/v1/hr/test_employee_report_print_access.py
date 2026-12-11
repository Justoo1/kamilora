"""Who may print the Employees kanban card's reports for ANOTHER employee.

The card's links — SOPs Read, Hands-on Training, Training Sessions Attended,
Job Description, CV, Curriculum — open for any employee to:
  - anyone linked to an active employee record in the company (no HR or SOP
    group needed), and
  - an External User (users / "External User"), who has no employee record.
Anyone else keeps the old rule: their own record, or a training/curriculum
(or, for SOPs Read, `manage_readings`) grant. `/hr/employees/report-access`
answers the same question for the card, so it shows the links exactly when
they will work.
"""

from api.v1.hr.models import EmployeeStatus

from .test_handson_crud import _employee
from .test_training_rbac import _register_with_groups

REPORT_PATHS = (
    "/hr/employees/{id}/handson/report",
    "/hr/employees/{id}/sessions/report",
    "/hr/employees/{id}/cv/report",
    "/hr/employees/{id}/job-description/report",
    "/hr/employees/{id}/curriculum/report",
    "/sop_tracker/reports/sop-read/{id}/pdf",
)

EXTERNAL_USER = [("users", "External User")]
INTERNAL_USER = [("users", "Internal User")]


def _statuses(client, headers, employee_id):
    return {
        path: client.get(path.format(id=employee_id), headers=headers).status_code
        for path in REPORT_PATHS
    }


def _can_print(client, headers):
    resp = client.get("/hr/employees/report-access", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["can_print"]


class TestEmployeeReportPrintAccess:
    def test_linked_employee_prints_any_employees_reports(
        self, client, db, seeded_company
    ):
        # Linked to an employee record, and no HR / SOP group at all.
        headers, _u, _e = _register_with_groups(
            client, db, seeded_company, [], link_employee=True
        )
        other = _employee(db, seeded_company.id)

        assert _statuses(client, headers, other.id) == dict.fromkeys(REPORT_PATHS, 200)
        assert _can_print(client, headers) is True

    def test_external_user_prints_without_an_employee_record(
        self, client, db, seeded_company
    ):
        headers, _u, _e = _register_with_groups(
            client, db, seeded_company, EXTERNAL_USER
        )
        other = _employee(db, seeded_company.id)

        assert _statuses(client, headers, other.id) == dict.fromkeys(REPORT_PATHS, 200)
        assert _can_print(client, headers) is True

    def test_unlinked_internal_user_is_refused(self, client, db, seeded_company):
        headers, _u, _e = _register_with_groups(
            client, db, seeded_company, INTERNAL_USER
        )
        other = _employee(db, seeded_company.id)

        assert _statuses(client, headers, other.id) == dict.fromkeys(REPORT_PATHS, 403)
        assert _can_print(client, headers) is False

    def test_inactive_employee_loses_access_to_others_but_keeps_own(
        self, client, db, seeded_company
    ):
        headers, _u, own = _register_with_groups(
            client, db, seeded_company, [], link_employee=True
        )
        own.status = EmployeeStatus.inactive
        db.commit()
        other = _employee(db, seeded_company.id)

        assert _statuses(client, headers, other.id) == dict.fromkeys(REPORT_PATHS, 403)
        assert _statuses(client, headers, own.id) == dict.fromkeys(REPORT_PATHS, 200)
        assert _can_print(client, headers) is False

    def test_training_reader_still_prints_without_a_link(
        self, client, db, seeded_company
    ):
        # The old grant path is untouched for the HR reports.
        headers, _u, _e = _register_with_groups(
            client, db, seeded_company, [("hr_training", "Training Manager")]
        )
        other = _employee(db, seeded_company.id)

        statuses = _statuses(client, headers, other.id)
        assert all(
            code == 200 for path, code in statuses.items() if path.startswith("/hr/")
        ), statuses
