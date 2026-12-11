import uuid


def _create_employee_db(db, company_id, **extra):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name=extra.get("first_name", "Test"),
        last_name=extra.get("last_name", "User"),
        employment_type=extra.get("employment_type", EmploymentType.full_time),
        status=EmployeeStatus(extra.get("status", "active")),
        manager_id=extra.get("manager_id"),
        job_title=extra.get("job_title"),
        avatar=extra.get("avatar"),
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


class TestOrgTreeBasic:
    def test_response_shape(self, client, db, hr_admin_headers, seeded_company):
        emp = _create_employee_db(db, seeded_company.id)
        try:
            resp = client.get(
                f"/hr/employees/{emp.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 200
            body = resp.json()
            assert "employee" in body
            assert "manager_chain" in body
            assert "direct_reports" in body
        finally:
            db.delete(emp)
            db.commit()

    def test_no_manager_no_reports(self, client, db, hr_admin_headers, seeded_company):
        emp = _create_employee_db(
            db, seeded_company.id, first_name="Solo", last_name="Root"
        )
        try:
            resp = client.get(
                f"/hr/employees/{emp.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["manager_chain"] == []
            assert body["direct_reports"] == []
            assert body["employee"]["id"] == str(emp.id)
            assert body["employee"]["name"] == "Solo Root"
        finally:
            db.delete(emp)
            db.commit()

    def test_employee_node_fields(self, client, db, hr_admin_headers, seeded_company):
        emp = _create_employee_db(
            db,
            seeded_company.id,
            first_name="Field",
            last_name="Check",
            job_title="Engineer",
            avatar="https://example.com/avatar.png",
        )
        try:
            resp = client.get(
                f"/hr/employees/{emp.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 200
            node = resp.json()["employee"]
            assert node["name"] == "Field Check"
            assert node["job_title"] == "Engineer"
            assert node["avatar"] == "https://example.com/avatar.png"
            assert node["department"] is None
        finally:
            db.delete(emp)
            db.commit()

    def test_nonexistent_employee_returns_404(
        self, client, hr_admin_headers, seeded_company
    ):
        resp = client.get(
            f"/hr/employees/{uuid.uuid4()}/org-tree", headers=hr_admin_headers
        )
        assert resp.status_code == 404


class TestManagerChain:
    def test_single_manager(self, client, db, hr_admin_headers, seeded_company):
        ceo = _create_employee_db(
            db, seeded_company.id, first_name="CEO", last_name="Top"
        )
        emp = _create_employee_db(
            db,
            seeded_company.id,
            first_name="IC",
            last_name="Bottom",
            manager_id=ceo.id,
        )
        try:
            resp = client.get(
                f"/hr/employees/{emp.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 200
            chain = resp.json()["manager_chain"]
            assert len(chain) == 1
            assert chain[0]["id"] == str(ceo.id)
            assert chain[0]["name"] == "CEO Top"
        finally:
            db.delete(emp)
            db.delete(ceo)
            db.commit()

    def test_chain_ordered_direct_manager_first(
        self, client, db, hr_admin_headers, seeded_company
    ):
        ceo = _create_employee_db(
            db, seeded_company.id, first_name="CEO", last_name="One"
        )
        mgr = _create_employee_db(
            db,
            seeded_company.id,
            first_name="Manager",
            last_name="Two",
            manager_id=ceo.id,
        )
        emp = _create_employee_db(
            db,
            seeded_company.id,
            first_name="IC",
            last_name="Three",
            manager_id=mgr.id,
        )
        try:
            resp = client.get(
                f"/hr/employees/{emp.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 200
            chain = resp.json()["manager_chain"]
            assert len(chain) == 2
            assert chain[0]["id"] == str(mgr.id)
            assert chain[1]["id"] == str(ceo.id)
        finally:
            db.delete(emp)
            db.delete(mgr)
            db.delete(ceo)
            db.commit()

    def test_root_employee_has_empty_chain(
        self, client, db, hr_admin_headers, seeded_company
    ):
        ceo = _create_employee_db(
            db, seeded_company.id, first_name="CEO", last_name="Root"
        )
        emp = _create_employee_db(
            db,
            seeded_company.id,
            first_name="IC",
            last_name="Report",
            manager_id=ceo.id,
        )
        try:
            resp = client.get(
                f"/hr/employees/{ceo.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 200
            assert resp.json()["manager_chain"] == []
        finally:
            db.delete(emp)
            db.delete(ceo)
            db.commit()

    def test_circular_chain_returns_422(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp_a = _create_employee_db(
            db, seeded_company.id, first_name="A", last_name="Cycle"
        )
        emp_b = _create_employee_db(
            db,
            seeded_company.id,
            first_name="B",
            last_name="Cycle",
            manager_id=emp_a.id,
        )
        # create cycle: A → B → A
        emp_a.manager_id = emp_b.id
        db.commit()
        try:
            resp = client.get(
                f"/hr/employees/{emp_a.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 422
        finally:
            emp_a.manager_id = None
            db.commit()
            db.delete(emp_b)
            db.delete(emp_a)
            db.commit()


class TestDirectReports:
    def test_direct_reports_listed(self, client, db, hr_admin_headers, seeded_company):
        mgr = _create_employee_db(
            db, seeded_company.id, first_name="Manager", last_name="Boss"
        )
        reports = [
            _create_employee_db(
                db,
                seeded_company.id,
                first_name=f"Report{i}",
                last_name="Staff",
                manager_id=mgr.id,
            )
            for i in range(3)
        ]
        try:
            resp = client.get(
                f"/hr/employees/{mgr.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 200
            ids = {r["id"] for r in resp.json()["direct_reports"]}
            assert ids == {str(r.id) for r in reports}
        finally:
            for r in reports:
                db.delete(r)
            db.delete(mgr)
            db.commit()

    def test_inactive_reports_excluded(
        self, client, db, hr_admin_headers, seeded_company
    ):
        mgr = _create_employee_db(
            db, seeded_company.id, first_name="Manager", last_name="Filter"
        )
        active = _create_employee_db(
            db,
            seeded_company.id,
            first_name="Active",
            last_name="Staff",
            manager_id=mgr.id,
            status="active",
        )
        inactive = _create_employee_db(
            db,
            seeded_company.id,
            first_name="Inactive",
            last_name="Staff",
            manager_id=mgr.id,
            status="inactive",
        )
        try:
            resp = client.get(
                f"/hr/employees/{mgr.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 200
            ids = [r["id"] for r in resp.json()["direct_reports"]]
            assert str(active.id) in ids
            assert str(inactive.id) not in ids
        finally:
            db.delete(active)
            db.delete(inactive)
            db.delete(mgr)
            db.commit()

    def test_direct_reports_count_field(
        self, client, db, hr_admin_headers, seeded_company
    ):
        mgr = _create_employee_db(
            db, seeded_company.id, first_name="Manager", last_name="Count"
        )
        report = _create_employee_db(
            db,
            seeded_company.id,
            first_name="Report",
            last_name="HasTeam",
            manager_id=mgr.id,
        )
        nested = [
            _create_employee_db(
                db,
                seeded_company.id,
                first_name=f"Nested{i}",
                last_name="Staff",
                manager_id=report.id,
            )
            for i in range(2)
        ]
        try:
            resp = client.get(
                f"/hr/employees/{mgr.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 200
            reports_data = resp.json()["direct_reports"]
            assert len(reports_data) == 1
            assert reports_data[0]["direct_reports_count"] == 2
        finally:
            for n in nested:
                db.delete(n)
            db.delete(report)
            db.delete(mgr)
            db.commit()

    def test_direct_reports_count_zero_when_no_reports(
        self, client, db, hr_admin_headers, seeded_company
    ):
        mgr = _create_employee_db(
            db, seeded_company.id, first_name="Manager", last_name="Leaf"
        )
        report = _create_employee_db(
            db,
            seeded_company.id,
            first_name="Leaf",
            last_name="Staff",
            manager_id=mgr.id,
        )
        try:
            resp = client.get(
                f"/hr/employees/{mgr.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 200
            assert resp.json()["direct_reports"][0]["direct_reports_count"] == 0
        finally:
            db.delete(report)
            db.delete(mgr)
            db.commit()


class TestPermissionsAndScoping:
    def test_hr_viewer_can_access(self, client, db, hr_viewer_headers, seeded_company):
        emp = _create_employee_db(
            db, seeded_company.id, first_name="View", last_name="Me"
        )
        try:
            resp = client.get(
                f"/hr/employees/{emp.id}/org-tree", headers=hr_viewer_headers
            )
            assert resp.status_code == 200
        finally:
            db.delete(emp)
            db.commit()

    def test_unauthenticated_returns_401(self, client, db, seeded_company):
        emp = _create_employee_db(db, seeded_company.id)
        try:
            resp = client.get(f"/hr/employees/{emp.id}/org-tree")
            assert resp.status_code == 401
        finally:
            db.delete(emp)
            db.commit()

    def test_tenant_isolation(self, client, db, hr_admin_headers):
        from api.v1.company.models import Company

        other_company = Company(id=uuid.uuid4(), company_name="Other Corp")
        db.add(other_company)
        db.commit()
        emp = _create_employee_db(
            db, other_company.id, first_name="Other", last_name="Tenant"
        )
        try:
            resp = client.get(
                f"/hr/employees/{emp.id}/org-tree", headers=hr_admin_headers
            )
            assert resp.status_code == 404
        finally:
            db.delete(emp)
            db.delete(other_company)
            db.commit()
