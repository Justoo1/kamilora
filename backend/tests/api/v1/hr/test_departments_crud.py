import uuid


def _create_dept(client, headers, name="Engineering", **extra):
    payload = {"name": name, **extra}
    response = client.post("/hr/departments", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _create_employee(db, company_id, department_id=None, status="active", **extra):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name=extra.get("first_name", "Test"),
        last_name=extra.get("last_name", "User"),
        employment_type=EmploymentType.full_time,
        status=EmployeeStatus(status),
        department_id=department_id,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


class TestDepartmentCreate:
    def test_create_minimal_department(self, client, hr_admin_headers):
        body = _create_dept(
            client, hr_admin_headers, name=f"Finance_{uuid.uuid4().hex[:4]}"
        )
        assert body["description"] is None
        assert body["parent_id"] is None
        assert body["manager_id"] is None
        assert body["headcount"] == 0
        assert body["employees"] == []
        assert body["manager"] is None

    def test_create_with_description(self, client, hr_admin_headers):
        body = _create_dept(
            client,
            hr_admin_headers,
            name=f"Legal_{uuid.uuid4().hex[:4]}",
            description="Corporate legal team",
        )
        assert body["description"] == "Corporate legal team"

    def test_create_duplicate_name_returns_409(self, client, hr_admin_headers):
        unique_name = f"Sales_{uuid.uuid4().hex[:6]}"
        _create_dept(client, hr_admin_headers, name=unique_name)
        response = client.post(
            "/hr/departments", json={"name": unique_name}, headers=hr_admin_headers
        )
        assert response.status_code == 409
        assert unique_name in response.json()["message"]

    def test_create_with_valid_parent_id(self, client, hr_admin_headers):
        parent = _create_dept(
            client, hr_admin_headers, name=f"Operations_{uuid.uuid4().hex[:4]}"
        )
        child = _create_dept(
            client,
            hr_admin_headers,
            name=f"Ops Sub_{uuid.uuid4().hex[:4]}",
            parent_id=parent["id"],
        )
        assert child["parent_id"] == parent["id"]

    def test_create_with_invalid_parent_id_returns_422(self, client, hr_admin_headers):
        response = client.post(
            "/hr/departments",
            json={
                "name": f"Orphan_{uuid.uuid4().hex[:4]}",
                "parent_id": str(uuid.uuid4()),
            },
            headers=hr_admin_headers,
        )
        assert response.status_code == 422

    def test_create_with_inactive_manager_returns_422(
        self, client, db, hr_admin_headers, seeded_company
    ):
        inactive_emp = _create_employee(db, seeded_company.id, status="inactive")
        response = client.post(
            "/hr/departments",
            json={
                "name": f"NoGo_{uuid.uuid4().hex[:4]}",
                "manager_id": str(inactive_emp.id),
            },
            headers=hr_admin_headers,
        )
        assert response.status_code == 422
        db.delete(inactive_emp)
        db.commit()

    def test_create_with_active_manager_succeeds(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _create_employee(
            db, seeded_company.id, status="active", first_name="Jane", last_name="Doe"
        )
        body = _create_dept(
            client,
            hr_admin_headers,
            name=f"Managed_{uuid.uuid4().hex[:4]}",
            manager_id=str(emp.id),
        )
        assert body["manager_id"] == str(emp.id)
        assert body["manager"]["name"] == "Jane Doe"
        db.delete(emp)
        db.commit()


class TestDepartmentRead:
    def test_list_departments_returns_paginated(self, client, hr_admin_headers):
        _create_dept(client, hr_admin_headers, name=f"ListTest_{uuid.uuid4().hex[:4]}")
        response = client.get("/hr/departments", headers=hr_admin_headers)
        assert response.status_code == 200
        body = response.json()
        assert "items" in body
        assert "total" in body

    def test_list_search_filters_by_name(self, client, hr_admin_headers):
        unique = f"Zephyr_{uuid.uuid4().hex[:4]}"
        _create_dept(client, hr_admin_headers, name=unique)
        response = client.get(f"/hr/departments?q={unique}", headers=hr_admin_headers)
        items = response.json()["items"]
        assert any(item["name"] == unique for item in items)

    def test_list_search_excludes_non_matching(self, client, hr_admin_headers):
        other = f"Alpha_{uuid.uuid4().hex[:4]}"
        _create_dept(client, hr_admin_headers, name=other)
        response = client.get("/hr/departments?q=Zzznotmatch", headers=hr_admin_headers)
        items = response.json()["items"]
        assert all(item["name"] != other for item in items)

    def test_list_includes_headcount_for_active_employees(
        self, client, db, hr_admin_headers, seeded_company
    ):
        dept = _create_dept(client, hr_admin_headers, name=f"HC_{uuid.uuid4().hex[:4]}")
        active = _create_employee(
            db, seeded_company.id, department_id=uuid.UUID(dept["id"])
        )
        inactive = _create_employee(
            db,
            seeded_company.id,
            department_id=uuid.UUID(dept["id"]),
            status="inactive",
        )
        response = client.get("/hr/departments", headers=hr_admin_headers)
        items = {item["id"]: item for item in response.json()["items"]}
        assert items[dept["id"]]["headcount"] == 1  # only active employee counted
        active.department_id = None
        inactive.department_id = None
        db.commit()
        db.delete(active)
        db.delete(inactive)
        db.commit()

    def test_list_empty_department_has_zero_headcount(self, client, hr_admin_headers):
        dept = _create_dept(
            client, hr_admin_headers, name=f"Empty_{uuid.uuid4().hex[:4]}"
        )
        response = client.get("/hr/departments", headers=hr_admin_headers)
        items = {item["id"]: item for item in response.json()["items"]}
        assert items[dept["id"]]["headcount"] == 0

    def test_get_department_detail(self, client, hr_admin_headers):
        dept = _create_dept(
            client, hr_admin_headers, name=f"Detail_{uuid.uuid4().hex[:4]}"
        )
        response = client.get(f"/hr/departments/{dept['id']}", headers=hr_admin_headers)
        assert response.status_code == 200
        body = response.json()
        assert body["id"] == dept["id"]
        assert "employees" in body
        assert "headcount" in body

    def test_get_department_404_when_unknown(self, client, hr_admin_headers):
        response = client.get(
            f"/hr/departments/{uuid.uuid4()}", headers=hr_admin_headers
        )
        assert response.status_code == 404

    def test_get_department_detail_includes_manager_info(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _create_employee(
            db, seeded_company.id, first_name="Jane", last_name="Doe"
        )
        dept = _create_dept(
            client,
            hr_admin_headers,
            name=f"Mgr_{uuid.uuid4().hex[:4]}",
            manager_id=str(emp.id),
        )
        response = client.get(f"/hr/departments/{dept['id']}", headers=hr_admin_headers)
        body = response.json()
        assert body["manager"]["id"] == str(emp.id)
        assert body["manager"]["name"] == "Jane Doe"
        emp.department_id = None
        db.commit()
        db.delete(emp)
        db.commit()

    def test_get_department_detail_includes_employees(
        self, client, db, hr_admin_headers, seeded_company
    ):
        dept = _create_dept(
            client, hr_admin_headers, name=f"Team_{uuid.uuid4().hex[:4]}"
        )
        emp = _create_employee(
            db,
            seeded_company.id,
            department_id=uuid.UUID(dept["id"]),
            first_name="Bob",
            last_name="Smith",
        )
        response = client.get(f"/hr/departments/{dept['id']}", headers=hr_admin_headers)
        body = response.json()
        assert len(body["employees"]) == 1
        assert body["employees"][0]["name"] == "Bob Smith"
        emp.department_id = None
        db.commit()
        db.delete(emp)
        db.commit()


class TestDepartmentUpdate:
    def test_update_name(self, client, hr_admin_headers):
        dept = _create_dept(
            client, hr_admin_headers, name=f"Old_{uuid.uuid4().hex[:4]}"
        )
        new_name = f"New_{uuid.uuid4().hex[:4]}"
        response = client.put(
            f"/hr/departments/{dept['id']}",
            json={"name": new_name},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["name"] == new_name

    def test_update_description(self, client, hr_admin_headers):
        dept = _create_dept(
            client, hr_admin_headers, name=f"Desc_{uuid.uuid4().hex[:4]}"
        )
        response = client.put(
            f"/hr/departments/{dept['id']}",
            json={"description": "Updated description"},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["description"] == "Updated description"

    def test_update_name_to_existing_name_returns_409(self, client, hr_admin_headers):
        taken = f"Taken_{uuid.uuid4().hex[:6]}"
        _create_dept(client, hr_admin_headers, name=taken)
        dept = _create_dept(
            client, hr_admin_headers, name=f"Other_{uuid.uuid4().hex[:4]}"
        )
        response = client.put(
            f"/hr/departments/{dept['id']}",
            json={"name": taken},
            headers=hr_admin_headers,
        )
        assert response.status_code == 409

    def test_update_name_to_own_name_succeeds(self, client, hr_admin_headers):
        dept = _create_dept(
            client, hr_admin_headers, name=f"Same_{uuid.uuid4().hex[:4]}"
        )
        response = client.put(
            f"/hr/departments/{dept['id']}",
            json={"name": dept["name"]},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200

    def test_update_with_inactive_manager_returns_422(
        self, client, db, hr_admin_headers, seeded_company
    ):
        dept = _create_dept(
            client, hr_admin_headers, name=f"Upd_{uuid.uuid4().hex[:4]}"
        )
        inactive = _create_employee(db, seeded_company.id, status="inactive")
        response = client.put(
            f"/hr/departments/{dept['id']}",
            json={"manager_id": str(inactive.id)},
            headers=hr_admin_headers,
        )
        assert response.status_code == 422
        db.delete(inactive)
        db.commit()

    def test_update_404_when_unknown(self, client, hr_admin_headers):
        response = client.put(
            f"/hr/departments/{uuid.uuid4()}",
            json={"name": "Ghost"},
            headers=hr_admin_headers,
        )
        assert response.status_code == 404

    def test_partial_update_does_not_touch_other_fields(self, client, hr_admin_headers):
        dept = _create_dept(
            client,
            hr_admin_headers,
            name=f"Partial_{uuid.uuid4().hex[:4]}",
            description="Keep me",
        )
        response = client.put(
            f"/hr/departments/{dept['id']}",
            json={"name": f"Renamed_{uuid.uuid4().hex[:4]}"},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["description"] == "Keep me"


class TestDepartmentDelete:
    def test_delete_empty_department_returns_204(self, client, hr_admin_headers):
        dept = _create_dept(
            client, hr_admin_headers, name=f"Del_{uuid.uuid4().hex[:4]}"
        )
        response = client.delete(
            f"/hr/departments/{dept['id']}", headers=hr_admin_headers
        )
        assert response.status_code == 204

    def test_deleted_department_is_gone(self, client, db, hr_admin_headers):
        from api.v1.hr.models import Department

        dept = _create_dept(
            client, hr_admin_headers, name=f"Gone_{uuid.uuid4().hex[:4]}"
        )
        client.delete(f"/hr/departments/{dept['id']}", headers=hr_admin_headers)
        row = db.query(Department).filter(Department.id == dept["id"]).first()
        assert row is None

    def test_delete_department_with_employees_returns_409(
        self, client, db, hr_admin_headers, seeded_company
    ):
        dept = _create_dept(
            client, hr_admin_headers, name=f"Busy_{uuid.uuid4().hex[:4]}"
        )
        emp = _create_employee(
            db, seeded_company.id, department_id=uuid.UUID(dept["id"])
        )
        response = client.delete(
            f"/hr/departments/{dept['id']}", headers=hr_admin_headers
        )
        assert response.status_code == 409
        assert "employee" in response.json()["message"].lower()
        assert "1" in response.json()["message"]
        emp.department_id = None
        db.commit()
        client.delete(f"/hr/departments/{dept['id']}", headers=hr_admin_headers)
        db.delete(emp)
        db.commit()

    def test_delete_404_when_unknown(self, client, hr_admin_headers):
        response = client.delete(
            f"/hr/departments/{uuid.uuid4()}", headers=hr_admin_headers
        )
        assert response.status_code == 404


class TestPermissions:
    def test_viewer_can_list(self, client, hr_viewer_headers):
        response = client.get("/hr/departments", headers=hr_viewer_headers)
        assert response.status_code == 200

    def test_viewer_can_get(self, client, hr_admin_headers, hr_viewer_headers):
        dept = _create_dept(
            client, hr_admin_headers, name=f"ViewGet_{uuid.uuid4().hex[:4]}"
        )
        response = client.get(
            f"/hr/departments/{dept['id']}", headers=hr_viewer_headers
        )
        assert response.status_code == 200

    def test_viewer_cannot_create(self, client, hr_viewer_headers):
        response = client.post(
            "/hr/departments",
            json={"name": f"Forbidden_{uuid.uuid4().hex[:4]}"},
            headers=hr_viewer_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_update(self, client, hr_admin_headers, hr_viewer_headers):
        dept = _create_dept(
            client, hr_admin_headers, name=f"Perm_{uuid.uuid4().hex[:4]}"
        )
        response = client.put(
            f"/hr/departments/{dept['id']}",
            json={"name": f"Hijacked_{uuid.uuid4().hex[:4]}"},
            headers=hr_viewer_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_delete(self, client, hr_admin_headers, hr_viewer_headers):
        dept = _create_dept(
            client, hr_admin_headers, name=f"Guard_{uuid.uuid4().hex[:4]}"
        )
        response = client.delete(
            f"/hr/departments/{dept['id']}", headers=hr_viewer_headers
        )
        assert response.status_code == 403

    def test_hr_manager_can_create(self, client, hr_manager_headers):
        response = client.post(
            "/hr/departments",
            json={"name": f"MgrCreate_{uuid.uuid4().hex[:4]}"},
            headers=hr_manager_headers,
        )
        assert response.status_code == 201

    def test_hr_manager_can_update(self, client, hr_admin_headers, hr_manager_headers):
        dept = _create_dept(
            client, hr_admin_headers, name=f"MgrUpd_{uuid.uuid4().hex[:4]}"
        )
        response = client.put(
            f"/hr/departments/{dept['id']}",
            json={"description": "Manager updated"},
            headers=hr_manager_headers,
        )
        assert response.status_code == 200

    def test_hr_manager_cannot_delete(
        self, client, hr_admin_headers, hr_manager_headers
    ):
        dept = _create_dept(
            client, hr_admin_headers, name=f"NoDel_{uuid.uuid4().hex[:4]}"
        )
        response = client.delete(
            f"/hr/departments/{dept['id']}", headers=hr_manager_headers
        )
        assert response.status_code == 403

    def test_hr_admin_can_delete(self, client, hr_admin_headers):
        dept = _create_dept(
            client, hr_admin_headers, name=f"AdminDel_{uuid.uuid4().hex[:4]}"
        )
        response = client.delete(
            f"/hr/departments/{dept['id']}", headers=hr_admin_headers
        )
        assert response.status_code == 204

    def test_hr_groups_synced(self, db):
        from api.v1.security_groups.models import SecurityGroup

        rows = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name.in_(["hr_departments", "hr_employees"]))
            .all()
        )
        by_app = {}
        for r in rows:
            by_app.setdefault(r.app_name, set()).add(r.name)
        assert {
            "Department Admin",
            "Department Manager",
            "Department User",
        } <= by_app.get("hr_departments", set())
        assert {"Employee Admin", "Employee Manager", "Employee User"} <= by_app.get(
            "hr_employees", set()
        )

    def test_companyless_user_blocked(self, client, companyless_user_headers):
        response = client.get("/hr/departments", headers=companyless_user_headers)
        assert response.status_code == 403


class TestTenantScoping:
    def test_cross_tenant_get_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.company.models import Company
        from api.v1.hr.models import Department

        other_company = Company(id=uuid.uuid4(), company_name="Other Tenant HR")
        db.add(other_company)
        db.commit()

        foreign_dept = Department(
            id=uuid.uuid4(),
            company_id=other_company.id,
            name="Foreign Dept",
        )
        db.add(foreign_dept)
        db.commit()

        response = client.get(
            f"/hr/departments/{foreign_dept.id}", headers=hr_admin_headers
        )
        assert response.status_code == 404

        db.delete(foreign_dept)
        db.commit()

    def test_cross_tenant_parent_id_rejected(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.company.models import Company
        from api.v1.hr.models import Department

        other_company = Company(id=uuid.uuid4(), company_name="Other Tenant HR 2")
        db.add(other_company)
        db.commit()

        foreign_dept = Department(
            id=uuid.uuid4(),
            company_id=other_company.id,
            name="Foreign Parent",
        )
        db.add(foreign_dept)
        db.commit()

        response = client.post(
            "/hr/departments",
            json={
                "name": f"CrossChild_{uuid.uuid4().hex[:4]}",
                "parent_id": str(foreign_dept.id),
            },
            headers=hr_admin_headers,
        )
        assert response.status_code == 422

        db.delete(foreign_dept)
        db.commit()
