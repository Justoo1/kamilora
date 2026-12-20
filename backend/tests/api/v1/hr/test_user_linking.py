import uuid

from core.security import generate_otp


def _create_employee_via_api(client, headers, **fields):
    payload = {
        "first_name": fields.pop("first_name", "Link"),
        "last_name": fields.pop("last_name", "Test"),
        "employment_type": fields.pop("employment_type", "full_time"),
        **fields,
    }
    response = client.post("/hr/employees", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _make_plain_user(client, db, company_id):
    """Register + verify a user, assign them to the given company, return their id."""
    user_id, user = _make_unclaimed_user(client, db)
    user.company_id = company_id
    db.commit()
    return user_id


def _make_unclaimed_user(client, db):
    """Register + verify a user, leaving company_id unset. Returns (id, User)."""
    from api.v1.users.models import User

    email = f"plain_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    return str(user.id), user


class TestLinkUser:
    def test_link_user_success(self, client, db, hr_admin_headers, seeded_company):
        emp = _create_employee_via_api(client, hr_admin_headers)
        user_id = _make_plain_user(client, db, seeded_company.id)

        response = client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["user_id"] == user_id

    def test_link_user_cross_company_returns_422(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.company.models import Company

        other_company = Company(id=uuid.uuid4(), company_name="Other Corp")
        db.add(other_company)
        db.commit()

        emp = _create_employee_via_api(client, hr_admin_headers)
        foreign_user_id = _make_plain_user(client, db, other_company.id)

        response = client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": foreign_user_id},
            headers=hr_admin_headers,
        )
        assert response.status_code == 422, response.text

        db.delete(other_company)
        db.commit()

    def test_link_user_already_linked_to_different_employee_returns_409(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp_a = _create_employee_via_api(client, hr_admin_headers)
        emp_b = _create_employee_via_api(
            client, hr_admin_headers, first_name="Second", last_name="Emp"
        )
        user_id = _make_plain_user(client, db, seeded_company.id)

        r1 = client.post(
            f"/hr/employees/{emp_a['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_admin_headers,
        )
        assert r1.status_code == 200, r1.text

        r2 = client.post(
            f"/hr/employees/{emp_b['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_admin_headers,
        )
        assert r2.status_code == 409, r2.text
        assert emp_a["employee_number"] in r2.json()["message"]

    def test_link_user_employee_already_has_user_returns_409(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        user_id_a = _make_plain_user(client, db, seeded_company.id)
        user_id_b = _make_plain_user(client, db, seeded_company.id)

        r1 = client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": user_id_a},
            headers=hr_admin_headers,
        )
        assert r1.status_code == 200, r1.text

        r2 = client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": user_id_b},
            headers=hr_admin_headers,
        )
        assert r2.status_code == 409, r2.text
        assert "already linked" in r2.json()["message"]

    def test_link_user_nonexistent_employee_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        user_id = _make_plain_user(client, db, seeded_company.id)
        response = client.post(
            f"/hr/employees/{uuid.uuid4()}/link-user",
            json={"user_id": user_id},
            headers=hr_admin_headers,
        )
        assert response.status_code == 404, response.text


class TestUnlinkUser:
    def test_unlink_user_success(self, client, db, hr_admin_headers, seeded_company):
        emp = _create_employee_via_api(client, hr_admin_headers)
        user_id = _make_plain_user(client, db, seeded_company.id)

        client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_admin_headers,
        )

        response = client.delete(
            f"/hr/employees/{emp['id']}/link-user",
            headers=hr_admin_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["user_id"] is None

    def test_unlink_user_no_link_returns_409(self, client, hr_admin_headers):
        emp = _create_employee_via_api(client, hr_admin_headers)
        response = client.delete(
            f"/hr/employees/{emp['id']}/link-user",
            headers=hr_admin_headers,
        )
        assert response.status_code == 409, response.text
        assert "not linked" in response.json()["message"]

    def test_unlink_user_nonexistent_employee_returns_404(
        self, client, hr_admin_headers
    ):
        response = client.delete(
            f"/hr/employees/{uuid.uuid4()}/link-user",
            headers=hr_admin_headers,
        )
        assert response.status_code == 404, response.text


class TestLinkUserPermissions:
    def test_viewer_cannot_link(
        self, client, db, hr_viewer_headers, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        user_id = _make_plain_user(client, db, seeded_company.id)
        response = client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_viewer_headers,
        )
        assert response.status_code == 403, response.text

    def test_manager_cannot_link(
        self, client, db, hr_manager_headers, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        user_id = _make_plain_user(client, db, seeded_company.id)
        response = client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_manager_headers,
        )
        assert response.status_code == 403, response.text

    def test_admin_can_link(self, client, db, hr_admin_headers, seeded_company):
        emp = _create_employee_via_api(client, hr_admin_headers)
        user_id = _make_plain_user(client, db, seeded_company.id)
        response = client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200, response.text

    def test_viewer_cannot_unlink(
        self, client, db, hr_viewer_headers, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        user_id = _make_plain_user(client, db, seeded_company.id)
        client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_admin_headers,
        )
        response = client.delete(
            f"/hr/employees/{emp['id']}/link-user",
            headers=hr_viewer_headers,
        )
        assert response.status_code == 403, response.text

    def test_manager_cannot_unlink(
        self, client, db, hr_manager_headers, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        user_id = _make_plain_user(client, db, seeded_company.id)
        client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_admin_headers,
        )
        response = client.delete(
            f"/hr/employees/{emp['id']}/link-user",
            headers=hr_manager_headers,
        )
        assert response.status_code == 403, response.text

    def test_admin_can_unlink(self, client, db, hr_admin_headers, seeded_company):
        emp = _create_employee_via_api(client, hr_admin_headers)
        user_id = _make_plain_user(client, db, seeded_company.id)
        client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_admin_headers,
        )
        response = client.delete(
            f"/hr/employees/{emp['id']}/link-user",
            headers=hr_admin_headers,
        )
        assert response.status_code == 200, response.text


class TestLinkableUsersPicker:
    def test_already_linked_user_excluded(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp_a = _create_employee_via_api(client, hr_admin_headers)
        user_id = _make_plain_user(client, db, seeded_company.id)
        client.post(
            f"/hr/employees/{emp_a['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_admin_headers,
        )

        response = client.get("/hr/employees/linkable-users", headers=hr_admin_headers)
        assert response.status_code == 200, response.text
        assert user_id not in {u["id"] for u in response.json()}

    def test_unclaimed_user_not_offered(
        self, client, db, hr_admin_headers, seeded_company
    ):
        """An account with no company belongs to no school (Phase 15): many
        schools share the database, so no school may claim it."""
        user_id, user = _make_unclaimed_user(client, db)
        assert user.company_id is None

        response = client.get("/hr/employees/linkable-users", headers=hr_admin_headers)
        assert response.status_code == 200, response.text
        assert user_id not in {u["id"] for u in response.json()}

    def test_linking_unclaimed_user_refused(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        user_id, user = _make_unclaimed_user(client, db)

        response = client.post(
            f"/hr/employees/{emp['id']}/link-user",
            json={"user_id": user_id},
            headers=hr_admin_headers,
        )
        assert response.status_code == 422, response.text

        db.refresh(user)
        assert user.company_id is None

    def test_unlinked_in_company_user_still_included(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _create_employee_via_api(client, hr_admin_headers)
        user_id = _make_plain_user(client, db, seeded_company.id)

        response = client.get("/hr/employees/linkable-users", headers=hr_admin_headers)
        assert response.status_code == 200, response.text
        assert user_id in {u["id"] for u in response.json()}
