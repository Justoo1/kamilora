import uuid

import pytest

# ── Helpers ──────────────────────────────────────────────────────────────────


def _employee(db, company_id, user_id=None):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name="Jay",
        last_name="Dee",
        employment_type=EmploymentType.full_time,
        status=EmployeeStatus.active,
        user_id=user_id,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _get_jd(client, headers, employee_id):
    return client.get(f"/hr/employees/{employee_id}/job-description", headers=headers)


def _put_jd(client, headers, employee_id, text):
    return client.put(
        f"/hr/employees/{employee_id}/job-description",
        json={"job_description": text},
        headers=headers,
    )


def _seed_job_description(client, db, headers, company_id, employee_user_id=None):
    """Create an employee + set a job description; return (jd_json, employee)."""
    emp = _employee(db, company_id, user_id=employee_user_id)
    resp = _put_jd(client, headers, emp.id, "Runs the lab and trains staff.")
    assert resp.status_code == 200, resp.text
    return resp.json(), emp


# ── Get / Update ──────────────────────────────────────────────────────────────


class TestJobDescription:
    def test_get_default_is_empty(self, client, db, hr_admin_headers, seeded_company):
        emp = _employee(db, seeded_company.id)
        resp = _get_jd(client, hr_admin_headers, emp.id)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["employee_id"] == str(emp.id)
        assert body["job_description"] is None
        assert body["job_position"] is None

    def test_update_sets_text(self, client, db, hr_admin_headers, seeded_company):
        emp = _employee(db, seeded_company.id)
        resp = _put_jd(client, hr_admin_headers, emp.id, "Manages assays.")
        assert resp.status_code == 200
        assert resp.json()["job_description"] == "Manages assays."
        # GET reflects it.
        again = _get_jd(client, hr_admin_headers, emp.id).json()
        assert again["job_description"] == "Manages assays."

    def test_unknown_employee_returns_404(self, client, hr_admin_headers):
        resp = _get_jd(client, hr_admin_headers, uuid.uuid4())
        assert resp.status_code == 404


# ── Permissions ──────────────────────────────────────────────────────────────


class TestJobDescriptionPermissions:
    def test_trainee_cannot_update(self, client, db, hr_viewer_headers, seeded_company):
        emp = _employee(db, seeded_company.id)
        resp = _put_jd(client, hr_viewer_headers, emp.id, "nope")
        assert resp.status_code == 403

    def test_manager_can_update(self, client, db, hr_manager_headers, seeded_company):
        emp = _employee(db, seeded_company.id)
        resp = _put_jd(client, hr_manager_headers, emp.id, "ok")
        assert resp.status_code == 200


# ── Tenant scoping ───────────────────────────────────────────────────────────


class TestJobDescriptionTenantScoping:
    def test_cross_tenant_get_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.company.models import Company

        other = Company(id=uuid.uuid4(), company_name=f"Other_{uuid.uuid4().hex[:6]}")
        db.add(other)
        db.commit()
        emp2 = _employee(db, other.id)

        resp = _get_jd(client, hr_admin_headers, emp2.id)
        assert resp.status_code == 404

        db.delete(emp2)
        db.delete(other)
        db.commit()


# ── Standard job description from the job title ─────────────────────────────


def _job_title(client, headers, name, **sections):
    resp = client.post(
        "/hr/job-titles", json={"name": name, **sections}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _signed_jd(db, company_id, employee_id):
    """A job description that has been fully signed (nothing pending)."""
    from api.v1.hr.models import DocumentType, HrSignableDocument

    doc = HrSignableDocument(
        company_id=company_id,
        employee_id=employee_id,
        document_type=DocumentType.job_description,
        source_record_id=employee_id,
        employee_signature="data:image/png;base64,aGVsbG8=",
        approver_signature="data:image/png;base64,aGVsbG8=",
        is_updated=False,
        approval_required=False,
    )
    db.add(doc)
    db.commit()
    return doc


def _needs_resign(db, doc):
    db.refresh(doc)
    return doc.is_updated and doc.approval_required and doc.approver_signature is None


SECTIONS = {
    "job_summary": "Leads the toxicology group.",
    "supervisor_responsibilities": "Supervises toxicologists.",
    "essential_functions": "• Assigns study directors\n• Reviews protocols",
    "required_skills": "GLP knowledge.",
    "education_experience": "PhD and 10 years' experience.",
    "physical_demands": "Able to lift 25 lb.",
    "work_environment": "Laboratory and vivarium.",
    "equal_opportunity_statement": "We are an equal opportunity employer.",
}


class TestJobDescriptionFromJobTitle:
    def test_job_title_stores_sections(self, client, hr_admin_headers):
        jt = _job_title(
            client, hr_admin_headers, f"Tox {uuid.uuid4().hex[:6]}", **SECTIONS
        )
        for field, text in SECTIONS.items():
            assert jt[field] == text
        cleared = client.put(
            f"/hr/job-titles/{jt['id']}",
            json={"supervisor_responsibilities": "   "},
            headers=hr_admin_headers,
        ).json()
        assert cleared["supervisor_responsibilities"] is None
        assert cleared["job_summary"] == SECTIONS["job_summary"]

    def test_report_prints_sections_in_order(self, monkeypatch):
        from types import SimpleNamespace

        from api.v1.hr import reports
        from api.v1.hr.schemas import JOB_DESCRIPTION_SECTIONS

        captured = {}
        monkeypatch.setattr(
            reports, "render_pdf", lambda name, ctx: captured.update(ctx) or b""
        )
        reports.render_job_description_pdf(
            employee=SimpleNamespace(first_name="A", last_name="B"),
            position=None,
            job_title="Tox",
            job_description=None,
            signable=SimpleNamespace(
                employee_signature=None,
                approver_signature=None,
                employee_signed_by=None,
                employee_signed_date=None,
                approver=None,
                approver_signed_date=None,
            ),
            version_number=0,
            generated_at=None,
            from_job_title=SimpleNamespace(**{**SECTIONS, "required_skills": None}),
        )
        labels = [label for label, _ in captured["sections"]]
        # Empty Required Skills/Abilities is skipped; the Equal Opportunity
        # Statement prints separately, last (company-wide or the title's own).
        assert labels == [
            "Job Summary",
            "Supervisor Responsibilities",
            "Essential Functions & Responsibilities",
            "Education and Experience Preferred",
            "Physical Demands",
            "Work Environment",
        ]
        assert len(JOB_DESCRIPTION_SECTIONS) == 8

    def test_description_capped_at_255(self, client, hr_admin_headers):
        """QA: a 300-character description pushed the list off screen."""
        name = f"Desc {uuid.uuid4().hex[:6]}"
        resp = client.post(
            "/hr/job-titles",
            json={"name": name, "description": "x" * 256},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 422
        assert "255 characters" in resp.text
        jt = _job_title(client, hr_admin_headers, name, description="x" * 255)
        resp = client.put(
            f"/hr/job-titles/{jt['id']}",
            json={"description": "y" * 300},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 422

    def test_section_length_capped(self, client, hr_admin_headers):
        resp = client.post(
            "/hr/job-titles",
            json={"name": f"Long {uuid.uuid4().hex[:6]}", "job_summary": "x" * 10001},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 422

    def test_employee_inherits_title_description(
        self, client, db, hr_admin_headers, seeded_company
    ):
        name = f"Director {uuid.uuid4().hex[:6]}"
        jt = _job_title(client, hr_admin_headers, name, **SECTIONS)
        emp = _employee(db, seeded_company.id)
        emp.job_title = name.upper()  # matched ignoring case
        db.commit()

        body = _get_jd(client, hr_admin_headers, emp.id).json()
        assert body["from_job_title"]["job_title_id"] == jt["id"]
        assert (
            body["from_job_title"]["essential_functions"]
            == SECTIONS["essential_functions"]
        )

    def test_title_without_sections_keeps_employee_text(
        self, client, db, hr_admin_headers, seeded_company
    ):
        name = f"Plain {uuid.uuid4().hex[:6]}"
        _job_title(client, hr_admin_headers, name)
        emp = _employee(db, seeded_company.id)
        emp.job_title = name
        db.commit()

        assert (
            _get_jd(client, hr_admin_headers, emp.id).json()["from_job_title"] is None
        )
        assert _put_jd(client, hr_admin_headers, emp.id, "Own text.").status_code == 200

    def test_employee_text_edit_refused_when_title_has_description(
        self, client, db, hr_admin_headers, seeded_company
    ):
        name = f"Vet {uuid.uuid4().hex[:6]}"
        _job_title(client, hr_admin_headers, name, job_summary="Treats animals.")
        emp = _employee(db, seeded_company.id)
        emp.job_title = name
        db.commit()

        resp = _put_jd(client, hr_admin_headers, emp.id, "Something else")
        assert resp.status_code == 409
        assert name in resp.text

    def test_report_prints_title_sections(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.hr.services import render_job_description_preview

        name = f"Sci {uuid.uuid4().hex[:6]}"
        _job_title(client, hr_admin_headers, name, **SECTIONS)
        emp = _employee(db, seeded_company.id)
        emp.job_title = name
        emp.job_description = "Old per-employee text"
        db.commit()

        pdf = render_job_description_preview(db, emp.id, company_id=seeded_company.id)
        assert pdf.startswith(b"%PDF")
        resp = client.get(
            f"/hr/employees/{emp.id}/job-description/report", headers=hr_admin_headers
        )
        assert resp.status_code == 200

    def test_editing_sections_voids_holders_signatures(
        self, client, db, hr_admin_headers, seeded_company
    ):
        name = f"Tech {uuid.uuid4().hex[:6]}"
        jt = _job_title(client, hr_admin_headers, name, **SECTIONS)
        holder = _employee(db, seeded_company.id)
        holder.job_title = name
        other = _employee(db, seeded_company.id)
        other.job_title = "Someone else"
        db.commit()
        holder_doc = _signed_jd(db, seeded_company.id, holder.id)
        other_doc = _signed_jd(db, seeded_company.id, other.id)

        # Saving unchanged text is not a change.
        client.put(
            f"/hr/job-titles/{jt['id']}",
            json={"job_summary": SECTIONS["job_summary"], "description": "note"},
            headers=hr_admin_headers,
        )
        assert not _needs_resign(db, holder_doc)

        resp = client.put(
            f"/hr/job-titles/{jt['id']}",
            json={"supervisor_responsibilities": "Supervises no one."},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert _needs_resign(db, holder_doc)
        assert not _needs_resign(db, other_doc)

    def test_rename_moves_holders_to_new_name(
        self, client, db, hr_admin_headers, seeded_company
    ):
        tag = uuid.uuid4().hex[:6]
        jt = _job_title(client, hr_admin_headers, f"Old {tag}", **SECTIONS)
        emp = _employee(db, seeded_company.id)
        emp.job_title = f"Old {tag}"
        db.commit()

        resp = client.put(
            f"/hr/job-titles/{jt['id']}",
            json={"name": f"New {tag}"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200, resp.text
        db.refresh(emp)
        assert emp.job_title == f"New {tag}"
        body = _get_jd(client, hr_admin_headers, emp.id).json()
        assert body["from_job_title"]["name"] == f"New {tag}"

    def test_changing_employee_title_voids_signature(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        emp.job_title = "First"
        db.commit()
        doc = _signed_jd(db, seeded_company.id, emp.id)

        resp = client.put(
            f"/hr/employees/{emp.id}",
            json={"job_title": "First"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert not _needs_resign(db, doc)  # saved unchanged

        # Same title in a different case still prints differently on the
        # signed document, so it must be signed again.
        resp = client.put(
            f"/hr/employees/{emp.id}",
            json={"job_title": "first"},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert _needs_resign(db, doc)

    def test_changing_employee_position_voids_signature(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.hr.models import JobPosition

        emp = _employee(db, seeded_company.id)
        position = JobPosition(
            company_id=seeded_company.id, name=f"Position {uuid.uuid4().hex[:6]}"
        )
        db.add(position)
        db.commit()
        doc = _signed_jd(db, seeded_company.id, emp.id)

        resp = client.put(
            f"/hr/employees/{emp.id}",
            json={"job_position_id": str(position.id)},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert _needs_resign(db, doc)

    def test_title_in_use_cannot_be_deleted(
        self, client, db, hr_admin_headers, seeded_company
    ):
        name = f"Busy {uuid.uuid4().hex[:6]}"
        jt = _job_title(client, hr_admin_headers, name)
        emp = _employee(db, seeded_company.id)
        emp.job_title = name
        db.commit()

        resp = client.delete(f"/hr/job-titles/{jt['id']}", headers=hr_admin_headers)
        assert resp.status_code == 409
        assert "1 employee" in resp.text

        emp.job_title = None
        db.commit()
        resp = client.delete(f"/hr/job-titles/{jt['id']}", headers=hr_admin_headers)
        assert resp.status_code == 204


# ── Company-wide Equal Opportunity Statement ────────────────────────────────


@pytest.fixture
def clean_hr_settings(db, seeded_company):
    """The test company is shared across tests: leave no statement behind."""
    from api.v1.hr.models import HrSettings

    def _clear():
        db.query(HrSettings).filter(HrSettings.company_id == seeded_company.id).delete()
        db.commit()

    _clear()
    yield
    _clear()


def _set_company_statement(client, headers, text):
    resp = client.put(
        "/hr/settings", json={"equal_opportunity_statement": text}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.usefixtures("clean_hr_settings")
class TestCompanyEqualOpportunityStatement:
    def test_settings_round_trip(self, client, hr_admin_headers):
        assert client.get("/hr/settings", headers=hr_admin_headers).json() == {
            "equal_opportunity_statement": None
        }
        body = _set_company_statement(client, hr_admin_headers, "  We are EOE.  ")
        assert body["equal_opportunity_statement"] == "We are EOE."
        cleared = _set_company_statement(client, hr_admin_headers, "   ")
        assert cleared["equal_opportunity_statement"] is None

    def test_viewer_cannot_change_settings(self, client, hr_viewer_headers):
        resp = client.put(
            "/hr/settings",
            json={"equal_opportunity_statement": "x"},
            headers=hr_viewer_headers,
        )
        assert resp.status_code == 403

    def test_company_statement_prints_for_every_employee(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _set_company_statement(client, hr_admin_headers, "Company EOE.")
        no_title = _employee(db, seeded_company.id)
        body = _get_jd(client, hr_admin_headers, no_title.id).json()
        assert body["equal_opportunity_statement"] == "Company EOE."
        assert body["equal_opportunity_statement_source"] == "company"

        name = f"Std {uuid.uuid4().hex[:6]}"
        _job_title(client, hr_admin_headers, name, job_summary="Does things.")
        holder = _employee(db, seeded_company.id)
        holder.job_title = name
        db.commit()
        body = _get_jd(client, hr_admin_headers, holder.id).json()
        assert body["from_job_title"]["name"] == name
        assert body["equal_opportunity_statement"] == "Company EOE."

    def test_job_title_statement_overrides_company(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _set_company_statement(client, hr_admin_headers, "Company EOE.")
        name = f"Own {uuid.uuid4().hex[:6]}"
        _job_title(
            client, hr_admin_headers, name, equal_opportunity_statement="Title EOE."
        )
        emp = _employee(db, seeded_company.id)
        emp.job_title = name
        db.commit()

        body = _get_jd(client, hr_admin_headers, emp.id).json()
        assert body["equal_opportunity_statement"] == "Title EOE."
        assert body["equal_opportunity_statement_source"] == "job_title"
        # A statement alone doesn't take over the employee's own text.
        assert body["from_job_title"] is None
        assert _put_jd(client, hr_admin_headers, emp.id, "Own text.").status_code == 200

    def test_no_statement_anywhere(self, client, db, hr_admin_headers, seeded_company):
        emp = _employee(db, seeded_company.id)
        body = _get_jd(client, hr_admin_headers, emp.id).json()
        assert body["equal_opportunity_statement"] is None
        assert body["equal_opportunity_statement_source"] is None

    def test_changing_company_statement_voids_signatures_that_print_it(
        self, client, db, hr_admin_headers, seeded_company
    ):
        name = f"Ovr {uuid.uuid4().hex[:6]}"
        _job_title(client, hr_admin_headers, name, equal_opportunity_statement="Own.")
        uses_company = _employee(db, seeded_company.id)
        overrides = _employee(db, seeded_company.id)
        overrides.job_title = name
        db.commit()
        company_doc = _signed_jd(db, seeded_company.id, uses_company.id)
        own_doc = _signed_jd(db, seeded_company.id, overrides.id)

        _set_company_statement(client, hr_admin_headers, "New company EOE.")
        assert _needs_resign(db, company_doc)
        assert not _needs_resign(db, own_doc)

    def test_saving_same_statement_keeps_signatures(
        self, client, db, hr_admin_headers, seeded_company
    ):
        _set_company_statement(client, hr_admin_headers, "Same.")
        emp = _employee(db, seeded_company.id)
        doc = _signed_jd(db, seeded_company.id, emp.id)
        _set_company_statement(client, hr_admin_headers, "Same.")
        assert not _needs_resign(db, doc)

    def test_report_prints_statement_last(
        self, client, db, hr_admin_headers, seeded_company, monkeypatch
    ):
        from api.v1.hr import reports
        from api.v1.hr.services import render_job_description_preview

        captured = {}
        monkeypatch.setattr(
            reports, "render_pdf", lambda name, ctx: captured.update(ctx) or b""
        )
        _set_company_statement(client, hr_admin_headers, "Company EOE.")
        emp = _employee(db, seeded_company.id)
        emp.job_description = "Own text."
        db.commit()

        render_job_description_preview(db, emp.id, company_id=seeded_company.id)
        assert captured["equal_opportunity_statement"] == "Company EOE."
        assert captured["job_description"] == "Own text."
