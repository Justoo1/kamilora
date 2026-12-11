import uuid


def _create_employee_via_api(client, headers, **fields):
    payload = {
        "first_name": fields.pop("first_name", "Jane"),
        "last_name": fields.pop("last_name", "Doe"),
        "employment_type": fields.pop("employment_type", "full_time"),
        **fields,
    }
    response = client.post("/hr/employees", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _create_department(db, company_id, name="TestDept"):
    from api.v1.hr.models import Department

    dept = Department(id=uuid.uuid4(), company_id=company_id, name=name)
    db.add(dept)
    db.commit()
    db.refresh(dept)
    return dept


def _create_job_position(db, company_id, name="TestRole"):
    from api.v1.hr.models import JobPosition

    pos = JobPosition(id=uuid.uuid4(), company_id=company_id, name=name)
    db.add(pos)
    db.commit()
    db.refresh(pos)
    return pos


def _create_employee_db(db, company_id, **extra):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name=extra.get("first_name", "Test"),
        last_name=extra.get("last_name", "User"),
        employment_type=extra.get("employment_type", EmploymentType.full_time),
        status=EmployeeStatus(extra.get("status", "active")),
        department_id=extra.get("department_id"),
        job_position_id=extra.get("job_position_id"),
        manager_id=extra.get("manager_id"),
        employee_number=extra.get("employee_number"),
        job_title=extra.get("job_title"),
        work_email=extra.get("work_email"),
        work_phone=extra.get("work_phone"),
        avatar=extra.get("avatar"),
        end_date=extra.get("end_date"),
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


class TestEmployeeCreate:
    def test_create_minimal_employee(self, client, hr_admin_headers):
        body = _create_employee_via_api(client, hr_admin_headers)
        assert body["first_name"] == "Jane"
        assert body["last_name"] == "Doe"
        assert body["employment_type"] == "full_time"
        assert body["status"] == "active"
        assert body["employee_number"].startswith("EMP-")
        assert body["department"] is None
        assert body["direct_reports_count"] == 0

    def test_create_with_employee_number(self, client, hr_admin_headers):
        num = f"EMP-{uuid.uuid4().hex[:6]}"
        body = _create_employee_via_api(client, hr_admin_headers, employee_number=num)
        # Codes are normalised to one case (QA CB-12).
        assert body["employee_number"] == num.upper()

    def test_create_duplicate_employee_number_returns_409(
        self, client, hr_admin_headers
    ):
        num = f"DUP-{uuid.uuid4().hex[:6]}"
        _create_employee_via_api(client, hr_admin_headers, employee_number=num)
        response = client.post(
            "/hr/employees",
            json={
                "first_name": "Other",
                "last_name": "Person",
                "employment_type": "part_time",
                "employee_number": num,
            },
            headers=hr_admin_headers,
        )
        assert response.status_code == 409
        assert num.upper() in response.json()["message"]

    def test_create_with_invalid_department_id_returns_422(
        self, client, hr_admin_headers
    ):
        response = client.post(
            "/hr/employees",
            json={
                "first_name": "A",
                "last_name": "B",
                "employment_type": "full_time",
                "department_id": str(uuid.uuid4()),
            },
            headers=hr_admin_headers,
        )
        assert response.status_code == 422

    def test_create_with_invalid_job_position_id_returns_422(
        self, client, hr_admin_headers
    ):
        response = client.post(
            "/hr/employees",
            json={
                "first_name": "A",
                "last_name": "B",
                "employment_type": "full_time",
                "job_position_id": str(uuid.uuid4()),
            },
            headers=hr_admin_headers,
        )
        assert response.status_code == 422

    def test_create_with_inactive_manager_returns_422(
        self, client, db, hr_admin_headers, seeded_company
    ):
        inactive = _create_employee_db(db, seeded_company.id, status="inactive")
        response = client.post(
            "/hr/employees",
            json={
                "first_name": "A",
                "last_name": "B",
                "employment_type": "full_time",
                "manager_id": str(inactive.id),
            },
            headers=hr_admin_headers,
        )
        assert response.status_code == 422
        db.delete(inactive)
        db.commit()

    def test_create_with_valid_manager_succeeds(
        self, client, db, hr_admin_headers, seeded_company
    ):
        manager = _create_employee_db(
            db, seeded_company.id, first_name="Boss", last_name="Person"
        )
        body = _create_employee_via_api(
            client, hr_admin_headers, manager_id=str(manager.id)
        )
        assert body["manager_id"] == str(manager.id)
        assert body["manager"]["first_name"] == "Boss"
        assert body["manager"]["last_name"] == "Person"
        db.delete(manager)
        db.commit()


class TestEmployeeNumberConcurrency:
    def test_concurrent_creates_assign_unique_numbers(
        self, app, hr_admin_headers, db, seeded_company
    ):
        from concurrent.futures import ThreadPoolExecutor

        from api.v1.hr.models import Employee
        from tests.helpers.clients import fresh_client

        def make_employee(i):
            tc = fresh_client(app)
            try:
                return tc.post(
                    "/hr/employees",
                    json={
                        "first_name": f"Conc{i}",
                        "last_name": "Test",
                        "employment_type": "full_time",
                    },
                    headers=hr_admin_headers,
                )
            finally:
                tc.close()

        with ThreadPoolExecutor(max_workers=5) as pool:
            responses = list(pool.map(make_employee, range(5)))

        assert all(r.status_code == 201 for r in responses), [r.text for r in responses]
        numbers = [r.json()["employee_number"] for r in responses]
        assert len(set(numbers)) == 5, f"Duplicate numbers: {numbers}"
        assert all(n.startswith("EMP-") for n in numbers)

        ids = [r.json()["id"] for r in responses]
        for eid in ids:
            emp = db.query(Employee).filter(Employee.id == eid).first()
            if emp:
                db.delete(emp)
        db.commit()


class TestEmployeeRead:
    def test_list_returns_paginated(self, client, hr_admin_headers):
        _create_employee_via_api(client, hr_admin_headers)
        response = client.get("/hr/employees", headers=hr_admin_headers)
        assert response.status_code == 200
        body = response.json()
        assert "items" in body
        assert "total" in body

    def test_list_search_filters_by_name(self, client, hr_admin_headers):
        unique_last = f"Zyx_{uuid.uuid4().hex[:4]}"
        _create_employee_via_api(client, hr_admin_headers, last_name=unique_last)
        response = client.get(
            f"/hr/employees?q={unique_last}", headers=hr_admin_headers
        )
        items = response.json()["items"]
        assert any(item["last_name"] == unique_last for item in items)

    def test_list_search_excludes_non_matching(self, client, hr_admin_headers):
        other_last = f"Alpha_{uuid.uuid4().hex[:4]}"
        _create_employee_via_api(client, hr_admin_headers, last_name=other_last)
        response = client.get("/hr/employees?q=Zzznotmatch", headers=hr_admin_headers)
        items = response.json()["items"]
        assert all(item["last_name"] != other_last for item in items)

    def test_list_filters_by_status(
        self, client, db, hr_inactive_viewer_headers, seeded_company
    ):
        inactive = _create_employee_db(db, seeded_company.id, status="inactive")
        response = client.get(
            "/hr/employees?status=inactive", headers=hr_inactive_viewer_headers
        )
        ids = [item["id"] for item in response.json()["items"]]
        assert str(inactive.id) in ids
        db.delete(inactive)
        db.commit()

    def test_list_filters_by_department_id(
        self, client, db, hr_admin_headers, seeded_company
    ):
        dept = _create_department(
            db, seeded_company.id, name=f"Dept_{uuid.uuid4().hex[:4]}"
        )
        emp = _create_employee_db(db, seeded_company.id, department_id=dept.id)
        response = client.get(
            f"/hr/employees?department_id={dept.id}", headers=hr_admin_headers
        )
        ids = [item["id"] for item in response.json()["items"]]
        assert str(emp.id) in ids
        emp.department_id = None
        db.commit()
        db.delete(emp)
        db.delete(dept)
        db.commit()

    def test_get_employee_detail(self, client, hr_admin_headers):
        emp = _create_employee_via_api(client, hr_admin_headers)
        response = client.get(f"/hr/employees/{emp['id']}", headers=hr_admin_headers)
        assert response.status_code == 200
        body = response.json()
        assert body["id"] == emp["id"]
        assert "direct_reports_count" in body

    def test_get_employee_404_when_unknown(self, client, hr_admin_headers):
        response = client.get(f"/hr/employees/{uuid.uuid4()}", headers=hr_admin_headers)
        assert response.status_code == 404

    def test_detail_includes_manager_info(
        self, client, db, hr_admin_headers, seeded_company
    ):
        manager = _create_employee_db(
            db, seeded_company.id, first_name="Mgr", last_name="One"
        )
        emp = _create_employee_via_api(
            client, hr_admin_headers, manager_id=str(manager.id)
        )
        response = client.get(f"/hr/employees/{emp['id']}", headers=hr_admin_headers)
        body = response.json()
        assert body["manager"]["id"] == str(manager.id)
        assert body["manager"]["first_name"] == "Mgr"
        assert body["manager"]["last_name"] == "One"
        db.delete(manager)
        db.commit()

    def test_detail_includes_direct_reports_count(
        self, client, db, hr_admin_headers, seeded_company
    ):
        manager = _create_employee_via_api(
            client, hr_admin_headers, first_name="Lead", last_name="Mgr"
        )
        report = _create_employee_db(
            db, seeded_company.id, manager_id=uuid.UUID(manager["id"])
        )
        response = client.get(
            f"/hr/employees/{manager['id']}", headers=hr_admin_headers
        )
        assert response.json()["direct_reports_count"] == 1
        report.manager_id = None
        db.commit()
        db.delete(report)
        db.commit()


class TestEmployeeUpdate:
    def test_update_first_name(self, client, hr_admin_headers):
        emp = _create_employee_via_api(client, hr_admin_headers)
        response = client.put(
            f"/hr/employees/{emp['id']}",
            json={"first_name": "Updated"},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["first_name"] == "Updated"

    def test_update_status_to_on_leave(self, client, hr_admin_headers):
        emp = _create_employee_via_api(client, hr_admin_headers)
        response = client.put(
            f"/hr/employees/{emp['id']}",
            json={"status": "on_leave"},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["status"] == "on_leave"

    def test_update_employee_number_duplicate_returns_409(
        self, client, hr_admin_headers
    ):
        num = f"X-{uuid.uuid4().hex[:6]}"
        _create_employee_via_api(client, hr_admin_headers, employee_number=num)
        emp2 = _create_employee_via_api(client, hr_admin_headers)
        response = client.put(
            f"/hr/employees/{emp2['id']}",
            json={"employee_number": num},
            headers=hr_admin_headers,
        )
        assert response.status_code == 409

    def test_update_own_employee_number_succeeds(self, client, hr_admin_headers):
        num = f"Y-{uuid.uuid4().hex[:6]}"
        emp = _create_employee_via_api(client, hr_admin_headers, employee_number=num)
        response = client.put(
            f"/hr/employees/{emp['id']}",
            json={"employee_number": num},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200

    def test_update_with_inactive_manager_returns_422(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        inactive = _create_employee_db(db, seeded_company.id, status="inactive")
        response = client.put(
            f"/hr/employees/{emp['id']}",
            json={"manager_id": str(inactive.id)},
            headers=hr_admin_headers,
        )
        assert response.status_code == 422
        db.delete(inactive)
        db.commit()

    def test_partial_update_does_not_touch_other_fields(self, client, hr_admin_headers):
        emp = _create_employee_via_api(
            client, hr_admin_headers, first_name="Keep", last_name="This"
        )
        response = client.put(
            f"/hr/employees/{emp['id']}",
            json={"first_name": "Changed"},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["last_name"] == "This"

    def test_update_404_when_unknown(self, client, hr_admin_headers):
        response = client.put(
            f"/hr/employees/{uuid.uuid4()}",
            json={"first_name": "Ghost"},
            headers=hr_admin_headers,
        )
        assert response.status_code == 404


class TestEmployeeDeactivate:
    def test_delete_sets_status_inactive(self, client, hr_admin_headers):
        emp = _create_employee_via_api(client, hr_admin_headers)
        response = client.delete(f"/hr/employees/{emp['id']}", headers=hr_admin_headers)
        assert response.status_code == 200
        assert response.json()["status"] == "inactive"

    def test_delete_already_inactive_returns_409(
        self, client, db, hr_admin_headers, seeded_company
    ):
        inactive = _create_employee_db(db, seeded_company.id, status="inactive")
        response = client.delete(
            f"/hr/employees/{inactive.id}", headers=hr_admin_headers
        )
        assert response.status_code == 409
        assert "already inactive" in response.json()["message"].lower()
        db.delete(inactive)
        db.commit()

    def test_delete_404_when_unknown(self, client, hr_admin_headers):
        response = client.delete(
            f"/hr/employees/{uuid.uuid4()}", headers=hr_admin_headers
        )
        assert response.status_code == 404

    def test_deactivated_employee_appears_with_status_filter(
        self, client, hr_admin_headers, hr_inactive_viewer_headers
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        client.delete(f"/hr/employees/{emp['id']}", headers=hr_admin_headers)
        response = client.get(
            "/hr/employees?status=inactive", headers=hr_inactive_viewer_headers
        )
        ids = [item["id"] for item in response.json()["items"]]
        assert emp["id"] in ids


class TestEmployeeBulkDelete:
    def test_bulk_delete_deactivates_all(self, client, hr_admin_headers):
        first = _create_employee_via_api(client, hr_admin_headers, first_name="Bulk1")
        second = _create_employee_via_api(client, hr_admin_headers, first_name="Bulk2")

        response = client.post(
            "/hr/employees/bulk-delete",
            json={"employee_ids": [first["id"], second["id"]]},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert set(body["deleted_ids"]) == {first["id"], second["id"]}
        assert body["failed"] == []

        for emp_id in (first["id"], second["id"]):
            detail = client.get(f"/hr/employees/{emp_id}", headers=hr_admin_headers)
            assert detail.json()["status"] == "inactive"

    def test_bulk_delete_reports_partial_failure(
        self, client, db, hr_admin_headers, seeded_company
    ):
        active = _create_employee_via_api(client, hr_admin_headers, first_name="Bulk3")
        already_inactive = _create_employee_db(db, seeded_company.id, status="inactive")

        response = client.post(
            "/hr/employees/bulk-delete",
            json={"employee_ids": [active["id"], str(already_inactive.id)]},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["deleted_ids"] == [active["id"]]
        assert len(body["failed"]) == 1
        assert body["failed"][0]["id"] == str(already_inactive.id)

        db.delete(already_inactive)
        db.commit()

    def test_bulk_delete_requires_delete_permission(
        self, client, hr_admin_headers, hr_manager_headers
    ):
        emp = _create_employee_via_api(client, hr_admin_headers, first_name="Bulk4")
        response = client.post(
            "/hr/employees/bulk-delete",
            json={"employee_ids": [emp["id"]]},
            headers=hr_manager_headers,
        )
        assert response.status_code == 403

    def test_bulk_delete_rejects_empty_list(self, client, hr_admin_headers):
        response = client.post(
            "/hr/employees/bulk-delete",
            json={"employee_ids": []},
            headers=hr_admin_headers,
        )
        assert response.status_code == 422


class TestPermissions:
    def test_viewer_can_list(self, client, hr_viewer_headers):
        response = client.get("/hr/employees", headers=hr_viewer_headers)
        assert response.status_code == 200

    def test_viewer_can_get(self, client, hr_admin_headers, hr_viewer_headers):
        emp = _create_employee_via_api(client, hr_admin_headers)
        response = client.get(f"/hr/employees/{emp['id']}", headers=hr_viewer_headers)
        assert response.status_code == 200

    def test_viewer_cannot_create(self, client, hr_viewer_headers):
        response = client.post(
            "/hr/employees",
            json={
                "first_name": "A",
                "last_name": "B",
                "employment_type": "full_time",
            },
            headers=hr_viewer_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_update(self, client, hr_admin_headers, hr_viewer_headers):
        emp = _create_employee_via_api(client, hr_admin_headers)
        response = client.put(
            f"/hr/employees/{emp['id']}",
            json={"first_name": "Hijacked"},
            headers=hr_viewer_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_delete(self, client, hr_admin_headers, hr_viewer_headers):
        emp = _create_employee_via_api(client, hr_admin_headers)
        response = client.delete(
            f"/hr/employees/{emp['id']}", headers=hr_viewer_headers
        )
        assert response.status_code == 403

    def test_hr_manager_can_create(self, client, hr_manager_headers):
        response = client.post(
            "/hr/employees",
            json={
                "first_name": "Mgr",
                "last_name": "Create",
                "employment_type": "full_time",
            },
            headers=hr_manager_headers,
        )
        assert response.status_code == 201

    def test_hr_manager_cannot_delete(
        self, client, hr_admin_headers, hr_manager_headers
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        response = client.delete(
            f"/hr/employees/{emp['id']}", headers=hr_manager_headers
        )
        assert response.status_code == 403

    def test_hr_admin_can_delete(self, client, hr_admin_headers):
        emp = _create_employee_via_api(client, hr_admin_headers)
        response = client.delete(f"/hr/employees/{emp['id']}", headers=hr_admin_headers)
        assert response.status_code == 200


class TestTenantScoping:
    def test_cross_tenant_get_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.company.models import Company
        from api.v1.hr.models import Employee, EmploymentType

        other = Company(id=uuid.uuid4(), company_name="Other Tenant Emp")
        db.add(other)
        db.commit()

        foreign_emp = Employee(
            id=uuid.uuid4(),
            company_id=other.id,
            first_name="Foreign",
            last_name="Emp",
            employment_type=EmploymentType.full_time,
        )
        db.add(foreign_emp)
        db.commit()

        response = client.get(
            f"/hr/employees/{foreign_emp.id}", headers=hr_admin_headers
        )
        assert response.status_code == 404

        db.delete(foreign_emp)
        db.commit()


class TestPersonalDataVisibility:
    PERSONAL_FIELDS = [
        "date_of_birth",
        "personal_email",
        "personal_phone",
        "gender",
        "nationality",
        "notes",
    ]

    def test_viewer_sees_no_personal_fields(
        self, client, hr_viewer_headers, seeded_employee_with_personal_data
    ):
        emp_id = seeded_employee_with_personal_data.id
        resp = client.get(f"/hr/employees/{emp_id}", headers=hr_viewer_headers)
        assert resp.status_code == 200
        data = resp.json()
        for field in self.PERSONAL_FIELDS:
            assert data.get(field) is None, f"viewer should not see {field}"

    def test_manager_sees_personal_fields(
        self, client, hr_manager_headers, seeded_employee_with_personal_data
    ):
        emp_id = seeded_employee_with_personal_data.id
        resp = client.get(f"/hr/employees/{emp_id}", headers=hr_manager_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["personal_email"] == "private@personal.com"
        assert data["notes"] == "Sensitive notes here."
        assert data["nationality"] == "Canadian"

    def test_admin_sees_personal_fields(
        self, client, hr_admin_headers, seeded_employee_with_personal_data
    ):
        emp_id = seeded_employee_with_personal_data.id
        resp = client.get(f"/hr/employees/{emp_id}", headers=hr_admin_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["personal_email"] == "private@personal.com"
        assert data["nationality"] == "Canadian"
        assert data["date_of_birth"] == "1990-06-15"

    def test_directory_never_returns_personal_fields(
        self, client, hr_admin_headers, seeded_employee_with_personal_data
    ):
        resp = client.get("/hr/directory", headers=hr_admin_headers)
        assert resp.status_code == 200
        for item in resp.json()["items"]:
            for field in self.PERSONAL_FIELDS:
                assert field not in item, f"/directory must never expose {field}"

    def test_viewer_can_access_directory(self, client, hr_viewer_headers):
        resp = client.get("/hr/directory", headers=hr_viewer_headers)
        assert resp.status_code == 200


class TestEmployeeAutoNumber:
    def test_create_without_employee_number_generates_emp_number(
        self, client, hr_admin_headers
    ):
        body = _create_employee_via_api(client, hr_admin_headers)
        assert body["employee_number"] is not None
        assert body["employee_number"].startswith("EMP-")

    def test_sequential_numbers_increase(self, client, hr_admin_headers):
        body1 = _create_employee_via_api(client, hr_admin_headers)
        body2 = _create_employee_via_api(client, hr_admin_headers)
        n1 = int(body1["employee_number"][4:])
        n2 = int(body2["employee_number"][4:])
        assert n2 > n1

    def test_create_without_employment_type_defaults_to_full_time(
        self, client, hr_admin_headers
    ):
        response = client.post(
            "/hr/employees",
            json={"first_name": "Default", "last_name": "Type"},
            headers=hr_admin_headers,
        )
        assert response.status_code == 201
        assert response.json()["employment_type"] == "full_time"


class TestEmployeeListFilters:
    def test_list_filters_by_employment_type(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.hr.models import EmploymentType

        contractor = _create_employee_db(
            db,
            seeded_company.id,
            employment_type=EmploymentType.contractor,
            first_name="Contract",
            last_name="Worker",
        )
        response = client.get(
            "/hr/employees?employment_type=contractor", headers=hr_admin_headers
        )
        ids = [item["id"] for item in response.json()["items"]]
        assert str(contractor.id) in ids

        response_ft = client.get(
            "/hr/employees?employment_type=full_time", headers=hr_admin_headers
        )
        ids_ft = [item["id"] for item in response_ft.json()["items"]]
        assert str(contractor.id) not in ids_ft

        db.delete(contractor)
        db.commit()

    def test_list_filters_by_manager_id(
        self, client, db, hr_admin_headers, seeded_company
    ):
        mgr = _create_employee_db(
            db, seeded_company.id, first_name="Boss", last_name="Lead"
        )
        report1 = _create_employee_db(db, seeded_company.id, manager_id=mgr.id)
        report2 = _create_employee_db(db, seeded_company.id, manager_id=mgr.id)

        response = client.get(
            f"/hr/employees?manager_id={mgr.id}", headers=hr_admin_headers
        )
        ids = [item["id"] for item in response.json()["items"]]
        assert str(report1.id) in ids
        assert str(report2.id) in ids
        assert str(mgr.id) not in ids

        report1.manager_id = None
        report2.manager_id = None
        db.commit()
        db.delete(report1)
        db.delete(report2)
        db.delete(mgr)
        db.commit()

    def test_list_search_by_work_email(
        self, client, db, hr_admin_headers, seeded_company
    ):
        unique_email = f"worksearch_{uuid.uuid4().hex[:6]}@corp.test"
        emp = _create_employee_db(db, seeded_company.id, work_email=unique_email)
        response = client.get(
            f"/hr/employees?q={unique_email}", headers=hr_admin_headers
        )
        ids = [item["id"] for item in response.json()["items"]]
        assert str(emp.id) in ids
        db.delete(emp)
        db.commit()

    def test_list_search_by_job_title(
        self, client, db, hr_admin_headers, seeded_company
    ):
        unique_title = f"SeniorArch_{uuid.uuid4().hex[:4]}"
        emp = _create_employee_db(db, seeded_company.id, job_title=unique_title)
        response = client.get(
            f"/hr/employees?q={unique_title}", headers=hr_admin_headers
        )
        ids = [item["id"] for item in response.json()["items"]]
        assert str(emp.id) in ids
        db.delete(emp)
        db.commit()


class TestEmployeeDeactivateCascade:
    def test_deactivate_sets_end_date(self, client, hr_admin_headers):
        from datetime import date

        emp = _create_employee_via_api(client, hr_admin_headers)
        assert emp.get("end_date") is None
        response = client.delete(f"/hr/employees/{emp['id']}", headers=hr_admin_headers)
        assert response.status_code == 200
        assert response.json()["end_date"] == str(date.today())

    def test_deactivate_clears_department_manager_id(
        self, client, db, hr_admin_headers, seeded_company
    ):
        mgr = _create_employee_db(
            db, seeded_company.id, first_name="Dept", last_name="Mgr"
        )
        dept = _create_department(
            db, seeded_company.id, name=f"MgrDept_{uuid.uuid4().hex[:4]}"
        )
        dept.manager_id = mgr.id
        db.commit()

        response = client.delete(f"/hr/employees/{mgr.id}", headers=hr_admin_headers)
        assert response.status_code == 200

        db.refresh(dept)
        assert dept.manager_id is None

        db.delete(dept)
        db.commit()

    def test_deactivate_clears_subordinates_manager_id(
        self, client, db, hr_admin_headers, seeded_company
    ):
        mgr = _create_employee_db(
            db, seeded_company.id, first_name="Going", last_name="Away"
        )
        report1 = _create_employee_db(db, seeded_company.id, manager_id=mgr.id)
        report2 = _create_employee_db(db, seeded_company.id, manager_id=mgr.id)

        response = client.delete(f"/hr/employees/{mgr.id}", headers=hr_admin_headers)
        assert response.status_code == 200

        db.refresh(report1)
        db.refresh(report2)
        assert report1.manager_id is None
        assert report2.manager_id is None

        db.delete(report1)
        db.delete(report2)
        db.delete(mgr)
        db.commit()
