"""School — request and response schemas.

Text is trimmed and a whitespace-only value is treated as empty (so
"required" catches it); codes are upper-cased letters, digits, ``_`` and
``-``; every length matches its column (CB-10/12). Date pairs are checked
here when both arrive together, and again in the services against the
stored row on a PATCH (CB-01).
"""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from core.validators import (
    FieldValueError,
    check_date_order,
    clean_code,
    clean_text,
    normalize_name,
)

from .models import EnrollmentStatus, Gender, GuardianRelationship, StudentStatus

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


class ClassSubjectResponse(BaseModel):
    id: UUID
    subject: Ref
    subject_code: str
    is_core: bool
    teacher: Ref | None
    periods_per_week: int | None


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


# ── School profile ────────────────────────────────────────────────────────────


class SchoolProfile(BaseModel):
    school_type: str | None = Field(default=None, max_length=64)
    school_code: str | None = Field(default=None, max_length=32)
    motto: str | None = Field(default=None, max_length=200)
    region: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    established_year: int | None = Field(default=None, ge=1000, le=2999)

    @field_validator("school_type", "motto", "region", "district", mode="before")
    @classmethod
    def _text(cls, v):
        return _optional_text(v)

    @field_validator("school_code", mode="before")
    @classmethod
    def _code(cls, v):
        return clean_code(v, label="School code")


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
