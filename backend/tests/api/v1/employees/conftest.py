import uuid

import pytest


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


@pytest.fixture
def seeded_department(db, seeded_company):
    from api.v1.hr.models import Department

    existing = (
        db.query(Department)
        .filter(
            Department.company_id == seeded_company.id,
            Department.name == "Engineering",
        )
        .first()
    )
    if existing:
        return existing

    dept = Department(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name="Engineering",
    )
    db.add(dept)
    db.commit()
    db.refresh(dept)
    return dept


@pytest.fixture
def seeded_job_position(db, seeded_company, seeded_department):
    from api.v1.hr.models import JobPosition

    existing = (
        db.query(JobPosition)
        .filter(
            JobPosition.company_id == seeded_company.id,
            JobPosition.name == "Software Engineer",
        )
        .first()
    )
    if existing:
        return existing

    pos = JobPosition(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name="Software Engineer",
        department_id=seeded_department.id,
    )
    db.add(pos)
    db.commit()
    db.refresh(pos)
    return pos
