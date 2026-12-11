import uuid

from core.security import generate_otp

# ── Helpers ──────────────────────────────────────────────────────────────────


def _skill(client, headers, name=None):
    name = name or f"Skill_{uuid.uuid4().hex[:8]}"
    r = client.post("/hr/training-skills", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _species(client, headers, name=None):
    name = name or f"Species_{uuid.uuid4().hex[:8]}"
    r = client.post("/hr/species", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _employee(db, company_id, user_id=None):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name="Hands",
        last_name="On",
        employment_type=EmploymentType.full_time,
        status=EmployeeStatus.active,
        user_id=user_id,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _user(db, company_id):
    from api.v1.users.models import User

    u = User(
        id=uuid.uuid4(),
        email=f"trainer_{uuid.uuid4().hex[:8]}@test.com",
        company_id=company_id,
        email_verified=True,
        active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _create_record(client, headers, employee_id, skill_id, species_id, trainer_id):
    payload = {
        "skill_id": skill_id,
        "species_id": species_id,
        "trainer_id": trainer_id,
    }
    return client.post(
        f"/hr/employees/{employee_id}/handson", json=payload, headers=headers
    )


def _seed_record(client, db, headers, company_id, employee_user_id=None):
    """Create skill + species + trainer + employee + one handson record; return its JSON."""
    skill_id = _skill(client, headers)
    species_id = _species(client, headers)
    trainer = _user(db, company_id)
    emp = _employee(db, company_id, user_id=employee_user_id)
    resp = _create_record(
        client, headers, emp.id, skill_id, species_id, str(trainer.id)
    )
    assert resp.status_code == 201, resp.text
    return resp.json(), emp, trainer


def _register_training_user(
    client, db, company, group_name, *, link_employee=False, extra_groups=()
):
    """Register a verified user in `company` with one hr_training group (plus any
    `extra_groups` as (app_name, group_name) pairs), optionally linked to a fresh
    employee record. Returns (headers, user, employee)."""
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"tr_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = company.id
    # Signing re-authenticates with the signature PIN (conftest.FIXTURE_PIN).
    from core.security import hash_password

    user.validation_pin = hash_password("2468")

    for app_name, name in [("hr_training", group_name), *extra_groups]:
        group = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == app_name, SecurityGroup.name == name)
            .first()
        )
        assert group is not None, f"missing security group {app_name}/{name}"
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))
    db.commit()

    employee = None
    if link_employee:
        employee = Employee(
            id=uuid.uuid4(),
            company_id=company.id,
            first_name="Self",
            last_name="Approver",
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


class TestHandsOnCreate:
    def test_create_returns_201_with_nested_refs(
        self, client, db, hr_admin_headers, seeded_company
    ):
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)

        resp = _create_record(
            client, hr_admin_headers, emp.id, skill_id, species_id, str(trainer.id)
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["employee_id"] == str(emp.id)
        assert body["skill"]["id"] == skill_id
        assert body["species"]["id"] == species_id
        assert body["trainer"]["id"] == str(trainer.id)
        assert body["state_perform"] == "submitted"
        assert body["state_train"] == "submitted"
        assert body["sent"] is False
        assert body["practices"] == []

    def test_duplicate_skill_species_returns_409(
        self, client, db, hr_admin_headers, seeded_company
    ):
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)

        first = _create_record(
            client, hr_admin_headers, emp.id, skill_id, species_id, str(trainer.id)
        )
        assert first.status_code == 201
        dup = _create_record(
            client, hr_admin_headers, emp.id, skill_id, species_id, str(trainer.id)
        )
        assert dup.status_code == 409

    def test_unknown_employee_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        resp = _create_record(
            client,
            hr_admin_headers,
            uuid.uuid4(),
            skill_id,
            species_id,
            str(trainer.id),
        )
        assert resp.status_code == 404

    def test_invalid_skill_returns_422(
        self, client, db, hr_admin_headers, seeded_company
    ):
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)
        resp = _create_record(
            client,
            hr_admin_headers,
            emp.id,
            str(uuid.uuid4()),
            species_id,
            str(trainer.id),
        )
        assert resp.status_code == 422

    def test_invalid_trainer_returns_422(
        self, client, db, hr_admin_headers, seeded_company
    ):
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        emp = _employee(db, seeded_company.id)
        resp = _create_record(
            client, hr_admin_headers, emp.id, skill_id, species_id, str(uuid.uuid4())
        )
        assert resp.status_code == 422


# ── Read / Update / Delete ───────────────────────────────────────────────────


class TestHandsOnReadUpdateDelete:
    def test_list_by_employee(self, client, db, hr_admin_headers, seeded_company):
        record, emp, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.get(f"/hr/employees/{emp.id}/handson", headers=hr_admin_headers)
        assert resp.status_code == 200
        ids = [r["id"] for r in resp.json()["items"]]
        assert record["id"] in ids

    def test_list_search_and_pagination(
        self, client, db, hr_admin_headers, seeded_company
    ):
        tag = uuid.uuid4().hex[:8]
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)
        mouse = _species(client, hr_admin_headers, f"Mouse {tag}")
        for skill_name in (f"Gavage {tag}", f"Injection {tag}", f"Gavage 100% {tag}"):
            resp = _create_record(
                client,
                hr_admin_headers,
                emp.id,
                _skill(client, hr_admin_headers, skill_name),
                mouse,
                str(trainer.id),
            )
            assert resp.status_code == 201, resp.text
        url = f"/hr/employees/{emp.id}/handson"

        body = client.get(url, params={"q": "gavage"}, headers=hr_admin_headers).json()
        assert body["total"] == 2
        # Species and trainer are searchable too.
        body = client.get(url, params={"q": "mouse"}, headers=hr_admin_headers).json()
        assert body["total"] == 3
        body = client.get(
            url, params={"q": trainer.email}, headers=hr_admin_headers
        ).json()
        assert body["total"] == 3
        # `%` is literal, not a wildcard (CB-15).
        body = client.get(url, params={"q": "%"}, headers=hr_admin_headers).json()
        assert [r["skill"]["name"] for r in body["items"]] == [f"Gavage 100% {tag}"]

        page = client.get(
            url, params={"page": 2, "size": 2}, headers=hr_admin_headers
        ).json()
        assert page["total"] == 3
        assert page["pages"] == 2
        assert len(page["items"]) == 1

    def test_get_detail_and_404(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.get(f"/hr/handson/{record['id']}", headers=hr_admin_headers)
        assert resp.status_code == 200
        assert (
            client.get(
                f"/hr/handson/{uuid.uuid4()}", headers=hr_admin_headers
            ).status_code
            == 404
        )

    def test_update_description(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.put(
            f"/hr/handson/{record['id']}",
            json={"description": "Updated notes"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["description"] == "Updated notes"

    def test_delete(self, client, db, hr_admin_headers, seeded_company):
        from api.v1.hr.models import HandsOnRecord

        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.delete(f"/hr/handson/{record['id']}", headers=hr_admin_headers)
        assert resp.status_code == 204
        assert (
            db.query(HandsOnRecord).filter(HandsOnRecord.id == record["id"]).first()
            is None
        )


# ── Practice sessions ────────────────────────────────────────────────────────


class TestHandsOnPractices:
    def test_add_update_delete_practice(
        self, client, db, hr_admin_headers, seeded_company
    ):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        rid = record["id"]

        add = client.post(
            f"/hr/handson/{rid}/practices",
            json={"practiced_on": "2026-01-15", "comment": "First session"},
            headers=hr_admin_headers,
        )
        assert add.status_code == 201
        practices = add.json()["practices"]
        assert len(practices) == 1
        pid = practices[0]["id"]
        assert practices[0]["practiced_on"] == "2026-01-15"

        upd = client.put(
            f"/hr/handson/{rid}/practices/{pid}",
            json={"comment": "Edited"},
            headers=hr_admin_headers,
        )
        assert upd.status_code == 200
        assert upd.json()["practices"][0]["comment"] == "Edited"

        dele = client.delete(
            f"/hr/handson/{rid}/practices/{pid}", headers=hr_admin_headers
        )
        assert dele.status_code == 200
        assert dele.json()["practices"] == []


# ── Approval tracks ──────────────────────────────────────────────────────────


class TestHandsOnApprovals:
    def test_approve_perform(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(
            f"/hr/handson/{record['id']}/perform/approve", headers=hr_admin_headers
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["state_perform"] == "approved"
        assert body["date_signed_perform"] is not None
        assert body["approver_perform"] is not None
        # Train track untouched
        assert body["state_train"] == "submitted"

    def test_reject_then_cancel_train(
        self, client, db, hr_admin_headers, seeded_company
    ):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        rej = client.post(
            f"/hr/handson/{record['id']}/train/reject", headers=hr_admin_headers
        )
        assert rej.status_code == 200
        assert rej.json()["state_train"] == "rejected"

        cancel = client.post(
            f"/hr/handson/{record['id']}/train/cancel", headers=hr_admin_headers
        )
        assert cancel.status_code == 200
        body = cancel.json()
        assert body["state_train"] == "submitted"
        assert body["date_signed_train"] is None
        assert body["approver_train"] is None

    def test_cannot_approve_own_record(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # An approver who IS the employee's user cannot approve their own record.
        headers, user, employee = _register_training_user(
            client, db, seeded_company, "Training Admin", link_employee=True
        )
        # Catalogs need hr_training_config (admin); the self-approver only has hr_training.
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        created = _create_record(
            client, headers, employee.id, skill_id, species_id, str(trainer.id)
        )
        assert created.status_code == 201
        record_id = created.json()["id"]

        resp = client.post(f"/hr/handson/{record_id}/perform/approve", headers=headers)
        assert resp.status_code == 403


# ── Notify trainer ───────────────────────────────────────────────────────────


class TestNotifyTrainer:
    def test_notify_sets_sent_and_posts_chatter(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.chatter.models import Message

        record, emp, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(
            f"/hr/handson/{record['id']}/notify-trainer", headers=hr_admin_headers
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["sent"] is True
        assert body["sent_at"] is not None

        msg = (
            db.query(Message)
            .filter(Message.res_model == "employees", Message.res_id == emp.id)
            .first()
        )
        assert msg is not None


# ── Permissions ──────────────────────────────────────────────────────────────


class TestHandsOnPermissions:
    def test_trainee_cannot_create(
        self, client, db, hr_admin_headers, hr_viewer_headers, seeded_company
    ):
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)
        resp = _create_record(
            client, hr_viewer_headers, emp.id, skill_id, species_id, str(trainer.id)
        )
        assert resp.status_code == 403

    def test_manager_can_create_not_delete(
        self, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        record, _, _ = _seed_record(client, db, hr_manager_headers, seeded_company.id)
        resp = client.delete(f"/hr/handson/{record['id']}", headers=hr_manager_headers)
        assert resp.status_code == 403

    def test_admin_can_delete(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.delete(f"/hr/handson/{record['id']}", headers=hr_admin_headers)
        assert resp.status_code == 204

    def test_trainee_cannot_approve(
        self, client, db, hr_admin_headers, hr_viewer_headers, seeded_company
    ):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(
            f"/hr/handson/{record['id']}/perform/approve", headers=hr_viewer_headers
        )
        assert resp.status_code == 403


# ── Tenant scoping ───────────────────────────────────────────────────────────


class TestHandsOnTenantScoping:
    def test_cross_tenant_get_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        # The admin belongs to seeded_company; fabricate another tenant's record id
        # by deleting nothing — just assert a random id is 404 within own tenant.
        from api.v1.company.models import Company
        from api.v1.hr.models import HandsOnRecord

        other = Company(id=uuid.uuid4(), company_name=f"Other_{uuid.uuid4().hex[:6]}")
        db.add(other)
        db.commit()
        emp2 = _employee(db, other.id)
        skill_id = _skill(client, hr_admin_headers)  # belongs to seeded company
        # Build a foreign record directly in DB under the other company
        foreign = HandsOnRecord(
            id=uuid.uuid4(),
            company_id=other.id,
            employee_id=emp2.id,
            skill_id=uuid.UUID(skill_id),
            species_id=uuid.UUID(_species(client, hr_admin_headers)),
        )
        # skill/species belong to seeded company but FK only checks existence;
        # the point is the record's company_id differs from the caller's.
        db.add(foreign)
        db.commit()

        resp = client.get(f"/hr/handson/{foreign.id}", headers=hr_admin_headers)
        assert resp.status_code == 404

        db.delete(foreign)
        db.delete(emp2)
        db.delete(other)
        db.commit()
