import uuid

from tests.conftest import doc_type_sequence_id

# SOP Reading (HR employee-profile tab) is read-only: rows are derived from
# sop_tracker's Reading-Group system (group membership + document assignment),
# not entered manually. See api/v1/hr/services.py::list_sop_reading.

# ── Helpers ──────────────────────────────────────────────────────────────────


def _employee(db, company_id, user_id=None):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name="Ess",
        last_name="Oh-Pee",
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
    from core.security import hash_password

    user = User(
        id=uuid.uuid4(),
        email=f"sop_reading_{uuid.uuid4().hex[:8]}@test.com",
        password=hash_password("test-password"),
        company_id=company_id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _document_with_approved_version(
    db, company_id, owner_id, *, version_code="KG:040:01"
):
    from api.v1.sop_tracker.models import (
        Document,
        DocumentType,
        SopVersion,
        SopVersionState,
    )

    suffix = uuid.uuid4().hex[:6]
    doc_type = DocumentType(
        id=uuid.uuid4(),
        company_id=company_id,
        name=f"Type {suffix}",
        code_prefix=f"KG{suffix}",
        sequence_id=doc_type_sequence_id(db, company_id, f"KG{suffix}"),
    )
    db.add(doc_type)
    db.flush()

    doc = Document(
        id=uuid.uuid4(),
        company_id=company_id,
        name="SOP Format and Administration",
        type_id=doc_type.id,
        owner_id=owner_id,
        type_count=1,
    )
    db.add(doc)
    db.flush()

    version = SopVersion(
        id=uuid.uuid4(),
        company_id=company_id,
        document_id=doc.id,
        state=SopVersionState.approved,
        owner_id=owner_id,
        rev_number=1,
    )
    db.add(version)
    db.commit()
    db.refresh(doc)
    db.refresh(version)
    return doc, version


def _reading(
    db,
    *,
    company_id,
    user_id,
    document_id,
    version_id,
    version_code="KG:040:01",
    read_status="unread",
    active=True,
    date_read=None,
):
    from api.v1.sop_tracker.models import Reading, SopReadingStatus

    reading = Reading(
        id=uuid.uuid4(),
        company_id=company_id,
        user_id=user_id,
        version_id=version_id,
        document_id=document_id,
        version_code=version_code,
        read_status=SopReadingStatus(read_status),
        active=active,
        date_read=date_read,
    )
    db.add(reading)
    db.commit()
    db.refresh(reading)
    return reading


def _seed_sop(client, db, headers, company_id, employee_user_id=None):
    """Seed one Reading row (group-sourced) for an employee; return (row, employee).

    Used by test_document_signoff.py's shared sign-off harness — the SOP tab is
    read-only, so seeding goes straight through the ORM rather than an API call.
    """
    emp = _employee(db, company_id, user_id=employee_user_id)
    reader_user_id = employee_user_id
    if reader_user_id is None:
        reader_user_id = _user(db, company_id).id
        emp.user_id = reader_user_id
        db.commit()
        db.refresh(emp)
    owner = _user(db, company_id)
    doc, version = _document_with_approved_version(db, company_id, owner.id)
    reading = _reading(
        db,
        company_id=company_id,
        user_id=reader_user_id,
        document_id=doc.id,
        version_id=version.id,
    )
    return {"id": str(reading.id), "employee_id": str(emp.id)}, emp


# ── List (group-sourced) ──────────────────────────────────────────────────────


class TestSopReadingList:
    def test_list_returns_reading_assigned_via_group(
        self, client, db, hr_admin_headers, seeded_company
    ):
        owner = _user(db, seeded_company.id)
        reader = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id, user_id=reader.id)
        doc, version = _document_with_approved_version(db, seeded_company.id, owner.id)
        _reading(
            db,
            company_id=seeded_company.id,
            user_id=reader.id,
            document_id=doc.id,
            version_id=version.id,
        )

        resp = client.get(
            f"/hr/employees/{emp.id}/sop-readings", headers=hr_admin_headers
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()["items"]
        assert len(body) == 1
        row = body[0]
        assert row["employee_id"] == str(emp.id)
        assert row["document_id"] == str(doc.id)
        assert row["sop_reference"] == "KG:040:01"
        assert row["sop_title"] == "SOP Format and Administration"
        assert row["read_status"] == "unread"
        assert row["is_printed"] is False

    def test_employee_without_linked_user_returns_empty(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id, user_id=None)
        resp = client.get(
            f"/hr/employees/{emp.id}/sop-readings", headers=hr_admin_headers
        )
        assert resp.status_code == 200
        assert resp.json()["items"] == []

    def test_inactive_reading_is_excluded(
        self, client, db, hr_admin_headers, seeded_company
    ):
        owner = _user(db, seeded_company.id)
        reader = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id, user_id=reader.id)
        doc, version = _document_with_approved_version(db, seeded_company.id, owner.id)
        _reading(
            db,
            company_id=seeded_company.id,
            user_id=reader.id,
            document_id=doc.id,
            version_id=version.id,
            active=False,
        )

        resp = client.get(
            f"/hr/employees/{emp.id}/sop-readings", headers=hr_admin_headers
        )
        assert resp.status_code == 200
        assert resp.json()["items"] == []

    def test_state_filter_shows_archived_readings(
        self, client, db, hr_admin_headers, seeded_company
    ):
        owner = _user(db, seeded_company.id)
        reader = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id, user_id=reader.id)
        for code, active in (("AC:001:01", True), ("AC:002:01", False)):
            doc, version = _document_with_approved_version(
                db, seeded_company.id, owner.id, version_code=code
            )
            _reading(
                db,
                company_id=seeded_company.id,
                user_id=reader.id,
                document_id=doc.id,
                version_id=version.id,
                version_code=code,
                active=active,
            )
        url = f"/hr/employees/{emp.id}/sop-readings"

        def rows(**params):
            resp = client.get(url, params=params, headers=hr_admin_headers)
            assert resp.status_code == 200, resp.text
            return [(r["sop_reference"], r["active"]) for r in resp.json()["items"]]

        assert rows() == [("AC:001:01", True)]
        assert rows(state="active") == [("AC:001:01", True)]
        assert rows(state="archived") == [("AC:002:01", False)]
        assert rows(state="all") == [("AC:001:01", True), ("AC:002:01", False)]
        bad = client.get(url, params={"state": "bogus"}, headers=hr_admin_headers)
        assert bad.status_code == 422

    def test_list_search_sort_and_pagination(
        self, client, db, hr_admin_headers, seeded_company
    ):
        owner = _user(db, seeded_company.id)
        reader = _user(db, seeded_company.id)
        emp = _employee(db, seeded_company.id, user_id=reader.id)
        for code, title in (
            ("AC:002:04", "Vermin Control"),
            ("AC:001:04", "ordering and Receipt of Animals"),
            ("AC:003:01", "Cleaning 100% of Racks"),
        ):
            doc, version = _document_with_approved_version(
                db, seeded_company.id, owner.id, version_code=code
            )
            doc.name = title
            db.commit()
            _reading(
                db,
                company_id=seeded_company.id,
                user_id=reader.id,
                document_id=doc.id,
                version_id=version.id,
                version_code=code,
            )
        url = f"/hr/employees/{emp.id}/sop-readings"

        def refs(**params):
            resp = client.get(url, params=params, headers=hr_admin_headers)
            assert resp.status_code == 200, resp.text
            return [r["sop_reference"] for r in resp.json()["items"]]

        # Default order is by reference.
        assert refs() == ["AC:001:04", "AC:002:04", "AC:003:01"]
        # Search matches the reference or the title.
        assert refs(q="ac:002") == ["AC:002:04"]
        assert refs(q="VERMIN") == ["AC:002:04"]
        # `%` is literal, not a wildcard (CB-15).
        assert refs(q="%") == ["AC:003:01"]
        # Title sort is case-insensitive.
        assert refs(sort="title") == ["AC:003:01", "AC:001:04", "AC:002:04"]
        assert refs(sort="-title") == ["AC:002:04", "AC:001:04", "AC:003:01"]
        # An unknown key falls back to the default order.
        assert refs(sort="nope") == ["AC:001:04", "AC:002:04", "AC:003:01"]
        assert refs(page=2, size=2) == ["AC:003:01"]

    def test_get_unknown_employee_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        resp = client.get(
            f"/hr/employees/{uuid.uuid4()}/sop-readings", headers=hr_admin_headers
        )
        assert resp.status_code == 404


# ── Permissions ──────────────────────────────────────────────────────────────


class TestSopReadingPermissions:
    def test_trainee_can_list_own_record(
        self, client, db, hr_viewer_headers, seeded_company
    ):
        me = client.get("/users/me", headers=hr_viewer_headers)
        assert me.status_code == 200, me.text
        viewer_user_id = uuid.UUID(me.json()["id"])

        emp = _employee(db, seeded_company.id, user_id=viewer_user_id)
        resp = client.get(
            f"/hr/employees/{emp.id}/sop-readings", headers=hr_viewer_headers
        )
        assert resp.status_code == 200

    def test_trainee_cannot_list_another_employee(
        self, client, db, hr_viewer_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        resp = client.get(
            f"/hr/employees/{emp.id}/sop-readings", headers=hr_viewer_headers
        )
        assert resp.status_code == 403

    def test_manager_can_list_any_employee(
        self, client, db, hr_manager_headers, seeded_company
    ):
        emp = _employee(db, seeded_company.id)
        resp = client.get(
            f"/hr/employees/{emp.id}/sop-readings", headers=hr_manager_headers
        )
        assert resp.status_code == 200


# ── Tenant scoping ───────────────────────────────────────────────────────────


class TestSopReadingTenantScoping:
    def test_cross_tenant_employee_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.company.models import Company

        other = Company(id=uuid.uuid4(), company_name=f"Other_{uuid.uuid4().hex[:6]}")
        db.add(other)
        db.commit()
        emp = _employee(db, other.id)

        resp = client.get(
            f"/hr/employees/{emp.id}/sop-readings", headers=hr_admin_headers
        )
        assert resp.status_code == 404

        db.delete(emp)
        db.delete(other)
        db.commit()


# ── Signed SOP Readings report ────────────────────────────────────────────────


class TestSopReadingReport:
    def test_report_lists_only_dated_readings(self, db, seeded_company, monkeypatch):
        """The signed SOP Readings PDF lists what was read and when: unread
        readings and reads with no date (Odoo back-fill) are left off."""
        from datetime import UTC, datetime

        from api.v1.hr import reports
        from api.v1.hr.services import render_sop_preview

        captured = {}

        def fake_render(**kwargs):
            captured["readings"] = kwargs["readings"]
            return b"%PDF"

        monkeypatch.setattr(reports, "render_sop_pdf", fake_render)

        company_id = seeded_company.id
        reader = _user(db, company_id)
        emp = _employee(db, company_id, user_id=reader.id)
        owner = _user(db, company_id)
        for code, status, date_read in (
            ("KG:001:01", "read", datetime(2025, 3, 4, tzinfo=UTC)),
            ("KG:002:01", "read", None),
            ("KG:003:01", "unread", None),
        ):
            doc, version = _document_with_approved_version(
                db, company_id, owner.id, version_code=code
            )
            _reading(
                db,
                company_id=company_id,
                user_id=reader.id,
                document_id=doc.id,
                version_id=version.id,
                version_code=code,
                read_status=status,
                date_read=date_read,
            )

        render_sop_preview(db, emp.id, company_id=company_id)
        assert [r.sop_reference for r in captured["readings"]] == ["KG:001:01"]
