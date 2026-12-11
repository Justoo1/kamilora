"""DB-level invariants for ERP-201 schema.

These tests bypass the HTTP layer and assert that the constraints declared in
models.py + the migration actually hold at the Postgres level.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError


def _new_employee(db, company_id, **overrides):
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    defaults = {
        "id": uuid.uuid4(),
        "company_id": company_id,
        "first_name": "Jane",
        "last_name": "Doe",
        "employment_type": EmploymentType.full_time,
        "status": EmployeeStatus.active,
    }
    defaults.update(overrides)
    return Employee(**defaults)


class TestSchemaConstraints:
    def test_first_name_not_null(self, db, seeded_company):
        from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

        emp = Employee(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            last_name="Doe",
            employment_type=EmploymentType.full_time,
            status=EmployeeStatus.active,
        )
        db.add(emp)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_last_name_not_null(self, db, seeded_company):
        from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

        emp = Employee(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            first_name="Jane",
            employment_type=EmploymentType.full_time,
            status=EmployeeStatus.active,
        )
        db.add(emp)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_unique_employee_number_per_company(self, db, seeded_company):
        a = _new_employee(db, seeded_company.id, employee_number="EMP-001")
        b = _new_employee(db, seeded_company.id, employee_number="EMP-001")
        db.add_all([a, b])
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_same_employee_number_allowed_across_companies(self, db, seeded_company):
        from api.v1.company.models import Company

        other = Company(id=uuid.uuid4(), company_name="Other Tenant")
        db.add(other)
        db.flush()

        a = _new_employee(db, seeded_company.id, employee_number="EMP-SHARED")
        b = _new_employee(db, other.id, employee_number="EMP-SHARED")
        db.add_all([a, b])
        db.commit()

        db.delete(a)
        db.delete(b)
        db.delete(other)
        db.commit()

    def test_null_employee_numbers_do_not_conflict(self, db, seeded_company):
        a = _new_employee(db, seeded_company.id, employee_number=None)
        b = _new_employee(db, seeded_company.id, employee_number=None)
        db.add_all([a, b])
        db.commit()

        db.delete(a)
        db.delete(b)
        db.commit()

    def test_user_id_globally_unique(
        self, db, seeded_company, unique_email, user_password, client
    ):
        from api.v1.users.models import User
        from core.security import generate_otp

        client.post(
            "/auth/register", json={"email": unique_email, "password": user_password}
        )
        user = db.query(User).filter(User.email == unique_email).first()
        otp = generate_otp(user.secret)
        client.post("/auth/verify-email", json={"email": unique_email, "otp": otp})
        db.refresh(user)
        user.company_id = seeded_company.id
        db.commit()

        a = _new_employee(db, seeded_company.id, user_id=user.id)
        db.add(a)
        db.flush()
        b = _new_employee(db, seeded_company.id, user_id=user.id)
        db.add(b)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_department_name_not_null(self, db, seeded_company):
        from api.v1.hr.models import Department

        dept = Department(id=uuid.uuid4(), company_id=seeded_company.id)
        db.add(dept)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_job_position_name_not_null(self, db, seeded_company):
        from api.v1.hr.models import JobPosition

        pos = JobPosition(id=uuid.uuid4(), company_id=seeded_company.id)
        db.add(pos)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


class TestForeignKeyBehaviour:
    def test_delete_department_sets_employee_department_id_null(
        self, db, seeded_company, seeded_department
    ):
        emp = _new_employee(db, seeded_company.id, department_id=seeded_department.id)
        db.add(emp)
        db.commit()

        db.delete(seeded_department)
        db.commit()
        db.refresh(emp)
        assert emp.department_id is None

        db.delete(emp)
        db.commit()

    def test_delete_job_position_sets_employee_job_position_id_null(
        self, db, seeded_company, seeded_job_position
    ):
        emp = _new_employee(
            db, seeded_company.id, job_position_id=seeded_job_position.id
        )
        db.add(emp)
        db.commit()

        db.delete(seeded_job_position)
        db.commit()
        db.refresh(emp)
        assert emp.job_position_id is None

        db.delete(emp)
        db.commit()

    def test_delete_manager_sets_report_manager_id_null(self, db, seeded_company):
        manager = _new_employee(db, seeded_company.id, first_name="Manager")
        db.add(manager)
        db.flush()

        report = _new_employee(
            db, seeded_company.id, first_name="Report", manager_id=manager.id
        )
        db.add(report)
        db.commit()

        db.delete(manager)
        db.commit()
        db.refresh(report)
        assert report.manager_id is None

        db.delete(report)
        db.commit()

    def test_delete_employee_sets_department_manager_id_null(self, db, seeded_company):
        from api.v1.hr.models import Department

        manager = _new_employee(db, seeded_company.id, first_name="Mgr")
        db.add(manager)
        db.flush()

        dept = Department(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            name="Temp Dept",
            manager_id=manager.id,
        )
        db.add(dept)
        db.commit()

        db.delete(manager)
        db.commit()
        db.refresh(dept)
        assert dept.manager_id is None

        db.delete(dept)
        db.commit()

    def test_delete_department_sets_job_position_department_id_null(
        self, db, seeded_company
    ):
        from api.v1.hr.models import Department, JobPosition

        dept = Department(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            name="Temp Dept",
        )
        db.add(dept)
        db.flush()

        pos = JobPosition(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            name="Role",
            department_id=dept.id,
        )
        db.add(pos)
        db.commit()

        db.delete(dept)
        db.commit()
        db.refresh(pos)
        assert pos.department_id is None

        db.delete(pos)
        db.commit()


class TestRelationships:
    def test_department_employees_relationship(
        self, db, seeded_company, seeded_department
    ):
        emp = _new_employee(db, seeded_company.id, department_id=seeded_department.id)
        db.add(emp)
        db.commit()
        db.refresh(seeded_department)

        assert any(e.id == emp.id for e in seeded_department.employees)

        db.delete(emp)
        db.commit()

    def test_job_position_employees_relationship(
        self, db, seeded_company, seeded_job_position
    ):
        emp = _new_employee(
            db, seeded_company.id, job_position_id=seeded_job_position.id
        )
        db.add(emp)
        db.commit()
        db.refresh(seeded_job_position)

        assert any(e.id == emp.id for e in seeded_job_position.employees)

        db.delete(emp)
        db.commit()

    def test_department_job_positions_relationship(
        self, db, seeded_company, seeded_department, seeded_job_position
    ):
        db.refresh(seeded_department)
        assert any(
            p.id == seeded_job_position.id for p in seeded_department.job_positions
        )

    def test_manager_direct_reports_relationship(self, db, seeded_company):
        manager = _new_employee(db, seeded_company.id, first_name="Boss")
        db.add(manager)
        db.flush()

        report = _new_employee(
            db, seeded_company.id, first_name="Worker", manager_id=manager.id
        )
        db.add(report)
        db.commit()
        db.refresh(manager)

        assert any(r.id == report.id for r in manager.direct_reports)
        assert report.manager.id == manager.id

        db.delete(report)
        db.delete(manager)
        db.commit()

    def test_department_manager_relationship(self, db, seeded_company):
        from api.v1.hr.models import Department

        emp = _new_employee(db, seeded_company.id, first_name="Lead")
        db.add(emp)
        db.flush()

        dept = Department(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            name="Led Dept",
            manager_id=emp.id,
        )
        db.add(dept)
        db.commit()
        db.refresh(dept)
        db.refresh(emp)

        assert dept.manager.id == emp.id
        assert any(d.id == dept.id for d in emp.managed_department)

        db.delete(dept)
        db.delete(emp)
        db.commit()

    def test_user_employee_backref(
        self, db, seeded_company, unique_email, user_password, client
    ):
        from api.v1.users.models import User
        from core.security import generate_otp

        client.post(
            "/auth/register", json={"email": unique_email, "password": user_password}
        )
        user = db.query(User).filter(User.email == unique_email).first()
        otp = generate_otp(user.secret)
        client.post("/auth/verify-email", json={"email": unique_email, "otp": otp})
        db.refresh(user)
        user.company_id = seeded_company.id
        db.commit()

        emp = _new_employee(db, seeded_company.id, user_id=user.id)
        db.add(emp)
        db.commit()
        db.refresh(user)

        assert user.employee is not None
        assert user.employee.id == emp.id

        db.delete(emp)
        db.commit()
