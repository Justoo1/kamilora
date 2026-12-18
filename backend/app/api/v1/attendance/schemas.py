"""Attendance — request and response schemas.

Text is trimmed and whitespace-only is empty; lengths match the columns
(CB-10). The rules that need the roster or the calendar (who must be on
the register, minutes late only when late, the date in term time on a
school day) are the service's, so every problem with a register is
reported at once, row by row.
"""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from core.validators import clean_text

from .models import MAX_MINUTES_LATE, AttendanceStatus


class Ref(BaseModel):
    id: UUID
    name: str


class StatusCounts(BaseModel):
    present: int = 0
    absent: int = 0
    late: int = 0
    excused: int = 0
    #: Students marked on the register(s): the sum of the four.
    total: int = 0


# ── The sheet: one class, one day ─────────────────────────────────────────────


class SheetLineIn(BaseModel):
    student_id: UUID
    status: AttendanceStatus
    minutes_late: int | None = Field(None, ge=0, le=MAX_MINUTES_LATE)
    reason: str | None = Field(None, max_length=255)

    @field_validator("reason", mode="before")
    @classmethod
    def _clean_reason(cls, value):
        return clean_text(value) if isinstance(value, str) else value


class SheetSave(BaseModel):
    notes: str | None = Field(None, max_length=500)
    lines: list[SheetLineIn] = Field(default_factory=list, max_length=500)
    #: What the sender was looking at when they started: whether a register
    #: existed and when it last changed. Given, the save is refused (409
    #: ``register_changed``, with the register as it is now) when somebody
    #: else has saved in between. Left out (None), nothing is compared.
    base_exists: bool | None = None
    base_updated_at: datetime | None = None
    #: Set by a device that took the register with no connection: when it
    #: was taken. Marks for students who have since left the class are
    #: dropped (and named in ``dropped``) instead of refusing the register.
    recorded_at: datetime | None = None

    @field_validator("notes", mode="before")
    @classmethod
    def _clean_notes(cls, value):
        return clean_text(value) if isinstance(value, str) else value


class SheetLine(BaseModel):
    student_id: UUID
    student_number: str
    full_name: str
    #: The School photo's version (None: no photo), for the thumbnail.
    photo_version: str | None = None
    status: AttendanceStatus
    minutes_late: int | None = None
    reason: str | None = None
    #: False for a new sheet's default mark, or a student added to the class
    #: on that day after the register was taken: not saved yet.
    recorded: bool
    #: False for a saved mark of a student who is no longer in the class on
    #: that day (their enrollment was changed afterwards). Shown, not sent:
    #: the next save drops it.
    in_class: bool = True
    #: When this absence was emailed to the student's guardians (once).
    guardian_notified_at: datetime | None = None


class Sheet(BaseModel):
    id: UUID | None = None
    exists: bool
    class_id: UUID
    class_name: str
    academic_year: Ref
    date: date
    weekday: str
    term: Ref | None = None
    can_take: bool
    #: Why a register can't be taken for this class and day (Save disabled).
    why_not: str | None = None
    notes: str | None = None
    taken_by: Ref | None = None
    taken_at: datetime | None = None
    updated_at: datetime | None = None
    counts: StatusCounts
    lines: list[SheetLine]
    #: Whether "Absence notices to guardians" emails are switched on.
    absence_notices_enabled: bool = False
    #: On a save only: absence emails queued by this save, and for how many
    #: students (0 on a read).
    notices_sent: int = 0
    notices_students: int = 0
    #: On a save from a device that was offline: students whose marks were
    #: left out because they are no longer in the class on that day.
    dropped: list[str] = Field(default_factory=list)


# ── Register list ─────────────────────────────────────────────────────────────


class RegisterListItem(BaseModel):
    id: UUID
    class_id: UUID
    class_name: str
    academic_year: str
    date: date
    term_id: UUID
    term_name: str
    present: int
    absent: int
    late: int
    excused: int
    total: int
    taken_by: Ref | None = None
    taken_at: datetime


class BulkIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class BulkDeleteFailure(BaseModel):
    id: UUID
    label: str
    reason: str


class BulkDeleteResult(BaseModel):
    deleted: int
    failed: list[BulkDeleteFailure] = []


# ── The day's board ───────────────────────────────────────────────────────────


class DayClass(BaseModel):
    class_id: UUID
    class_name: str
    grade_level: str
    #: Students in the class on that day.
    student_count: int
    taken: bool
    register_id: UUID | None = None
    counts: StatusCounts
    taken_by: Ref | None = None
    taken_at: datetime | None = None


class DayAbsence(BaseModel):
    register_id: UUID
    student_id: UUID
    student_number: str
    full_name: str
    class_id: UUID
    class_name: str
    status: AttendanceStatus
    minutes_late: int | None = None
    reason: str | None = None


class ClosureRef(BaseModel):
    id: UUID
    name: str
    start_date: date
    end_date: date


class DayBoard(BaseModel):
    date: date
    weekday: str
    academic_year: Ref | None = None
    term: Ref | None = None
    #: False when no register can be taken that day (weekend, holiday, no
    #: current year, the future); ``why_not`` says which.
    is_school_day: bool
    why_not: str | None = None
    classes_total: int
    classes_taken: int
    counts: StatusCounts
    classes: list[DayClass]
    #: Absent and late students that day, by class then name.
    absences: list[DayAbsence]
    #: The school is closed that day (a school closure): no registers.
    closure: ClosureRef | None = None


# ── Summaries ─────────────────────────────────────────────────────────────────


class TermRef(BaseModel):
    id: UUID
    name: str
    start_date: date
    end_date: date


class ClassSummaryStudent(BaseModel):
    student_id: UUID
    student_number: str
    full_name: str
    present: int
    absent: int
    late: int
    excused: int
    #: Registers this student was marked on.
    marked: int
    #: (present + late) / marked, as a percentage to 1 dp; null when the
    #: student has not been marked yet.
    rate: float | None = None
    #: Still in the class at the end of the term (or today, mid-term).
    in_class: bool


class ClassSummary(BaseModel):
    class_id: UUID
    class_name: str
    academic_year: Ref
    term: TermRef
    terms: list[TermRef]
    #: Registers taken for the class in the term.
    registers_taken: int
    counts: StatusCounts
    rate: float | None = None
    students: list[ClassSummaryStudent]


class StudentTermSummary(BaseModel):
    term: TermRef
    counts: StatusCounts
    rate: float | None = None


class StudentDay(BaseModel):
    register_id: UUID
    date: date
    class_id: UUID
    class_name: str
    status: AttendanceStatus
    minutes_late: int | None = None
    reason: str | None = None


class StudentSummary(BaseModel):
    student_id: UUID
    student_number: str
    full_name: str
    academic_year: Ref
    terms: list[StudentTermSummary]
    counts: StatusCounts
    rate: float | None = None
    #: Days not marked present, newest first.
    days: list[StudentDay]
