import uuid

from core.security import generate_otp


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
        user_id=extra.get("user_id"),
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _make_user_with_picture(client, db, company_id, picture):
    """Register + verify a user, assign them to the company, and set a profile picture."""
    from api.v1.user_profiles.models import UserProfile
    from api.v1.users.models import User

    email = f"orgchart_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = company_id
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    profile.picture = picture
    db.commit()
    return user


class TestOrgChartAvatar:
    def test_falls_back_to_linked_user_picture(
        self, client, db, hr_admin_headers, seeded_company
    ):
        user = _make_user_with_picture(
            client, db, seeded_company.id, "/uploads/profile_pics/abc.png"
        )
        emp = _create_employee_db(
            db,
            seeded_company.id,
            user_id=user.id,
            first_name="Photo",
            last_name="Person",
        )
        try:
            resp = client.get("/hr/org-chart/employees", headers=hr_admin_headers)
            assert resp.status_code == 200, resp.text
            item = next(e for e in resp.json() if e["id"] == str(emp.id))
            assert item["avatar"] == "/uploads/profile_pics/abc.png"
        finally:
            db.delete(emp)
            db.commit()

    def test_explicit_employee_avatar_takes_precedence(
        self, client, db, hr_admin_headers, seeded_company
    ):
        user = _make_user_with_picture(
            client, db, seeded_company.id, "/uploads/profile_pics/user.png"
        )
        emp = _create_employee_db(
            db,
            seeded_company.id,
            user_id=user.id,
            avatar="/uploads/employee_avatars/explicit.png",
            first_name="Explicit",
            last_name="Avatar",
        )
        try:
            resp = client.get("/hr/org-chart/employees", headers=hr_admin_headers)
            assert resp.status_code == 200, resp.text
            item = next(e for e in resp.json() if e["id"] == str(emp.id))
            assert item["avatar"] == "/uploads/employee_avatars/explicit.png"
        finally:
            db.delete(emp)
            db.commit()

    def test_no_avatar_no_linked_user_returns_none(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_db(
            db, seeded_company.id, first_name="No", last_name="Photo"
        )
        try:
            resp = client.get("/hr/org-chart/employees", headers=hr_admin_headers)
            assert resp.status_code == 200, resp.text
            item = next(e for e in resp.json() if e["id"] == str(emp.id))
            assert item["avatar"] is None
        finally:
            db.delete(emp)
            db.commit()


class TestOrgChartSavedLayoutSync:
    """End-to-end regression for: a saved layout exists, someone creates a new
    employee and assigns their manager afterward (not at creation time) — the
    employee must show up in the saved layout on the very next load, not just
    via "Rebuild from live data"."""

    def test_employee_assigned_a_manager_after_creation_appears_in_saved_layout(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        from api.v1.hr.models import Employee, HrOrgChartData

        root = _create_employee_db(
            db, isolated_hr_company.id, first_name="Root", last_name="Boss"
        )
        new_emp_id = None
        try:
            # Establish a saved layout containing just the root, as if someone
            # had used "Edit Layout" -> "Save Layout" before the new hire existed.
            save = client.put(
                "/hr/org-chart?variant=standard",
                json={"records": [{"id": str(root.id), "text": "Root Boss"}]},
                headers=isolated_hr_admin_headers,
            )
            assert save.status_code == 200, save.text

            # Create the new employee with NO manager yet...
            create = client.post(
                "/hr/employees",
                json={
                    "first_name": "New",
                    "last_name": "Hire",
                    "employment_type": "full_time",
                },
                headers=isolated_hr_admin_headers,
            )
            assert create.status_code == 201, create.text
            new_emp_id = create.json()["id"]

            # ...then assign their manager afterward, via a separate edit.
            update = client.put(
                f"/hr/employees/{new_emp_id}",
                json={"manager_id": str(root.id)},
                headers=isolated_hr_admin_headers,
            )
            assert update.status_code == 200, update.text

            fetch = client.get(
                "/hr/org-chart?variant=standard", headers=isolated_hr_admin_headers
            )
            assert fetch.status_code == 200, fetch.text
            records = fetch.json()["records"] or []
            node_ids = {r["id"] for r in records if "from" not in r}
            edges = [r for r in records if "from" in r]

            assert new_emp_id in node_ids, (
                "New hire must appear in the saved layout without needing "
                "'Rebuild from live data'"
            )
            assert any(
                e["from"] == str(root.id) and e["to"] == new_emp_id for e in edges
            )
        finally:
            if new_emp_id:
                db.query(Employee).filter(Employee.id == new_emp_id).delete()
            db.delete(root)
            db.query(HrOrgChartData).filter(
                HrOrgChartData.company_id == isolated_hr_company.id
            ).delete()
            db.commit()

    def test_renamed_employee_shows_new_name_in_saved_layout(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        """An employee renamed after their node was saved must show the new
        name on the very next load — not the name frozen at the last save."""
        from api.v1.hr.models import HrOrgChartData

        root = _create_employee_db(
            db, isolated_hr_company.id, first_name="Root", last_name="Boss"
        )
        report = _create_employee_db(
            db,
            isolated_hr_company.id,
            first_name="Before",
            last_name="Rename",
            manager_id=root.id,
        )
        try:
            save = client.put(
                "/hr/org-chart?variant=standard",
                json={
                    "records": [
                        {"id": str(root.id), "text": "Root Boss"},
                        {
                            "id": str(report.id),
                            "text": "Before Rename\n",
                            "x": 250,
                            "y": 130,
                        },
                    ]
                },
                headers=isolated_hr_admin_headers,
            )
            assert save.status_code == 200, save.text

            rename = client.put(
                f"/hr/employees/{report.id}",
                json={"first_name": "After", "last_name": "Rename"},
                headers=isolated_hr_admin_headers,
            )
            assert rename.status_code == 200, rename.text

            fetch = client.get(
                "/hr/org-chart?variant=standard", headers=isolated_hr_admin_headers
            )
            assert fetch.status_code == 200, fetch.text
            records = fetch.json()["records"] or []
            nodes_by_id = {r["id"]: r for r in records if "from" not in r}

            renamed_node = nodes_by_id[str(report.id)]
            assert "After Rename" in renamed_node["text"]
            assert "Before Rename" not in renamed_node["text"]
            # The manually-dragged position from the original save is untouched.
            assert renamed_node["x"] == 250
            assert renamed_node["y"] == 130
        finally:
            db.delete(report)
            db.delete(root)
            db.query(HrOrgChartData).filter(
                HrOrgChartData.company_id == isolated_hr_company.id
            ).delete()
            db.commit()
