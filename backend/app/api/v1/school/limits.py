"""School's part of the plan limits (Phase 15, ``tenants/limits.py``): how
many active students a school has. Registered on import; School calls
``check_students`` itself before adding or bringing back a student."""

from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.tenants.limits import check_students, register_counter

from .models import SchStudent, StudentStatus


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


register_counter("students", count_active_students)

__all__ = ["check_students", "count_active_students"]
