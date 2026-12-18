"""Exams — request and response schemas (the API contract).

Text is trimmed and whitespace-only is empty; lengths match the columns
(CB-10). Marks in requests are Decimals with at most 2 decimal places
(CB-09: refused, not rounded); marks in responses are floats, already
rounded the way they print (scores 2 dp, class/exam/total 1 dp, averages
2 dp). Rules that need the database (a score above the assessment's
maximum, a student not on the subject, a locked term) are the service's,
reported row by row.
"""

import datetime as dt
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from core.validators import FieldValueError, clean_text

from .models import (
    MAX_MARKS,
    CommentKind,
    Component,
    ReportStatus,
    ScoreStatus,
    TimetableStatus,
)

Marks = Annotated[Decimal, Field(ge=0, le=MAX_MARKS, decimal_places=2)]
Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)]


def _clean(value):
    return clean_text(value) if isinstance(value, str) else value


class Ref(BaseModel):
    id: UUID
    name: str


class BulkIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class BulkDeleteFailure(BaseModel):
    id: UUID
    label: str
    reason: str


class BulkDeleteResult(BaseModel):
    deleted: int
    failed: list[BulkDeleteFailure] = Field(default_factory=list)


# ── Settings ──────────────────────────────────────────────────────────────────


class SettingsOut(BaseModel):
    class_score_weight: int
    exam_weight: int
    pass_mark: float
    default_scale: Ref | None = None
    report_card_photos: bool = True


class SettingsIn(BaseModel):
    class_score_weight: int = Field(ge=0, le=100)
    exam_weight: int = Field(ge=0, le=100)
    pass_mark: Percent
    default_scale_id: UUID | None = None
    #: Left out: unchanged.
    report_card_photos: bool | None = None

    @model_validator(mode="after")
    def _weights_sum(self):
        if self.class_score_weight + self.exam_weight != 100:
            raise FieldValueError(
                "exam_weight", "Class score and exam weights must add up to 100."
            )
        return self


# ── Assessment types ──────────────────────────────────────────────────────────


class AssessmentTypeOut(BaseModel):
    id: UUID
    name: str
    component: Component
    sequence: int
    is_active: bool
    #: Assessments of this type (a used type can't be deleted).
    assessment_count: int = 0


class AssessmentTypeIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    component: Component
    sequence: int = Field(10, ge=0, le=9999)
    is_active: bool = True

    _clean_name = field_validator("name", mode="before")(_clean)


class AssessmentTypePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=64)
    component: Component | None = None
    sequence: int | None = Field(None, ge=0, le=9999)
    is_active: bool | None = None

    _clean_name = field_validator("name", mode="before")(_clean)


# ── Grading scales ────────────────────────────────────────────────────────────


class BandIn(BaseModel):
    grade: str = Field(min_length=1, max_length=8)
    #: The band runs from here up to the next band's minimum (top band: 100).
    min_score: Percent
    interpretation: str | None = Field(None, max_length=64)
    points: Decimal | None = Field(None, ge=0, le=100, decimal_places=1)

    _clean_text = field_validator("grade", "interpretation", mode="before")(_clean)


class BandOut(BaseModel):
    id: UUID
    grade: str
    min_score: float
    #: The band's top as printed: the next band's minimum less 0.01, or 100.
    max_score: float
    interpretation: str | None = None
    points: float | None = None


class ScaleIn(BaseModel):
    """A whole scale, saved at once (bands, grade levels, aggregate)."""

    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(None, max_length=255)
    bands: list[BandIn] = Field(min_length=1, max_length=30)
    grade_level_ids: list[UUID] = Field(default_factory=list, max_length=100)
    show_aggregate: bool = False
    #: Subjects always counted in the aggregate (e.g. the four core subjects).
    aggregate_subject_ids: list[UUID] = Field(default_factory=list, max_length=30)
    #: How many of the student's other subjects, best first, are added.
    aggregate_best_of: int = Field(0, ge=0, le=20)
    #: Make this the school's default scale.
    is_default: bool = False

    _clean_text = field_validator("name", "description", mode="before")(_clean)


class ScaleListItem(BaseModel):
    id: UUID
    name: str
    description: str | None = None
    bands: list[BandOut]
    grade_levels: list[Ref]
    is_default: bool
    show_aggregate: bool


class ScaleOut(ScaleListItem):
    aggregate_subjects: list[Ref]
    aggregate_best_of: int


# ── Comment bank ──────────────────────────────────────────────────────────────


class CommentTemplateOut(BaseModel):
    id: UUID
    kind: CommentKind
    min_average: float
    max_average: float
    body: str
    is_active: bool


class CommentTemplateIn(BaseModel):
    kind: CommentKind
    min_average: Percent
    max_average: Percent
    body: str = Field(min_length=1, max_length=500)
    is_active: bool = True

    _clean_body = field_validator("body", mode="before")(_clean)

    @model_validator(mode="after")
    def _order(self):
        if self.max_average < self.min_average:
            raise FieldValueError(
                "max_average", "Highest average must be at least the lowest average."
            )
        return self


class CommentTemplatePatch(BaseModel):
    kind: CommentKind | None = None
    min_average: Percent | None = None
    max_average: Percent | None = None
    body: str | None = Field(None, min_length=1, max_length=500)
    is_active: bool | None = None

    _clean_body = field_validator("body", mode="before")(_clean)


# ── Class subjects (pickers) ──────────────────────────────────────────────────


class ClassSubjectOption(BaseModel):
    id: UUID
    #: "Primary 3A · Mathematics", for pickers.
    name: str
    school_class: Ref
    subject: Ref
    academic_year: Ref
    teacher: Ref | None = None
    is_elective: bool
    #: Whether the caller may set assessments and enter scores for it.
    can_score: bool


# ── Assessments ───────────────────────────────────────────────────────────────


class AssessmentIn(BaseModel):
    class_subject_id: UUID
    term_id: UUID
    type_id: UUID
    name: str = Field(min_length=1, max_length=100)
    date: dt.date | None = None
    max_marks: Annotated[Decimal, Field(gt=0, le=MAX_MARKS, decimal_places=2)]
    description: str | None = Field(None, max_length=500)

    _clean_text = field_validator("name", "description", mode="before")(_clean)


class AssessmentPatch(BaseModel):
    """The class subject and term can't change (scores belong to them)."""

    type_id: UUID | None = None
    name: str | None = Field(None, min_length=1, max_length=100)
    date: dt.date | None = None
    max_marks: (
        Annotated[Decimal, Field(gt=0, le=MAX_MARKS, decimal_places=2)] | None
    ) = None
    description: str | None = Field(None, max_length=500)

    _clean_text = field_validator("name", "description", mode="before")(_clean)


class AssessmentOut(BaseModel):
    id: UUID
    name: str
    school_class: Ref
    class_subject_id: UUID
    subject: Ref
    term: Ref
    academic_year: Ref
    type: Ref
    component: Component
    date: dt.date | None = None
    max_marks: float
    description: str | None = None
    teacher: Ref | None = None
    #: Scores entered (any status) and students who should have one.
    scores_entered: int
    scores_expected: int
    #: The class's term reports are published: scores and the assessment
    #: are read-only until they are reopened.
    locked: bool
    #: Whether the caller may edit it and its scores.
    can_edit: bool
    created_at: dt.datetime | None = None
    updated_at: dt.datetime | None = None


# ── Score sheet: one class subject, one term ──────────────────────────────────


class SheetColumn(BaseModel):
    id: UUID
    name: str
    type: Ref
    component: Component
    max_marks: float
    date: dt.date | None = None


class ScoreCell(BaseModel):
    status: ScoreStatus
    score: float | None = None
    remark: str | None = None


class SubjectResult(BaseModel):
    """A student's result in one subject for a term."""

    #: None when that part has nothing counted yet.
    class_score: float | None = None
    exam_score: float | None = None
    total: float | None = None
    grade: str | None = None
    interpretation: str | None = None
    points: float | None = None
    #: Position in the class for this subject (1, 2, 2, 4…).
    position: int | None = None
    #: Assessments without a score for this student.
    missing: int = 0


class SheetStudent(BaseModel):
    id: UUID
    student_number: str
    full_name: str
    #: False for a student who has scores here but is no longer in the class
    #: (or no longer takes the elective). Shown, read-only.
    in_class: bool = True
    #: assessment id → the student's score on it (absent from the map: not
    #: entered yet).
    scores: dict[UUID, ScoreCell] = Field(default_factory=dict)
    result: SubjectResult


class ScoreConflict(BaseModel):
    """A cell that was not saved because it changed on the server first."""

    assessment_id: UUID
    assessment_name: str
    student_id: UUID
    student_name: str
    #: What the sender wanted (None: cleared) and what is stored now.
    yours: ScoreCell | None = None
    theirs: ScoreCell | None = None


class Sheet(BaseModel):
    class_subject_id: UUID
    school_class: Ref
    subject: Ref
    term: Ref
    academic_year: Ref
    teacher: Ref | None = None
    is_elective: bool
    class_score_weight: int
    exam_weight: int
    scale: Ref | None = None
    assessments: list[SheetColumn]
    students: list[SheetStudent]
    locked: bool
    #: Whether the caller may enter scores (and why not, when not).
    can_edit: bool
    read_only_reason: str | None = None
    #: On a save only: how many cells were written, the cells left alone
    #: because somebody else changed them first, and (from an offline
    #: device) the cells left out because they are no longer on the sheet.
    saved: int = 0
    conflicts: list[ScoreConflict] = Field(default_factory=list)
    dropped: list[str] = Field(default_factory=list)


class ScoreIn(BaseModel):
    assessment_id: UUID
    student_id: UUID
    #: None clears the score (back to "not entered").
    status: ScoreStatus | None = None
    score: Marks | None = None
    remark: str | None = Field(None, max_length=255)
    #: The cell as the sender saw it before changing it (None: not entered).
    #: Read only when the save says ``check_base``.
    base: ScoreCell | None = None

    _clean_remark = field_validator("remark", mode="before")(_clean)

    @model_validator(mode="after")
    def _status_and_score(self):
        if self.status == ScoreStatus.scored and self.score is None:
            raise FieldValueError("score", "Score is required.")
        if self.status != ScoreStatus.scored and self.score is not None:
            raise FieldValueError(
                "score", "An absent, exempt or cleared score has no marks."
            )
        return self


class SheetSave(BaseModel):
    """Only the cells that changed; the others are left as they are."""

    scores: list[ScoreIn] = Field(min_length=1, max_length=20000)
    #: Compare each cell's ``base`` with what is stored: a cell somebody else
    #: changed in between is not written and comes back in ``conflicts``; the
    #: others are saved. Off, every cell sent is written.
    check_base: bool = False
    #: Set by a device that entered the scores with no connection: when.
    #: Cells for a student or an assessment no longer on the sheet are left
    #: out (and named in ``dropped``) instead of refusing the whole save.
    recorded_at: dt.datetime | None = None


class ImportRow(BaseModel):
    row_number: int
    student_number: str = ""
    label: str = ""
    #: "update" (has changes), "unchanged" or "error".
    action: str
    changes: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ImportOutcome(BaseModel):
    total_rows: int
    updated: int
    unchanged: int
    error_count: int
    #: Problems with the file itself (unknown columns, wrong subject…).
    file_errors: list[str] = Field(default_factory=list)
    rows: list[ImportRow]


# ── Results ───────────────────────────────────────────────────────────────────


class BroadsheetSubject(BaseModel):
    class_subject_id: UUID
    subject: Ref
    code: str
    is_elective: bool


class BroadsheetStudent(BaseModel):
    id: UUID
    student_number: str
    full_name: str
    #: class subject id → result; missing key: the student doesn't take it.
    subjects: dict[UUID, SubjectResult]
    subjects_taken: int
    #: Sum of the subject totals, the average of them, and the position by
    #: average (None while the student has no result).
    total: float | None = None
    average: float | None = None
    position: int | None = None
    aggregate: int | None = None
    #: Why there is no aggregate, when the scale shows one.
    aggregate_note: str | None = None
    subjects_passed: int = 0
    missing: int = 0


class Broadsheet(BaseModel):
    school_class: Ref
    term: Ref
    academic_year: Ref
    grade_level: Ref
    scale: Ref | None = None
    show_aggregate: bool
    class_score_weight: int
    exam_weight: int
    pass_mark: float
    subjects: list[BroadsheetSubject]
    students: list[BroadsheetStudent]
    #: Scores not entered yet, all subjects together.
    missing_scores: int
    #: The figures shown are the published ones (frozen), not live.
    published: bool
    report_set_id: UUID | None = None


class StudentTermSubject(BaseModel):
    subject: Ref
    result: SubjectResult


class StudentTermResult(BaseModel):
    term: Ref
    academic_year: Ref
    school_class: Ref
    report_set_id: UUID | None = None
    report_id: UUID | None = None
    report_status: ReportStatus | None = None
    subjects: list[StudentTermSubject]
    total: float | None = None
    average: float | None = None
    position: int | None = None
    out_of: int
    aggregate: int | None = None


class StudentResults(BaseModel):
    student: Ref
    student_number: str
    academic_year: Ref | None = None
    terms: list[StudentTermResult]


# ── Term reports ──────────────────────────────────────────────────────────────


class ReportSetCreate(BaseModel):
    class_id: UUID
    term_id: UUID


class ReportSetBulkCreate(BaseModel):
    """Draft reports for every class of the term's year that has none."""

    term_id: UUID


class BulkCreated(BaseModel):
    created: int


class ReportSetListItem(BaseModel):
    id: UUID
    school_class: Ref
    term: Ref
    academic_year: Ref
    status: ReportStatus
    students: int
    #: Reports with the class teacher's comment written.
    comments_written: int
    published_at: dt.datetime | None = None
    published_by: Ref | None = None


class StudentReportRow(BaseModel):
    id: UUID
    student: Ref
    student_number: str
    #: False for a report kept for a student no longer in the class.
    in_class: bool = True
    total: float | None = None
    average: float | None = None
    position: int | None = None
    aggregate: int | None = None
    conduct: str | None = None
    attitude: str | None = None
    interest: str | None = None
    class_teacher_comment: str | None = None
    head_comment: str | None = None
    emailed_at: dt.datetime | None = None


class ReportSetOut(BaseModel):
    id: UUID
    school_class: Ref
    term: Ref
    academic_year: Ref
    class_teacher: Ref | None = None
    status: ReportStatus
    published_at: dt.datetime | None = None
    published_by: Ref | None = None
    next_term_begins: dt.date | None = None
    #: The year's last term: reports show the promotion outcome.
    is_last_term: bool
    reports: list[StudentReportRow]
    #: What stops publishing (scores not entered, …); empty = can publish.
    publish_problems: list[str]
    can_edit_comments: bool
    can_edit_head_comment: bool
    can_publish: bool
    #: "Report cards to guardians" email is switched on.
    emails_enabled: bool


class StudentReportPatch(BaseModel):
    conduct: str | None = Field(None, max_length=100)
    attitude: str | None = Field(None, max_length=100)
    interest: str | None = Field(None, max_length=100)
    class_teacher_comment: str | None = Field(None, max_length=500)
    head_comment: str | None = Field(None, max_length=500)

    _clean_text = field_validator(
        "conduct",
        "attitude",
        "interest",
        "class_teacher_comment",
        "head_comment",
        mode="before",
    )(_clean)


class FillComments(BaseModel):
    kind: CommentKind
    #: Replace comments already written (default: fill only empty ones).
    overwrite: bool = False


class FillResult(BaseModel):
    filled: int
    #: Reports with no matching template for their average.
    no_template: int
    report_set: ReportSetOut


class ReopenIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)

    _clean_reason = field_validator("reason", mode="before")(_clean)


class EmailResult(BaseModel):
    #: Report cards queued for emailing, and students without an address.
    queued: int
    no_address: int


# ── Dashboard ─────────────────────────────────────────────────────────────────


class DashboardClass(BaseModel):
    school_class: Ref
    grade_level: Ref
    subjects: int
    assessments: int
    scores_entered: int
    scores_expected: int
    report_set_id: UUID | None = None
    report_status: ReportStatus | None = None


class DashboardSubject(BaseModel):
    """One of the caller's own class subjects this term."""

    class_subject_id: UUID
    name: str
    assessments: int
    scores_entered: int
    scores_expected: int
    locked: bool


class Dashboard(BaseModel):
    term: Ref | None = None
    academic_year: Ref | None = None
    term_start: dt.date | None = None
    term_end: dt.date | None = None
    classes: list[DashboardClass]
    my_subjects: list[DashboardSubject]
    reports_published: int
    reports_total: int


# ── Exam timetables ───────────────────────────────────────────────────────────


class TimetableIn(BaseModel):
    term_id: UUID
    name: str = Field(max_length=100)
    start_date: dt.date
    end_date: dt.date
    assessment_type_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=500)

    _c = field_validator("name", "notes", mode="before")(_clean)

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        if not v:
            raise ValueError("Name is required.")
        return " ".join(v.split())

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date < self.start_date:
            raise FieldValueError(
                "end_date", "End date must be on or after Start date."
            )
        return self


class TimetablePatch(BaseModel):
    """The term stays: make a new timetable for another term."""

    name: str | None = Field(default=None, max_length=100)
    start_date: dt.date | None = None
    end_date: dt.date | None = None
    assessment_type_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=500)

    _c = field_validator("name", "notes", mode="before")(_clean)


class TimetableListItem(BaseModel):
    id: UUID
    name: str
    term: Ref
    academic_year: Ref
    start_date: dt.date
    end_date: dt.date
    status: TimetableStatus
    assessment_type: Ref | None = None
    sittings: int
    classes: int
    needs_publish: bool
    published_at: dt.datetime | None = None
    created_at: dt.datetime
    updated_at: dt.datetime | None = None


class SittingClassIn(BaseModel):
    class_id: UUID
    assessment_id: UUID | None = None
    room_id: UUID | None = None


class InvigilatorIn(BaseModel):
    teacher_id: UUID
    #: Blank: across the sitting, every room.
    room_id: UUID | None = None


class SittingIn(BaseModel):
    subject_id: UUID
    paper: str | None = Field(default=None, max_length=64)
    date: dt.date
    start_time: dt.time
    end_time: dt.time
    notes: str | None = Field(default=None, max_length=255)
    classes: list[SittingClassIn] = Field(default_factory=list, max_length=200)
    invigilators: list[InvigilatorIn] = Field(default_factory=list, max_length=200)

    _c = field_validator("paper", "notes", mode="before")(_clean)

    @model_validator(mode="after")
    def _times(self):
        if self.end_time <= self.start_time:
            raise FieldValueError("end_time", "End time must be after Start time.")
        if not self.classes:
            raise FieldValueError("classes", "Add at least one class.")
        return self


class RoomRef(BaseModel):
    id: UUID
    name: str
    seats: int | None = None


class SittingClassOut(BaseModel):
    school_class: Ref
    class_subject_id: UUID
    assessment: Ref | None = None
    room: RoomRef | None = None
    #: The students who write it (an elective's takers only).
    students: int


class InvigilatorOut(BaseModel):
    teacher: Ref
    room: RoomRef | None = None
    #: A teacher with no sign-in can't have it on their calendar.
    has_user: bool


class SittingRoomOut(BaseModel):
    room: RoomRef
    classes: list[str]
    students: int
    invigilators: list[str]


class SittingOut(BaseModel):
    id: UUID
    subject: Ref
    paper: str | None = None
    label: str
    date: dt.date
    start_time: str
    end_time: str
    notes: str | None = None
    classes: list[SittingClassOut]
    invigilators: list[InvigilatorOut]
    rooms: list[SittingRoomOut]
    warnings: list[str] = []


class TimetableOut(TimetableListItem):
    notes: str | None = None
    published_by: str | None = None
    sitting_list: list[SittingOut]
    warnings: int
    can_schedule: bool
    #: The portal is on, so publishing can tell families.
    portal_on: bool


class ClassAssessmentOption(BaseModel):
    id: UUID
    name: str
    type: Ref


class SittingClassOption(BaseModel):
    """A class of the term's year taught the subject, for the sitting form."""

    class_id: UUID
    class_name: str
    grade_level: str | None = None
    class_subject_id: UUID
    is_elective: bool
    students: int
    #: The register room matching the class's home room, if any.
    home_room_id: UUID | None = None
    assessments: list[ClassAssessmentOption]
    #: The assessment linked on save when none is picked.
    default_assessment_id: UUID | None = None


class PublishIn(BaseModel):
    """``announce``: also post a portal announcement to the classes'
    families (guardians and students)."""

    announce: bool = False
    title: str | None = Field(default=None, max_length=200)
    message: str | None = Field(default=None, max_length=5000)

    _c = field_validator("title", "message", mode="before")(_clean)

    @model_validator(mode="after")
    def _announce(self):
        if self.announce:
            if not self.title:
                raise FieldValueError("title", "Title is required.")
            if not self.message:
                raise FieldValueError("message", "Message is required.")
        return self


class PublishSkip(BaseModel):
    teacher: str
    reason: str


class PublishResult(BaseModel):
    timetable: TimetableOut
    sittings: int
    events_created: int
    invigilators: int
    skipped: list[PublishSkip] = []
    #: The announcement posted to the families, when asked for.
    announcement_id: UUID | None = None
    announcement_note: str | None = None


class AssessmentsCreated(BaseModel):
    created: int
    linked: int
    skipped: list[str] = []


class FamilyExamSitting(BaseModel):
    date: dt.date
    start_time: str
    end_time: str
    subject: str
    paper: str | None = None
    room: str | None = None


class FamilyExamTimetable(BaseModel):
    id: UUID
    name: str
    term: str
    start_date: dt.date
    end_date: dt.date
    sittings: list[FamilyExamSitting]
