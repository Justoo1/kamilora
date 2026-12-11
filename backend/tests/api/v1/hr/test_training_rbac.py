"""Separation-of-duties RBAC for training approvals.

Approving/signing is a dedicated duty, split out of the Training Admin/Manager
record-management roles, and Curriculum approvals live in their own
`hr_curriculum` sub-resource. Approving is itself further split into two
independent tracks (perform vs. train, each its own group — "Training
Approver - Perform"/"- Train", and the curriculum equivalents) since being
cleared to sign off that someone can *perform* a skill doesn't mean they're
qualified to sign off that they can *train others* in it. Most tests here
register a user in both track groups (i.e. "an approver, full stop") because
they're pinning boundaries orthogonal to the perform/train split; only
`TestApprovalTrackIsolation` exercises the split itself. These tests pin the
boundaries:
  - a record manager (Admin) cannot approve or approver-sign,
  - a Training Approver can approve/sign but cannot create,
  - a Perform-only (or Train-only) approver cannot act on the other track,
  - the Curriculum Approver is isolated from the Training Approver (neither can
    act on the other's document type),
  - self-approval is still blocked even for a properly-permissioned approver.
"""

import uuid

import pytest

from core.security import generate_otp, hash_password
from tests.helpers.users import bearer_for_email, create_verified_user

from .conftest import employee_headers
from .test_curriculum_crud import _curriculum_skill
from .test_document_signoff import _make_direct_manager
from .test_handson_crud import _employee, _skill, _species, _user
from .test_sessions_crud import _training

VALID_SIG = "data:image/png;base64,aGVsbG8="
PWD = "TestPassword123!"
# Signature PIN the role fixtures carry (conftest.FIXTURE_PIN).
PIN = "2468"


def _register_with_groups(client, db, company, groups, *, link_employee=False):
    """Register a verified user holding exactly `groups` (list of (app, name))."""
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User
    from core.security import hash_password

    email = f"rbac_{uuid.uuid4().hex[:8]}@test.com"
    client.post("/auth/register", json={"email": email, "password": PWD})
    user = db.query(User).filter(User.email == email).first()
    client.post(
        "/auth/verify-email",
        json={"email": email, "otp": generate_otp(user.secret)},
    )
    db.refresh(user)
    user.company_id = company.id
    user.validation_pin = hash_password(PIN)
    for app_name, name in groups:
        g = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == app_name, SecurityGroup.name == name)
            .first()
        )
        assert g is not None, f"missing group {app_name}/{name}"
        db.add(UserGroup(user_id=user.id, group_id=g.id, company_id=company.id))
    db.commit()

    employee = None
    if link_employee:
        employee = Employee(
            id=uuid.uuid4(),
            company_id=company.id,
            first_name="Self",
            last_name="Signer",
            employment_type=EmploymentType.full_time,
            status=EmployeeStatus.active,
            user_id=user.id,
        )
        db.add(employee)
        db.commit()
        db.refresh(employee)

    resp = client.post("/auth/token", data={"username": email, "password": PWD})
    assert resp.status_code == 200, resp.text
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    return headers, user, employee


# Seed helpers (records created by the all-powerful admin fixture).


def _handson(client, db, admin, company_id, employee=None):
    skill_id = _skill(client, admin)
    species_id = _species(client, admin)
    trainer = _user(db, company_id)
    emp = employee or _employee(db, company_id)
    r = client.post(
        f"/hr/employees/{emp.id}/handson",
        json={
            "skill_id": skill_id,
            "species_id": species_id,
            "trainer_id": str(trainer.id),
        },
        headers=admin,
    )
    assert r.status_code == 201, r.text
    return r.json(), emp


def _curriculum(client, db, admin, company_id, employee=None):
    skill_id = _curriculum_skill(client, admin)
    trainer = _user(db, company_id)
    emp = employee or _employee(db, company_id)
    r = client.post(
        f"/hr/employees/{emp.id}/curriculum",
        json={"skill_id": skill_id, "trainer_id": str(trainer.id)},
        headers=admin,
    )
    assert r.status_code == 201, r.text
    return r.json(), emp


def _session(client, db, admin, company_id):
    training_id = _training(client, admin)
    emp = _employee(db, company_id)
    r = client.post(
        f"/hr/employees/{emp.id}/sessions",
        json={"training_id": training_id},
        headers=admin,
    )
    assert r.status_code == 201, r.text
    return r.json(), emp


def _emp_then_approver_sign(
    client, db, admin, company_id, doc_type, approver_headers, track="perform"
):
    """Seed a record, employee-sign (as the employee), then attempt approver-sign as the
    given approver. Returns the approver-sign response.

    `doc_type` is always handson or curriculum here (both dual-track), so
    `track` ("perform" | "train") is always required by the schema.
    """
    if doc_type == "curriculum":
        _rec, emp = _curriculum(client, db, admin, company_id)
    else:
        _rec, emp = _handson(client, db, admin, company_id)
    es = client.post(
        "/hr/signable-documents/employee-sign",
        json={
            "document_type": doc_type,
            "source_record_id": str(emp.id),
            "signature": VALID_SIG,
            "pin": PIN,
        },
        headers=employee_headers(emp.id),
    )
    assert es.status_code == 200, es.text
    _make_direct_manager(client, approver_headers, emp.id)
    return client.post(
        "/hr/signable-documents/approver-sign",
        json={
            "document_type": doc_type,
            "source_record_id": str(emp.id),
            "signature": VALID_SIG,
            "pin": PIN,
            "track": track,
        },
        headers=approver_headers,
    )


# ── Separation of duties (hr_training) ───────────────────────────────────────


class TestSeparationOfDuties:
    def test_admin_role_cannot_approve(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # A pure record-manager (Training Admin: create/update/delete, no approver).
        mgr, _u, _e = _register_with_groups(
            client, db, seeded_company, [("hr_training", "Training Admin")]
        )
        rec, _emp = _handson(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(f"/hr/handson/{rec['id']}/perform/approve", headers=mgr)
        assert resp.status_code == 403

    def test_approver_role_cannot_create(
        self, client, db, hr_admin_headers, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
        )
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)
        resp = client.post(
            f"/hr/employees/{emp.id}/handson",
            json={
                "skill_id": skill_id,
                "species_id": species_id,
                "trainer_id": str(trainer.id),
            },
            headers=appr,
        )
        assert resp.status_code == 403

    def test_approver_role_can_approve_and_review(
        self, client, db, hr_admin_headers, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
        )
        rec, _emp = _handson(client, db, hr_admin_headers, seeded_company.id)
        assert (
            client.post(
                f"/hr/handson/{rec['id']}/perform/approve", headers=appr
            ).status_code
            == 200
        )
        sess, _e2 = _session(client, db, hr_admin_headers, seeded_company.id)
        assert (
            client.post(f"/hr/sessions/{sess['id']}/reviewed", headers=appr).status_code
            == 200
        )

    def test_admin_role_cannot_review_session(
        self, client, db, hr_admin_headers, seeded_company
    ):
        mgr, _u, _e = _register_with_groups(
            client, db, seeded_company, [("hr_training", "Training Admin")]
        )
        sess, _emp = _session(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(f"/hr/sessions/{sess['id']}/reviewed", headers=mgr)
        assert resp.status_code == 403

    def test_admin_role_cannot_approver_sign(
        self, client, db, hr_admin_headers, seeded_company
    ):
        mgr, _u, _e = _register_with_groups(
            client, db, seeded_company, [("hr_training", "Training Admin")]
        )
        resp = _emp_then_approver_sign(
            client, db, hr_admin_headers, seeded_company.id, "handson", mgr
        )
        assert resp.status_code == 403

    def test_approver_role_can_approver_sign(
        self, client, db, hr_admin_headers, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
        )
        resp = _emp_then_approver_sign(
            client, db, hr_admin_headers, seeded_company.id, "handson", appr
        )
        assert resp.status_code == 200


# ── Perform/Train approval track isolation ───────────────────────────────────


class TestApprovalTrackIsolation:
    """The actual point of the split: a Perform-only approver cannot approve
    the Train track, and vice versa — for both hands-on and curriculum
    records. approve_session/sign_approver are NOT track-specific (both new
    hr_training groups carry them), so those stay reachable regardless of
    which track a given approver holds."""

    def test_perform_approver_cannot_approve_train(
        self, client, db, hr_admin_headers, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [("hr_training", "Training Approver - Perform")],
        )
        rec, _emp = _handson(client, db, hr_admin_headers, seeded_company.id)
        assert (
            client.post(
                f"/hr/handson/{rec['id']}/perform/approve", headers=appr
            ).status_code
            == 200
        )
        resp = client.post(f"/hr/handson/{rec['id']}/train/approve", headers=appr)
        assert resp.status_code == 403

    def test_train_approver_cannot_approve_perform(
        self, client, db, hr_admin_headers, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client, db, seeded_company, [("hr_training", "Training Approver - Train")]
        )
        rec, _emp = _handson(client, db, hr_admin_headers, seeded_company.id)
        assert (
            client.post(
                f"/hr/handson/{rec['id']}/train/approve", headers=appr
            ).status_code
            == 200
        )
        resp = client.post(f"/hr/handson/{rec['id']}/perform/approve", headers=appr)
        assert resp.status_code == 403

    def test_perform_approver_can_still_review_session_and_sign(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # approve_session/sign_approver aren't perform/train-specific — both
        # track groups carry them.
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [("hr_training", "Training Approver - Perform")],
        )
        sess, _emp = _session(client, db, hr_admin_headers, seeded_company.id)
        assert (
            client.post(f"/hr/sessions/{sess['id']}/reviewed", headers=appr).status_code
            == 200
        )
        resp = _emp_then_approver_sign(
            client, db, hr_admin_headers, seeded_company.id, "handson", appr
        )
        assert resp.status_code == 200

    def test_curriculum_perform_approver_cannot_approve_train(
        self, client, db, hr_admin_headers, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [("hr_curriculum", "Curriculum Approver - Perform")],
        )
        rec, _emp = _curriculum(client, db, hr_admin_headers, seeded_company.id)
        assert (
            client.post(
                f"/hr/curriculum/{rec['id']}/perform/approve", headers=appr
            ).status_code
            == 200
        )
        resp = client.post(f"/hr/curriculum/{rec['id']}/train/approve", headers=appr)
        assert resp.status_code == 403

    def test_curriculum_train_approver_cannot_approve_perform(
        self, client, db, hr_admin_headers, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [("hr_curriculum", "Curriculum Approver - Train")],
        )
        rec, _emp = _curriculum(client, db, hr_admin_headers, seeded_company.id)
        assert (
            client.post(
                f"/hr/curriculum/{rec['id']}/train/approve", headers=appr
            ).status_code
            == 200
        )
        resp = client.post(f"/hr/curriculum/{rec['id']}/perform/approve", headers=appr)
        assert resp.status_code == 403


# ── Self-service training record creation ────────────────────────────────────


class TestSelfServiceTrainingCreate:
    """Every employee can log their own training records now, even holding no
    hr_training group at all — but only for their own employee record."""

    def test_employee_with_no_training_role_can_create_own_handson(
        self, client, db, hr_admin_headers, seeded_company
    ):
        plain, _u, employee = _register_with_groups(
            client, db, seeded_company, [], link_employee=True
        )
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        resp = client.post(
            f"/hr/employees/{employee.id}/handson",
            json={
                "skill_id": skill_id,
                "species_id": species_id,
                "trainer_id": str(trainer.id),
            },
            headers=plain,
        )
        assert resp.status_code == 201, resp.text

    def test_employee_with_no_training_role_cannot_create_for_others(
        self, client, db, hr_admin_headers, seeded_company
    ):
        plain, _u, _e = _register_with_groups(
            client, db, seeded_company, [], link_employee=True
        )
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        other_emp = _employee(db, seeded_company.id)
        resp = client.post(
            f"/hr/employees/{other_emp.id}/handson",
            json={
                "skill_id": skill_id,
                "species_id": species_id,
                "trainer_id": str(trainer.id),
            },
            headers=plain,
        )
        assert resp.status_code == 403

    def test_employee_with_no_training_role_can_add_own_practice(
        self, client, db, hr_admin_headers, seeded_company
    ):
        plain, _u, employee = _register_with_groups(
            client, db, seeded_company, [], link_employee=True
        )
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        created = client.post(
            f"/hr/employees/{employee.id}/handson",
            json={
                "skill_id": skill_id,
                "species_id": species_id,
                "trainer_id": str(trainer.id),
            },
            headers=plain,
        )
        assert created.status_code == 201, created.text
        record_id = created.json()["id"]

        resp = client.post(
            f"/hr/handson/{record_id}/practices",
            json={"practiced_on": "2026-01-15", "comment": "Solo practice"},
            headers=plain,
        )
        assert resp.status_code == 201, resp.text
        assert len(resp.json()["practices"]) == 1

    def test_employee_with_no_training_role_cannot_add_practice_for_others(
        self, client, db, hr_admin_headers, seeded_company
    ):
        plain, _u, _e = _register_with_groups(
            client, db, seeded_company, [], link_employee=True
        )
        record, _emp = _handson(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(
            f"/hr/handson/{record['id']}/practices",
            json={"practiced_on": "2026-01-15", "comment": "Not mine"},
            headers=plain,
        )
        assert resp.status_code == 403

    def test_employee_with_no_training_role_can_sign_own_document(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # The reported bug: a plain employee (no hr_training group at all)
        # opening their own record saw "Awaiting signature" with no Sign
        # button reachable, because the endpoint required hr_training
        # membership before the ownership check even ran.
        plain, _u, employee = _register_with_groups(
            client, db, seeded_company, [], link_employee=True
        )
        record, _emp = _handson(
            client, db, hr_admin_headers, seeded_company.id, employee=employee
        )
        resp = client.post(
            "/hr/signable-documents/employee-sign",
            json={
                "document_type": "handson",
                "source_record_id": str(employee.id),
                "signature": VALID_SIG,
                "pin": PIN,
            },
            headers=plain,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["employee_signed_date"] is not None

    def test_employee_with_no_training_role_cannot_sign_for_others(
        self, client, db, hr_admin_headers, seeded_company
    ):
        plain, _u, _e = _register_with_groups(
            client, db, seeded_company, [], link_employee=True
        )
        _record, other_emp = _handson(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(
            "/hr/signable-documents/employee-sign",
            json={
                "document_type": "handson",
                "source_record_id": str(other_emp.id),
                "signature": VALID_SIG,
                "pin": PIN,
            },
            headers=plain,
        )
        assert resp.status_code == 403

    @pytest.mark.parametrize(
        "groups",
        [
            [("hr_training", "Training Approver - Perform")],
            [("hr_training", "Training Approver - Train")],
            [("hr_training", "Training Manager")],
            [("hr_training", "Training Admin")],
        ],
        ids=["approver-perform", "approver-train", "manager", "admin"],
    )
    def test_nobody_signs_as_another_employee(
        self, groups, client, db, hr_admin_headers, seeded_company
    ):
        """Reported on staging: a Training Approver could apply the EMPLOYEE
        signature on someone else's record. Only the employee may, whatever
        the signer's training grants."""
        other, _u, _e = _register_with_groups(
            client, db, seeded_company, groups, link_employee=True
        )
        _record, emp = _handson(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(
            "/hr/signable-documents/employee-sign",
            json={
                "document_type": "handson",
                "source_record_id": str(emp.id),
                "signature": VALID_SIG,
                "pin": PIN,
            },
            headers=other,
        )
        assert resp.status_code == 403
        assert resp.json()["message"] == "Only the employee can sign as the employee."

    def test_platform_admin_cannot_sign_as_another_employee(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _record, emp = _handson(client, db, hr_admin_headers, seeded_company.id)
        admin = create_verified_user(
            db,
            company_id=seeded_company.id,
            is_admin=True,
            validation_pin=hash_password(PIN),
        )
        resp = client.post(
            "/hr/signable-documents/employee-sign",
            json={
                "document_type": "handson",
                "source_record_id": str(emp.id),
                "signature": VALID_SIG,
                "pin": PIN,
            },
            headers=bearer_for_email(admin.email),
        )
        assert resp.status_code == 403

    def test_employee_with_no_training_role_can_notify_approver_for_own_document(
        self, client, db, hr_admin_headers, seeded_company
    ):
        plain, _u, employee = _register_with_groups(
            client, db, seeded_company, [], link_employee=True
        )
        record, _emp = _handson(
            client, db, hr_admin_headers, seeded_company.id, employee=employee
        )
        signed = client.post(
            "/hr/signable-documents/employee-sign",
            json={
                "document_type": "handson",
                "source_record_id": str(employee.id),
                "signature": VALID_SIG,
                "pin": PIN,
            },
            headers=plain,
        )
        assert signed.status_code == 200, signed.text

        resp = client.post(
            "/hr/signable-documents/notify-approver",
            json={
                "document_type": "handson",
                "source_record_id": str(employee.id),
                "track": "perform",
            },
            headers=plain,
        )
        assert resp.status_code == 200, resp.text


# ── Curriculum approver isolation (hr_curriculum) ────────────────────────────


class TestCurriculumApproverIsolation:
    def test_training_approver_cannot_approve_curriculum(
        self, client, db, hr_admin_headers, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
        )
        rec, _emp = _curriculum(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(f"/hr/curriculum/{rec['id']}/perform/approve", headers=appr)
        assert resp.status_code == 403

    def test_curriculum_approver_can_approve_curriculum(
        self, client, db, hr_admin_headers, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_curriculum", "Curriculum Approver - Perform"),
                ("hr_curriculum", "Curriculum Approver - Train"),
            ],
        )
        rec, _emp = _curriculum(client, db, hr_admin_headers, seeded_company.id)
        assert (
            client.post(
                f"/hr/curriculum/{rec['id']}/perform/approve", headers=appr
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/hr/curriculum/{rec['id']}/train/approve", headers=appr
            ).status_code
            == 200
        )

    def test_curriculum_approver_cannot_approve_handson(
        self, client, db, hr_admin_headers, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_curriculum", "Curriculum Approver - Perform"),
                ("hr_curriculum", "Curriculum Approver - Train"),
            ],
        )
        rec, _emp = _handson(client, db, hr_admin_headers, seeded_company.id)
        resp = client.post(f"/hr/handson/{rec['id']}/perform/approve", headers=appr)
        assert resp.status_code == 403

    def test_curriculum_approver_signs_curriculum_not_handson(
        self, client, db, hr_admin_headers, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_curriculum", "Curriculum Approver - Perform"),
                ("hr_curriculum", "Curriculum Approver - Train"),
            ],
        )
        # Curriculum doc → allowed.
        assert (
            _emp_then_approver_sign(
                client, db, hr_admin_headers, seeded_company.id, "curriculum", appr
            ).status_code
            == 200
        )
        # Hands-on doc → blocked (that's hr_training sign_approver).
        assert (
            _emp_then_approver_sign(
                client, db, hr_admin_headers, seeded_company.id, "handson", appr
            ).status_code
            == 403
        )


# ── View access follows the approval/signing duty ────────────────────────────


class TestApproverCanViewRecords:
    """An approver/signer must be able to SEE the records they act on, even with
    no plain `read` grant — and only within their own duty's app."""

    def test_training_approver_can_view_handson(self, client, db, seeded_company):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
        )
        emp = _employee(db, seeded_company.id)
        resp = client.get(f"/hr/employees/{emp.id}/handson", headers=appr)
        assert resp.status_code == 200, resp.text

    def test_training_approver_can_view_sop_readings(self, client, db, seeded_company):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
        )
        emp = _employee(db, seeded_company.id)
        resp = client.get(f"/hr/employees/{emp.id}/sop-readings", headers=appr)
        assert resp.status_code == 200, resp.text

    def test_training_approver_cannot_view_curriculum(self, client, db, seeded_company):
        # Curriculum is a separate duty: a Training Approver (no hr_training read,
        # no hr_curriculum grant) must not see curriculum records.
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
        )
        emp = _employee(db, seeded_company.id)
        resp = client.get(f"/hr/employees/{emp.id}/curriculum", headers=appr)
        assert resp.status_code == 403, resp.text

    def test_curriculum_approver_can_view_curriculum(self, client, db, seeded_company):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_curriculum", "Curriculum Approver - Perform"),
                ("hr_curriculum", "Curriculum Approver - Train"),
            ],
        )
        emp = _employee(db, seeded_company.id)
        resp = client.get(f"/hr/employees/{emp.id}/curriculum", headers=appr)
        assert resp.status_code == 200, resp.text

    def test_curriculum_approver_cannot_view_handson(self, client, db, seeded_company):
        # And the converse: a Curriculum Approver must not see training records.
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_curriculum", "Curriculum Approver - Perform"),
                ("hr_curriculum", "Curriculum Approver - Train"),
            ],
        )
        emp = _employee(db, seeded_company.id)
        resp = client.get(f"/hr/employees/{emp.id}/handson", headers=appr)
        assert resp.status_code == 403, resp.text

    def test_training_approver_reads_signed_document(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # The reported bug: after the employee signs, the approver's sign-off panel
        # showed "Awaiting signature" because the approver couldn't READ the doc.
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
        )
        _rec, emp = _handson(client, db, hr_admin_headers, seeded_company.id)
        es = client.post(
            "/hr/signable-documents/employee-sign",
            json={
                "document_type": "handson",
                "source_record_id": str(emp.id),
                "signature": VALID_SIG,
                "pin": PIN,
            },
            headers=employee_headers(emp.id),
        )
        assert es.status_code == 200, es.text
        resp = client.get(
            "/hr/signable-documents",
            params={"document_type": "handson", "source_record_id": str(emp.id)},
            headers=appr,
        )
        assert resp.status_code == 200, resp.text
        # The approver SEES the employee's signature (panel no longer "awaiting").
        assert resp.json()["employee_signed_date"] is not None

    def test_curriculum_approver_reads_curriculum_document(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # A Curriculum Approver holds no hr_training membership, so the old coarse
        # gate would have 403'd them even on their own document type.
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_curriculum", "Curriculum Approver - Perform"),
                ("hr_curriculum", "Curriculum Approver - Train"),
            ],
        )
        _rec, emp = _curriculum(client, db, hr_admin_headers, seeded_company.id)
        es = client.post(
            "/hr/signable-documents/employee-sign",
            json={
                "document_type": "curriculum",
                "source_record_id": str(emp.id),
                "signature": VALID_SIG,
                "pin": PIN,
            },
            headers=employee_headers(emp.id),
        )
        assert es.status_code == 200, es.text
        resp = client.get(
            "/hr/signable-documents",
            params={"document_type": "curriculum", "source_record_id": str(emp.id)},
            headers=appr,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["employee_signed_date"] is not None

    def test_training_approver_cannot_read_curriculum_document(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # Separation holds on the document read path too.
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
        )
        _rec, emp = _curriculum(client, db, hr_admin_headers, seeded_company.id)
        resp = client.get(
            "/hr/signable-documents",
            params={"document_type": "curriculum", "source_record_id": str(emp.id)},
            headers=appr,
        )
        assert resp.status_code == 403, resp.text

    def test_training_approver_can_open_employee_record(
        self, client, db, seeded_company
    ):
        # An approver must be able to open the base employee record — the
        # page every approval/sign tab is nested under — even with no
        # hr_employees grant at all.
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
        )
        emp = _employee(db, seeded_company.id)
        resp = client.get(f"/hr/employees/{emp.id}", headers=appr)
        assert resp.status_code == 200, resp.text

    def test_training_approver_still_cannot_edit_employee_record(
        self, client, db, seeded_company
    ):
        # Viewing to approve/sign must not confer edit rights on someone
        # else's record — the self-edit-only restriction stays intact.
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
        )
        emp = _employee(db, seeded_company.id)
        resp = client.put(f"/hr/employees/{emp.id}", json={"notes": "hi"}, headers=appr)
        assert resp.status_code == 403, resp.text

    def test_curriculum_approver_can_open_employee_record(
        self, client, db, seeded_company
    ):
        appr, _u, _e = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_curriculum", "Curriculum Approver - Perform"),
                ("hr_curriculum", "Curriculum Approver - Train"),
            ],
        )
        emp = _employee(db, seeded_company.id)
        resp = client.get(f"/hr/employees/{emp.id}", headers=appr)
        assert resp.status_code == 200, resp.text

    def test_unrelated_user_still_cannot_open_employee_record(
        self, client, db, seeded_company
    ):
        # No grants at all, and not the owner — the fix must not broaden
        # access beyond the intended view grants.
        appr, _u, _e = _register_with_groups(client, db, seeded_company, [])
        emp = _employee(db, seeded_company.id)
        resp = client.get(f"/hr/employees/{emp.id}", headers=appr)
        assert resp.status_code == 403, resp.text


# ── Self-approval still enforced ─────────────────────────────────────────────


class TestTrainerOptionsEndpoint:
    """GET /hr/employees/trainers powers the "Trainer" picker on the hands-on
    and curriculum forms — every employee with a linked user can now be
    offered as a trainer, and any authenticated employee can call it (they
    need it to log their own training records)."""

    def test_training_admin_appears_in_trainer_options(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _headers, _u, employee = _register_with_groups(
            client,
            db,
            seeded_company,
            [("hr_training", "Training Admin")],
            link_employee=True,
        )
        resp = client.get("/hr/employees/trainers", headers=hr_admin_headers)
        assert resp.status_code == 200, resp.text
        user_ids = {row["user_id"] for row in resp.json()}
        assert str(employee.user_id) in user_ids

    def test_training_approver_appears_in_trainer_options(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _headers, _u, employee = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
            link_employee=True,
        )
        resp = client.get("/hr/employees/trainers", headers=hr_admin_headers)
        assert resp.status_code == 200, resp.text
        user_ids = {row["user_id"] for row in resp.json()}
        assert str(employee.user_id) in user_ids

    def test_training_manager_appears_in_trainer_options(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # No group-based restriction anymore — any employee can be offered.
        _headers, _u, employee = _register_with_groups(
            client,
            db,
            seeded_company,
            [("hr_training", "Training Manager")],
            link_employee=True,
        )
        resp = client.get("/hr/employees/trainers", headers=hr_admin_headers)
        assert resp.status_code == 200, resp.text
        user_ids = {row["user_id"] for row in resp.json()}
        assert str(employee.user_id) in user_ids

    def test_employee_with_no_training_role_included(
        self, client, db, hr_admin_headers, seeded_company
    ):
        user = _user(db, seeded_company.id)
        _employee(db, seeded_company.id, user_id=user.id)
        resp = client.get("/hr/employees/trainers", headers=hr_admin_headers)
        assert resp.status_code == 200, resp.text
        user_ids = {row["user_id"] for row in resp.json()}
        assert str(user.id) in user_ids

    def test_endpoint_only_requires_authentication(self, client, db, seeded_company):
        headers, _u, _e = _register_with_groups(client, db, seeded_company, [])
        resp = client.get("/hr/employees/trainers", headers=headers)
        assert resp.status_code == 200, resp.text


class TestSelfApprovalStillBlocked:
    def test_approver_cannot_approve_own_record(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # The user CAN approve in general (Training Approver) but is the employee
        # on the record → blocked by the self-approval guard, not by permission.
        appr, _u, employee = _register_with_groups(
            client,
            db,
            seeded_company,
            [
                ("hr_training", "Training Approver - Perform"),
                ("hr_training", "Training Approver - Train"),
            ],
            link_employee=True,
        )
        rec, _emp = _handson(
            client, db, hr_admin_headers, seeded_company.id, employee=employee
        )
        resp = client.post(f"/hr/handson/{rec['id']}/perform/approve", headers=appr)
        assert resp.status_code == 403
