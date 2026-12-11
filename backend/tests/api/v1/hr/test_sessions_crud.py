import uuid

from core.security import generate_otp

# ── Helpers ──────────────────────────────────────────────────────────────────


def _training(client, headers, name=None):
    name = name or f"Training_{uuid.uuid4().hex[:8]}"
    r = client.post("/hr/trainings", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _employee(db, company_id, user_id=None):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name="Class",
        last_name="Room",
        employment_type=EmploymentType.full_time,
        status=EmployeeStatus.active,
        user_id=user_id,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _create_session(client, headers, employee_id, training_id, **extra):
    payload = {"training_id": training_id, **extra}
    return client.post(
        f"/hr/employees/{employee_id}/sessions", json=payload, headers=headers
    )


def _seed_session(client, db, headers, company_id, employee_user_id=None):
    """Create training + employee + one session record; return (json, emp, training_id)."""
    training_id = _training(client, headers)
    emp = _employee(db, company_id, user_id=employee_user_id)
    resp = _create_session(
        client,
        headers,
        emp.id,
        training_id,
        date_attended="2026-01-15",
        trainer_name="Stericycle",
    )
    assert resp.status_code == 201, resp.text
    return resp.json(), emp, training_id


def _register_training_user(client, db, company, group_name, *, link_employee=False):
    """Register a verified user in `company` with a single hr_training group,
    optionally linked to a fresh employee record. Returns (headers, user, employee)."""
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"se_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = company.id

    group = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "hr_training",
            SecurityGroup.name == group_name,
        )
        .first()
    )
    assert group is not None
    db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))
    db.commit()

    employee = None
    if link_employee:
        employee = Employee(
            id=uuid.uuid4(),
            company_id=company.id,
            first_name="Self",
            last_name="Reviewer",
            employment_type=EmploymentType.full_time,
            status=EmployeeStatus.active,
            user_id=user.id,
        )
        db.add(employee)
        db.commit()
        db.refresh(employee)

    resp = client.post("/auth/token", data={"username": email, "password": password})
    assert resp.status_code == 200, resp.text
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    return headers, user, employee


# ── Create ───────────────────────────────────────────────────────────────────


class TestSessionCreate:
    def test_create_returns_201_with_nested_refs(
        self, client, db, hr_admin_headers, seeded_company
    ):
        training_id = _training(client, hr_admin_headers)
        emp = _employee(db, seeded_company.id)

        resp = _create_session(
            client,
            hr_admin_headers,
            emp.id,
            training_id,
            date_attended="2026-02-01",
            trainer_name="Stericycle",
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["employee_id"] == str(emp.id)
        assert body["training"]["id"] == training_id
        assert body["date_attended"] == "2026-02-01"
        assert body["trainer_name"] == "Stericycle"
        assert body["state"] == "submitted"
        assert body["reviewer"] is None

    def test_unknown_employee_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        training_id = _training(client, hr_admin_headers)
        resp = _create_session(client, hr_admin_headers, uuid.uuid4(), training_id)
        assert resp.status_code == 404

    def test_invalid_training_returns_422(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        resp = _create_session(client, hr_admin_headers, emp.id, str(uuid.uuid4()))
        assert resp.status_code == 422

    def test_duplicate_training_allowed(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # Unlike hands-on, attending the same training twice is allowed.
        training_id = _training(client, hr_admin_headers)
        emp = _employee(db, seeded_company.id)
        first = _create_session(client, hr_admin_headers, emp.id, training_id)
        second = _create_session(client, hr_admin_headers, emp.id, training_id)
        assert first.status_code == 201
        assert second.status_code == 201


# ── Read / Update / Delete ───────────────────────────────────────────────────


class TestSessionReadUpdateDelete:
    def test_list_by_employee(self, client, db, hr_admin_headers, seeded_company):
        record, emp, _ = _seed_session(client, db, hr_admin_headers, seeded_company.id)
        resp = client.get(f"/hr/employees/{emp.id}/sessions", headers=hr_admin_headers)
        assert resp.status_code == 200
        ids = [r["id"] for r in resp.json()["items"]]
        assert record["id"] in ids

    def test_list_search(self, client, db, hr_admin_headers, seeded_company):
        tag = uuid.uuid4().hex[:8]
        emp = _employee(db, seeded_company.id)
        for training_name, trainer_name in (
            (f"Biosafety {tag}", "Stericycle"),
            (f"Fire Safety {tag}", "City Fire Dept"),
        ):
            resp = _create_session(
                client,
                hr_admin_headers,
                emp.id,
                _training(client, hr_admin_headers, training_name),
                trainer_name=trainer_name,
            )
            assert resp.status_code == 201, resp.text
        url = f"/hr/employees/{emp.id}/sessions"

        body = client.get(
            url, params={"q": "biosafety"}, headers=hr_admin_headers
        ).json()
        assert [s["training"]["name"] for s in body["items"]] == [f"Biosafety {tag}"]
        body = client.get(
            url, params={"q": "fire dept"}, headers=hr_admin_headers
        ).json()
        assert body["total"] == 1
        body = client.get(url, params={"q": "safety"}, headers=hr_admin_headers).json()
        assert body["total"] == 2
        body = client.get(url, params={"q": "_"}, headers=hr_admin_headers).json()
        assert body["total"] == 0

    def test_get_detail_and_404(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_session(client, db, hr_admin_headers, seeded_company.id)
        resp = client.get(f"/hr/sessions/{record['id']}", headers=hr_admin_headers)
        assert resp.status_code == 200
        assert (
            client.get(
                f"/hr/sessions/{uuid.uuid4()}", headers=hr_admin_headers
            ).status_code
            == 404
        )

    def test_update_fields(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_session(client, db, hr_admin_headers, seeded_company.id)
        resp = client.put(
            f"/hr/sessions/{record['id']}",
            json={"trainer_name": "VWR", "date_attended": "2026-03-03"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["trainer_name"] == "VWR"
        assert body["date_attended"] == "2026-03-03"

    def test_delete(self, client, db, hr_admin_headers, seeded_company):
        from api.v1.hr.models import ClassroomSession

        record, _, _ = _seed_session(client, db, hr_admin_headers, seeded_company.id)
        resp = client.delete(f"/hr/sessions/{record['id']}", headers=hr_admin_headers)
        assert resp.status_code == 204
        assert (
            db.query(ClassroomSession)
            .filter(ClassroomSession.id == record["id"])
            .first()
            is None
        )


# ── Proctor review ───────────────────────────────────────────────────────────


class TestSessionReview:
    def test_reviewed(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_session(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(
            f"/hr/sessions/{record['id']}/reviewed", headers=hr_admin_headers
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["state"] == "approved"
        assert body["reviewer"] is not None

    def test_reject_then_cancel(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_session(client, db, hr_admin_headers, seeded_company.id)
        rej = client.post(
            f"/hr/sessions/{record['id']}/rejected", headers=hr_admin_headers
        )
        assert rej.status_code == 200
        assert rej.json()["state"] == "rejected"

        cancel = client.post(
            f"/hr/sessions/{record['id']}/cancel", headers=hr_admin_headers
        )
        assert cancel.status_code == 200
        body = cancel.json()
        assert body["state"] == "submitted"
        assert body["reviewer"] is None

    def test_cannot_review_own_record(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # A proctor who IS the employee's user cannot review their own session.
        headers, user, employee = _register_training_user(
            client, db, seeded_company, "Training Admin", link_employee=True
        )
        # Catalog creation needs hr_training_config; use the admin headers for that.
        training_id = _training(client, hr_admin_headers)
        created = _create_session(client, headers, employee.id, training_id)
        assert created.status_code == 201
        record_id = created.json()["id"]

        resp = client.post(f"/hr/sessions/{record_id}/reviewed", headers=headers)
        assert resp.status_code == 403


# ── Permissions ──────────────────────────────────────────────────────────────


class TestSessionPermissions:
    def test_trainee_cannot_create(
        self, client, db, hr_admin_headers, hr_viewer_headers, seeded_company
    ):
        training_id = _training(client, hr_admin_headers)
        emp = _employee(db, seeded_company.id)
        resp = _create_session(client, hr_viewer_headers, emp.id, training_id)
        assert resp.status_code == 403

    def test_manager_can_create_not_delete(
        self, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        record, _, _ = _seed_session(client, db, hr_manager_headers, seeded_company.id)
        resp = client.delete(f"/hr/sessions/{record['id']}", headers=hr_manager_headers)
        assert resp.status_code == 403

    def test_admin_can_delete(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_session(client, db, hr_admin_headers, seeded_company.id)
        resp = client.delete(f"/hr/sessions/{record['id']}", headers=hr_admin_headers)
        assert resp.status_code == 204

    def test_trainee_cannot_review(
        self, client, db, hr_admin_headers, hr_viewer_headers, seeded_company
    ):
        record, _, _ = _seed_session(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(
            f"/hr/sessions/{record['id']}/reviewed", headers=hr_viewer_headers
        )
        assert resp.status_code == 403


# ── Tenant scoping ───────────────────────────────────────────────────────────


class TestSessionTenantScoping:
    def test_cross_tenant_get_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.company.models import Company
        from api.v1.hr.models import ClassroomSession

        other = Company(id=uuid.uuid4(), company_name=f"Other_{uuid.uuid4().hex[:6]}")
        db.add(other)
        db.commit()
        emp2 = _employee(db, other.id)
        training_id = _training(client, hr_admin_headers)  # seeded company catalog
        foreign = ClassroomSession(
            id=uuid.uuid4(),
            company_id=other.id,
            employee_id=emp2.id,
            training_id=uuid.UUID(training_id),
        )
        db.add(foreign)
        db.commit()

        resp = client.get(f"/hr/sessions/{foreign.id}", headers=hr_admin_headers)
        assert resp.status_code == 404

        db.delete(foreign)
        db.delete(emp2)
        db.delete(other)
        db.commit()
