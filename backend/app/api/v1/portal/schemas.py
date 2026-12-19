"""Portal request and response shapes: the staff screens (accounts,
announcements) and the family pages."""

import datetime as dt
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from core.validators import FieldValueError

from .models import REASON_LEN, TITLE_LEN, AnnouncementStatus, Audience


class Ref(BaseModel):
    id: UUID
    name: str


# ══ Staff: accounts ═══════════════════════════════════════════════════════════

#: invited, expired (invitation not used within 7 days), active, off, staff
#: (a staff sign-in that is also this guardian), none (no account).
ACCOUNT_STATES = ("none", "invited", "expired", "active", "off", "staff")


class AccountListItem(BaseModel):
    id: UUID
    name: str
    email: str | None
    kind: str
    state: str
    invited_at: dt.datetime | None
    last_login: dt.datetime | None
    #: Guardian: their children at the school; student: themselves.
    students: list[Ref]
    #: Where the account is linked: a guardian's contact, or the student.
    partner_id: UUID | None = None
    student_id: UUID | None = None


class AccessEntry(BaseModel):
    """One person's portal access on a student's (or guardian's) page."""

    kind: str
    name: str
    email: str | None
    #: The guardian's contact (guardians only).
    partner_id: UUID | None = None
    student_id: UUID | None = None
    relationship: str | None = None
    is_primary: bool = False
    state: str
    user_id: UUID | None = None
    invited_at: dt.datetime | None = None
    last_login: dt.datetime | None = None
    #: Why "Invite" can't be pressed (no email, already staff ...), if so.
    cannot_invite: str | None = None


class StudentAccess(BaseModel):
    student: AccessEntry
    guardians: list[AccessEntry]


class InviteIn(BaseModel):
    """Invite one guardian (their contact) or one student."""

    partner_id: UUID | None = None
    student_id: UUID | None = None

    @model_validator(mode="after")
    def _one(self):
        if (self.partner_id is None) == (self.student_id is None):
            raise ValueError("Invite one guardian or one student.")
        return self


class InviteResult(BaseModel):
    state: str
    message: str
    user_id: UUID | None = None


class BulkInviteIn(BaseModel):
    """Invite the guardians of a whole school, grade levels or classes who
    have an email address and no account yet."""

    audience: Audience = Audience.school
    grade_level_ids: list[UUID] = Field(default_factory=list, max_length=200)
    class_ids: list[UUID] = Field(default_factory=list, max_length=500)
    primary_only: bool = True
    #: Preview only: count, invite nobody.
    dry_run: bool = True

    @model_validator(mode="after")
    def _targets(self):
        if self.audience == Audience.grade_levels and not self.grade_level_ids:
            raise FieldValueError("grade_level_ids", "Choose at least one grade level.")
        if self.audience == Audience.classes and not self.class_ids:
            raise FieldValueError("class_ids", "Choose at least one class.")
        return self


class BulkInviteResult(BaseModel):
    #: Guardians who would be (or were) invited.
    invited: int
    #: Already have an account (any state) or sign in as staff.
    already: int
    #: No email address on their contact.
    no_email: int
    #: Could not be invited (address used elsewhere ...), with the reason.
    problems: list[str] = []


class BulkIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class BulkResult(BaseModel):
    done: int
    skipped: list[str] = []


# ══ Public: accepting an invitation ══════════════════════════════════════════


class WelcomeCheckIn(BaseModel):
    token: str = Field(min_length=10, max_length=2000)


class WelcomeInfo(BaseModel):
    name: str
    email: str
    school: str
    kind: str


class WelcomeAcceptIn(BaseModel):
    token: str = Field(min_length=10, max_length=2000)
    password: str = Field(min_length=1, max_length=128)
    password_confirm: str = Field(min_length=1, max_length=128)

    @field_validator("password")
    @classmethod
    def _complex(cls, v: str) -> str:
        from core.security import validate_password_complexity

        try:
            return validate_password_complexity(v)
        except ValueError as exc:
            raise FieldValueError("password", str(exc)) from None

    @model_validator(mode="after")
    def _same(self):
        if self.password != self.password_confirm:
            raise FieldValueError("password_confirm", "The two passwords don't match.")
        return self


# ══ Staff: announcements ══════════════════════════════════════════════════════


class AnnouncementIn(BaseModel):
    title: str = Field(max_length=TITLE_LEN)
    body: str = Field(default="", max_length=100_000)
    audience: Audience = Audience.school
    grade_level_ids: list[UUID] = Field(default_factory=list, max_length=200)
    class_ids: list[UUID] = Field(default_factory=list, max_length=500)
    for_guardians: bool = True
    for_students: bool = False
    pinned: bool = False


class AnnouncementUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=TITLE_LEN)
    body: str | None = Field(default=None, max_length=100_000)
    audience: Audience | None = None
    grade_level_ids: list[UUID] | None = Field(default=None, max_length=200)
    class_ids: list[UUID] | None = Field(default=None, max_length=500)
    for_guardians: bool | None = None
    for_students: bool | None = None
    pinned: bool | None = None


class WithdrawIn(BaseModel):
    reason: str = Field(max_length=REASON_LEN)


class AnnouncementListItem(BaseModel):
    id: UUID
    title: str
    status: AnnouncementStatus
    audience: Audience
    audience_text: str
    for_guardians: bool
    for_students: bool
    pinned: bool
    author: Ref | None
    published_at: dt.datetime | None
    emailed_at: dt.datetime | None
    emailed_count: int | None
    created_at: dt.datetime | None
    updated_at: dt.datetime | None


class AnnouncementOut(AnnouncementListItem):
    body: str
    grade_levels: list[Ref]
    classes: list[Ref]
    published_by: Ref | None
    withdrawn_at: dt.datetime | None
    withdrawn_reason: str | None
    #: Families who would see it now (students in the audience).
    reach_students: int
    #: Addresses it would be (or was) emailed to.
    reach_emails: int
    #: Whether the email kind is switched on for this school.
    email_on: bool


# ══ Families ══════════════════════════════════════════════════════════════════


class Sections(BaseModel):
    """Which family pages this school has (apps installed)."""

    attendance: bool
    reports: bool
    fees: bool
    timetable: bool
    #: Exam timetables (the Exams app).
    exams: bool = False


class ChildOut(BaseModel):
    id: UUID
    name: str
    first_name: str
    student_number: str
    class_name: str | None
    academic_year: str | None
    is_primary: bool
    is_self: bool
    sees_fees: bool
    #: The School photo's version (None: no photo).
    photo_version: str | None = None


class PortalMe(BaseModel):
    kind: str
    name: str | None
    school: str
    children: list[ChildOut]
    sections: Sections


class TodayMark(BaseModel):
    date: dt.date
    #: present, absent, late, excused, or none (no register yet / no school)
    status: str
    minutes_late: int | None = None
    closure: str | None = None


class FeesBrief(BaseModel):
    currency: str
    balance: float
    overdue: float
    #: The school takes payments online (Phase 10).
    pay_online: bool = False


class ReportBrief(BaseModel):
    id: UUID
    term: str
    academic_year: str
    class_name: str
    published_at: dt.datetime | None
    position: str | None = None
    average: str | None = None


class DateSpan(BaseModel):
    name: str
    start_date: dt.date
    end_date: dt.date


class AnnouncementBrief(BaseModel):
    id: UUID
    title: str
    excerpt: str
    pinned: bool
    published_at: dt.datetime | None


class ChildOverview(BaseModel):
    child: ChildOut
    today: TodayMark | None
    fees: FeesBrief | None
    latest_report: ReportBrief | None
    next_closure: DateSpan | None
    current_term: DateSpan | None
    announcements: list[AnnouncementBrief]


class AttendanceCounts(BaseModel):
    present: int = 0
    absent: int = 0
    late: int = 0
    excused: int = 0


class AttendanceTerm(BaseModel):
    id: UUID
    name: str
    counts: AttendanceCounts
    rate: float | None


class AttendanceDay(BaseModel):
    date: dt.date
    status: str
    minutes_late: int | None
    reason: str | None
    term_id: UUID | None


class LessonSubject(BaseModel):
    subject: str
    #: Lessons marked absent, and lessons marked at all, this term.
    missed: int
    late: int
    excused: int
    marked: int


class MissedLessonOut(BaseModel):
    date: dt.date
    period: str
    start_time: dt.time
    subject: str
    status: str
    minutes_late: int | None
    reason: str | None


class ChildAttendance(BaseModel):
    academic_year: str | None
    terms: list[AttendanceTerm]
    counts: AttendanceCounts
    rate: float | None
    #: Days not marked present, newest first.
    days: list[AttendanceDay]
    #: Lesson registers are in use; then the term's lessons per subject and
    #: the lessons not marked present (newest first).
    lessons_in_use: bool = False
    lessons_term: str | None = None
    lesson_subjects: list[LessonSubject] = []
    missed_lessons: list[MissedLessonOut] = []


class FeeBillOut(BaseModel):
    id: UUID
    number: str
    description: str
    date: dt.date | None
    due_date: dt.date | None
    total: float
    paid: float
    balance: float
    status: str
    overdue: bool


class FeeReceiptOut(BaseModel):
    id: UUID
    number: str
    date: dt.date
    amount: float
    method: str | None
    voided: bool


class ChildFees(BaseModel):
    currency: str
    billed: float
    paid: float
    balance: float
    overdue: float
    bills: list[FeeBillOut]
    receipts: list[FeeReceiptOut]
    #: Paid online but not applied to a bill yet (Phase 10).
    credit_held: float = 0
    #: The school takes payments online.
    pay_online: bool = False


class TimetableCell(BaseModel):
    weekday: int
    period_id: UUID
    subject: str
    teacher: str | None
    room: str | None


class TimetablePeriod(BaseModel):
    id: UUID
    name: str
    start_time: str
    end_time: str
    is_break: bool


class ChildTimetable(BaseModel):
    term: str | None
    class_name: str | None
    weekdays: list[int]
    periods: list[TimetablePeriod]
    cells: list[TimetableCell]
    #: Why the grid is empty, when it is.
    note: str | None = None


class TermDates(BaseModel):
    academic_year: str | None
    terms: list[DateSpan]
    closures: list[DateSpan]


class FamilyAnnouncement(BaseModel):
    id: UUID
    title: str
    body: str
    pinned: bool
    published_at: dt.datetime | None
    audience_text: str
