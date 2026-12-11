import uuid
from types import SimpleNamespace

import pytest

from api.v1.hr.models import Employee

from .conftest import employee_headers
from .test_curriculum_crud import _curriculum_skill
from .test_curriculum_crud import _seed_record as _seed_curriculum
from .test_cv_crud import _sample_cv, _seed_cv
from .test_handson_crud import (
    _register_training_user,
    _seed_record,
    _skill,
    _species,
    _user,
)
from .test_job_description_crud import _seed_job_description
from .test_sessions_crud import _seed_session, _training
from .test_sop_crud import _document_with_approved_version, _reading, _seed_sop
from .test_sop_crud import _user as _sop_user

# Re-auth password used by the role-based fixtures (see conftest._make_hr_role_user).
FIXTURE_PASSWORD = "TestPassword123!"
# Signature PIN every role fixture has (conftest.FIXTURE_PIN); signing uses it.
FIXTURE_PIN = "2468"

VALID_SIG = "data:image/png;base64,aGVsbG8="  # "hello" — valid base64, small
INVALID_SIG = "i-am-not-a-data-url"

# handson/curriculum have independent Perform/Train approver signatures; every
# other document type has the one combined approver signature it always had.
# Tests in this file don't care about track isolation (see test_training_rbac.py
# for that) — they default to "perform" wherever a track is required.
DUAL_TRACK_DOC_TYPES = {"handson", "curriculum"}

# Both hands-on and training sessions are signed at the EMPLOYEE level (the whole
# tab), so the signing source_record_id is the employee id, not a row id. The
# generic signing/history/PDF core is document-type-agnostic, so the same flow is
# exercised across both via parametrization.
DOC_TYPES = ["handson", "session", "cv", "job_description", "sop", "curriculum"]

# SOP Reading is read-only (rows are derived from reading-group membership), so
# it has no user-editable content to dirty a signed document — excluded from the
# resign/dirty-flag suite, which edits a record's content via PUT.
DOC_TYPES_EDITABLE = [d for d in DOC_TYPES if d != "sop"]


# ── Document-type-aware helpers ──────────────────────────────────────────────


def _seed(doc_type, client, db, headers, company_id, employee_user_id=None):
    """Seed one record of the given doc_type; return (record_json, employee).

    For per-employee documents whose seed returns no row id (cv, job_description),
    the employee id is exposed as `id` so the shared resign tests — which edit via
    record["id"] — target the right document.
    """
    if doc_type == "handson":
        record, emp, _ = _seed_record(client, db, headers, company_id, employee_user_id)
    elif doc_type == "session":
        record, emp, _ = _seed_session(
            client, db, headers, company_id, employee_user_id
        )
    elif doc_type == "cv":
        record, emp = _seed_cv(client, db, headers, company_id, employee_user_id)
        record = {**record, "id": str(emp.id)}
    elif doc_type == "job_description":
        record, emp = _seed_job_description(
            client, db, headers, company_id, employee_user_id
        )
        record = {**record, "id": str(emp.id)}
    elif doc_type == "curriculum":
        record, emp, _ = _seed_curriculum(
            client, db, headers, company_id, employee_user_id
        )
    else:  # sop
        record, emp = _seed_sop(client, db, headers, company_id, employee_user_id)
    return record, emp


def _edit(doc_type, client, headers, record_id, marker):
    """Mutate a record's content to dirty the employee's signed document.

    For cv/job_description, `record_id` is the employee id (the whole tab is the
    document); for handson/session/sop it is the row id.
    """
    if doc_type == "handson":
        return client.put(
            f"/hr/handson/{record_id}",
            json={"description": marker},
            headers=headers,
        )
    if doc_type == "session":
        return client.put(
            f"/hr/sessions/{record_id}",
            json={"trainer_name": marker},
            headers=headers,
        )
    if doc_type == "cv":
        cv = _sample_cv()
        cv["professional_orgs"] = [{"name": marker}]
        return client.put(f"/hr/employees/{record_id}/cv", json=cv, headers=headers)
    if doc_type == "job_description":
        return client.put(
            f"/hr/employees/{record_id}/job-description",
            json={"job_description": marker},
            headers=headers,
        )
    if doc_type == "curriculum":
        return client.put(
            f"/hr/curriculum/{record_id}",
            json={"description": marker},
            headers=headers,
        )
    raise ValueError(f"{doc_type} has no editable content (excluded from this suite)")


def _create_own(
    doc_type, client, self_headers, admin_headers, db, company, employee_id
):
    """Create a record for `employee_id` as the (self) caller; catalogs via admin."""
    if doc_type == "handson":
        skill_id = _skill(client, admin_headers)
        species_id = _species(client, admin_headers)
        trainer = _user(db, company.id)
        return client.post(
            f"/hr/employees/{employee_id}/handson",
            json={
                "skill_id": skill_id,
                "species_id": species_id,
                "trainer_id": str(trainer.id),
            },
            headers=self_headers,
        )
    if doc_type == "session":
        training_id = _training(client, admin_headers)
        return client.post(
            f"/hr/employees/{employee_id}/sessions",
            json={"training_id": training_id},
            headers=self_headers,
        )
    if doc_type == "cv":
        return client.put(
            f"/hr/employees/{employee_id}/cv", json=_sample_cv(), headers=self_headers
        )
    if doc_type == "job_description":
        # Nobody edits their own job description (it's on the Job & Position
        # tab, locked on one's own record) — HR writes it.
        return client.put(
            f"/hr/employees/{employee_id}/job-description",
            json={"job_description": "written by HR"},
            headers=admin_headers,
        )
    if doc_type == "curriculum":
        skill_id = _curriculum_skill(client, admin_headers)
        trainer = _user(db, company.id)
        return client.post(
            f"/hr/employees/{employee_id}/curriculum",
            json={"skill_id": skill_id, "trainer_id": str(trainer.id)},
            headers=self_headers,
        )
    # SOP Reading is read-only — "creating your own" means a Reading row exists
    # for your linked user, seeded directly via the ORM (group-sourced, no API).
    emp = db.query(Employee).filter(Employee.id == employee_id).first()
    owner = _sop_user(db, company.id)
    doc, version = _document_with_approved_version(db, company.id, owner.id)
    _reading(
        db,
        company_id=company.id,
        user_id=emp.user_id,
        document_id=doc.id,
        version_id=version.id,
    )
    return SimpleNamespace(status_code=201)


def _report_path(doc_type, employee_id):
    seg = {
        "handson": "handson",
        "session": "sessions",
        "cv": "cv",
        "job_description": "job-description",
        "sop": "sop-readings",
        "curriculum": "curriculum",
    }[doc_type]
    return f"/hr/employees/{employee_id}/{seg}/report"


def _emp_sign_body(doc_type, employee_id, signature=VALID_SIG, pin=FIXTURE_PIN):
    return {
        "document_type": doc_type,
        "source_record_id": str(employee_id),
        "signature": signature,
        "pin": pin,
    }


def _appr_sign_body(
    doc_type, employee_id, signature=VALID_SIG, pin=FIXTURE_PIN, track=None
):
    body = {
        "document_type": doc_type,
        "source_record_id": str(employee_id),
        "signature": signature,
        "pin": pin,
    }
    if doc_type in DUAL_TRACK_DOC_TYPES:
        body["track"] = track or "perform"
    return body


def _notify_approver(doc_type, client, headers, employee_id, track=None):
    body = {"document_type": doc_type, "source_record_id": str(employee_id)}
    if doc_type in DUAL_TRACK_DOC_TYPES:
        body["track"] = track or "perform"
    return client.post(
        "/hr/signable-documents/notify-approver",
        json=body,
        headers=headers,
    )


def _employee_sign(doc_type, client, employee_id, headers=None, **kw):
    """Apply the employee signature. Only the employee may, so by default it is
    signed as the employee's own user (`employee_headers`); pass `headers` to
    try it as someone else."""
    return client.post(
        "/hr/signable-documents/employee-sign",
        json=_emp_sign_body(doc_type, employee_id, **kw),
        headers=headers if headers is not None else employee_headers(employee_id),
    )


def _make_direct_manager(client, headers, employee_id):
    """Make the user behind `headers` the employee's direct manager — only the
    direct manager may apply an approver signature. Links that user to an
    employee record of their own when they have none."""
    import uuid as _uuid

    from api.v1.hr.models import Employee, EmploymentType
    from core.db import SessionLocal

    me = client.get("/users/me", headers=headers)
    assert me.status_code == 200, me.text
    user_id = _uuid.UUID(me.json()["id"])
    with SessionLocal() as s:
        emp = s.get(Employee, _uuid.UUID(str(employee_id)))
        assert emp is not None
        if emp.user_id == user_id:
            return  # signing their own document: refused anyway
        manager = (
            s.query(Employee)
            .filter(Employee.user_id == user_id, Employee.company_id == emp.company_id)
            .first()
        )
        if manager is None:
            manager = Employee(
                id=_uuid.uuid4(),
                company_id=emp.company_id,
                first_name="Direct",
                last_name="Manager",
                employment_type=EmploymentType.full_time,
                user_id=user_id,
            )
            s.add(manager)
            s.flush()
        emp.manager_id = manager.id
        s.commit()


def _approver_sign(doc_type, client, headers, employee_id, **kw):
    _make_direct_manager(client, headers, employee_id)
    return client.post(
        "/hr/signable-documents/approver-sign",
        json=_appr_sign_body(doc_type, employee_id, **kw),
        headers=headers,
    )


# ── Employee sign ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("doc_type", DOC_TYPES)
class TestEmployeeSign:
    def test_employee_sign_creates_signable(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        resp = _employee_sign(doc_type, client, emp.id)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["employee_signed_date"] is not None
        assert body["employee_signature"] == VALID_SIG
        assert body["is_updated"] is False
        assert body["approval_required"] is True
        assert body["approver_signed_date"] is None

    def test_invalid_signature_returns_422(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        resp = _employee_sign(doc_type, client, emp.id, signature=INVALID_SIG)
        assert resp.status_code == 422

    def test_unknown_employee_returns_404(self, doc_type, client, hr_admin_headers):
        resp = _employee_sign(doc_type, client, uuid.uuid4(), headers=hr_admin_headers)
        assert resp.status_code == 404


# ── Approver sign ────────────────────────────────────────────────────────────


class TestSigningPin:
    """Every HR document signature re-authenticates the signer's PIN — the
    employee side included, which used to have no check at all."""

    def test_employee_sign_wrong_pin_refused(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _record, emp = _seed("cv", client, db, hr_admin_headers, seeded_company.id)
        resp = _employee_sign("cv", client, emp.id, pin="0000")
        assert resp.status_code == 401
        assert resp.json()["code"] == "signature.reauthentication_failed"

    def test_employee_sign_needs_a_pin(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _record, emp = _seed("cv", client, db, hr_admin_headers, seeded_company.id)
        body = _emp_sign_body("cv", emp.id)
        del body["pin"]
        resp = client.post(
            "/hr/signable-documents/employee-sign", json=body, headers=hr_admin_headers
        )
        assert resp.status_code == 422

    def test_approver_password_is_not_accepted(
        self, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        _record, emp = _seed("cv", client, db, hr_admin_headers, seeded_company.id)
        assert _employee_sign("cv", client, emp.id).status_code == 200
        resp = _approver_sign(
            "cv", client, hr_manager_headers, emp.id, pin=FIXTURE_PASSWORD[:6]
        )
        assert resp.status_code == 401


@pytest.mark.parametrize("doc_type", DOC_TYPES)
class TestApproverSign:
    def test_approver_before_employee_returns_409(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        resp = _approver_sign(doc_type, client, hr_manager_headers, emp.id)
        assert resp.status_code == 409

    def test_wrong_password_returns_401(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        assert _employee_sign(doc_type, client, emp.id).status_code == 200
        resp = _approver_sign(doc_type, client, hr_manager_headers, emp.id, pin="0000")
        assert resp.status_code == 401

    def test_approver_sign_creates_history_version(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        assert _employee_sign(doc_type, client, emp.id).status_code == 200
        resp = _approver_sign(doc_type, client, hr_manager_headers, emp.id)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["approver_signed_date"] is not None
        assert body["approval_required"] is False

        hist = client.get(
            f"/hr/document-history?document_type={doc_type}&source_record_id={emp.id}",
            headers=hr_admin_headers,
        )
        assert hist.status_code == 200
        versions = hist.json()
        assert len(versions) == 1
        assert versions[0]["version_number"] == 1
        # A signed PDF + checksum is generated at approval time.
        assert versions[0]["has_pdf"] is True
        assert versions[0]["pdf_checksum"]

    def test_cannot_approve_own_document(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        # Approver who IS the employee cannot approve their own document.
        headers, _user_obj, employee = _register_training_user(
            client, db, seeded_company, "Training Admin", link_employee=True
        )
        created = _create_own(
            doc_type, client, headers, hr_admin_headers, db, seeded_company, employee.id
        )
        # handson/session create via POST (201); cv replaces via PUT (200).
        assert created.status_code in (200, 201)

        # Employee signs their own (ownership) — allowed.
        assert _employee_sign(doc_type, client, employee.id).status_code == 200
        # Then tries to approve their own — blocked.
        resp = _approver_sign(doc_type, client, headers, employee.id)
        assert resp.status_code == 403


# ── Notify approver ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("doc_type", DOC_TYPES)
class TestNotifyApprover:
    def test_notify_before_employee_sign_returns_409(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        resp = _notify_approver(doc_type, client, hr_admin_headers, emp.id)
        assert resp.status_code == 409

    def test_notify_posts_chatter_after_employee_sign(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.chatter.models import Message

        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        assert _employee_sign(doc_type, client, emp.id).status_code == 200
        before = (
            db.query(Message)
            .filter(Message.res_model == "employees", Message.res_id == emp.id)
            .count()
        )
        resp = _notify_approver(doc_type, client, hr_admin_headers, emp.id)
        assert resp.status_code == 200, resp.text
        after = (
            db.query(Message)
            .filter(Message.res_model == "employees", Message.res_id == emp.id)
            .count()
        )
        assert after == before + 1


# ── Re-sign / version increment + dirty flag ─────────────────────────────────


@pytest.mark.parametrize("doc_type", DOC_TYPES_EDITABLE)
class TestResignAndDirtyFlag:
    def test_edit_marks_dirty_and_clears_approver(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        assert _employee_sign(doc_type, client, emp.id).status_code == 200
        assert (
            _approver_sign(doc_type, client, hr_manager_headers, emp.id).status_code
            == 200
        )

        # Editing a record's content invalidates the employee's signed document.
        upd = _edit(
            doc_type, client, hr_admin_headers, record["id"], "Changed after signing"
        )
        assert upd.status_code == 200

        doc = client.get(
            f"/hr/signable-documents?document_type={doc_type}&source_record_id={emp.id}",
            headers=hr_admin_headers,
        )
        assert doc.status_code == 200
        body = doc.json()
        assert body["is_updated"] is True
        assert body["approval_required"] is True
        assert body["approver_signed_date"] is None
        assert body["approver_signature"] is None
        # The employee attested to the old content too, so they sign again.
        assert body["employee_signed_date"] is None
        assert body["employee_signature"] is None
        assert body["employee_signed_by"] is None

    def test_approver_cannot_countersign_changed_content(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        """After an edit the approver must wait for the employee's new
        signature — not countersign the stale one."""
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        _edit(doc_type, client, hr_admin_headers, record["id"], "Changed after signing")

        resp = _approver_sign(doc_type, client, hr_manager_headers, emp.id)
        assert resp.status_code == 409, resp.text

    def test_resign_increments_version(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        _approver_sign(doc_type, client, hr_manager_headers, emp.id)

        # Edit, then re-sign the full cycle → a second immutable version.
        _edit(doc_type, client, hr_admin_headers, record["id"], "v2 content")
        _employee_sign(doc_type, client, emp.id)
        _approver_sign(doc_type, client, hr_manager_headers, emp.id)

        hist = client.get(
            f"/hr/document-history?document_type={doc_type}&source_record_id={emp.id}",
            headers=hr_admin_headers,
        )
        versions = sorted(v["version_number"] for v in hist.json())
        assert versions == [1, 2]


# ── Signature IDs (printed under each signature on the PDF) ──────────────────


@pytest.mark.parametrize("doc_type", DOC_TYPES_EDITABLE)
class TestSignatureIds:
    def _signable(self, db, doc_type, emp):
        from api.v1.hr.models import HrSignableDocument

        db.expire_all()
        return (
            db.query(HrSignableDocument)
            .filter(
                HrSignableDocument.document_type == doc_type,
                HrSignableDocument.source_record_id == emp.id,
            )
            .one()
        )

    def test_each_signing_gets_its_own_id_and_voiding_clears_it(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        doc = self._signable(db, doc_type, emp)
        first_employee_id = doc.employee_signature_uuid
        assert first_employee_id is not None
        assert doc.approver_signature_uuid is None

        _approver_sign(doc_type, client, hr_manager_headers, emp.id)
        doc = self._signable(db, doc_type, emp)
        assert doc.approver_signature_uuid is not None
        assert doc.approver_signature_uuid != first_employee_id
        assert doc.employee_signature_uuid == first_employee_id

        _edit(doc_type, client, hr_admin_headers, record["id"], "Changed after signing")
        doc = self._signable(db, doc_type, emp)
        assert doc.employee_signature_uuid is None
        assert doc.approver_signature_uuid is None

        # Signing again is a new signing, so it gets a new ID.
        _employee_sign(doc_type, client, emp.id)
        doc = self._signable(db, doc_type, emp)
        assert doc.employee_signature_uuid not in (None, first_employee_id)


# ── PDF view / download ───────────────────────────────────────────────────────


@pytest.mark.parametrize("doc_type", DOC_TYPES)
class TestDownload:
    def _signed_version(self, doc_type, client, db, admin, manager, company):
        _record, emp = _seed(doc_type, client, db, admin, company.id)
        _employee_sign(doc_type, client, emp.id)
        _approver_sign(doc_type, client, manager, emp.id)
        return client.get(
            f"/hr/document-history?document_type={doc_type}&source_record_id={emp.id}",
            headers=admin,
        ).json()[0]

    def test_view_inline_returns_pdf_matching_checksum(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        import hashlib

        version = self._signed_version(
            doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
        )
        resp = client.get(
            f"/hr/document-history/{version['id']}/download", headers=hr_admin_headers
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/pdf"
        assert "content-disposition" not in resp.headers  # inline names no file
        assert resp.content[:4] == b"%PDF"
        assert hashlib.sha256(resp.content).hexdigest() == version["pdf_checksum"]

    def test_download_forces_attachment(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        version = self._signed_version(
            doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
        )
        resp = client.get(
            f"/hr/document-history/{version['id']}/download?download=true",
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200
        assert resp.headers["content-disposition"].startswith("attachment")

    def test_download_404_for_unknown_version(self, doc_type, client, hr_admin_headers):
        resp = client.get(
            f"/hr/document-history/{uuid.uuid4()}/download", headers=hr_admin_headers
        )
        assert resp.status_code == 404


# ── On-demand report preview ──────────────────────────────────────────────────


@pytest.mark.parametrize("doc_type", DOC_TYPES)
class TestReportPreview:
    def test_preview_renders_unsigned(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        # No signing yet — the live preview should still render.
        resp = client.get(_report_path(doc_type, emp.id), headers=hr_admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/pdf"
        assert "content-disposition" not in resp.headers  # inline names no file
        assert resp.content[:4] == b"%PDF"

    def test_preview_unknown_employee_404(self, doc_type, client, hr_admin_headers):
        resp = client.get(
            _report_path(doc_type, uuid.uuid4()), headers=hr_admin_headers
        )
        assert resp.status_code == 404


# ── Permissions ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("doc_type", DOC_TYPES)
class TestSignoffPermissions:
    def test_trainee_cannot_approver_sign(
        self, doc_type, client, db, hr_admin_headers, hr_viewer_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        assert _employee_sign(doc_type, client, emp.id).status_code == 200
        resp = _approver_sign(doc_type, client, hr_viewer_headers, emp.id)
        assert resp.status_code == 403


# ── Dual-track approver signatures (handson/curriculum) ──────────────────────
#
# handson/curriculum have independent Perform/Train approver e-signatures on
# HrSignableDocument (distinct from the per-row approval tracks tested in
# test_training_rbac.py::TestApprovalTrackIsolation) — a Perform-only approver
# cannot sign the Train slot and vice versa, both slots can be signed
# independently, and a fresh employee signature clears both.

_TRACK_APPROVER_GROUPS = {
    "handson": {
        "app_name": "hr_training",
        "perform": "Training Approver - Perform",
        "train": "Training Approver - Train",
    },
    "curriculum": {
        "app_name": "hr_curriculum",
        "perform": "Curriculum Approver - Perform",
        "train": "Curriculum Approver - Train",
    },
}


def _register_track_approver(client, db, company, doc_type, track):
    """A user holding ONLY the single-track approver group for `doc_type`."""
    cfg = _TRACK_APPROVER_GROUPS[doc_type]
    app_name = cfg["app_name"]
    group_name = cfg[track]
    if app_name == "hr_training":
        headers, user, _emp = _register_training_user(client, db, company, group_name)
    else:
        # Curriculum Approver groups live outside hr_training — "Trainee" is a
        # harmless throwaway hr_training membership (sign_employee only).
        headers, user, _emp = _register_training_user(
            client, db, company, "Trainee", extra_groups=[(app_name, group_name)]
        )
    return headers, user


@pytest.mark.parametrize("doc_type", ["handson", "curriculum"])
class TestDualTrackApproverSignatures:
    def test_track_required_for_dual_track_types(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        body = _appr_sign_body(doc_type, emp.id)
        del body["track"]
        resp = client.post(
            "/hr/signable-documents/approver-sign",
            json=body,
            headers=hr_manager_headers,
        )
        assert resp.status_code == 422

    def test_perform_only_approver_cannot_sign_train(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        headers, _u = _register_track_approver(
            client, db, seeded_company, doc_type, "perform"
        )
        assert (
            _approver_sign(
                doc_type, client, headers, emp.id, track="perform"
            ).status_code
            == 200
        )
        resp = _approver_sign(doc_type, client, headers, emp.id, track="train")
        assert resp.status_code == 403

    def test_train_only_approver_cannot_sign_perform(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        headers, _u = _register_track_approver(
            client, db, seeded_company, doc_type, "train"
        )
        resp = _approver_sign(doc_type, client, headers, emp.id, track="perform")
        assert resp.status_code == 403

    def test_both_tracks_sign_independently(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        perform_headers, perform_user = _register_track_approver(
            client, db, seeded_company, doc_type, "perform"
        )
        train_headers, train_user = _register_track_approver(
            client, db, seeded_company, doc_type, "train"
        )

        resp = _approver_sign(
            doc_type, client, perform_headers, emp.id, track="perform"
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["approver_signed_date"] is not None
        assert body["approver"]["email"] == perform_user.email
        # The Train slot is untouched by the Perform sign.
        assert body["approver_train_signed_date"] is None

        resp = _approver_sign(doc_type, client, train_headers, emp.id, track="train")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        # The Perform slot signed earlier is still intact.
        assert body["approver_signed_date"] is not None
        assert body["approver"]["email"] == perform_user.email
        assert body["approver_train_signed_date"] is not None
        assert body["approver_train"]["email"] == train_user.email

        hist = client.get(
            f"/hr/document-history?document_type={doc_type}&source_record_id={emp.id}",
            headers=hr_admin_headers,
        ).json()
        assert sorted(h["track"] for h in hist) == ["perform", "train"]

    def test_employee_resign_clears_both_tracks(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        perform_headers, _u = _register_track_approver(
            client, db, seeded_company, doc_type, "perform"
        )
        train_headers, _u2 = _register_track_approver(
            client, db, seeded_company, doc_type, "train"
        )
        _approver_sign(doc_type, client, perform_headers, emp.id, track="perform")
        _approver_sign(doc_type, client, train_headers, emp.id, track="train")

        # Re-signing as the employee invalidates BOTH approver tracks.
        resp = _employee_sign(doc_type, client, emp.id)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["approver_signed_date"] is None
        assert body["approver_train_signed_date"] is None

    def test_edit_clears_both_tracks(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        perform_headers, _u = _register_track_approver(
            client, db, seeded_company, doc_type, "perform"
        )
        train_headers, _u2 = _register_track_approver(
            client, db, seeded_company, doc_type, "train"
        )
        _approver_sign(doc_type, client, perform_headers, emp.id, track="perform")
        _approver_sign(doc_type, client, train_headers, emp.id, track="train")

        # A content change voids the Train signature as well as the Perform one.
        assert (
            _edit(
                doc_type, client, hr_admin_headers, record["id"], "changed"
            ).status_code
            == 200
        )
        body = client.get(
            f"/hr/signable-documents?document_type={doc_type}&source_record_id={emp.id}",
            headers=hr_admin_headers,
        ).json()
        assert body["employee_signed_date"] is None
        assert body["approver_signed_date"] is None
        assert body["approver_train_signed_date"] is None
        assert body["approver_train_signature"] is None


# ── A reviewer's row approval keeps the employee's signature ─────────────────
# Approving, rejecting or cancelling one row (hands-on / curriculum track, a
# session's proctor review) is the reviewer's decision, not new content: the
# employee's signature stands, and only an approver signature already applied
# is voided so the approver signs the updated document.

_ROW_REVIEWS = [
    ("handson", "handson", "perform/approve"),
    ("handson", "handson", "train/reject"),
    ("handson", "handson", "perform/cancel"),
    ("curriculum", "curriculum", "perform/approve"),
    ("curriculum", "curriculum", "train/reject"),
    ("session", "sessions", "reviewed"),
    ("session", "sessions", "rejected"),
    ("session", "sessions", "cancel"),
]


def _row_review(client, headers, path, record_id, action):
    return client.post(f"/hr/{path}/{record_id}/{action}", headers=headers)


def _get_signable(client, headers, doc_type, employee_id):
    resp = client.get(
        f"/hr/signable-documents?document_type={doc_type}"
        f"&source_record_id={employee_id}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.parametrize(("doc_type", "path", "action"), _ROW_REVIEWS)
class TestRowReviewKeepsEmployeeSignature:
    def test_employee_signature_stands(
        self,
        doc_type,
        path,
        action,
        client,
        db,
        hr_admin_headers,
        hr_manager_headers,
        seeded_company,
    ):
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        assert _employee_sign(doc_type, client, emp.id).status_code == 200

        resp = _row_review(client, hr_manager_headers, path, record["id"], action)
        assert resp.status_code == 200, resp.text

        doc = _get_signable(client, hr_admin_headers, doc_type, emp.id)
        assert doc["employee_signed_date"] is not None
        assert doc["employee_signature"] == VALID_SIG
        assert doc["is_updated"] is False
        assert doc["approval_required"] is True

    def test_only_the_approver_signature_is_voided(
        self,
        doc_type,
        path,
        action,
        client,
        db,
        hr_admin_headers,
        hr_manager_headers,
        seeded_company,
    ):
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        assert _employee_sign(doc_type, client, emp.id).status_code == 200
        signed = _approver_sign(doc_type, client, hr_manager_headers, emp.id)
        assert signed.status_code == 200, signed.text

        resp = _row_review(client, hr_manager_headers, path, record["id"], action)
        assert resp.status_code == 200, resp.text

        doc = _get_signable(client, hr_admin_headers, doc_type, emp.id)
        assert doc["employee_signed_date"] is not None
        assert doc["approver_signed_date"] is None
        assert doc["approval_required"] is True
        assert doc["is_updated"] is False
        # ...and the approver can sign the updated document straight away.
        again = _approver_sign(doc_type, client, hr_manager_headers, emp.id)
        assert again.status_code == 200, again.text


# ── Signers are shown by name ────────────────────────────────────────────────


class TestSignerIsShownByName:
    """A signer's summary carries their name — the profile's, else their
    employee record's — and `name` is null only when neither is set, which is
    when the screen falls back to the email."""

    def _signer(self, client, db, headers, full_name):
        from api.v1.user_profiles.models import UserProfile
        from api.v1.users.models import User

        me = client.get("/users/me", headers=headers)
        assert me.status_code == 200, me.text
        user = db.get(User, uuid.UUID(me.json()["id"]))
        profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
        if profile is None:
            profile = UserProfile(user_id=user.id, company_id=user.company_id)
            db.add(profile)
        profile.full_name = full_name
        db.commit()
        return user

    def _seed_employee(self, client, db, headers, company_id):
        """A cv to sign, and the employee's own headers (only they may sign)."""
        _record, emp = _seed("cv", client, db, headers, company_id)
        return emp, employee_headers(emp.id)

    def _signed_by(self, client, emp):
        resp = _employee_sign("cv", client, emp.id)
        assert resp.status_code == 200, resp.text
        return resp.json()["employee_signed_by"]

    def test_profile_name(self, client, db, hr_admin_headers, seeded_company):
        emp, own = self._seed_employee(client, db, hr_admin_headers, seeded_company.id)
        user = self._signer(client, db, own, "  Ama  Mensah ")
        signed_by = self._signed_by(client, emp)
        assert signed_by["name"] == "Ama  Mensah"
        assert signed_by["email"] == user.email

    def test_employee_name_when_the_profile_has_none(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp, own = self._seed_employee(client, db, hr_admin_headers, seeded_company.id)
        self._signer(client, db, own, "   ")
        emp.first_name, emp.last_name = "Kofi", "Boateng"
        db.merge(emp)
        db.commit()
        signed_by = self._signed_by(client, emp)
        assert signed_by["name"] == "Kofi Boateng"

    def test_no_name_at_all_leaves_the_email(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp, own = self._seed_employee(client, db, hr_admin_headers, seeded_company.id)
        user = self._signer(client, db, own, None)
        emp.first_name, emp.last_name = "", ""
        db.merge(emp)
        db.commit()
        signed_by = self._signed_by(client, emp)
        assert signed_by["name"] is None
        assert signed_by["email"] == user.email
