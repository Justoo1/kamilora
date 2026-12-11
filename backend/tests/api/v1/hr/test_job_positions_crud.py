import uuid


def _create_job_position(client, headers, name=None, **extra):
    if name is None:
        name = f"Position_{uuid.uuid4().hex[:6]}"
    payload = {"name": name, **extra}
    response = client.post("/hr/job-positions", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _create_employee_db(db, company_id, job_position_id=None, **extra):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name=extra.get("first_name", "Test"),
        last_name=extra.get("last_name", "User"),
        employment_type=EmploymentType.full_time,
        status=EmployeeStatus.active,
        job_position_id=job_position_id,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


class TestJobPositionCreate:
    def test_create_minimal_returns_201(self, client, hr_admin_headers):
        body = _create_job_position(client, hr_admin_headers)
        assert body["description"] is None
        assert body["department_id"] is None
        assert body["department"] is None
        assert body["employee_count"] == 0

    def test_create_with_description(self, client, hr_admin_headers):
        body = _create_job_position(
            client, hr_admin_headers, description="Leads toxicology studies"
        )
        assert body["description"] == "Leads toxicology studies"

    def test_create_with_department(self, client, hr_admin_headers):
        dept = client.post(
            "/hr/departments",
            json={"name": f"Dept_{uuid.uuid4().hex[:4]}"},
            headers=hr_admin_headers,
        ).json()
        body = _create_job_position(client, hr_admin_headers, department_id=dept["id"])
        assert body["department_id"] == dept["id"]
        assert body["department"]["id"] == dept["id"]
        assert body["department"]["name"] == dept["name"]

    def test_duplicate_name_returns_409(self, client, hr_admin_headers):
        name = f"Study Director_{uuid.uuid4().hex[:6]}"
        _create_job_position(client, hr_admin_headers, name=name)
        response = client.post(
            "/hr/job-positions", json={"name": name}, headers=hr_admin_headers
        )
        assert response.status_code == 409
        assert name in response.json()["message"]

    def test_invalid_department_id_returns_422(self, client, hr_admin_headers):
        response = client.post(
            "/hr/job-positions",
            json={
                "name": f"Orphan_{uuid.uuid4().hex[:4]}",
                "department_id": str(uuid.uuid4()),
            },
            headers=hr_admin_headers,
        )
        assert response.status_code == 422


class TestJobPositionRead:
    def test_list_returns_paginated(self, client, hr_admin_headers):
        _create_job_position(client, hr_admin_headers)
        response = client.get("/hr/job-positions", headers=hr_admin_headers)
        assert response.status_code == 200
        body = response.json()
        assert "items" in body
        assert "total" in body

    def test_list_search_filters_by_name(self, client, hr_admin_headers):
        unique = f"Zephyr_{uuid.uuid4().hex[:6]}"
        _create_job_position(client, hr_admin_headers, name=unique)
        response = client.get(f"/hr/job-positions?q={unique}", headers=hr_admin_headers)
        items = response.json()["items"]
        assert any(item["name"] == unique for item in items)

    def test_list_search_excludes_non_matching(self, client, hr_admin_headers):
        other = f"Alpha_{uuid.uuid4().hex[:6]}"
        _create_job_position(client, hr_admin_headers, name=other)
        response = client.get(
            "/hr/job-positions?q=ZzzNotMatch", headers=hr_admin_headers
        )
        items = response.json()["items"]
        assert all(item["name"] != other for item in items)

    def test_list_filter_by_department_id(self, client, hr_admin_headers):
        dept = client.post(
            "/hr/departments",
            json={"name": f"FilterDept_{uuid.uuid4().hex[:4]}"},
            headers=hr_admin_headers,
        ).json()
        jp = _create_job_position(client, hr_admin_headers, department_id=dept["id"])
        _create_job_position(client, hr_admin_headers)  # position with no department

        response = client.get(
            f"/hr/job-positions?department_id={dept['id']}", headers=hr_admin_headers
        )
        items = response.json()["items"]
        assert all(item["department_id"] == dept["id"] for item in items)
        assert any(item["id"] == jp["id"] for item in items)

    def test_detail_returns_position(self, client, hr_admin_headers):
        jp = _create_job_position(client, hr_admin_headers)
        response = client.get(f"/hr/job-positions/{jp['id']}", headers=hr_admin_headers)
        assert response.status_code == 200
        body = response.json()
        assert body["id"] == jp["id"]
        assert body["employee_count"] == 0

    def test_detail_employee_count_increments_when_employee_assigned(
        self, client, db, hr_admin_headers, seeded_company
    ):
        jp = _create_job_position(client, hr_admin_headers)
        emp = _create_employee_db(
            db, seeded_company.id, job_position_id=uuid.UUID(jp["id"])
        )

        response = client.get(f"/hr/job-positions/{jp['id']}", headers=hr_admin_headers)
        assert response.json()["employee_count"] == 1

        emp.job_position_id = None
        db.commit()
        db.delete(emp)
        db.commit()

    def test_detail_returns_department_info(self, client, hr_admin_headers):
        dept = client.post(
            "/hr/departments",
            json={"name": f"InfoDept_{uuid.uuid4().hex[:4]}"},
            headers=hr_admin_headers,
        ).json()
        jp = _create_job_position(client, hr_admin_headers, department_id=dept["id"])
        response = client.get(f"/hr/job-positions/{jp['id']}", headers=hr_admin_headers)
        body = response.json()
        assert body["department"]["id"] == dept["id"]
        assert body["department"]["name"] == dept["name"]

    def test_detail_404_when_unknown(self, client, hr_admin_headers):
        response = client.get(
            f"/hr/job-positions/{uuid.uuid4()}", headers=hr_admin_headers
        )
        assert response.status_code == 404


class TestJobPositionUpdate:
    def test_update_name(self, client, hr_admin_headers):
        jp = _create_job_position(client, hr_admin_headers)
        new_name = f"Updated_{uuid.uuid4().hex[:6]}"
        response = client.put(
            f"/hr/job-positions/{jp['id']}",
            json={"name": new_name},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["name"] == new_name

    def test_partial_update_preserves_other_fields(self, client, hr_admin_headers):
        jp = _create_job_position(client, hr_admin_headers, description="Keep this")
        new_name = f"Renamed_{uuid.uuid4().hex[:6]}"
        response = client.put(
            f"/hr/job-positions/{jp['id']}",
            json={"name": new_name},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["description"] == "Keep this"

    def test_update_to_own_name_succeeds(self, client, hr_admin_headers):
        jp = _create_job_position(client, hr_admin_headers)
        response = client.put(
            f"/hr/job-positions/{jp['id']}",
            json={"name": jp["name"]},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200

    def test_update_to_existing_name_returns_409(self, client, hr_admin_headers):
        taken = f"Taken_{uuid.uuid4().hex[:6]}"
        _create_job_position(client, hr_admin_headers, name=taken)
        jp = _create_job_position(client, hr_admin_headers)
        response = client.put(
            f"/hr/job-positions/{jp['id']}",
            json={"name": taken},
            headers=hr_admin_headers,
        )
        assert response.status_code == 409

    def test_update_invalid_department_id_returns_422(self, client, hr_admin_headers):
        jp = _create_job_position(client, hr_admin_headers)
        response = client.put(
            f"/hr/job-positions/{jp['id']}",
            json={"department_id": str(uuid.uuid4())},
            headers=hr_admin_headers,
        )
        assert response.status_code == 422

    def test_update_404_when_unknown(self, client, hr_admin_headers):
        response = client.put(
            f"/hr/job-positions/{uuid.uuid4()}",
            json={"name": "Ghost"},
            headers=hr_admin_headers,
        )
        assert response.status_code == 404


class TestJobPositionDelete:
    def test_delete_returns_204(self, client, hr_admin_headers):
        jp = _create_job_position(client, hr_admin_headers)
        response = client.delete(
            f"/hr/job-positions/{jp['id']}", headers=hr_admin_headers
        )
        assert response.status_code == 204

    def test_deleted_position_is_gone(self, client, db, hr_admin_headers):
        from api.v1.hr.models import JobPosition

        jp = _create_job_position(client, hr_admin_headers)
        client.delete(f"/hr/job-positions/{jp['id']}", headers=hr_admin_headers)
        row = db.query(JobPosition).filter(JobPosition.id == jp["id"]).first()
        assert row is None

    def test_delete_refused_while_employees_use_it(
        self, client, db, hr_admin_headers, seeded_company
    ):
        """QA CB-28: a position still assigned to an employee (any status) can't
        be deleted — the FK's SET NULL would silently strip it from them."""
        jp = _create_job_position(client, hr_admin_headers)
        emp = _create_employee_db(
            db, seeded_company.id, job_position_id=uuid.UUID(jp["id"])
        )

        response = client.delete(
            f"/hr/job-positions/{jp['id']}", headers=hr_admin_headers
        )
        assert response.status_code == 409
        assert "used by 1 employee" in response.json()["message"]

        db.refresh(emp)
        assert str(emp.job_position_id) == jp["id"]

        db.delete(emp)
        db.commit()
        response = client.delete(
            f"/hr/job-positions/{jp['id']}", headers=hr_admin_headers
        )
        assert response.status_code == 204

    def test_delete_404_when_unknown(self, client, hr_admin_headers):
        response = client.delete(
            f"/hr/job-positions/{uuid.uuid4()}", headers=hr_admin_headers
        )
        assert response.status_code == 404


class TestPermissions:
    def test_viewer_can_list(self, client, hr_viewer_headers):
        response = client.get("/hr/job-positions", headers=hr_viewer_headers)
        assert response.status_code == 200

    def test_viewer_can_get(self, client, hr_admin_headers, hr_viewer_headers):
        jp = _create_job_position(client, hr_admin_headers)
        response = client.get(
            f"/hr/job-positions/{jp['id']}", headers=hr_viewer_headers
        )
        assert response.status_code == 200

    def test_viewer_cannot_create(self, client, hr_viewer_headers):
        response = client.post(
            "/hr/job-positions",
            json={"name": f"Forbidden_{uuid.uuid4().hex[:4]}"},
            headers=hr_viewer_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_update(self, client, hr_admin_headers, hr_viewer_headers):
        jp = _create_job_position(client, hr_admin_headers)
        response = client.put(
            f"/hr/job-positions/{jp['id']}",
            json={"name": f"Hijacked_{uuid.uuid4().hex[:4]}"},
            headers=hr_viewer_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_delete(self, client, hr_admin_headers, hr_viewer_headers):
        jp = _create_job_position(client, hr_admin_headers)
        response = client.delete(
            f"/hr/job-positions/{jp['id']}", headers=hr_viewer_headers
        )
        assert response.status_code == 403

    def test_hr_manager_can_create(self, client, hr_manager_headers):
        response = client.post(
            "/hr/job-positions",
            json={"name": f"MgrCreate_{uuid.uuid4().hex[:4]}"},
            headers=hr_manager_headers,
        )
        assert response.status_code == 201

    def test_hr_manager_can_update(self, client, hr_admin_headers, hr_manager_headers):
        jp = _create_job_position(client, hr_admin_headers)
        response = client.put(
            f"/hr/job-positions/{jp['id']}",
            json={"description": "Manager updated"},
            headers=hr_manager_headers,
        )
        assert response.status_code == 200

    def test_hr_manager_cannot_delete(
        self, client, hr_admin_headers, hr_manager_headers
    ):
        jp = _create_job_position(client, hr_admin_headers)
        response = client.delete(
            f"/hr/job-positions/{jp['id']}", headers=hr_manager_headers
        )
        assert response.status_code == 403

    def test_hr_admin_can_delete(self, client, hr_admin_headers):
        jp = _create_job_position(client, hr_admin_headers)
        response = client.delete(
            f"/hr/job-positions/{jp['id']}", headers=hr_admin_headers
        )
        assert response.status_code == 204

    def test_companyless_user_blocked(self, client, companyless_user_headers):
        response = client.get("/hr/job-positions", headers=companyless_user_headers)
        assert response.status_code == 403


class TestTenantScoping:
    def test_cross_tenant_get_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.company.models import Company
        from api.v1.hr.models import JobPosition

        other_company = Company(id=uuid.uuid4(), company_name="Other Tenant JP")
        db.add(other_company)
        db.commit()

        foreign_jp = JobPosition(
            id=uuid.uuid4(),
            company_id=other_company.id,
            name="Foreign Position",
        )
        db.add(foreign_jp)
        db.commit()

        response = client.get(
            f"/hr/job-positions/{foreign_jp.id}", headers=hr_admin_headers
        )
        assert response.status_code == 404

        db.delete(foreign_jp)
        db.commit()
