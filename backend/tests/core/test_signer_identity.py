import uuid

import pytest

from core.security import generate_otp
from core.signer_identity import resolve_signer_identity


@pytest.fixture
def seeded_company(db):
    from api.v1.company.models import Company

    existing = db.query(Company).first()
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Kamilora Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _register_verified_user(client, db, seeded_company):
    from api.v1.users.models import User

    email = f"signer_{uuid.uuid4().hex[:8]}@test.com"
    client.post("/auth/register", json={"email": email, "password": "TestPassword123!"})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = seeded_company.id
    db.commit()
    db.refresh(user)
    return user


class TestResolveSignerIdentity:
    def test_falls_back_to_email_when_no_linked_employee(
        self, client, db, seeded_company
    ):
        user = _register_verified_user(client, db, seeded_company)
        name, title = resolve_signer_identity(
            db, user_id=user.id, company_id=seeded_company.id
        )
        assert name == user.email
        assert title is None

    def test_uses_linked_employee_name_and_job_title(self, client, db, seeded_company):
        from api.v1.hr.models import Employee, EmploymentType

        user = _register_verified_user(client, db, seeded_company)
        employee = Employee(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            user_id=user.id,
            first_name="Alfred",
            last_name="Botchway",
            employment_type=EmploymentType.full_time,
            job_title="President & CEO",
        )
        db.add(employee)
        db.commit()

        name, title = resolve_signer_identity(
            db, user_id=user.id, company_id=seeded_company.id
        )
        assert name == "Alfred Botchway"
        assert title == "President & CEO"

    def test_prefers_preferred_name_when_set(self, client, db, seeded_company):
        from api.v1.hr.models import Employee, EmploymentType

        user = _register_verified_user(client, db, seeded_company)
        employee = Employee(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            user_id=user.id,
            first_name="Alfred",
            last_name="Botchway",
            preferred_name="Alfred Botchway, PhD., DSP",
            employment_type=EmploymentType.full_time,
            job_title="President & CEO",
        )
        db.add(employee)
        db.commit()

        name, _ = resolve_signer_identity(
            db, user_id=user.id, company_id=seeded_company.id
        )
        assert name == "Alfred Botchway, PhD., DSP"

    def test_does_not_leak_employee_from_another_tenant(
        self, client, db, seeded_company
    ):
        from api.v1.company.models import Company
        from api.v1.hr.models import Employee, EmploymentType

        other_company = Company(id=uuid.uuid4(), company_name="Other Tenant")
        db.add(other_company)
        db.commit()

        user = _register_verified_user(client, db, seeded_company)
        # Employee row for this user exists, but under a DIFFERENT company —
        # must not be picked up when resolving identity for seeded_company.
        foreign_employee = Employee(
            id=uuid.uuid4(),
            company_id=other_company.id,
            user_id=user.id,
            first_name="Foreign",
            last_name="Record",
            employment_type=EmploymentType.full_time,
            job_title="Should Not Appear",
        )
        db.add(foreign_employee)
        db.commit()

        name, title = resolve_signer_identity(
            db, user_id=user.id, company_id=seeded_company.id
        )
        assert name == user.email
        assert title is None
