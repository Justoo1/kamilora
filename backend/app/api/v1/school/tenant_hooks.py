"""School's hooks into many schools on one server (Phase 15, ``api/v1/tenants``).

- The plan's student limit: how many active students a school has
  (``tenants/limits.py``). School calls ``check_students`` itself before adding
  or bringing back a student.
- Opening a school (``tenants/opening.py``): the level a new school gave at
  sign-up becomes its school type, which the "Fill in for me" lists read.

Registered on import (``tenants/limits.load_hooks``).
"""

from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.tenants.limits import check_students, register_counter
from api.v1.tenants.opening import register_opening_step

from .models import SchSettings, SchStudent, StudentStatus


def count_active_students(db: Session, school_id: UUID) -> int:
    return (
        db.query(func.count(SchStudent.id))
        .filter(
            SchStudent.company_id == school_id,
            SchStudent.status == StudentStatus.active,
        )
        .scalar()
        or 0
    )


def set_school_type(db: Session, school_id: UUID, facts: dict) -> None:
    school_type = facts.get("school_type")
    if not school_type:
        return
    row = db.query(SchSettings).filter(SchSettings.company_id == school_id).first()
    if row is None:
        row = SchSettings(company_id=school_id)
        db.add(row)
    row.school_type = school_type
    db.flush()


register_counter("students", count_active_students)
register_opening_step(set_school_type)

__all__ = ["check_students", "count_active_students", "set_school_type"]
