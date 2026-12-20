"""School — request and response schemas.

Text is trimmed and a whitespace-only value is treated as empty (so
"required" catches it); codes are upper-cased letters, digits, ``_`` and
``-``; every length matches its column (CB-10/12). Date pairs are checked
here when both arrive together, and again in the services against the
stored row on a PATCH (CB-01).
"""

from datetime import date, datetime, time
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from core.validators import (
    FieldValueError,
    check_date_order,
    clean_code,
    clean_text,
    normalize_name,
)

from .models import (
    DEFAULT_SCHOOL_DAYS,
    EnrollmentStatus,
    Gender,
    GuardianRelationship,
    StudentStatus,
)

AcademicYearState = Literal["upcoming", "active", "completed"]


def _required_name(value: str | None, label: str) -> str:
    cleaned = normalize_name(value)
    if not cleaned:
        raise ValueError(f"{label} is required.")
    return cleaned


def _optional_text(value: str | None) -> str | None:
    return clean_text(value)


# ── Shared ────────────────────────────────────────────────────────────────────


class BulkIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class BulkDeleteFailure(BaseModel):
    id: UUID
    label: str
    reason: str


class BulkDeleteResult(BaseModel):
    deleted: int
    failed: list[BulkDeleteFailure] = []


class Ref(BaseModel):
    """A linked record as a list or form shows it: id and name."""

    id: UUID
    name: str


# ── Academic years and terms ──────────────────────────────────────────────────


class TermIn(BaseModel):
    #: Present when editing an existing term inside the year form.
    id: UUID | None = None
    name: str = Field(max_length=64)
    sequence: int = Field(ge=1, le=12)
    start_date: date
    end_date: date

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _required_name(v, "Term name")

    @model_validator(mode="after")
    def _dates(self):
        check_date_order(
            self.start_date,
            self.end_date,
            start_label="Start date",
            end_label="End date",
            end_field="end_date",
            strict=True,
        )
        return self


class AcademicYearCreate(BaseModel):
    name: str = Field(max_length=64)
    start_date: date
    end_date: date
    is_current: bool = False
    terms: list[TermIn] = Field(default=[], max_length=12)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _required_name(v, "Name")

    @model_validator(mode="after")
    def _dates(self):
        check_date_order(
            self.start_date,
            self.end_date,
            start_label="Start date",
            end_label="End date",
            end_field="end_date",
            strict=True,
        )
        return self


class AcademicYearUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=64)
    start_date: date | None = None
    end_date: date | None = None
    is_current: bool | None = None
    #: Sent, the year's terms become exactly this list: rows with an id are
    #: updated, rows without one are added, and terms left out are removed.
    terms: list[TermIn] | None = Field(default=None, max_length=12)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return None if v is None else _required_name(v, "Name")


class TermResponse(BaseModel):
    id: UUID
    name: str
    sequence: int
    start_date: date
    end_date: date
    is_current: bool
    state: AcademicYearState


class AcademicYearResponse(BaseModel):
    id: UUID
    name: str
    start_date: date
    end_date: date
    is_current: bool
    state: AcademicYearState
    terms: list[TermResponse]
    class_count: int = 0
    student_count: int = 0


class SetCurrentTerm(BaseModel):
    term_id: UUID


# ── Grade levels ──────────────────────────────────────────────────────────────


class GradeLevelCreate(BaseModel):
    name: str = Field(max_length=64)
    sequence: int = Field(default=10, ge=0, le=9999)
    is_active: bool = True

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _required_name(v, "Name")


class GradeLevelUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=64)
    sequence: int | None = Field(default=None, ge=0, le=9999)
    is_active: bool | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return None if v is None else _required_name(v, "Name")


class GradeLevelResponse(BaseModel):
    id: UUID
    name: str
    sequence: int
    is_active: bool
    class_count: int = 0


# ── Subjects and programmes ───────────────────────────────────────────────────


class SubjectCreate(BaseModel):
    name: str = Field(max_length=128)
    code: str = Field(max_length=20)
    description: str | None = Field(default=None, max_length=5000)
    is_core: bool = True
    is_active: bool = True

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _required_name(v, "Name")

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, v):
        code = clean_code(v)
        if not code:
            raise ValueError("Code is required.")
        return code

    @field_validator("description", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)


class SubjectUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    code: str | None = Field(default=None, max_length=20)
    description: str | None = Field(default=None, max_length=5000)
    is_core: bool | None = None
    is_active: bool | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return None if v is None else _required_name(v, "Name")

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, v):
        if v is None:
            return None
        code = clean_code(v)
        if not code:
            raise ValueError("Code is required.")
        return code

    @field_validator("description", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)


class SubjectResponse(BaseModel):
    id: UUID
    name: str
    code: str
    description: str | None
    is_core: bool
    is_active: bool
    programmes: list[Ref] = []
    class_count: int = 0


class ProgrammeCreate(BaseModel):
    name: str = Field(max_length=128)
    code: str = Field(max_length=20)
    department: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=5000)
    is_active: bool = True
    subject_ids: list[UUID] = Field(default=[], max_length=200)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _required_name(v, "Name")

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, v):
        code = clean_code(v)
        if not code:
            raise ValueError("Code is required.")
        return code

    @field_validator("department", "description", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)


class ProgrammeUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    code: str | None = Field(default=None, max_length=20)
    department: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=5000)
    is_active: bool | None = None
    subject_ids: list[UUID] | None = Field(default=None, max_length=200)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return None if v is None else _required_name(v, "Name")

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, v):
        if v is None:
            return None
        code = clean_code(v)
        if not code:
            raise ValueError("Code is required.")
        return code

    @field_validator("department", "description", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)


class ProgrammeResponse(BaseModel):
    id: UUID
    name: str
    code: str
    department: str | None
    description: str | None
    is_active: bool
    subjects: list[Ref] = []
    class_count: int = 0


# ── Teachers ──────────────────────────────────────────────────────────────────


class TeacherCreate(BaseModel):
    employee_id: UUID
    notes: str | None = Field(default=None, max_length=5000)

    @field_validator("notes", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)


class TeacherUpdate(BaseModel):
    is_active: bool | None = None
    notes: str | None = Field(default=None, max_length=5000)

    @field_validator("notes", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)


class TeacherResponse(BaseModel):
    id: UUID
    employee_id: UUID
    name: str
    employee_number: str | None
    work_email: str | None
    department: str | None
    is_active: bool
    notes: str | None
    #: Classes this teacher is class teacher of, in the current year.
    class_teacher_of: list[Ref] = []
    #: "Mathematics — JHS 2A", in the current year.
    teaches: list[str] = []


class EmployeeOption(BaseModel):
    id: UUID
    name: str
    employee_number: str | None
    is_teacher: bool


class TeacherTime(BaseModel):
    """A time in the week: ``weekday`` (0 = Monday) in ``period_id``."""

    weekday: int = Field(ge=0, le=6)
    period_id: UUID


class TeacherTimesIn(BaseModel):
    #: The times the teacher can't teach; the whole list, replacing the last.
    unavailable: list[TeacherTime] = Field(default_factory=list, max_length=7 * 20)


class TeacherTimesResponse(BaseModel):
    teacher: Ref
    unavailable: list[TeacherTime]
    #: Their lessons this term already in those times (current term only).
    lessons_then: list[str] = []


# ── Students ──────────────────────────────────────────────────────────────────

_STUDENT_TEXT = ("middle_name", "email", "phone", "address", "city", "previous_school")


class StudentBase(BaseModel):
    student_number: str | None = Field(default=None, max_length=32)
    first_name: str = Field(max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    last_name: str = Field(max_length=100)
    gender: Gender | None = None
    date_of_birth: date | None = None
    admission_date: date | None = None
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    previous_school: str | None = Field(default=None, max_length=200)
    medical_notes: str | None = Field(default=None, max_length=5000)
    notes: str | None = Field(default=None, max_length=5000)

    @field_validator("first_name", mode="before")
    @classmethod
    def _first(cls, v):
        return _required_name(v, "First name")

    @field_validator("last_name", mode="before")
    @classmethod
    def _last(cls, v):
        return _required_name(v, "Last name")

    @field_validator("student_number", mode="before")
    @classmethod
    def _number(cls, v):
        return clean_code(v, label="Student number")

    @field_validator(*_STUDENT_TEXT, "medical_notes", "notes", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)

    @model_validator(mode="after")
    def _dates(self):
        check_date_order(
            self.date_of_birth,
            self.admission_date,
            start_label="Date of birth",
            end_label="Admission date",
            end_field="admission_date",
            strict=True,
        )
        return self


class StudentCreate(StudentBase):
    #: Enrol the new student straight into a class (optional).
    class_id: UUID | None = None


class StudentUpdate(BaseModel):
    student_number: str | None = Field(default=None, max_length=32)
    first_name: str | None = Field(default=None, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    gender: Gender | None = None
    date_of_birth: date | None = None
    admission_date: date | None = None
    status: StudentStatus | None = None
    left_on: date | None = None
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    previous_school: str | None = Field(default=None, max_length=200)
    medical_notes: str | None = Field(default=None, max_length=5000)
    notes: str | None = Field(default=None, max_length=5000)

    @field_validator("first_name", mode="before")
    @classmethod
    def _first(cls, v):
        return None if v is None else _required_name(v, "First name")

    @field_validator("last_name", mode="before")
    @classmethod
    def _last(cls, v):
        return None if v is None else _required_name(v, "Last name")

    @field_validator("student_number", mode="before")
    @classmethod
    def _number(cls, v):
        if v is None:
            return None
        number = clean_code(v, label="Student number")
        if not number:
            raise ValueError("Student number is required.")
        return number

    @field_validator(*_STUDENT_TEXT, "medical_notes", "notes", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)


class CurrentClass(BaseModel):
    enrollment_id: UUID
    class_id: UUID
    name: str
    academic_year: str


class GuardianSummary(BaseModel):
    """A guardian on a student's record."""

    link_id: UUID
    partner_id: UUID
    name: str
    relationship_type: GuardianRelationship
    is_primary: bool
    is_emergency_contact: bool
    phone: str | None
    mobile: str | None
    email: str | None


class StudentListItem(BaseModel):
    id: UUID
    student_number: str
    full_name: str
    first_name: str
    middle_name: str | None
    last_name: str
    gender: Gender | None
    date_of_birth: date | None
    admission_date: date | None
    status: StudentStatus
    current_class: CurrentClass | None = None
    primary_guardian: str | None = None
    #: Changes whenever the photo does (None: no photo), so the browser's
    #: cached copy is replaced (``services/photos.py::photo_version``).
    photo_version: str | None = None


class EnrollmentHistoryItem(BaseModel):
    id: UUID
    class_id: UUID
    class_name: str
    academic_year: str
    grade_level: str
    status: EnrollmentStatus
    enrolled_on: date
    ended_on: date | None
    notes: str | None


class StudentResponse(StudentListItem):
    left_on: date | None
    email: str | None
    phone: str | None
    address: str | None
    city: str | None
    previous_school: str | None
    medical_notes: str | None
    notes: str | None
    guardians: list[GuardianSummary] = []
    enrollments: list[EnrollmentHistoryItem] = []


class PhotoMatchRequest(BaseModel):
    """File names picked for a bulk photo upload."""

    names: list[Annotated[str, Field(max_length=255)]] = Field(max_length=2000)


class PhotoMatch(BaseModel):
    name: str
    student_id: UUID | None = None
    student_number: str | None = None
    full_name: str | None = None
    status: StudentStatus | None = None
    has_photo: bool = False
    photo_version: str | None = None


class StudentOption(BaseModel):
    id: UUID
    student_number: str
    full_name: str
    current_class: str | None = None


# ── Guardians ─────────────────────────────────────────────────────────────────


class NewGuardianContact(BaseModel):
    """A guardian not yet in the contact list, created with the link."""

    name: str = Field(max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    mobile: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    address_line1: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    job_position: str | None = Field(default=None, max_length=128)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _required_name(v, "Name")

    @field_validator(
        "phone", "mobile", "address_line1", "city", "job_position", mode="before"
    )
    @classmethod
    def _text(cls, v):
        return _optional_text(v)


class GuardianLinkCreate(BaseModel):
    #: An existing contact, or ``contact`` to create one. Exactly one.
    partner_id: UUID | None = None
    contact: NewGuardianContact | None = None
    relationship_type: GuardianRelationship = GuardianRelationship.guardian
    is_primary: bool = False
    is_emergency_contact: bool = True

    @model_validator(mode="after")
    def _one_source(self):
        if (self.partner_id is None) == (self.contact is None):
            raise FieldValueError(
                "partner_id", "Pick an existing contact or enter a new guardian's name."
            )
        return self


class GuardianLinkUpdate(BaseModel):
    relationship_type: GuardianRelationship | None = None
    is_primary: bool | None = None
    is_emergency_contact: bool | None = None


class GuardianListItem(BaseModel):
    """One guardian contact with the students they are linked to."""

    partner_id: UUID
    name: str
    phone: str | None
    mobile: str | None
    email: str | None
    students: list[Ref]


# ── Classes ───────────────────────────────────────────────────────────────────


class ClassCreate(BaseModel):
    name: str = Field(max_length=64)
    academic_year_id: UUID
    grade_level_id: UUID
    programme_id: UUID | None = None
    class_teacher_id: UUID | None = None
    capacity: int | None = Field(default=None, ge=1, le=1000)
    room: str | None = Field(default=None, max_length=64)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _required_name(v, "Name")

    @field_validator("room", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)


class ClassUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=64)
    grade_level_id: UUID | None = None
    programme_id: UUID | None = None
    class_teacher_id: UUID | None = None
    capacity: int | None = Field(default=None, ge=1, le=1000)
    room: str | None = Field(default=None, max_length=64)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return None if v is None else _required_name(v, "Name")

    @field_validator("room", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)


class ClassSubjectIn(BaseModel):
    subject_id: UUID
    teacher_id: UUID | None = None
    periods_per_week: int | None = Field(default=None, ge=0, le=60)
    #: Of the periods per week, how many pairs are double periods.
    double_periods: int = Field(default=0, ge=0, le=30)
    #: The room its lessons use; blank = the class's room.
    room: str | None = Field(default=None, max_length=64)

    @field_validator("room", mode="before")
    @classmethod
    def _room(cls, v):
        return (normalize_name(v) or None) if isinstance(v, str) else v


class ClassSubjectResponse(BaseModel):
    id: UUID
    subject: Ref
    subject_code: str
    is_core: bool
    teacher: Ref | None
    periods_per_week: int | None
    double_periods: int = 0
    room: str | None = None


class ClassListItem(BaseModel):
    id: UUID
    name: str
    academic_year: Ref
    academic_year_is_current: bool
    grade_level: Ref
    programme: Ref | None
    class_teacher: Ref | None
    capacity: int | None
    room: str | None
    student_count: int = 0


class ClassResponse(ClassListItem):
    subjects: list[ClassSubjectResponse] = []


class ClassOption(BaseModel):
    id: UUID
    name: str
    academic_year: str
    grade_level: str
    student_count: int
    capacity: int | None


# ── Enrollments ───────────────────────────────────────────────────────────────


class EnrollmentCreate(BaseModel):
    student_ids: list[UUID] = Field(min_length=1, max_length=500)
    enrolled_on: date | None = None


class EnrollmentResult(BaseModel):
    enrolled: int
    failed: list[BulkDeleteFailure] = []


class ClassStudentItem(BaseModel):
    enrollment_id: UUID
    student_id: UUID
    student_number: str
    full_name: str
    gender: Gender | None
    status: EnrollmentStatus
    enrolled_on: date
    ended_on: date | None
    photo_version: str | None = None


class EnrollmentEnd(BaseModel):
    """Take a student off a class without a new class (a correction, or a
    student who left mid-year without the student record saying so yet)."""

    ended_on: date | None = None
    notes: str | None = Field(default=None, max_length=500)


class EnrollmentMove(BaseModel):
    target_class_id: UUID
    moved_on: date | None = None


PromotionAction = Literal["promote", "repeat", "complete"]


class ClassPromotion(BaseModel):
    """End-of-year promotion for some or all of a class's active students.

    - promote / repeat: into ``target_class_id``, a class of a later academic
      year (the next grade level for promote, the same one for repeat).
    - complete: the students finish the school; they are marked graduated.
    """

    action: PromotionAction
    student_ids: list[UUID] = Field(min_length=1, max_length=500)
    target_class_id: UUID | None = None
    effective_on: date | None = None

    @model_validator(mode="after")
    def _target(self):
        if self.action in ("promote", "repeat") and self.target_class_id is None:
            raise FieldValueError("target_class_id", "Target class is required.")
        return self


class PromotionResult(BaseModel):
    moved: int
    failed: list[BulkDeleteFailure] = []


# ── Year end ──────────────────────────────────────────────────────────────────


class YearEndSkipped(BaseModel):
    name: str
    reason: str


class YearEndDone(BaseModel):
    class_id: UUID
    name: str
    lessons: int | None = None


class YearEndClassItem(BaseModel):
    """A class of the from-year and what copying it would do: ``create``,
    ``exists`` (next year already has a class of that name) or ``skip``."""

    class_id: UUID
    name: str
    grade_level: str
    programme: str | None = None
    class_teacher: str | None = None
    room: str | None = None
    capacity: int | None = None
    subject_count: int = 0
    student_count: int = 0
    status: Literal["create", "exists", "skip"]
    reason: str | None = None
    existing_class_id: UUID | None = None
    #: What the copy leaves off (an inactive teacher, subject or programme).
    notes: list[str] = []


class YearEndClassesPreview(BaseModel):
    from_year: str
    to_year: str
    classes: list[YearEndClassItem] = []


class YearEndYears(BaseModel):
    from_year_id: UUID
    to_year_id: UUID


class YearEndClassesRun(YearEndYears):
    class_ids: list[UUID] = Field(min_length=1, max_length=500)


class YearEndClassesResult(BaseModel):
    created: list[YearEndDone] = []
    skipped: list[YearEndSkipped] = []


class YearEndTimetableItem(BaseModel):
    class_id: UUID
    name: str
    from_class: str
    source_term: str | None = None
    lessons: int = 0
    status: Literal["copy", "exists", "skip"]
    reason: str | None = None


class YearEndTimetablePreview(BaseModel):
    from_year: str
    to_year: str
    #: Next year's first term, which the lessons go into.
    term_id: UUID | None = None
    term: str | None = None
    classes: list[YearEndTimetableItem] = []


class YearEndTimetableRun(YearEndYears):
    class_ids: list[UUID] = Field(min_length=1, max_length=500)


class YearEndTimetableResult(BaseModel):
    term: str
    copied: list[YearEndDone] = []
    skipped: list[YearEndSkipped] = []


class YearEndTargetClass(BaseModel):
    id: UUID
    name: str
    grade_level_id: UUID
    grade_level: str
    grade_sequence: int
    programme: str | None = None
    capacity: int | None = None
    student_count: int = 0


class YearEndPromotionStudent(BaseModel):
    student_id: UUID
    student_number: str
    full_name: str
    gender: Gender | None = None
    photo_version: str | None = None


class YearEndPromotionClass(BaseModel):
    class_id: UUID
    name: str
    grade_level: str
    grade_sequence: int
    #: None: the last grade level, whose students complete the school.
    next_grade_level: str | None = None
    action: PromotionAction = "promote"
    target_class_id: UUID | None = None
    repeat_class_id: UUID | None = None
    note: str | None = None
    students: list[YearEndPromotionStudent] = []


class YearEndPromotionPreview(BaseModel):
    from_year: str
    to_year: str
    classes: list[YearEndPromotionClass] = []
    #: Next year's classes, for the pickers.
    targets: list[YearEndTargetClass] = []


class YearEndMove(BaseModel):
    student_id: UUID
    class_id: UUID
    action: PromotionAction
    target_class_id: UUID | None = None


class YearEndPromotionRun(YearEndYears):
    moves: list[YearEndMove] = Field(min_length=1, max_length=5000)


# ── School profile ────────────────────────────────────────────────────────────


class SchoolProfile(BaseModel):
    school_type: str | None = Field(default=None, max_length=64)
    school_code: str | None = Field(default=None, max_length=32)
    motto: str | None = Field(default=None, max_length=200)
    region: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    established_year: int | None = Field(default=None, ge=1000, le=2999)
    # 0 = Monday … 6 = Sunday.
    school_days: list[int] = Field(default_factory=lambda: list(DEFAULT_SCHOOL_DAYS))

    @field_validator("school_days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in v):
            raise FieldValueError("school_days", "School days must be weekdays 0 to 6.")
        if not v:
            raise FieldValueError("school_days", "Pick at least one school day.")
        return sorted(set(v))

    @field_validator("school_type", "motto", "region", "district", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)

    @field_validator("school_code", mode="before")
    @classmethod
    def _code(cls, v):
        return clean_code(v, label="School code")


# ── Closures ──────────────────────────────────────────────────────────────────

#: The list's filter: closures not over yet (running today or later), those
#: that are over, or every one.
ClosureWhen = Literal["upcoming", "past", "all"]
ClosureState = Literal["upcoming", "current", "past"]


def _closure_name(v):
    return _required_name(v, "Name")


class ClosureCreate(BaseModel):
    name: str = Field(max_length=120)
    start_date: date
    end_date: date
    note: str | None = Field(default=None, max_length=255)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _closure_name(v)

    @field_validator("note", mode="before")
    @classmethod
    def _note(cls, v):
        return _optional_text(v)

    @model_validator(mode="after")
    def _dates(self):
        check_date_order(
            self.start_date,
            self.end_date,
            start_label="Start date",
            end_label="End date",
            end_field="end_date",
        )
        return self


class ClosureUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    start_date: date | None = None
    end_date: date | None = None
    note: str | None = Field(default=None, max_length=255)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return None if v is None else _closure_name(v)

    @field_validator("note", mode="before")
    @classmethod
    def _note(cls, v):
        return _optional_text(v)


# ── Rooms ─────────────────────────────────────────────────────────────────────


def _room_name(v):
    return _required_name(v, "Name")


class RoomCreate(BaseModel):
    name: str = Field(max_length=64)
    seats: int | None = Field(default=None, ge=1, le=10_000)
    is_active: bool = True
    notes: str | None = Field(default=None, max_length=255)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _room_name(v)

    @field_validator("notes", mode="before")
    @classmethod
    def _notes(cls, v):
        return _optional_text(v)


class RoomUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=64)
    seats: int | None = Field(default=None, ge=1, le=10_000)
    is_active: bool | None = None
    notes: str | None = Field(default=None, max_length=255)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return None if v is None else _room_name(v)

    @field_validator("notes", mode="before")
    @classmethod
    def _notes(cls, v):
        return _optional_text(v)


class RoomResponse(BaseModel):
    id: UUID
    name: str
    seats: int | None = None
    is_active: bool
    notes: str | None = None
    #: Exam sittings that use the room (from apps that register a count).
    used_by: int = 0
    created_at: datetime
    updated_at: datetime | None = None


class RoomsAdded(BaseModel):
    added: int
    names: list[str] = []


class ClosureBrief(BaseModel):
    """A closure as the timetable, the dashboard and the day's board show it."""

    id: UUID
    name: str
    start_date: date
    end_date: date


class ClosureResponse(ClosureBrief):
    note: str | None = None
    #: Calendar days closed, both ends counted.
    days: int
    #: Against today in the company's time zone.
    state: ClosureState


# ── Dashboard ─────────────────────────────────────────────────────────────────


class SchoolDashboard(BaseModel):
    current_year: Ref | None
    current_term: Ref | None
    active_students: int
    students_in_classes: int
    students_without_class: int
    class_count: int
    teacher_count: int
    by_gender: dict[str, int]
    by_grade_level: list[dict]
    #: The school is closed today: the closure.
    closed_today: ClosureBrief | None = None
    #: The next closures that start after today, soonest first.
    upcoming_closures: list[ClosureBrief] = []


# ── Periods ───────────────────────────────────────────────────────────────────


def _check_times(start: time | None, end: time | None) -> None:
    if start is not None and end is not None and end <= start:
        raise FieldValueError("end_time", "End time must be after Start time.")


class PeriodCreate(BaseModel):
    name: str = Field(max_length=64)
    sequence: int = Field(ge=1, le=99)
    start_time: time
    end_time: time
    is_break: bool = False
    is_active: bool = True

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _required_name(v, "Name")

    @model_validator(mode="after")
    def _times(self):
        _check_times(self.start_time, self.end_time)
        return self


class PeriodUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=64)
    sequence: int | None = Field(default=None, ge=1, le=99)
    start_time: time | None = None
    end_time: time | None = None
    is_break: bool | None = None
    is_active: bool | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return None if v is None else _required_name(v, "Name")


class PeriodResponse(BaseModel):
    id: UUID
    name: str
    sequence: int
    start_time: time
    end_time: time
    is_break: bool
    is_active: bool
    #: Lessons placed in this period, in every term.
    lesson_count: int = 0


PeriodPresetKey = Literal["primary", "jhs", "shs"]


class PresetPeriodOut(BaseModel):
    name: str
    sequence: int
    start_time: time
    end_time: time
    is_break: bool


class PeriodPresetOut(BaseModel):
    key: PeriodPresetKey
    label: str
    description: str
    periods: list[PresetPeriodOut]


class PeriodPresetsResponse(BaseModel):
    """The ready-made school days, and the one that fits this school."""

    presets: list[PeriodPresetOut]
    #: The levels found in the school type and grade level names, lowest first.
    detected_levels: list[PeriodPresetKey]
    #: The preset to offer first: the highest level found, or null.
    recommended: PeriodPresetKey | None
    #: Where the levels were read from, for the person to check.
    reason: str | None
    #: The school's periods now: populating replaces them.
    existing: int
    #: Of those, how many have lessons on the timetable (then it is refused).
    in_use: int


class PresetItemOut(BaseModel):
    """One thing a ready-made list would add: a grade level, a programme, a
    closure. ``new`` can be added; ``exists`` is already there; ``blocked``
    can't be (``reason`` says why)."""

    key: str
    label: str
    detail: str | None = None
    status: Literal["new", "exists", "blocked"]
    reason: str | None = None
    #: Something to check before relying on it (an Eid's date).
    note: str | None = None
    #: Ticked to start with: it fits the school and can be added.
    suggested: bool = False
    #: A closure's dates, so the page can show them in the company's format
    #: (``detail`` spells them out too, for anything else that reads it).
    start: date | None = None
    end: date | None = None
    #: A closure that falls in no term of the year.
    outside_terms: bool = False


class PresetGroupOut(BaseModel):
    key: str
    label: str
    description: str
    items: list[PresetItemOut]


class PresetCatalog(BaseModel):
    groups: list[PresetGroupOut]
    #: The levels found in the school type and grade level names.
    detected_levels: list[PeriodPresetKey]
    #: Where the levels were read from, for the person to check.
    reason: str | None
    #: Closures only: the academic year the dates are for.
    academic_year: Ref | None = None


class PresetPopulate(BaseModel):
    #: Keys of the items to add, from the catalog.
    items: list[str] = Field(min_length=1, max_length=300)
    #: Closures only: the academic year (the current one when left out).
    academic_year_id: UUID | None = None


class PresetSkipped(BaseModel):
    label: str
    reason: str


class PresetPopulateResult(BaseModel):
    created: list[str]
    skipped: list[PresetSkipped]


class PeriodPopulate(BaseModel):
    preset: PeriodPresetKey
    #: Move the whole day so the first period starts here; the preset's own
    #: start when left out.
    start_time: time | None = None
    #: Must be true when the school already has periods: they are deleted.
    replace: bool = False


# ── Timetable ─────────────────────────────────────────────────────────────────


class TimetableSlotIn(BaseModel):
    """One lesson of a class's grid. Leave ``teacher_id`` out to use the
    class subject's teacher, and ``room`` out to use the class's room; send
    ``null`` for no teacher / no room."""

    weekday: int = Field(ge=0, le=6)
    period_id: UUID
    class_subject_id: UUID
    teacher_id: UUID | None = None
    room: str | None = Field(default=None, max_length=64)
    #: Kept where it is when the timetable is generated. Leave it out to keep
    #: the lesson's current pin.
    pinned: bool = False

    @field_validator("room", mode="before")
    @classmethod
    def _room(cls, v):
        return normalize_name(v) if isinstance(v, str) else v


class TimetableTerm(BaseModel):
    id: UUID
    name: str
    academic_year_id: UUID
    academic_year: str
    start_date: date
    end_date: date


class TimetableSlotResponse(BaseModel):
    id: UUID
    class_id: UUID
    class_name: str
    term_id: UUID
    weekday: int
    weekday_label: str
    period_id: UUID
    period_name: str
    period_sequence: int
    start_time: time
    end_time: time
    class_subject_id: UUID
    subject_id: UUID
    subject_name: str
    subject_code: str
    teacher_id: UUID | None
    teacher_name: str | None
    room: str | None
    pinned: bool = False
    #: The lesson's teacher marked this time as one they can't teach.
    teacher_unavailable: bool = False


class PeriodsPlaced(BaseModel):
    """A class subject's lessons in the grid against its periods per week.
    A difference is shown, not refused."""

    class_subject_id: UUID
    subject: Ref
    subject_code: str
    teacher: Ref | None
    periods_per_week: int | None
    placed: int
    double_periods: int = 0
    room: str | None = None


class TimetableResponse(BaseModel):
    term: TimetableTerm
    #: What the view is of: the class, teacher or room name.
    title: str
    #: The weekdays the school teaches (0 = Monday), the grid's columns.
    school_days: list[int]
    slots: list[TimetableSlotResponse]
    #: Class view only: periods placed per class subject.
    summary: list[PeriodsPlaced] = []
    #: Lessons of this term are on teachers' calendars.
    calendar_published: bool = False
    #: The term was published and its lessons changed since: publish again.
    calendar_needs_publish: bool = False
    #: When the term's lessons were last put on teachers' calendars.
    calendar_published_at: datetime | None = None
    #: The teacher the view is of (teacher view, and "mine" for a teacher).
    teacher_id: UUID | None = None
    #: Closures that fall in the term, first first: no lessons on those days.
    closures: list[ClosureBrief] = []


class TimetableCopy(BaseModel):
    source_term_id: UUID
    #: Only these classes; all classes of the year when left out.
    class_ids: list[UUID] | None = Field(default=None, max_length=500)


class TimetableCopyItem(BaseModel):
    class_id: UUID
    class_name: str
    lessons: int = 0
    reason: str | None = None


class TimetableCopyResult(BaseModel):
    copied: list[TimetableCopyItem] = []
    skipped: list[TimetableCopyItem] = []


class PublishSkipped(BaseModel):
    slot_id: UUID
    class_name: str
    weekday_label: str
    period_name: str
    subject_name: str
    teacher_name: str | None
    reason: str


class TimetablePublishResult(BaseModel):
    term: Ref
    #: Lessons (grid slots) put on a calendar, each a weekly series.
    lessons_published: int
    #: Calendar events written (one per week per lesson).
    events_created: int
    #: Teachers whose calendars now carry lessons.
    teachers: int
    #: Earlier lesson events of this term removed first.
    events_removed: int
    skipped: list[PublishSkipped] = []


# ── Electives ─────────────────────────────────────────────────────────────────


class ElectiveStudent(BaseModel):
    id: UUID
    name: str
    student_number: str


class ClassElective(BaseModel):
    """An elective subject of a class (its subject is not core) and the
    students in the class who take it."""

    class_subject_id: UUID
    subject: Ref
    teacher: Ref | None = None
    students: list[ElectiveStudent]


class ElectiveStudentsIn(BaseModel):
    """Everyone in the class who takes the elective (students who have left
    the class keep their link, for the terms they were in it)."""

    student_ids: list[UUID] = Field(default_factory=list, max_length=500)


class StudentElective(BaseModel):
    class_subject_id: UUID
    subject: Ref
    teacher: Ref | None = None
    taken: bool


class StudentElectives(BaseModel):
    """The electives of the student's current class, and which they take.
    No class: nothing to choose from."""

    school_class: Ref | None = None
    academic_year: Ref | None = None
    electives: list[StudentElective]


class StudentElectivesIn(BaseModel):
    class_subject_ids: list[UUID] = Field(default_factory=list, max_length=100)


# ── Timetable generation ─────────────────────────────────────────────────────

#: How much a soft rule counts when generating: not at all, or a little to a
#: lot.
Importance = Literal["off", "low", "normal", "high"]
TimetableRunState = Literal["queued", "running", "done", "failed"]


class GenerateOptions(BaseModel):
    #: The classes to generate for; every class of the term's year when left
    #: out.
    class_ids: list[UUID] | None = Field(default=None, max_length=500)
    #: Seconds the solver may take.
    time_limit: int = Field(default=60, ge=30, le=300)
    #: The most lessons of one subject in one class in a day.
    max_per_day: int = Field(default=2, ge=1, le=10)
    doubles: Importance = "normal"
    spread: Importance = "normal"
    #: Each class's lessons spread evenly over its days.
    even_days: Importance = "normal"
    teacher_gaps: Importance = "normal"
    class_gaps: Importance = "normal"
    #: Replace the term's proposal waiting to be accepted.
    replace: bool = False


class GenerateProblem(BaseModel):
    message: str
    #: Refuses "Generate" (a warning doesn't).
    blocking: bool = True
    class_id: UUID | None = None
    teacher_id: UUID | None = None


class GenerateClass(BaseModel):
    id: UUID
    name: str
    #: Lessons its subjects ask for in a week (periods per week).
    lessons: int
    #: Of them, lessons already pinned.
    pinned: int
    #: Periods in its week (school days × teaching periods).
    periods: int
    #: Lessons it has in the term now.
    placed: int


class GenerateCheck(BaseModel):
    term: TimetableTerm
    #: Every class of the term's year, for the class picker.
    classes: list[GenerateClass]
    problems: list[GenerateProblem]
    warnings: list[GenerateProblem]
    #: Teaching periods in a day and school days in the week.
    periods_per_day: int
    school_days: list[int]


class RunReport(BaseModel):
    lessons_placed: int = 0
    pinned_kept: int = 0
    doubles_asked: int = 0
    doubles_given: int = 0
    doubles_short: list[str] = []
    subjects_crowded: list[str] = []
    #: Classes with a day fuller or emptier than an even week.
    uneven_days: list[str] = []
    teacher_gaps: int = 0
    teacher_gap_days: list[str] = []
    class_gaps: int = 0
    class_gap_days: list[str] = []
    #: The solver proved no better timetable meets the soft rules.
    best_possible: bool = False


class TimetableRunResponse(BaseModel):
    id: UUID
    term_id: UUID
    status: TimetableRunState
    classes: list[Ref]
    options: dict
    requested_by: Ref | None
    created_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    #: The rules that can't all hold together, when nothing fits.
    conflicts: list[str] = []
    report: RunReport | None = None
    #: The proposal: the chosen classes' lessons, pinned ones included.
    slots: list[TimetableSlotResponse] = []
    school_days: list[int] = []
    #: What it was made from has changed since: it can't be accepted.
    stale: bool = False


class GenerateRunId(BaseModel):
    run_id: UUID


class AcceptResult(BaseModel):
    classes: list[TimetableCopyItem]
    #: The term's lessons were on teachers' calendars: publish again.
    needs_publish: bool = False
