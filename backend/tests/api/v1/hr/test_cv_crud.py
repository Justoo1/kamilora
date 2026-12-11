import uuid

# ── Helpers ──────────────────────────────────────────────────────────────────


def _employee(db, company_id, user_id=None):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name="Cee",
        last_name="Vee",
        employment_type=EmploymentType.full_time,
        status=EmployeeStatus.active,
        user_id=user_id,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _sample_cv():
    return {
        "experience": [
            {
                "company_name": "Acme Labs",
                "location": "Boston, MA",
                "job_position": "Technician",
                "date_from": "2018",
                "date_to": "2021",
                "roles": [{"name": "Ran assays"}, {"name": "Trained juniors"}],
            }
        ],
        "education": [
            {"certificate": "BSc Biology", "institution": "MIT", "year": "2017"}
        ],
        "professional_orgs": [{"name": "AALAS"}],
        "publications": [{"name": "A paper on mice"}],
        "courses": [{"name": "GLP refresher 2022"}],
    }


def _get_cv(client, headers, employee_id):
    return client.get(f"/hr/employees/{employee_id}/cv", headers=headers)


def _put_cv(client, headers, employee_id, body):
    return client.put(f"/hr/employees/{employee_id}/cv", json=body, headers=headers)


def _seed_cv(client, db, headers, company_id, employee_user_id=None):
    """Create an employee + a populated CV; return (cv_json, employee)."""
    emp = _employee(db, company_id, user_id=employee_user_id)
    resp = _put_cv(client, headers, emp.id, _sample_cv())
    assert resp.status_code == 200, resp.text
    return resp.json(), emp


# ── Get / Replace ─────────────────────────────────────────────────────────────


class TestCvGetReplace:
    def test_get_empty_cv_returns_empty_sections(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        resp = _get_cv(client, hr_admin_headers, emp.id)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body == {
            "experience": [],
            "education": [],
            "professional_orgs": [],
            "publications": [],
            "courses": [],
        }

    def test_put_replaces_and_get_reflects(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        resp = _put_cv(client, hr_admin_headers, emp.id, _sample_cv())
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(body["experience"]) == 1
        exp = body["experience"][0]
        assert exp["company_name"] == "Acme Labs"
        # Roles are nested and order-preserved.
        assert [r["name"] for r in exp["roles"]] == ["Ran assays", "Trained juniors"]
        assert body["education"][0]["certificate"] == "BSc Biology"
        assert body["professional_orgs"][0]["name"] == "AALAS"
        assert body["publications"][0]["name"] == "A paper on mice"
        assert body["courses"][0]["name"] == "GLP refresher 2022"

        # GET returns the same persisted document.
        again = _get_cv(client, hr_admin_headers, emp.id).json()
        assert again == body

    def test_replace_all_wipes_removed_entries(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        _put_cv(client, hr_admin_headers, emp.id, _sample_cv())
        # Save a CV with fewer entries — the rest must be wiped (replace-all).
        trimmed = {
            "experience": [],
            "education": [
                {"certificate": "MSc", "institution": "Harvard", "year": "2019"}
            ],
            "professional_orgs": [],
            "publications": [],
            "courses": [],
        }
        resp = _put_cv(client, hr_admin_headers, emp.id, trimmed)
        assert resp.status_code == 200
        body = resp.json()
        assert body["experience"] == []
        assert len(body["education"]) == 1
        assert body["education"][0]["certificate"] == "MSc"
        assert body["professional_orgs"] == []

    def test_order_preserved_by_array_position(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        body = {
            "experience": [],
            "education": [],
            "professional_orgs": [
                {"name": "Org A"},
                {"name": "Org B"},
                {"name": "Org C"},
            ],
            "publications": [],
            "courses": [],
        }
        _put_cv(client, hr_admin_headers, emp.id, body)
        got = _get_cv(client, hr_admin_headers, emp.id).json()
        assert [o["name"] for o in got["professional_orgs"]] == [
            "Org A",
            "Org B",
            "Org C",
        ]

    def test_unknown_employee_returns_404(self, client, hr_admin_headers):
        resp = _get_cv(client, hr_admin_headers, uuid.uuid4())
        assert resp.status_code == 404


# ── Permissions ──────────────────────────────────────────────────────────────


class TestCvPermissions:
    def test_trainee_cannot_replace(
        self, client, db, hr_admin_headers, hr_viewer_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        resp = _put_cv(client, hr_viewer_headers, emp.id, _sample_cv())
        assert resp.status_code == 403

    def test_manager_can_replace(self, client, db, hr_manager_headers, seeded_company):
        emp = _employee(db, seeded_company.id)
        resp = _put_cv(client, hr_manager_headers, emp.id, _sample_cv())
        assert resp.status_code == 200


# ── Tenant scoping ───────────────────────────────────────────────────────────


class TestCvTenantScoping:
    def test_cross_tenant_get_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.company.models import Company

        other = Company(id=uuid.uuid4(), company_name=f"Other_{uuid.uuid4().hex[:6]}")
        db.add(other)
        db.commit()
        emp2 = _employee(db, other.id)

        resp = _get_cv(client, hr_admin_headers, emp2.id)
        assert resp.status_code == 404

        db.delete(emp2)
        db.delete(other)
        db.commit()
