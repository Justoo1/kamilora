"""The school profile (``SchSettings``) and the dashboard figures."""

from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import (
    EnrollmentStatus,
    SchClass,
    SchEnrollment,
    SchGradeLevel,
    SchSettings,
    SchStudent,
    SchTeacher,
    SchTerm,
    StudentStatus,
)
from ..schemas import Ref, SchoolDashboard, SchoolProfile
from .common import current_year


def get_profile(db: Session, *, company_id: UUID) -> SchoolProfile:
    row = db.query(SchSettings).filter(SchSettings.company_id == company_id).first()
    if row is None:
        return SchoolProfile()
    return SchoolProfile(
        school_type=row.school_type,
        school_code=row.school_code,
        motto=row.motto,
        region=row.region,
        district=row.district,
        established_year=row.established_year,
    )


def save_profile(
    db: Session, data: SchoolProfile, *, company_id: UUID
) -> SchoolProfile:
    """A full replace: what the form sends is the profile."""
    row = db.query(SchSettings).filter(SchSettings.company_id == company_id).first()
    if row is None:
        row = SchSettings(company_id=company_id)
        db.add(row)
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    safe_commit(db)
    return get_profile(db, company_id=company_id)


def dashboard(db: Session, *, company_id: UUID) -> SchoolDashboard:
    year = current_year(db, company_id)
    term = (
        db.query(SchTerm)
        .filter(SchTerm.company_id == company_id, SchTerm.is_current.is_(True))
        .first()
    )
    active_students = (
        db.query(func.count(SchStudent.id))
        .filter(
            SchStudent.company_id == company_id,
            SchStudent.status == StudentStatus.active,
        )
        .scalar()
    )
    by_gender_rows = (
        db.query(SchStudent.gender, func.count(SchStudent.id))
        .filter(
            SchStudent.company_id == company_id,
            SchStudent.status == StudentStatus.active,
        )
        .group_by(SchStudent.gender)
        .all()
    )
    by_gender = {"male": 0, "female": 0, "unspecified": 0}
    for gender, n in by_gender_rows:
        by_gender[gender.value if gender else "unspecified"] += n

    in_classes = 0
    class_count = 0
    by_grade: list[dict] = []
    if year is not None:
        in_classes = (
            db.query(func.count(func.distinct(SchEnrollment.student_id)))
            .join(SchStudent, SchStudent.id == SchEnrollment.student_id)
            .filter(
                SchEnrollment.academic_year_id == year.id,
                SchEnrollment.status == EnrollmentStatus.active,
                SchStudent.status == StudentStatus.active,
            )
            .scalar()
        )
        class_count = (
            db.query(func.count(SchClass.id))
            .filter(
                SchClass.company_id == company_id, SchClass.academic_year_id == year.id
            )
            .scalar()
        )
        rows = (
            db.query(
                SchGradeLevel.id,
                SchGradeLevel.name,
                func.count(func.distinct(SchClass.id)),
                func.count(SchEnrollment.id),
            )
            .join(SchClass, SchClass.grade_level_id == SchGradeLevel.id)
            .outerjoin(
                SchEnrollment,
                (SchEnrollment.class_id == SchClass.id)
                & (SchEnrollment.status == EnrollmentStatus.active),
            )
            .filter(SchClass.academic_year_id == year.id)
            .group_by(SchGradeLevel.id, SchGradeLevel.name, SchGradeLevel.sequence)
            .order_by(SchGradeLevel.sequence)
            .all()
        )
        by_grade = [
            {"id": str(gid), "name": name, "classes": classes, "students": students}
            for gid, name, classes, students in rows
        ]

    teacher_count = (
        db.query(func.count(SchTeacher.id))
        .filter(SchTeacher.company_id == company_id, SchTeacher.is_active.is_(True))
        .scalar()
    )
    return SchoolDashboard(
        current_year=Ref(id=year.id, name=year.name) if year else None,
        current_term=Ref(id=term.id, name=term.name) if term else None,
        active_students=active_students,
        students_in_classes=in_classes,
        students_without_class=max(active_students - in_classes, 0),
        class_count=class_count,
        teacher_count=teacher_count,
        by_gender=by_gender,
        by_grade_level=by_grade,
    )
