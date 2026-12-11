import uuid

from .test_handson_crud import _employee, _register_training_user, _user

# ── Helpers ──────────────────────────────────────────────────────────────────


def _curriculum_skill(client, headers, name=None):
    """Curriculum has its own skill catalog, separate from hands-on's."""
    name = name or f"CurriculumSkill_{uuid.uuid4().hex[:8]}"
    r = client.post("/hr/curriculum-skills", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _create_record(client, headers, employee_id, skill_id, trainer_id):
    return client.post(
        f"/hr/employees/{employee_id}/curriculum",
        json={"skill_id": skill_id, "trainer_id": trainer_id},
        headers=headers,
    )


def _seed_record(client, db, headers, company_id, employee_user_id=None):
    """Create skill + trainer + employee + one curriculum record; return its JSON."""
    skill_id = _curriculum_skill(client, headers)
    trainer = _user(db, company_id)
    emp = _employee(db, company_id, user_id=employee_user_id)
    resp = _create_record(client, headers, emp.id, skill_id, str(trainer.id))
    assert resp.status_code == 201, resp.text
    return resp.json(), emp, trainer


# ── Create ───────────────────────────────────────────────────────────────────


class TestCurriculumCreate:
    def test_create_returns_201_with_nested_refs(
        self, client, db, hr_admin_headers, seeded_company
    ):
        skill_id = _curriculum_skill(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)

        resp = _create_record(
            client, hr_admin_headers, emp.id, skill_id, str(trainer.id)
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["employee_id"] == str(emp.id)
        assert body["skill"]["id"] == skill_id
        assert body["trainer"]["id"] == str(trainer.id)
        assert body["state_perform"] == "submitted"
        assert body["state_train"] == "submitted"
        assert body["sent"] is False
        assert body["sessions"] == []

    def test_duplicate_skill_returns_409(
        self, client, db, hr_admin_headers, seeded_company
    ):
        skill_id = _curriculum_skill(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)
        first = _create_record(
            client, hr_admin_headers, emp.id, skill_id, str(trainer.id)
        )
        assert first.status_code == 201
        dup = _create_record(
            client, hr_admin_headers, emp.id, skill_id, str(trainer.id)
        )
        assert dup.status_code == 409

    def test_invalid_skill_returns_422(
        self, client, db, hr_admin_headers, seeded_company
    ):
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)
        resp = _create_record(
            client, hr_admin_headers, emp.id, str(uuid.uuid4()), str(trainer.id)
        )
        assert resp.status_code == 422


# ── Read / Update / Delete ───────────────────────────────────────────────────


class TestCurriculumReadUpdateDelete:
    def test_list_by_employee(self, client, db, hr_admin_headers, seeded_company):
        record, emp, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.get(
            f"/hr/employees/{emp.id}/curriculum", headers=hr_admin_headers
        )
        assert resp.status_code == 200
        assert record["id"] in [r["id"] for r in resp.json()]

    def test_update_description(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.put(
            f"/hr/curriculum/{record['id']}",
            json={"description": "Updated notes"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["description"] == "Updated notes"

    def test_delete(self, client, db, hr_admin_headers, seeded_company):
        from api.v1.hr.models import CurriculumRecord

        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.delete(f"/hr/curriculum/{record['id']}", headers=hr_admin_headers)
        assert resp.status_code == 204
        assert (
            db.query(CurriculumRecord)
            .filter(CurriculumRecord.id == record["id"])
            .first()
            is None
        )


# ── Training sessions (child rows) ───────────────────────────────────────────


class TestCurriculumSessions:
    def test_add_delete_session(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        rid = record["id"]

        add = client.post(
            f"/hr/curriculum/{rid}/sessions",
            json={"session_date": "2026-01-15", "comment": "First session"},
            headers=hr_admin_headers,
        )
        assert add.status_code == 201
        sessions = add.json()["sessions"]
        assert len(sessions) == 1
        sid = sessions[0]["id"]
        assert sessions[0]["session_date"] == "2026-01-15"

        upd = client.put(
            f"/hr/curriculum/{rid}/sessions/{sid}",
            json={"comment": "Edited"},
            headers=hr_admin_headers,
        )
        assert upd.status_code == 200
        assert upd.json()["sessions"][0]["comment"] == "Edited"

        dele = client.delete(
            f"/hr/curriculum/{rid}/sessions/{sid}", headers=hr_admin_headers
        )
        assert dele.status_code == 200
        assert dele.json()["sessions"] == []


# ── Approval tracks ──────────────────────────────────────────────────────────


class TestCurriculumApprovals:
    def test_approve_perform(self, client, db, hr_admin_headers, seeded_company):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(
            f"/hr/curriculum/{record['id']}/perform/approve", headers=hr_admin_headers
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["state_perform"] == "approved"
        assert body["date_signed_perform"] is not None
        assert body["approver_perform"] is not None
        assert body["state_train"] == "submitted"

    def test_reject_then_cancel_train(
        self, client, db, hr_admin_headers, seeded_company
    ):
        record, _, _ = _seed_record(client, db, hr_admin_headers, seeded_company.id)
        rej = client.post(
            f"/hr/curriculum/{record['id']}/train/reject", headers=hr_admin_headers
        )
        assert rej.status_code == 200
        assert rej.json()["state_train"] == "rejected"

        cancel = client.post(
            f"/hr/curriculum/{record['id']}/train/cancel", headers=hr_admin_headers
        )
        assert cancel.status_code == 200
        body = cancel.json()
        assert body["state_train"] == "submitted"
        assert body["date_signed_train"] is None
        assert body["approver_train"] is None

    def test_cannot_approve_own_record(
        self, client, db, hr_admin_headers, seeded_company
    ):
        headers, _user_obj, employee = _register_training_user(
            client, db, seeded_company, "Training Admin", link_employee=True
        )
        skill_id = _curriculum_skill(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        created = _create_record(
            client, headers, employee.id, skill_id, str(trainer.id)
        )
        assert created.status_code == 201
        resp = client.post(
            f"/hr/curriculum/{created.json()['id']}/perform/approve", headers=headers
        )
        assert resp.status_code == 403


# ── Permissions ──────────────────────────────────────────────────────────────


class TestCurriculumPermissions:
    def test_trainee_cannot_create(
        self, client, db, hr_admin_headers, hr_viewer_headers, seeded_company
    ):
        skill_id = _curriculum_skill(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)
        resp = _create_record(
            client, hr_viewer_headers, emp.id, skill_id, str(trainer.id)
        )
        assert resp.status_code == 403

    def test_manager_can_create_not_delete(
        self, client, db, hr_manager_headers, seeded_company
    ):
        record, _, _ = _seed_record(client, db, hr_manager_headers, seeded_company.id)
        resp = client.delete(
            f"/hr/curriculum/{record['id']}", headers=hr_manager_headers
        )
        assert resp.status_code == 403


# ── Tenant scoping ───────────────────────────────────────────────────────────


class TestCurriculumTenantScoping:
    def test_cross_tenant_get_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.company.models import Company
        from api.v1.hr.models import CurriculumRecord

        other = Company(id=uuid.uuid4(), company_name=f"Other_{uuid.uuid4().hex[:6]}")
        db.add(other)
        db.commit()
        emp2 = _employee(db, other.id)
        skill_id = _curriculum_skill(client, hr_admin_headers)
        foreign = CurriculumRecord(
            id=uuid.uuid4(),
            company_id=other.id,
            employee_id=emp2.id,
            skill_id=uuid.UUID(skill_id),
        )
        db.add(foreign)
        db.commit()

        resp = client.get(f"/hr/curriculum/{foreign.id}", headers=hr_admin_headers)
        assert resp.status_code == 404

        db.delete(foreign)
        db.delete(emp2)
        db.delete(other)
        db.commit()
