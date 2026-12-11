"""QA common-bug rules (CLAUDE.md "QA common bugs", CB-01…CB-30) applied to HR.

Search escaping (CB-15), click-a-heading sort, near-duplicate names (CB-13),
business-key uniqueness (CB-14), date order / past-only dates (CB-01/02),
numeric bounds (CB-06/07), in-use deletes (CB-28) and trimming.
"""

import uuid
from datetime import date, timedelta

from api.v1.hr.models import Employee, EmploymentType


def _tag() -> str:
    return uuid.uuid4().hex[:8]


def _employee(db, company_id, **extra):
    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name=extra.pop("first_name", "Rule"),
        last_name=extra.pop("last_name", f"Check-{_tag()}"),
        employment_type=EmploymentType.full_time,
        **extra,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _items(resp):
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


# ── Search (CB-15) ────────────────────────────────────────────────────────────


class TestSearchEscapesWildcards:
    def test_percent_matches_only_literal_percent_departments(
        self, client, hr_admin_headers
    ):
        tag = _tag()
        plain = client.post(
            "/hr/departments", json={"name": f"Plain {tag}"}, headers=hr_admin_headers
        ).json()
        pct = client.post(
            "/hr/departments",
            json={"name": f"Hundred% {tag}"},
            headers=hr_admin_headers,
        ).json()
        rows = _items(
            client.get(
                "/hr/departments",
                params={"q": "%", "size": 100},
                headers=hr_admin_headers,
            )
        )
        ids = {r["id"] for r in rows}
        assert pct["id"] in ids
        assert plain["id"] not in ids

    def test_underscore_is_literal_in_catalog_search(self, client, hr_admin_headers):
        tag = _tag()
        a = client.post(
            "/hr/trainings", json={"name": f"GLPaB{tag}"}, headers=hr_admin_headers
        ).json()
        b = client.post(
            "/hr/trainings", json={"name": f"GLP_B{tag}"}, headers=hr_admin_headers
        ).json()
        rows = _items(
            client.get(
                "/hr/trainings",
                params={"q": f"P_B{tag}", "size": 100},
                headers=hr_admin_headers,
            )
        )
        ids = {r["id"] for r in rows}
        assert b["id"] in ids
        assert a["id"] not in ids

    def test_employee_search_matches_department_name(
        self, client, db, hr_admin_headers, seeded_company
    ):
        tag = _tag()
        dept = client.post(
            "/hr/departments",
            json={"name": f"Necropsy {tag}"},
            headers=hr_admin_headers,
        ).json()
        emp = _employee(db, seeded_company.id, department_id=uuid.UUID(dept["id"]))
        rows = _items(
            client.get(
                "/hr/employees",
                params={"q": f"necropsy {tag}", "size": 100},
                headers=hr_admin_headers,
            )
        )
        assert [r["id"] for r in rows] == [str(emp.id)]


# ── Sort ─────────────────────────────────────────────────────────────────────


class TestColumnSort:
    def test_job_titles_sort_case_insensitive_both_directions(
        self, client, hr_admin_headers
    ):
        tag = _tag()
        for name in (f"beta {tag}", f"Alpha {tag}", f"gamma {tag}"):
            r = client.post(
                "/hr/job-titles", json={"name": name}, headers=hr_admin_headers
            )
            assert r.status_code == 201, r.text

        def names(sort):
            rows = _items(
                client.get(
                    "/hr/job-titles",
                    params={"q": tag, "sort": sort, "size": 100},
                    headers=hr_admin_headers,
                )
            )
            return [r["name"] for r in rows]

        assert names("name") == [f"Alpha {tag}", f"beta {tag}", f"gamma {tag}"]
        assert names("-name") == [f"gamma {tag}", f"beta {tag}", f"Alpha {tag}"]
        # Unknown key falls back to the default order rather than erroring.
        assert names("bogus") == [f"Alpha {tag}", f"beta {tag}", f"gamma {tag}"]

    def test_employees_sort_by_employee_number_desc(
        self, client, db, hr_admin_headers, seeded_company
    ):
        tag = _tag()
        a = _employee(db, seeded_company.id, last_name=tag, employee_number=f"A-{tag}")
        b = _employee(db, seeded_company.id, last_name=tag, employee_number=f"B-{tag}")
        rows = _items(
            client.get(
                "/hr/employees",
                params={"q": tag, "sort": "-employee_number", "size": 100},
                headers=hr_admin_headers,
            )
        )
        assert [r["id"] for r in rows] == [str(b.id), str(a.id)]

    def test_departments_sort_by_headcount(
        self, client, db, hr_admin_headers, seeded_company
    ):
        tag = _tag()
        big = client.post(
            "/hr/departments", json={"name": f"Big {tag}"}, headers=hr_admin_headers
        ).json()
        small = client.post(
            "/hr/departments", json={"name": f"Small {tag}"}, headers=hr_admin_headers
        ).json()
        for _ in range(2):
            _employee(db, seeded_company.id, department_id=uuid.UUID(big["id"]))
        rows = _items(
            client.get(
                "/hr/departments",
                params={"q": tag, "sort": "-headcount", "size": 100},
                headers=hr_admin_headers,
            )
        )
        assert [r["id"] for r in rows] == [big["id"], small["id"]]


# ── Names and codes (CB-12/13/14) ────────────────────────────────────────────


class TestNearDuplicateNames:
    def test_department_name_differing_by_case_and_spaces_rejected(
        self, client, hr_admin_headers
    ):
        tag = _tag()
        first = client.post(
            "/hr/departments",
            json={"name": f"  Animal   Care {tag} "},
            headers=hr_admin_headers,
        )
        assert first.status_code == 201
        assert first.json()["name"] == f"Animal Care {tag}"
        dup = client.post(
            "/hr/departments",
            json={"name": f"animal care {tag.upper()}"},
            headers=hr_admin_headers,
        )
        assert dup.status_code == 409
        body = dup.json()
        assert "already exists" in body["message"]
        assert "name" in body["details"]["fields"]

    def test_catalog_rename_onto_existing_name_rejected(self, client, hr_admin_headers):
        tag = _tag()
        client.post(
            "/hr/species", json={"name": f"Rat {tag}"}, headers=hr_admin_headers
        )
        other = client.post(
            "/hr/species", json={"name": f"Mouse {tag}"}, headers=hr_admin_headers
        ).json()
        resp = client.put(
            f"/hr/species/{other['id']}",
            json={"name": f"RAT  {tag}"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 409
        assert resp.json()["message"] == f"A species named 'RAT {tag}' already exists."

    def test_percent_in_name_is_not_a_wildcard(self, client, hr_admin_headers):
        """The old ilike(name) uniqueness check treated '%' as a wildcard, so a
        title named '%' collided with every other title."""
        tag = _tag()
        assert (
            client.post(
                "/hr/job-titles", json={"name": f"Lead {tag}"}, headers=hr_admin_headers
            ).status_code
            == 201
        )
        resp = client.post(
            "/hr/job-titles", json={"name": f"%{tag}"}, headers=hr_admin_headers
        )
        assert resp.status_code == 201, resp.text

    def test_whitespace_only_name_is_required(self, client, hr_admin_headers):
        resp = client.post(
            "/hr/job-positions", json={"name": "   "}, headers=hr_admin_headers
        )
        assert resp.status_code == 422
        assert resp.json()["details"]["fields"]["name"] == "Name is required."

    def test_clearing_job_title_description_persists(self, client, hr_admin_headers):
        jt = client.post(
            "/hr/job-titles",
            json={"name": f"Clear {_tag()}", "description": "old"},
            headers=hr_admin_headers,
        ).json()
        resp = client.put(
            f"/hr/job-titles/{jt['id']}",
            json={"name": jt["name"], "description": None},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["description"] is None


class TestEmployeeNumber:
    def test_duplicate_ignoring_case_names_holder(
        self, client, db, hr_admin_headers, seeded_company
    ):
        tag = _tag()
        _employee(
            db,
            seeded_company.id,
            first_name="Ada",
            last_name=f"Holder{tag}",
            employee_number=f"HR-{tag.upper()}",
        )
        resp = client.post(
            "/hr/employees",
            json={
                "first_name": "New",
                "last_name": "Hire",
                "employee_number": f"hr-{tag}",
            },
            headers=hr_admin_headers,
        )
        assert resp.status_code == 409
        body = resp.json()
        assert f"Ada Holder{tag}" in body["message"]
        assert "employee_number" in body["details"]["fields"]

    def test_invalid_characters_rejected(self, client, hr_admin_headers):
        resp = client.post(
            "/hr/employees",
            json={"first_name": "A", "last_name": "B", "employee_number": "EMP 1/2"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 422
        assert "employee_number" in resp.json()["details"]["fields"]

    def test_unchanged_legacy_number_does_not_block_other_edits(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id, employee_number=f"OLD 1/{_tag()}")
        resp = client.put(
            f"/hr/employees/{emp.id}",
            json={"employee_number": emp.employee_number, "job_title": "Tech"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200, resp.text


# ── Dates (CB-01/02) ─────────────────────────────────────────────────────────


class TestDates:
    def test_leave_end_before_start_is_field_error(
        self, client, db, hr_manager_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        resp = client.post(
            "/hr/leaves",
            json={
                "employee_id": str(emp.id),
                "start_date": "2026-06-05",
                "end_date": "2026-06-01",
            },
            headers=hr_manager_headers,
        )
        assert resp.status_code == 422
        assert (
            resp.json()["details"]["fields"]["end_date"]
            == "End date must be on or after Start date."
        )

    def test_leave_for_other_tenants_employee_rejected(
        self, client, db, hr_manager_headers
    ):
        from api.v1.company.models import Company

        other = Company(id=uuid.uuid4(), company_name=f"Other {_tag()}")
        db.add(other)
        db.commit()
        emp = _employee(db, other.id)
        resp = client.post(
            "/hr/leaves",
            json={
                "employee_id": str(emp.id),
                "start_date": "2026-06-01",
                "end_date": "2026-06-02",
            },
            headers=hr_manager_headers,
        )
        assert resp.status_code == 404

    def test_future_date_of_birth_rejected(self, client, hr_admin_headers):
        future = (date.today() + timedelta(days=30)).isoformat()
        resp = client.post(
            "/hr/employees",
            json={"first_name": "A", "last_name": "B", "date_of_birth": future},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 422
        assert "date_of_birth" in resp.json()["details"]["fields"]

    def test_future_date_attended_rejected(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        training = client.post(
            "/hr/trainings", json={"name": f"T {_tag()}"}, headers=hr_admin_headers
        ).json()
        future = (date.today() + timedelta(days=30)).isoformat()
        resp = client.post(
            f"/hr/employees/{emp.id}/sessions",
            json={"training_id": training["id"], "date_attended": future},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 422
        assert (
            resp.json()["details"]["fields"]["date_attended"]
            == "Date attended can't be in the future."
        )


# ── Numbers (CB-06/07) ───────────────────────────────────────────────────────


class TestHourCaps:
    def test_daily_hours_over_24_rejected(self, client, hr_admin_headers):
        resp = client.post(
            "/hr/employees",
            json={"first_name": "A", "last_name": "B", "max_daily_hours": "25"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 422
        assert "max_daily_hours" in resp.json()["details"]["fields"]

    def test_weekly_hours_over_168_rejected(self, client, hr_admin_headers):
        resp = client.post(
            "/hr/employees",
            json={"first_name": "A", "last_name": "B", "max_weekly_hours": "999"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 422


# ── In-use deletes (CB-28) ───────────────────────────────────────────────────


class TestInUseDeletes:
    def test_department_with_sub_department_cannot_be_deleted(
        self, client, hr_admin_headers
    ):
        tag = _tag()
        parent = client.post(
            "/hr/departments", json={"name": f"Parent {tag}"}, headers=hr_admin_headers
        ).json()
        client.post(
            "/hr/departments",
            json={"name": f"Child {tag}", "parent_id": parent["id"]},
            headers=hr_admin_headers,
        )
        resp = client.delete(
            f"/hr/departments/{parent['id']}", headers=hr_admin_headers
        )
        assert resp.status_code == 409
        assert "1 sub-department" in resp.json()["message"]

    def test_department_with_employee_message_names_count(
        self, client, db, hr_admin_headers, seeded_company
    ):
        dept = client.post(
            "/hr/departments", json={"name": f"Busy {_tag()}"}, headers=hr_admin_headers
        ).json()
        _employee(db, seeded_company.id, department_id=uuid.UUID(dept["id"]))
        resp = client.delete(f"/hr/departments/{dept['id']}", headers=hr_admin_headers)
        assert resp.status_code == 409
        assert "used by 1 employee" in resp.json()["message"]

    def test_training_used_by_session_cannot_be_deleted(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        training = client.post(
            "/hr/trainings", json={"name": f"Used {_tag()}"}, headers=hr_admin_headers
        ).json()
        created = client.post(
            f"/hr/employees/{emp.id}/sessions",
            json={"training_id": training["id"]},
            headers=hr_admin_headers,
        )
        assert created.status_code == 201, created.text
        resp = client.delete(
            f"/hr/trainings/{training['id']}", headers=hr_admin_headers
        )
        assert resp.status_code == 409
        assert (
            resp.json()["message"]
            == "This training is used by 1 training session and can't be deleted."
        )


# ── Archived employees are read-only (CB-27) ─────────────────────────────────


class TestArchivedEmployeeReadOnly:
    def _archived(self, db, company_id):
        from api.v1.hr.models import EmployeeStatus

        return _employee(db, company_id, status=EmployeeStatus.inactive)

    def test_field_edit_refused(self, client, db, hr_admin_headers, seeded_company):
        emp = self._archived(db, seeded_company.id)
        resp = client.put(
            f"/hr/employees/{emp.id}",
            json={"job_title": "Changed"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 409
        assert "inactive (archived) and read-only" in resp.json()["message"]

    def test_status_only_reactivation_allowed(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = self._archived(db, seeded_company.id)
        resp = client.put(
            f"/hr/employees/{emp.id}",
            json={"status": "active"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "active"

    def test_new_training_session_refused(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = self._archived(db, seeded_company.id)
        training = client.post(
            "/hr/trainings", json={"name": f"T {_tag()}"}, headers=hr_admin_headers
        ).json()
        resp = client.post(
            f"/hr/employees/{emp.id}/sessions",
            json={"training_id": training["id"]},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 409

    def test_job_description_and_cv_refused(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = self._archived(db, seeded_company.id)
        jd = client.put(
            f"/hr/employees/{emp.id}/job-description",
            json={"job_description": "x"},
            headers=hr_admin_headers,
        )
        assert jd.status_code == 409
        cv = client.put(
            f"/hr/employees/{emp.id}/cv",
            json={"experience": []},
            headers=hr_admin_headers,
        )
        assert cv.status_code == 409


# ── Server-paged register ────────────────────────────────────────────────────


class TestEmployeeRegisterPaging:
    def test_pages_in_sql_with_total(
        self, client, db, hr_admin_headers, seeded_company
    ):
        tag = _tag()
        for i in range(3):
            _employee(db, seeded_company.id, last_name=f"{tag}{i}")
        first = client.get(
            "/hr/employees",
            params={"q": tag, "size": 2, "page": 1, "sort": "last_name"},
            headers=hr_admin_headers,
        ).json()
        second = client.get(
            "/hr/employees",
            params={"q": tag, "size": 2, "page": 2, "sort": "last_name"},
            headers=hr_admin_headers,
        ).json()
        assert first["total"] == 3
        assert [e["last_name"] for e in first["items"]] == [f"{tag}0", f"{tag}1"]
        assert [e["last_name"] for e in second["items"]] == [f"{tag}2"]

    def test_include_inactive_false_hides_archived(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.hr.models import EmployeeStatus

        tag = _tag()
        _employee(db, seeded_company.id, last_name=tag)
        _employee(db, seeded_company.id, last_name=tag, status=EmployeeStatus.inactive)
        rows = _items(
            client.get(
                "/hr/employees",
                params={"q": tag, "include_inactive": "false"},
                headers=hr_admin_headers,
            )
        )
        assert [r["status"] for r in rows] == ["active"]

    def test_custom_filter_applies_server_side(
        self, client, db, hr_admin_headers, seeded_company
    ):
        import json

        tag = _tag()
        _employee(db, seeded_company.id, last_name=tag, job_title="Necropsy Tech")
        _employee(db, seeded_company.id, last_name=tag, job_title="Vet")
        payload = {
            "combinator": "and",
            "conditions": [
                {"field": "job_title", "operator": "contains", "value": "necropsy"}
            ],
        }
        rows = _items(
            client.get(
                "/hr/employees",
                params={"q": tag, "filter": json.dumps(payload)},
                headers=hr_admin_headers,
            )
        )
        assert [r["job_title"] for r in rows] == ["Necropsy Tech"]

    def test_bad_custom_filter_is_422(self, client, hr_admin_headers):
        resp = client.get(
            "/hr/employees", params={"filter": "{not json"}, headers=hr_admin_headers
        )
        assert resp.status_code == 422

    def test_summary_counts_match_filters(
        self, client, db, hr_admin_headers, seeded_company
    ):
        tag = _tag()
        dept = client.post(
            "/hr/departments", json={"name": f"Sum {tag}"}, headers=hr_admin_headers
        ).json()
        _employee(
            db, seeded_company.id, last_name=tag, department_id=uuid.UUID(dept["id"])
        )
        _employee(db, seeded_company.id, last_name=tag)
        body = client.get(
            "/hr/employees/summary", params={"q": tag}, headers=hr_admin_headers
        ).json()
        assert body["total"] == 2
        assert body["active"] == 2
        assert body["new_this_month"] == 2
        assert body["department_count"] == 1
        assert body["by_department"] == {dept["id"]: 1}
