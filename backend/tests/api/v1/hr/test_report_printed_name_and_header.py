"""The printed HR documents: whose name goes on them.

The name is the EMPLOYEE record's ``first_name last_name`` — deliberately, and
deliberately not the linked user profile's free-text ``full_name`` or the
employee's ``preferred_name``. That was tried: profile names carry post-nominals
the employee columns cannot hold ("Jane Smith, PhD"), and it was reverted because
the printed document is a controlled record and its name has to be the one HR
administers, not one the account holder can retype for themselves. The test below
pins that, because "the CV drops the PhD" reads like a bug and will be reported
as one again.
"""

import uuid

from api.v1.hr import reports


def _employee(db, company_id, **extra):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=company_id,
        first_name=extra.pop("first_name", "Jane"),
        last_name=extra.pop("last_name", "Smith"),
        employment_type=EmploymentType.full_time,
        status=EmployeeStatus.active,
        **extra,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _user_with_full_name(db, company_id, full_name):
    """A login whose profile carries the person's complete name."""
    from api.v1.user_profiles.models import UserProfile
    from api.v1.users.models import User

    user = User(
        id=uuid.uuid4(),
        email=f"named_{uuid.uuid4().hex[:8]}@test.com",
        company_id=company_id,
        active=True,
        email_verified=True,
    )
    db.add(user)
    db.flush()
    db.add(
        UserProfile(
            id=uuid.uuid4(), user_id=user.id, company_id=company_id, full_name=full_name
        )
    )
    db.commit()
    db.refresh(user)
    return user


class TestCvReportPrintsTheEmployeeRecordName:
    """The CV print path — the one this keeps getting reported against."""

    def test_cv_header_uses_first_and_last_name(
        self, client, db, hr_admin_headers, seeded_company, monkeypatch
    ):
        """Even when the linked profile carries more, and the employee has a
        preferred_name, the employee record's first/last name wins.

        Not an oversight: printing "Jane Smith" for a profile that reads "Jane
        Smith, PhD" (and a preferred_name of "Janey") is the intended output.
        Change this only with HR's say-so.
        """
        user = _user_with_full_name(db, seeded_company.id, "Jane Smith, PhD")
        emp = _employee(
            db,
            seeded_company.id,
            first_name="Jane",
            last_name="Smith",
            preferred_name="Janey",
            user_id=user.id,
        )

        captured: dict = {}
        real_render_pdf = reports.render_pdf

        def spy(template_name, context):
            captured["template_name"] = template_name
            captured["context"] = context
            return real_render_pdf(template_name, context)

        monkeypatch.setattr(reports, "render_pdf", spy)

        resp = client.get(f"/hr/employees/{emp.id}/cv/report", headers=hr_admin_headers)
        assert resp.status_code == 200, resp.text
        assert resp.content[:4] == b"%PDF"
        assert captured, "the CV report should render through the report engine"
        assert captured["template_name"] == "hr/cv.html"
        assert captured["context"]["report"]["title"] == "Jane Smith"
