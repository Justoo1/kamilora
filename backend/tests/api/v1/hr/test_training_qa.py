"""Adversarial QA pass for the HR training / 21 CFR Part 11 sign-off stack.

Covers the six per-employee tabs (hands-on, sessions, CV, job description, SOP
reading, curriculum) and the shared dual e-signature core: tenant isolation,
cross-document-type leakage, signature validation, referential integrity,
ownership/least-privilege, audit-trail immutability and re-auth.

A happy-path test proves the feature works; these prove it can't be abused.
"""

import base64
import uuid

import pytest

from .conftest import employee_headers
from .test_curriculum_crud import _curriculum_skill
from .test_cv_crud import _sample_cv
from .test_document_signoff import _make_direct_manager
from .test_handson_crud import (
    _employee,
    _register_training_user,
    _skill,
    _species,
    _user,
)

VALID_SIG = "data:image/png;base64,aGVsbG8="
# 256 KB is the decoded cap (hr/utils.py); go just over it.
OVERSIZED_SIG = (
    "data:image/png;base64," + base64.b64encode(b"\x00" * (256 * 1024 + 16)).decode()
)


@pytest.fixture
def other_company(db):
    from api.v1.company.models import Company

    c = Company(id=uuid.uuid4(), company_name=f"QA Other {uuid.uuid4().hex[:6]}")
    db.add(c)
    db.commit()
    db.refresh(c)
    yield c
    db.delete(c)
    db.commit()


def _emp_sign(
    client, employee_id, doc_type="handson", signature=VALID_SIG, headers=None
):
    """Sign as the employee's own user (only the employee may); pass `headers`
    to try it as someone else."""
    return client.post(
        "/hr/signable-documents/employee-sign",
        json={
            "document_type": doc_type,
            "source_record_id": str(employee_id),
            "signature": signature,
            "pin": "2468",
        },
        headers=headers if headers is not None else employee_headers(employee_id),
    )


def _seed_handson(client, db, headers, company_id):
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
    return r.json(), emp


# ── Signature validation ──────────────────────────────────────────────────────


class TestSignatureValidation:
    def test_oversized_signature_rejected(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _rec, emp = _seed_handson(client, db, hr_admin_headers, seeded_company.id)
        resp = _emp_sign(client, emp.id, signature=OVERSIZED_SIG)
        assert resp.status_code == 422, resp.text

    def test_non_image_scheme_rejected(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _rec, emp = _seed_handson(client, db, hr_admin_headers, seeded_company.id)
        resp = _emp_sign(
            client,
            emp.id,
            signature="data:text/html;base64,aGVsbG8=",
        )
        assert resp.status_code == 422

    def test_empty_signature_rejected(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _rec, emp = _seed_handson(client, db, hr_admin_headers, seeded_company.id)
        # Empty string fails Pydantic min_length=1 → 422.
        resp = _emp_sign(client, emp.id, signature="")
        assert resp.status_code == 422


# ── Cross-tenant signing ──────────────────────────────────────────────────────


class TestCrossTenantSigning:
    def test_sign_other_tenant_employee_404(
        self, client, db, hr_admin_headers, other_company
    ):
        foreign_emp = _employee(db, other_company.id)
        resp = _emp_sign(client, foreign_emp.id, headers=hr_admin_headers)
        assert resp.status_code == 404
        db.delete(foreign_emp)
        db.commit()

    def test_notify_approver_other_tenant_404(
        self, client, db, hr_admin_headers, other_company
    ):
        foreign_emp = _employee(db, other_company.id)
        resp = client.post(
            "/hr/signable-documents/notify-approver",
            json={
                "document_type": "handson",
                "source_record_id": str(foreign_emp.id),
                "track": "perform",
            },
            headers=hr_admin_headers,
        )
        assert resp.status_code in (404, 409)
        db.delete(foreign_emp)
        db.commit()


# ── Cross-document-type isolation ─────────────────────────────────────────────


class TestCrossDocumentTypeIsolation:
    def test_signable_doc_not_leaked_across_types(
        self, client, db, hr_admin_headers, seeded_company
    ):
        # Sign the hands-on document for an employee...
        _rec, emp = _seed_handson(client, db, hr_admin_headers, seeded_company.id)
        assert _emp_sign(client, emp.id, "handson").status_code == 200
        # ...the CV document for the same employee must still be absent.
        resp = client.get(
            f"/hr/signable-documents?document_type=cv&source_record_id={emp.id}",
            headers=hr_admin_headers,
        )
        assert resp.status_code == 404

    def test_history_filtered_by_type(
        self, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        _rec, emp = _seed_handson(client, db, hr_admin_headers, seeded_company.id)
        _emp_sign(client, emp.id, "handson")
        _make_direct_manager(client, hr_manager_headers, emp.id)
        client.post(
            "/hr/signable-documents/approver-sign",
            json={
                "document_type": "handson",
                "source_record_id": str(emp.id),
                "signature": VALID_SIG,
                "pin": "2468",
                "track": "perform",
            },
            headers=hr_manager_headers,
        )
        # Hands-on has one version; CV has none.
        h = client.get(
            f"/hr/document-history?document_type=handson&source_record_id={emp.id}",
            headers=hr_admin_headers,
        ).json()
        cv = client.get(
            f"/hr/document-history?document_type=cv&source_record_id={emp.id}",
            headers=hr_admin_headers,
        ).json()
        assert len(h) == 1
        assert cv == []


# ── Cross-tenant record access ────────────────────────────────────────────────


class TestCrossTenantRecords:
    def test_handson_get_other_tenant_404(
        self, client, db, hr_admin_headers, other_company
    ):
        from api.v1.hr.models import HandsOnRecord

        emp = _employee(db, other_company.id)
        skill_id = _skill(client, hr_admin_headers)
        species_id = _species(client, hr_admin_headers)
        rec = HandsOnRecord(
            id=uuid.uuid4(),
            company_id=other_company.id,
            employee_id=emp.id,
            skill_id=uuid.UUID(skill_id),
            species_id=uuid.UUID(species_id),
        )
        db.add(rec)
        db.commit()
        assert (
            client.get(f"/hr/handson/{rec.id}", headers=hr_admin_headers).status_code
            == 404
        )
        # Mutations are equally blind to the foreign record.
        assert (
            client.put(
                f"/hr/handson/{rec.id}",
                json={"description": "x"},
                headers=hr_admin_headers,
            ).status_code
            == 404
        )
        assert (
            client.delete(f"/hr/handson/{rec.id}", headers=hr_admin_headers).status_code
            == 404
        )
        db.delete(rec)
        db.delete(emp)
        db.commit()

    def test_cv_get_other_tenant_404(self, client, db, hr_admin_headers, other_company):
        emp = _employee(db, other_company.id)
        assert (
            client.get(
                f"/hr/employees/{emp.id}/cv", headers=hr_admin_headers
            ).status_code
            == 404
        )
        assert (
            client.put(
                f"/hr/employees/{emp.id}/cv",
                json=_sample_cv(),
                headers=hr_admin_headers,
            ).status_code
            == 404
        )
        db.delete(emp)
        db.commit()


# ── Referential integrity (foreign catalog ids) ───────────────────────────────


class TestReferentialIntegrity:
    def test_handson_rejects_foreign_company_skill(
        self, client, db, hr_admin_headers, other_company, seeded_company
    ):
        # A skill that belongs to another company must not be usable here.
        from api.v1.hr.models import TrainingSkill

        foreign_skill = TrainingSkill(
            id=uuid.uuid4(), company_id=other_company.id, name="Foreign Skill"
        )
        db.add(foreign_skill)
        db.commit()
        species_id = _species(client, hr_admin_headers)
        trainer = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id)
        resp = client.post(
            f"/hr/employees/{emp.id}/handson",
            json={
                "skill_id": str(foreign_skill.id),
                "species_id": species_id,
                "trainer_id": str(trainer.id),
            },
            headers=hr_admin_headers,
        )
        assert resp.status_code == 422
        db.delete(foreign_skill)
        db.commit()

    def test_session_rejects_foreign_company_training(
        self, client, db, hr_admin_headers, other_company, seeded_company
    ):
        from api.v1.hr.models import Training

        foreign_training = Training(
            id=uuid.uuid4(), company_id=other_company.id, name="Foreign Training"
        )
        db.add(foreign_training)
        db.commit()
        emp = _employee(db, seeded_company.id)
        resp = client.post(
            f"/hr/employees/{emp.id}/sessions",
            json={"training_id": str(foreign_training.id)},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 422
        db.delete(foreign_training)
        db.commit()

    def test_curriculum_rejects_foreign_company_trainer(
        self, client, db, hr_admin_headers, other_company, seeded_company
    ):
        skill_id = _curriculum_skill(client, hr_admin_headers)
        foreign_trainer = _user(db, other_company.id)
        emp = _employee(db, seeded_company.id)
        resp = client.post(
            f"/hr/employees/{emp.id}/curriculum",
            json={"skill_id": skill_id, "trainer_id": str(foreign_trainer.id)},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 422


# ── Ownership / least privilege ───────────────────────────────────────────────


class TestOwnership:
    def test_trainee_cannot_read_another_employees_records(
        self, client, db, hr_admin_headers, seeded_company
    ):
        """A Trainee should see only their OWN training records (per the design
        contract), not a colleague's hands-on / CV / signatures."""
        headers, _user_obj, _own_emp = _register_training_user(
            client, db, seeded_company, "Trainee", link_employee=True
        )
        # A different employee's hands-on record, created by an admin.
        _rec, other_emp = _seed_handson(client, db, hr_admin_headers, seeded_company.id)

        resp = client.get(f"/hr/employees/{other_emp.id}/handson", headers=headers)
        assert resp.status_code == 403, (
            "Trainee read another employee's training records "
            f"(got {resp.status_code}); least-privilege contract violated"
        )

    def test_trainee_cannot_read_another_employees_cv(
        self, client, db, hr_admin_headers, seeded_company
    ):
        headers, _user_obj, _own_emp = _register_training_user(
            client, db, seeded_company, "Trainee", link_employee=True
        )
        other_emp = _employee(db, seeded_company.id)
        client.put(
            f"/hr/employees/{other_emp.id}/cv",
            json=_sample_cv(),
            headers=hr_admin_headers,
        )
        resp = client.get(f"/hr/employees/{other_emp.id}/cv", headers=headers)
        assert resp.status_code == 403


# ── Audit-trail immutability & re-auth ────────────────────────────────────────


class TestAuditTrailAndReauth:
    def test_history_is_read_only(self, client, hr_admin_headers):
        # No write routes on the immutable audit trail.
        vid = uuid.uuid4()
        assert client.put(
            f"/hr/document-history/{vid}", json={}, headers=hr_admin_headers
        ).status_code in (404, 405)
        assert client.delete(
            f"/hr/document-history/{vid}", headers=hr_admin_headers
        ).status_code in (404, 405)

    def test_approver_empty_password_rejected(
        self, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        _rec, emp = _seed_handson(client, db, hr_admin_headers, seeded_company.id)
        _emp_sign(client, emp.id, "handson")
        resp = client.post(
            "/hr/signable-documents/approver-sign",
            json={
                "document_type": "handson",
                "source_record_id": str(emp.id),
                "signature": VALID_SIG,
                "pin": "",
            },
            headers=hr_manager_headers,
        )
        assert resp.status_code in (401, 422)

    def test_unauthenticated_sign_rejected(self, client, seeded_company):
        resp = client.post(
            "/hr/signable-documents/employee-sign",
            json={
                "document_type": "handson",
                "source_record_id": str(uuid.uuid4()),
                "signature": VALID_SIG,
            },
        )
        assert resp.status_code in (401, 403)
