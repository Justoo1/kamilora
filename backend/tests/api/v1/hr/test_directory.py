import uuid

import pytest

from core.security import generate_otp

FORBIDDEN_FIELDS = {
    "user_id",
    "partner_id",
    "personal_email",
    "personal_phone",
    "date_of_birth",
    "gender",
    "nationality",
    "notes",
    "address_line1",
    "address_line2",
    "city",
    "state",
    "postal_code",
    "country",
}


@pytest.fixture
def plain_user_headers(client, db, seeded_company):
    """Authenticated user with a company but no HR security group."""
    email = f"plain_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    client.post("/auth/register", json={"email": email, "password": password})

    from api.v1.users.models import User

    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = seeded_company.id
    db.commit()

    response = client.post(
        "/auth/token", data={"username": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _make_dept(db, company_id, name=None):
    from api.v1.hr.models import Department

    dept = Department(
        id=uuid.uuid4(),
        company_id=company_id,
        name=name or f"Dept-{uuid.uuid4().hex[:6]}",
    )
    db.add(dept)
    db.commit()
    db.refresh(dept)
    return dept


def _make_employee(db, company_id, **kwargs):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name=kwargs.get("first_name", "Test"),
        last_name=kwargs.get("last_name", "User"),
        preferred_name=kwargs.get("preferred_name"),
        employment_type=kwargs.get("employment_type", EmploymentType.full_time),
        status=EmployeeStatus(kwargs.get("status", "active")),
        department_id=kwargs.get("department_id"),
        job_title=kwargs.get("job_title"),
        work_email=kwargs.get("work_email"),
        work_phone=kwargs.get("work_phone"),
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


class TestDirectoryAuth:
    def test_unauthenticated_returns_401(self, client):
        response = client.get("/hr/directory")
        assert response.status_code == 401

    def test_plain_user_can_access_directory(
        self, client, plain_user_headers, db, seeded_company
    ):
        response = client.get("/hr/directory", headers=plain_user_headers)
        assert response.status_code == 200

    def test_hr_viewer_can_access_directory(self, client, hr_viewer_headers):
        response = client.get("/hr/directory", headers=hr_viewer_headers)
        assert response.status_code == 200


class TestDirectoryStatusFilter:
    def test_active_employees_appear(
        self, client, plain_user_headers, db, seeded_company
    ):
        emp = _make_employee(
            db, seeded_company.id, first_name="Active", last_name="Visible"
        )
        try:
            # `seeded_company` is shared and never rolled back across the test
            # session, so the directory's default page can hold far more rows
            # than this one by the time a full-suite run reaches here. Search
            # by this employee's own distinctive name instead of assuming it
            # lands on an unfiltered page 1 (same approach as TestDirectorySearch
            # below).
            response = client.get(
                "/hr/directory", headers=plain_user_headers, params={"q": "Visible"}
            )
            assert response.status_code == 200
            ids = [item["id"] for item in response.json()["items"]]
            assert str(emp.id) in ids
        finally:
            db.delete(emp)
            db.commit()

    def test_inactive_employees_excluded(
        self, client, plain_user_headers, db, seeded_company
    ):
        emp = _make_employee(
            db,
            seeded_company.id,
            first_name="Gone",
            last_name="Inactive",
            status="inactive",
        )
        try:
            response = client.get("/hr/directory", headers=plain_user_headers)
            assert response.status_code == 200
            ids = [item["id"] for item in response.json()["items"]]
            assert str(emp.id) not in ids
        finally:
            db.delete(emp)
            db.commit()

    def test_on_leave_employees_excluded(
        self, client, plain_user_headers, db, seeded_company
    ):
        emp = _make_employee(
            db,
            seeded_company.id,
            first_name="Away",
            last_name="OnLeave",
            status="on_leave",
        )
        try:
            response = client.get("/hr/directory", headers=plain_user_headers)
            assert response.status_code == 200
            ids = [item["id"] for item in response.json()["items"]]
            assert str(emp.id) not in ids
        finally:
            db.delete(emp)
            db.commit()


class TestDirectorySearch:
    def test_search_by_first_name(self, client, plain_user_headers, db, seeded_company):
        emp = _make_employee(
            db, seeded_company.id, first_name="Zephyrine", last_name="Querysearch"
        )
        try:
            response = client.get(
                "/hr/directory?q=Zephyrine", headers=plain_user_headers
            )
            assert response.status_code == 200
            ids = [item["id"] for item in response.json()["items"]]
            assert str(emp.id) in ids
        finally:
            db.delete(emp)
            db.commit()

    def test_search_by_last_name(self, client, plain_user_headers, db, seeded_company):
        emp = _make_employee(
            db, seeded_company.id, first_name="Find", last_name="Uniquelastname"
        )
        try:
            response = client.get(
                "/hr/directory?q=Uniquelastname", headers=plain_user_headers
            )
            assert response.status_code == 200
            ids = [item["id"] for item in response.json()["items"]]
            assert str(emp.id) in ids
        finally:
            db.delete(emp)
            db.commit()

    def test_search_by_preferred_name(
        self, client, plain_user_headers, db, seeded_company
    ):
        emp = _make_employee(
            db,
            seeded_company.id,
            first_name="Elizabeth",
            last_name="Windsor",
            preferred_name="Libby",
        )
        try:
            response = client.get("/hr/directory?q=Libby", headers=plain_user_headers)
            assert response.status_code == 200
            ids = [item["id"] for item in response.json()["items"]]
            assert str(emp.id) in ids
        finally:
            db.delete(emp)
            db.commit()

    def test_search_by_work_email(self, client, plain_user_headers, db, seeded_company):
        email = f"uniqueaddr_{uuid.uuid4().hex[:6]}@corp.example.com"
        emp = _make_employee(
            db,
            seeded_company.id,
            first_name="Email",
            last_name="Search",
            work_email=email,
        )
        try:
            response = client.get(
                f"/hr/directory?q={email}", headers=plain_user_headers
            )
            assert response.status_code == 200
            ids = [item["id"] for item in response.json()["items"]]
            assert str(emp.id) in ids
        finally:
            db.delete(emp)
            db.commit()

    def test_search_by_job_title(self, client, plain_user_headers, db, seeded_company):
        emp = _make_employee(
            db,
            seeded_company.id,
            first_name="Job",
            last_name="Title",
            job_title="ChiefUniqueOfficer",
        )
        try:
            response = client.get(
                "/hr/directory?q=ChiefUniqueOfficer", headers=plain_user_headers
            )
            assert response.status_code == 200
            ids = [item["id"] for item in response.json()["items"]]
            assert str(emp.id) in ids
        finally:
            db.delete(emp)
            db.commit()

    def test_search_by_department_name(
        self, client, plain_user_headers, db, seeded_company
    ):
        dept = _make_dept(db, seeded_company.id, name="Xenobiology")
        emp = _make_employee(
            db,
            seeded_company.id,
            first_name="Dept",
            last_name="Match",
            department_id=dept.id,
        )
        try:
            response = client.get(
                "/hr/directory?q=Xenobiology", headers=plain_user_headers
            )
            assert response.status_code == 200
            ids = [item["id"] for item in response.json()["items"]]
            assert str(emp.id) in ids
        finally:
            db.delete(emp)
            db.delete(dept)
            db.commit()

    def test_search_returns_empty_on_no_match(
        self, client, plain_user_headers, db, seeded_company
    ):
        response = client.get(
            "/hr/directory?q=zzz_no_match_xyz_abc_999", headers=plain_user_headers
        )
        assert response.status_code == 200
        assert response.json()["items"] == []


class TestDirectoryDepartmentFilter:
    def test_department_id_filter(self, client, plain_user_headers, db, seeded_company):
        dept_a = _make_dept(db, seeded_company.id, name="FilterAlpha")
        dept_b = _make_dept(db, seeded_company.id, name="FilterBeta")
        emp_a = _make_employee(
            db,
            seeded_company.id,
            first_name="Alpha",
            last_name="Worker",
            department_id=dept_a.id,
        )
        emp_b = _make_employee(
            db,
            seeded_company.id,
            first_name="Beta",
            last_name="Worker",
            department_id=dept_b.id,
        )
        try:
            response = client.get(
                f"/hr/directory?department_id={dept_a.id}", headers=plain_user_headers
            )
            assert response.status_code == 200
            ids = [item["id"] for item in response.json()["items"]]
            assert str(emp_a.id) in ids
            assert str(emp_b.id) not in ids
        finally:
            for obj in [emp_a, emp_b, dept_a, dept_b]:
                db.delete(obj)
            db.commit()


class TestDirectorySort:
    def test_default_sort_by_last_name_ascending(
        self, client, plain_user_headers, db, seeded_company
    ):
        # Use unusual last names to avoid collisions with other test data
        emp_z = _make_employee(
            db, seeded_company.id, first_name="A", last_name="Zzz_SortTest"
        )
        emp_a = _make_employee(
            db, seeded_company.id, first_name="A", last_name="Aaa_SortTest"
        )
        try:
            response = client.get(
                "/hr/directory?q=SortTest", headers=plain_user_headers
            )
            assert response.status_code == 200
            items = response.json()["items"]
            last_names = [i["last_name"] for i in items]
            assert last_names == sorted(last_names)
            assert items[0]["last_name"] == "Aaa_SortTest"
        finally:
            db.delete(emp_z)
            db.delete(emp_a)
            db.commit()


class TestDirectoryResponseSchema:
    def test_response_contains_expected_fields(
        self, client, plain_user_headers, db, seeded_company
    ):
        emp = _make_employee(
            db,
            seeded_company.id,
            first_name="Schema",
            last_name="Test",
            preferred_name="Schemie",
            job_title="Tester",
            work_email="schema@test.example.com",
            work_phone="+1-555-0001",
        )
        try:
            response = client.get(
                "/hr/directory?q=schema@test.example.com", headers=plain_user_headers
            )
            assert response.status_code == 200
            items = response.json()["items"]
            assert len(items) == 1
            item = items[0]
            assert item["id"] == str(emp.id)
            assert item["first_name"] == "Schema"
            assert item["last_name"] == "Test"
            assert item["preferred_name"] == "Schemie"
            assert item["job_title"] == "Tester"
            assert item["work_email"] == "schema@test.example.com"
            assert item["work_phone"] == "+1-555-0001"
        finally:
            db.delete(emp)
            db.commit()

    def test_response_never_contains_forbidden_fields(
        self, client, plain_user_headers, db, seeded_company
    ):
        emp = _make_employee(
            db, seeded_company.id, first_name="Private", last_name="Fieldtest"
        )
        try:
            response = client.get(
                "/hr/directory?q=Fieldtest", headers=plain_user_headers
            )
            assert response.status_code == 200
            items = response.json()["items"]
            assert len(items) >= 1
            item = next(i for i in items if i["id"] == str(emp.id))
            for field in FORBIDDEN_FIELDS:
                assert field not in item, (
                    f"Forbidden field '{field}' appeared in directory response"
                )
        finally:
            db.delete(emp)
            db.commit()

    def test_department_field_contains_name_only(
        self, client, plain_user_headers, db, seeded_company
    ):
        dept = _make_dept(db, seeded_company.id, name="DeptSchemaCheck")
        emp = _make_employee(
            db,
            seeded_company.id,
            first_name="Dept",
            last_name="Schemacheck",
            department_id=dept.id,
        )
        try:
            response = client.get(
                "/hr/directory?q=Schemacheck", headers=plain_user_headers
            )
            assert response.status_code == 200
            items = response.json()["items"]
            assert len(items) >= 1
            item = next(i for i in items if i["id"] == str(emp.id))
            assert item["department"] == {"id": str(dept.id), "name": "DeptSchemaCheck"}
        finally:
            db.delete(emp)
            db.delete(dept)
            db.commit()
