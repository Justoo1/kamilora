"""Job Function — ported from the legacy Odoo organizational-chart addon.

An employee's job function (free text) and Job Function Manager (a reporting
line separate from their manager) draw the org chart's Job Function view:
everyone with a function, under their Job Function Manager, or under the top
of the organisation when that is unset or has no function itself.
"""

import uuid
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from api.v1.hr.schemas import OrgChartEmployee, OrgChartVariant
from api.v1.hr.services import _reconcile_saved_layout

from .test_handson_crud import _employee, _register_training_user


def _emp(id_, name, *, manager=None, function=None, function_manager=None):
    return OrgChartEmployee(
        id=id_,
        name=name,
        job_title=None,
        avatar=None,
        manager_id=manager,
        department_name=None,
        job_function=function,
        job_function_manager_id=function_manager,
    )


def _chart(employees, records=None):
    result = _reconcile_saved_layout(
        records or [], employees, OrgChartVariant.job_function
    )
    nodes = {r["id"]: r for r in result if "from" not in r}
    edges = {(r["from"], r["to"]) for r in result if "from" in r}
    return nodes, edges


# ── How the chart is drawn ───────────────────────────────────────────────────


class TestJobFunctionChart:
    ROSTER = [
        _emp("ceo", "The CEO", function="President"),
        _emp("sd", "Sam Director", manager="ceo", function="Study Director"),
        _emp(
            "tech",
            "Tia Tech",
            manager="sd",
            function="Lab Technician",
            function_manager="sd",
        ),
        _emp("plain", "Pat Plain", manager="ceo"),  # no job function
    ]

    def test_only_employees_with_a_function_appear(self):
        nodes, _edges = _chart(self.ROSTER)
        assert set(nodes) == {"ceo", "sd", "tech"}

    def test_cards_read_function_then_name(self):
        nodes, _edges = _chart(self.ROSTER)
        assert nodes["tech"]["text"] == "Lab Technician\nTia Tech"

    def test_lines_follow_the_job_function_manager(self):
        _nodes, edges = _chart(self.ROSTER)
        assert ("sd", "tech") in edges

    def test_no_function_manager_hangs_under_the_top(self):
        _nodes, edges = _chart(self.ROSTER)
        assert ("ceo", "sd") in edges

    def test_a_function_manager_without_a_function_falls_back_to_the_top(self):
        roster = [
            _emp("ceo", "The CEO", function="President"),
            _emp("plain", "Pat Plain", manager="ceo"),
            _emp(
                "qa",
                "Quinn QA",
                manager="ceo",
                function="QA Auditor",
                function_manager="plain",
            ),
        ]
        nodes, edges = _chart(roster)
        assert "plain" not in nodes
        assert ("ceo", "qa") in edges

    def test_the_top_always_appears_so_the_chart_is_one_tree(self):
        roster = [
            _emp("ceo", "The CEO"),  # no function of their own
            _emp("a", "Ada", manager="ceo", function="Archivist"),
            _emp("b", "Ben", manager="ceo", function="Vet"),
        ]
        nodes, edges = _chart(roster)
        assert set(nodes) == {"ceo", "a", "b"}
        assert edges == {("ceo", "a"), ("ceo", "b")}

    def test_saved_positions_are_kept_and_text_refreshed(self):
        saved = [
            {"id": "ceo", "text": "old", "x": 10, "y": 20},
            {"id": "sd", "text": "old", "x": 30, "y": 140},
        ]
        nodes, _edges = _chart(self.ROSTER, saved)
        assert (nodes["sd"]["x"], nodes["sd"]["y"]) == (30, 140)
        assert nodes["sd"]["text"] == "Study Director\nSam Director"


# ── The fields on an employee ────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _no_email():
    with patch("tasks.email.send_email_task.delay"):
        yield


def _put(client, headers, employee_id, body):
    return client.put(f"/hr/employees/{employee_id}", json=body, headers=headers)


class TestJobFunctionFields:
    def test_set_and_read_back(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        boss = _employee(db, isolated_hr_company.id)
        emp = _employee(db, isolated_hr_company.id)
        resp = _put(
            client,
            isolated_hr_admin_headers,
            emp.id,
            {
                "job_function": "  Study Director  ",
                "job_function_manager_id": str(boss.id),
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["job_function"] == "Study Director"
        assert body["job_function_manager_id"] == str(boss.id)
        assert body["job_function_manager"]["id"] == str(boss.id)

    def test_cannot_be_your_own_function_manager(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        emp = _employee(db, isolated_hr_company.id)
        resp = _put(
            client,
            isolated_hr_admin_headers,
            emp.id,
            {"job_function_manager_id": str(emp.id)},
        )
        assert resp.status_code == 422, resp.text
        assert "job_function_manager_id" in resp.json()["details"]["fields"]

    def test_the_function_line_cannot_loop(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        a = _employee(db, isolated_hr_company.id)
        b = _employee(db, isolated_hr_company.id)
        assert (
            _put(
                client,
                isolated_hr_admin_headers,
                b.id,
                {"job_function_manager_id": str(a.id)},
            ).status_code
            == 200
        )
        resp = _put(
            client,
            isolated_hr_admin_headers,
            a.id,
            {"job_function_manager_id": str(b.id)},
        )
        assert resp.status_code == 422, resp.text
        assert "loop" in resp.text

    def test_function_manager_must_be_active(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        from api.v1.hr.models import EmployeeStatus

        gone = _employee(db, isolated_hr_company.id)
        gone.status = EmployeeStatus.inactive
        db.commit()
        emp = _employee(db, isolated_hr_company.id)
        resp = _put(
            client,
            isolated_hr_admin_headers,
            emp.id,
            {"job_function_manager_id": str(gone.id)},
        )
        assert resp.status_code == 422, resp.text

    def test_deactivating_a_function_manager_releases_their_reports(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        boss = _employee(db, isolated_hr_company.id)
        emp = _employee(db, isolated_hr_company.id)
        _put(
            client,
            isolated_hr_admin_headers,
            emp.id,
            {"job_function_manager_id": str(boss.id)},
        )

        resp = client.delete(
            f"/hr/employees/{boss.id}", headers=isolated_hr_admin_headers
        )
        assert resp.status_code == 200, resp.text
        db.refresh(emp)
        assert emp.job_function_manager_id is None

    def test_changes_are_logged_on_the_employee(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        from api.v1.chatter.models import Message, MessageTrackingValue

        emp = _employee(db, isolated_hr_company.id)
        _put(client, isolated_hr_admin_headers, emp.id, {"job_function": "Archivist"})
        labels = {
            v.field_label
            for v in db.query(MessageTrackingValue)
            .join(Message, Message.id == MessageTrackingValue.message_id)
            .filter(Message.res_model == "employees", Message.res_id == emp.id)
        }
        assert "Job Function" in labels

    def test_nobody_sets_their_own_job_function(self, client, db, seeded_company):
        headers, _user, own = _register_training_user(
            client,
            db,
            seeded_company,
            "Training Admin",
            link_employee=True,
            extra_groups=[("hr_employees", "Employee Admin")],
        )
        resp = _put(client, headers, own.id, {"job_function": "CEO, obviously"})
        assert resp.status_code == 403, resp.text


class TestJobFunctionChangesTheSignedChart:
    def _sign(self, db, company_id):
        from api.v1.hr.models import HrOrgChartSignature

        row = HrOrgChartSignature(
            company_id=company_id,
            signed_at=datetime.now(UTC),
            signature="data:image/png;base64,aGVsbG8=",
        )
        db.add(row)
        db.commit()

    def _signed(self, client, headers):
        return client.get("/hr/org-chart/signature", headers=headers).json()["signed"]

    @pytest.mark.parametrize("field", ["job_function", "job_function_manager_id"])
    def test_changing_it_voids_the_org_chart_signature(
        self, field, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        boss = _employee(db, isolated_hr_company.id)
        emp = _employee(db, isolated_hr_company.id)
        self._sign(db, isolated_hr_company.id)
        assert self._signed(client, isolated_hr_admin_headers)

        value = "Study Director" if field == "job_function" else str(boss.id)
        assert (
            _put(client, isolated_hr_admin_headers, emp.id, {field: value}).status_code
            == 200
        )
        assert not self._signed(client, isolated_hr_admin_headers)

    def test_saving_the_unchanged_form_keeps_the_signature(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        emp = _employee(db, isolated_hr_company.id)
        self._sign(db, isolated_hr_company.id)
        resp = _put(
            client,
            isolated_hr_admin_headers,
            emp.id,
            {"job_function": None, "notes": f"unrelated {uuid.uuid4().hex[:4]}"},
        )
        assert resp.status_code == 200, resp.text
        assert self._signed(client, isolated_hr_admin_headers)


class TestJobFunctionChartEndpoint:
    def test_saved_layout_reconciles_against_live_functions(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        ceo = _employee(db, isolated_hr_company.id)
        sd = _employee(db, isolated_hr_company.id)
        sd.manager_id = ceo.id
        sd.job_function = "Study Director"
        db.commit()

        resp = client.put(
            "/hr/org-chart?variant=job_function",
            json={"records": [{"id": str(ceo.id), "text": "x", "x": 0, "y": 0}]},
            headers=isolated_hr_admin_headers,
        )
        assert resp.status_code == 200, resp.text

        body = client.get(
            "/hr/org-chart?variant=job_function", headers=isolated_hr_admin_headers
        ).json()
        nodes = {r["id"] for r in body["records"] if "from" not in r}
        edges = {(r["from"], r["to"]) for r in body["records"] if "from" in r}
        assert nodes >= {str(ceo.id), str(sd.id)}
        assert (str(ceo.id), str(sd.id)) in edges
        # Kept apart from the standard chart's saved layout.
        standard = client.get(
            "/hr/org-chart?variant=standard", headers=isolated_hr_admin_headers
        ).json()
        assert standard["records"] is None
