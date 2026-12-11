"""Competency search — 'who is approved-competent on skill X (× species)?'."""

import uuid

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user

from .test_handson_crud import _employee, _skill, _species, _user


def _seed_approved(client, db, headers, company_id, *, track="perform"):
    """Create a handson record and approve the given track; return (record, emp, skill_id, species_id)."""
    skill_id = _skill(client, headers)
    species_id = _species(client, headers)
    trainer = _user(db, company_id)
    emp = _employee(db, company_id)
    r = client.post(
        f"/hr/employees/{emp.id}/handson",
        json={
            "skill_id": skill_id,
            "species_id": species_id,
            "trainer_id": str(trainer.id),
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    rec = r.json()
    appr = client.post(f"/hr/handson/{rec['id']}/{track}/approve", headers=headers)
    assert appr.status_code == 200, appr.text
    return rec, emp, skill_id, species_id


def _headers_for_groups(db, company_id, groups):
    """A user holding exactly `groups` [(app_name, group_name)] — nothing else."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"cs_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, password="TestPassword123!")
    db.refresh(user)
    user.company_id = company_id
    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name, SecurityGroup.name == group_name
            )
            .one()
        )
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company_id))
    db.commit()
    return bearer_for_email(email)


def _search(client, headers, skill_id, **params):
    qs = {"skill_id": skill_id, **params}
    query = "&".join(f"{k}={v}" for k, v in qs.items())
    return client.get(f"/hr/competency-search?{query}", headers=headers)


class TestCompetencySearch:
    def test_finds_approved_employee(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _rec, emp, skill_id, species_id = _seed_approved(
            client, db, hr_admin_headers, seeded_company.id
        )
        resp = _search(client, hr_admin_headers, skill_id)
        assert resp.status_code == 200, resp.text
        rows = resp.json()
        match = [r for r in rows if r["employee_id"] == str(emp.id)]
        assert len(match) == 1
        assert match[0]["skill"]["id"] == skill_id
        assert match[0]["track"] == "perform"
        assert match[0]["date_signed"] is not None
        assert match[0]["approver"] is not None

    def test_inactive_employee_not_returned(
        self, client, db, hr_admin_headers, seeded_company
    ):
        """An archived employee's approvals don't make them available."""
        from api.v1.hr.models import EmployeeStatus

        _rec, emp, skill_id, _species_id = _seed_approved(
            client, db, hr_admin_headers, seeded_company.id
        )
        emp.status = EmployeeStatus.inactive
        db.commit()
        resp = _search(client, hr_admin_headers, skill_id)
        assert resp.status_code == 200
        assert [r for r in resp.json() if r["employee_id"] == str(emp.id)] == []

        # On leave is still employed — still listed.
        emp.status = EmployeeStatus.on_leave
        db.commit()
        resp = _search(client, hr_admin_headers, skill_id)
        assert any(r["employee_id"] == str(emp.id) for r in resp.json())

    def test_unapproved_not_returned(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # Create a record but DON'T approve perform → must not match a perform search.
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)
        client.post(
            f"/hr/employees/{emp.id}/handson",
            json={
                "skill_id": skill_id,
                "species_id": species_id,
                "trainer_id": str(trainer.id),
            },
            headers=hr_admin_headers,
        )
        resp = _search(client, hr_admin_headers, skill_id)
        assert resp.status_code == 200
        assert [r for r in resp.json() if r["employee_id"] == str(emp.id)] == []

    def test_species_filter(self, client, db, hr_admin_headers, seeded_company):
        _rec, emp, skill_id, species_id = _seed_approved(
            client, db, hr_admin_headers, seeded_company.id
        )
        # Matching species → found.
        assert any(
            r["employee_id"] == str(emp.id)
            for r in _search(
                client, hr_admin_headers, skill_id, species_id=species_id
            ).json()
        )
        # A different species → not found.
        other_species = _species(client, hr_admin_headers)
        assert not any(
            r["employee_id"] == str(emp.id)
            for r in _search(
                client, hr_admin_headers, skill_id, species_id=other_species
            ).json()
        )

    def test_track_filter(self, client, db, hr_admin_headers, seeded_company):
        # Approve only the TRAIN track.
        _rec, emp, skill_id, _sp = _seed_approved(
            client, db, hr_admin_headers, seeded_company.id, track="train"
        )
        # perform search → not found; train search → found.
        assert not any(
            r["employee_id"] == str(emp.id)
            for r in _search(client, hr_admin_headers, skill_id, track="perform").json()
        )
        assert any(
            r["employee_id"] == str(emp.id)
            for r in _search(client, hr_admin_headers, skill_id, track="train").json()
        )

    def test_invalid_track_422(self, client, hr_admin_headers, seeded_company):
        skill_id = _skill(client, hr_admin_headers)
        resp = _search(client, hr_admin_headers, skill_id, track="bogus")
        assert resp.status_code == 422

    def test_unknown_skill_422(self, client, hr_admin_headers, seeded_company):
        resp = _search(client, hr_admin_headers, str(uuid.uuid4()))
        assert resp.status_code == 422

    @pytest.mark.parametrize(
        "groups",
        [
            [("hr_employees", "Employee User")],
            [("hr_training", "Training Manager")],
        ],
        ids=["employee_user", "training_manager"],
    )
    def test_allowed_groups_can_search(
        self, client, db, hr_admin_headers, seeded_company, groups
    ):
        """Every Employee User may look up who is competent — not only the
        training-record readers — and gets the pickers the page needs."""
        _rec, emp, skill_id, species_id = _seed_approved(
            client, db, hr_admin_headers, seeded_company.id
        )
        headers = _headers_for_groups(db, seeded_company.id, groups)

        resp = _search(client, headers, skill_id)
        assert resp.status_code == 200, resp.text
        assert any(r["employee_id"] == str(emp.id) for r in resp.json())

        # Pickers: searched by name so the shared tenant's other rows can't
        # push this one off the first page.
        skill_name = client.get(
            f"/hr/training-skills/{skill_id}", headers=hr_admin_headers
        ).json()["name"]
        species_name = client.get(
            f"/hr/species/{species_id}", headers=hr_admin_headers
        ).json()["name"]
        skills = client.get(
            f"/hr/competency-search/skills?q={skill_name}", headers=headers
        )
        assert skills.status_code == 200, skills.text
        assert [i["id"] for i in skills.json()["items"]] == [skill_id]
        assert set(skills.json()["items"][0]) == {"id", "name"}
        species = client.get(
            f"/hr/competency-search/species?q={species_name}", headers=headers
        )
        assert species.status_code == 200, species.text
        assert [i["id"] for i in species.json()["items"]] == [species_id]

    @pytest.mark.parametrize(
        "groups",
        [
            [("hr_training", "Trainee")],
            [("hr_payroll", "Payroll User")],
            [],
        ],
        ids=["trainee_only", "other_hr_app", "no_groups"],
    )
    def test_other_users_refused(
        self, client, db, hr_admin_headers, seeded_company, groups
    ):
        skill_id = _skill(client, hr_admin_headers)
        headers = _headers_for_groups(db, seeded_company.id, groups)
        assert _search(client, headers, skill_id).status_code == 403
        assert (
            client.get("/hr/competency-search/skills", headers=headers).status_code
            == 403
        )
        assert (
            client.get("/hr/competency-search/species", headers=headers).status_code
            == 403
        )

    def test_tenant_scoped(self, client, db, hr_admin_headers, seeded_company):
        # An approved competency in another tenant must not surface here.
        from api.v1.company.models import Company
        from api.v1.hr.models import ApprovalState, HandsOnRecord

        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        other = Company(id=uuid.uuid4(), company_name=f"Other_{uuid.uuid4().hex[:6]}")
        db.add(other)
        db.commit()
        emp2 = _employee(db, other.id)
        foreign = HandsOnRecord(
            id=uuid.uuid4(),
            company_id=other.id,
            employee_id=emp2.id,
            skill_id=uuid.UUID(skill_id),
            species_id=uuid.UUID(species_id),
            state_perform=ApprovalState.approved,
        )
        db.add(foreign)
        db.commit()

        rows = _search(client, hr_admin_headers, skill_id).json()
        assert all(r["employee_id"] != str(emp2.id) for r in rows)

        db.delete(foreign)
        db.delete(emp2)
        db.delete(other)
        db.commit()
