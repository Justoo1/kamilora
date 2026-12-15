"""Helpers every exams service uses: who the caller is and what they may
touch, the roster of a class and of a subject for a term, the class's
grading scale, the publish lock, seeding a new school's defaults, and the
roundings every result goes through."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.v1.hr.models import Employee
from api.v1.school.models import (
    EnrollmentStatus,
    SchAcademicYear,
    SchClass,
    SchClassSubject,
    SchEnrollment,
    SchStudent,
    SchStudentSubject,
    SchTeacher,
    SchTerm,
)
from api.v1.school.services.common import get_or_404, post_note  # noqa: F401
from api.v1.users.models import User
from core.validators import company_today

from ..models import (
    CommentKind,
    Component,
    ExmAssessmentType,
    ExmCommentTemplate,
    ExmGradeBand,
    ExmGradingScale,
    ExmReportSet,
    ExmScaleGradeLevel,
    ExmSettings,
    ReportStatus,
)
from ..permissions import EXAMS_VERBS
from ..schemas import Ref

APP = "exams"

ONE_DP = Decimal("0.1")
TWO_DP = Decimal("0.01")


def q1(value: Decimal) -> Decimal:
    return value.quantize(ONE_DP, rounding=ROUND_HALF_UP)


def q2(value: Decimal) -> Decimal:
    return value.quantize(TWO_DP, rounding=ROUND_HALF_UP)


def q0(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def as_float(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def fmt_mark(value: Decimal | float | None) -> str:
    """12, 12.5, 12.25: a mark as messages print it (no padded zeros)."""
    if value is None:
        return "—"
    d = Decimal(str(value)).quantize(TWO_DP, rounding=ROUND_HALF_UP)
    text = format(d.normalize(), "f")
    return text


def fmt_day(value: date | None) -> str:
    return f"{value.day} {value:%b %Y}" if value else "—"


def today(db: Session, company_id: UUID) -> date:
    return company_today(db, company_id)


def ref(obj, name: str | None = None) -> Ref | None:
    if obj is None:
        return None
    return Ref(id=obj.id, name=name if name is not None else obj.name)


def user_name(user: User | None) -> str | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    if profile is not None and profile.full_name:
        return profile.full_name
    return user.email


def user_ref(user: User | None) -> Ref | None:
    name = user_name(user)
    return Ref(id=user.id, name=name) if user is not None and name else None


def forbidden(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=message)


def conflict(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


# ── The caller ────────────────────────────────────────────────────────────────

ONLY_OWN_SUBJECTS = "You can only work on the subjects you teach."
ONLY_OWN_CLASS = "You can only write reports for the classes you are class teacher of."


@dataclass
class Caller:
    """What the signed-in user may do in Exams, and the teacher records that
    are theirs (an HR employee linked to their sign-in)."""

    user_id: UUID | None
    verbs: set[str] = field(default_factory=set)
    teacher_ids: set[UUID] = field(default_factory=set)

    def has(self, verb: str) -> bool:
        return verb in self.verbs

    @property
    def any_class(self) -> bool:
        return "any_class" in self.verbs

    def can_score(self, class_subject: SchClassSubject) -> bool:
        """Set assessments and enter scores for this class subject: the
        ``create``/``update`` verbs, on any class subject with ``any_class``,
        otherwise only on one the caller teaches."""
        if not (self.has("create") or self.has("update")):
            return False
        return self.any_class or (
            class_subject.teacher_id is not None
            and class_subject.teacher_id in self.teacher_ids
        )

    def can_write_reports(self, cls: SchClass) -> bool:
        """Conduct, attitude, interest and the class teacher's comment."""
        if not self.has("update"):
            return False
        return self.any_class or (
            cls.class_teacher_id is not None
            and cls.class_teacher_id in self.teacher_ids
        )


def caller_for(db: Session, company_id: UUID, user_id: UUID | None) -> Caller:
    user = db.get(User, user_id) if user_id else None
    if user is None:
        return Caller(user_id=user_id)
    if user.is_admin:
        verbs = set(EXAMS_VERBS)
    else:
        verbs = set()
        for group in user.groups:
            if group.app_name == APP:
                verbs |= {p for p in (group.permissions or "").split(",") if p}
    teacher_ids = {
        tid
        for (tid,) in db.query(SchTeacher.id)
        .join(Employee, Employee.id == SchTeacher.employee_id)
        .filter(SchTeacher.company_id == company_id, Employee.user_id == user.id)
        .all()
    }
    return Caller(user_id=user.id, verbs=verbs, teacher_ids=teacher_ids)


def require_score(caller: Caller, class_subject: SchClassSubject) -> None:
    if not caller.can_score(class_subject):
        raise forbidden(ONLY_OWN_SUBJECTS)


# ── Rosters ───────────────────────────────────────────────────────────────────

_FINISHED = (
    EnrollmentStatus.promoted,
    EnrollmentStatus.repeated,
    EnrollmentStatus.completed,
)


def in_class_for_term(term: SchTerm):
    """The roster rule: in the class on the term's last day (or still in it),
    or finished the year with it (promoted, repeated, completed) during or
    after the term. A student who moved class or left before the term ended
    has no report here."""
    return and_(
        SchEnrollment.enrolled_on <= term.end_date,
        or_(
            SchEnrollment.ended_on.is_(None),
            SchEnrollment.ended_on >= term.end_date,
            and_(
                SchEnrollment.status.in_(_FINISHED),
                SchEnrollment.ended_on >= term.start_date,
            ),
        ),
    )


def student_order():
    return (
        func.lower(SchStudent.last_name),
        func.lower(SchStudent.first_name),
        SchStudent.student_number,
    )


def class_roster(db: Session, class_id: UUID, term: SchTerm) -> list[SchStudent]:
    """The students of the class for the term, by surname."""
    return (
        db.query(SchStudent)
        .join(SchEnrollment, SchEnrollment.student_id == SchStudent.id)
        .filter(SchEnrollment.class_id == class_id, in_class_for_term(term))
        .order_by(*student_order())
        .all()
    )


def is_elective(class_subject: SchClassSubject) -> bool:
    return not class_subject.subject.is_core


def elective_takers(
    db: Session, class_subject_ids: list[UUID]
) -> dict[UUID, set[UUID]]:
    """Elective class subject → the students linked to it."""
    out: dict[UUID, set[UUID]] = {cid: set() for cid in class_subject_ids}
    if not class_subject_ids:
        return out
    for cs_id, student_id in db.query(
        SchStudentSubject.class_subject_id, SchStudentSubject.student_id
    ).filter(SchStudentSubject.class_subject_id.in_(class_subject_ids)):
        out[cs_id].add(student_id)
    return out


def subject_roster_ids(
    class_subject: SchClassSubject,
    roster: list[SchStudent],
    takers: dict[UUID, set[UUID]],
) -> list[UUID]:
    """The roster students who take the subject (everyone for a core
    subject), in roster order."""
    if not is_elective(class_subject):
        return [s.id for s in roster]
    chosen = takers.get(class_subject.id, set())
    return [s.id for s in roster if s.id in chosen]


def subject_roster(
    db: Session, class_subject: SchClassSubject, term: SchTerm
) -> list[SchStudent]:
    roster = class_roster(db, class_subject.class_id, term)
    if not is_elective(class_subject):
        return roster
    takers = elective_takers(db, [class_subject.id])
    keep = set(subject_roster_ids(class_subject, roster, takers))
    return [s for s in roster if s.id in keep]


# ── Terms ─────────────────────────────────────────────────────────────────────


def current_term(db: Session, company_id: UUID) -> SchTerm | None:
    """The term flagged current, else the term of the current year holding
    today, else the current year's latest term that has started."""
    term = (
        db.query(SchTerm)
        .filter(SchTerm.company_id == company_id, SchTerm.is_current.is_(True))
        .first()
    )
    if term is not None:
        return term
    year = (
        db.query(SchAcademicYear)
        .filter(
            SchAcademicYear.company_id == company_id,
            SchAcademicYear.is_current.is_(True),
        )
        .first()
    )
    if year is None:
        return None
    day = today(db, company_id)
    terms = sorted(year.terms, key=lambda t: t.sequence)
    for t in terms:
        if t.start_date <= day <= t.end_date:
            return t
    started = [t for t in terms if t.start_date <= day]
    return started[-1] if started else (terms[0] if terms else None)


def term_label(term: SchTerm) -> str:
    """ "Term 1 2025/26"."""
    return f"{term.name} {term.academic_year.name}"


def check_term_of_class(term: SchTerm, cls: SchClass, field_name: str = "term_id"):
    from core.validators import field_error

    if term.academic_year_id != cls.academic_year_id:
        raise field_error(
            field_name,
            f"{term.name} is not a term of {cls.academic_year.name}, "
            f"the year of {cls.name}.",
        )


# ── The publish lock ──────────────────────────────────────────────────────────


def published_set(db: Session, class_id: UUID, term_id: UUID) -> ExmReportSet | None:
    return (
        db.query(ExmReportSet)
        .filter(
            ExmReportSet.class_id == class_id,
            ExmReportSet.term_id == term_id,
            ExmReportSet.status == ReportStatus.published,
        )
        .first()
    )


def lock_message(cls: SchClass) -> str:
    return f"Term reports for {cls.name} are published. Reopen them to change scores."


def ensure_unlocked(db: Session, cls: SchClass, term_id: UUID) -> None:
    if published_set(db, cls.id, term_id) is not None:
        # The code lets a device holding unsent scores tell "locked" from a
        # clash it could retry.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": lock_message(cls), "code": "scores_locked"},
        )


def locked_pairs(db: Session, company_id: UUID) -> set[tuple[UUID, UUID]]:
    """Every (class, term) whose reports are published."""
    return {
        (c, t)
        for c, t in db.query(ExmReportSet.class_id, ExmReportSet.term_id).filter(
            ExmReportSet.company_id == company_id,
            ExmReportSet.status == ReportStatus.published,
        )
    }


# ── Grading ───────────────────────────────────────────────────────────────────


def scale_for_class(
    db: Session, company_id: UUID, cls: SchClass
) -> ExmGradingScale | None:
    link = (
        db.query(ExmScaleGradeLevel)
        .filter(
            ExmScaleGradeLevel.company_id == company_id,
            ExmScaleGradeLevel.grade_level_id == cls.grade_level_id,
        )
        .first()
    )
    if link is not None:
        return link.scale
    return get_settings_row(db, company_id).default_scale


def band_for(bands: list[ExmGradeBand], total: Decimal | None) -> ExmGradeBand | None:
    """The highest band whose minimum is at or below ``total``."""
    if total is None:
        return None
    for band in sorted(bands, key=lambda b: b.min_score, reverse=True):
        if Decimal(band.min_score) <= total:
            return band
    return None


def band_max(bands: list[ExmGradeBand]) -> dict[UUID, Decimal]:
    """Each band's top as printed: the next band's minimum less 0.01, or 100."""
    ordered = sorted(bands, key=lambda b: b.min_score, reverse=True)
    out: dict[UUID, Decimal] = {}
    above: Decimal | None = None
    for band in ordered:
        out[band.id] = Decimal("100") if above is None else above - TWO_DP
        above = Decimal(band.min_score)
    return out


# ── Seeding ───────────────────────────────────────────────────────────────────

DEFAULT_TYPES = (
    ("Class test", Component.class_score, 10),
    ("Homework", Component.class_score, 20),
    ("Project", Component.class_score, 30),
    ("Mid-term test", Component.class_score, 40),
    ("End of term exam", Component.exam, 50),
)

DEFAULT_BANDS = (
    ("A1", "75", "Excellent", "1"),
    ("B2", "70", "Very good", "2"),
    ("B3", "65", "Good", "3"),
    ("C4", "60", "Credit", "4"),
    ("C5", "55", "Credit", "5"),
    ("C6", "50", "Credit", "6"),
    ("D7", "45", "Pass", "7"),
    ("E8", "40", "Pass", "8"),
    ("F9", "0", "Fail", "9"),
)

DEFAULT_COMMENTS = {
    CommentKind.class_teacher: (
        ("80", "100", "An outstanding term. Keep up the excellent work."),
        ("70", "79.99", "A very good term's work. Well done."),
        ("60", "69.99", "Good progress this term. Aim higher next term."),
        ("50", "59.99", "A fair term. More effort will bring better results."),
        ("0", "49.99", "Needs to work much harder and ask for help when stuck."),
    ),
    CommentKind.head: (
        ("80", "100", "Excellent results. Keep it up."),
        ("70", "79.99", "Very good. Keep working hard."),
        ("60", "69.99", "Good. There is room to do even better."),
        ("50", "59.99", "Satisfactory. More effort is needed."),
        ("0", "49.99", "Must work harder next term."),
    ),
}


def _seed(db: Session, company_id: UUID) -> ExmSettings:
    scale = ExmGradingScale(
        company_id=company_id,
        name="Standard",
        description="A1 to F9, as on WAEC results.",
    )
    for grade, min_score, meaning, points in DEFAULT_BANDS:
        scale.bands.append(
            ExmGradeBand(
                company_id=company_id,
                grade=grade,
                min_score=Decimal(min_score),
                interpretation=meaning,
                points=Decimal(points),
            )
        )
    db.add(scale)
    for name, component, sequence in DEFAULT_TYPES:
        db.add(
            ExmAssessmentType(
                company_id=company_id,
                name=name,
                component=component,
                sequence=sequence,
            )
        )
    for kind, rows in DEFAULT_COMMENTS.items():
        for low, high, body in rows:
            db.add(
                ExmCommentTemplate(
                    company_id=company_id,
                    kind=kind,
                    min_average=Decimal(low),
                    max_average=Decimal(high),
                    body=body,
                )
            )
    db.flush()
    settings = ExmSettings(
        company_id=company_id,
        class_score_weight=30,
        exam_weight=70,
        pass_mark=Decimal("50"),
        default_scale_id=scale.id,
    )
    db.add(settings)
    db.flush()
    return settings


def get_settings_row(db: Session, company_id: UUID) -> ExmSettings:
    """The school's exams settings, made (with the default assessment types,
    grading scale and comment bank) the first time anything asks."""
    row = db.query(ExmSettings).filter(ExmSettings.company_id == company_id).first()
    if row is not None:
        return row
    try:
        with db.begin_nested():
            row = _seed(db, company_id)
        db.commit()
    except IntegrityError:
        # Another request seeded first.
        db.rollback()
        row = db.query(ExmSettings).filter(ExmSettings.company_id == company_id).first()
    return row
