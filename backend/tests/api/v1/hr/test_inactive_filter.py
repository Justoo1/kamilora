"""Filtering the employee register for inactive employees belongs to the
Employee Inactive Viewer group alone (plus system admins) — not even Employee
Admin. Refused on the API, not only hidden on the page: Status is Inactive is
a 403, and a status filter that would bring inactive people back ("Status is
not Active") returns only active and on-leave ones. A request that doesn't
filter on status is unchanged, so reports that need a former employee (an SOP
training record) still find them."""

import json
import uuid

import pytest

from api.v1.hr.dependencies import INACTIVE_FILTER_REFUSED
from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType


def _employee(db, company_id, last_name, status):
    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name="Inactive",
        last_name=last_name,
        employment_type=EmploymentType.full_time,
        status=status,
    )
    db.add(emp)
    db.commit()
    return emp


@pytest.fixture
def roster(db, seeded_company):
    tag = f"Inact{uuid.uuid4().hex[:8]}"
    for status in EmployeeStatus:
        _employee(db, seeded_company.id, tag, status)
    return tag


def _status_filter(operator, value):
    return json.dumps(
        {
            "combinator": "and",
            "conditions": [{"field": "status", "operator": operator, "value": value}],
        }
    )


def _statuses(resp):
    assert resp.status_code == 200, resp.text
    return sorted(r["status"] for r in resp.json()["items"])


class TestWithoutTheGroup:
    @pytest.mark.parametrize("path", ["/hr/employees", "/hr/employees/summary"])
    def test_status_inactive_is_refused(self, client, hr_admin_headers, roster, path):
        resp = client.get(
            path, params={"q": roster, "status": "inactive"}, headers=hr_admin_headers
        )
        assert resp.status_code == 403
        assert resp.json()["message"] == INACTIVE_FILTER_REFUSED

    def test_custom_filter_status_is_inactive_is_refused(
        self, client, hr_admin_headers, roster
    ):
        resp = client.get(
            "/hr/employees",
            params={"q": roster, "filter": _status_filter("is", "inactive")},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 403

    def test_status_is_not_active_leaves_inactive_people_out(
        self, client, hr_admin_headers, roster
    ):
        resp = client.get(
            "/hr/employees",
            params={"q": roster, "filter": _status_filter("is_not", "active")},
            headers=hr_admin_headers,
        )
        assert _statuses(resp) == ["on_leave"]
        summary = client.get(
            "/hr/employees/summary",
            params={"q": roster, "filter": _status_filter("is_not", "active")},
            headers=hr_admin_headers,
        ).json()
        assert summary["total"] == 1

    def test_a_request_without_a_status_filter_is_unchanged(
        self, client, hr_admin_headers, roster
    ):
        resp = client.get(
            "/hr/employees", params={"q": roster}, headers=hr_admin_headers
        )
        assert _statuses(resp) == ["active", "inactive", "on_leave"]


class TestWithTheGroup:
    def test_status_inactive_lists_them(
        self, client, hr_inactive_viewer_headers, roster
    ):
        resp = client.get(
            "/hr/employees",
            params={"q": roster, "status": "inactive"},
            headers=hr_inactive_viewer_headers,
        )
        assert _statuses(resp) == ["inactive"]

    def test_custom_filter_status_is_inactive_lists_them(
        self, client, hr_inactive_viewer_headers, roster
    ):
        resp = client.get(
            "/hr/employees",
            params={"q": roster, "filter": _status_filter("is", "inactive")},
            headers=hr_inactive_viewer_headers,
        )
        assert _statuses(resp) == ["inactive"]
        summary = client.get(
            "/hr/employees/summary",
            params={"q": roster, "filter": _status_filter("is", "inactive")},
            headers=hr_inactive_viewer_headers,
        ).json()
        assert summary["total"] == 1

    def test_status_is_not_active_includes_them(
        self, client, hr_inactive_viewer_headers, roster
    ):
        resp = client.get(
            "/hr/employees",
            params={"q": roster, "filter": _status_filter("is_not", "active")},
            headers=hr_inactive_viewer_headers,
        )
        assert _statuses(resp) == ["inactive", "on_leave"]


def test_a_system_admin_may_filter_for_them(client, admin_auth_headers, roster):
    resp = client.get(
        "/hr/employees",
        params={"q": roster, "status": "inactive"},
        headers=admin_auth_headers,
    )
    assert _statuses(resp) == ["inactive"]


def test_the_group_is_its_own_grant():
    from api.v1.hr.permissions import APP_PERMISSIONS

    groups = APP_PERMISSIONS["hr_employees"]
    assert groups["Employee Inactive Viewer"] == ["view_inactive"]
    holders = [name for name, perms in groups.items() if "view_inactive" in perms]
    assert holders == ["Employee Inactive Viewer"]
