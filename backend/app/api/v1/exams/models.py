"""Exams — ORM models (tables ``exm_*``).

EduTrac (field by field, and what changed):

- ``exam_configurations`` → ``ExmSettings`` (class score and exam score
  weights, pass mark). ``examPercentageConfigs`` was never read: dropped.
- ``exam_types`` → ``ExmAssessmentType``. EduTrac guessed which exams were
  "the exam" by matching names ("end of term", "final"); here each type says
  whether it counts towards the class score or the exam score.
- ``exam_periods`` → dropped. A period was a label for a term; the term is
  the period.
- ``grade_system`` → ``ExmGradingScale`` with ``ExmGradeBand``. A band holds
  only its lowest score and runs up to the next band's, so a scale has no
  gaps (74.5 always has a grade) and no overlaps. A grade level uses one
  scale (``ExmScaleGradeLevel``), others the school's default.
- ``exams`` → ``ExmAssessment``: one class subject in one term (a class
  test, a project, the end-of-term paper) with its maximum marks.
- ``exam_students`` + ``exam_scores`` → ``ExmScore``: who sat it is who has
  a score; Absent and Exempt are statuses of the score.
- ``term_reports`` + ``term_report_details`` + ``termResults`` →
  ``ExmReportSet`` (a class's reports for a term: draft or published) and
  ``ExmStudentReport`` (one student's comments, and the figures frozen when
  published). Results are computed from the scores, not stored per subject,
  until publishing freezes them.
- The comment bank was six hard-coded bands in EduTrac's frontend; here it
  is ``ExmCommentTemplate``, edited by the school.
"""

import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Table,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.db import register_constraint_message
from core.model import Base, BaseModel

#: The most marks an assessment can be out of.
MAX_MARKS = 1000


class Component(str, enum.Enum):
    """The part of a subject's result an assessment type counts towards."""

    class_score = "class_score"
    exam = "exam"


class ScoreStatus(str, enum.Enum):
    """``scored`` has a mark; ``absent`` counts as 0; ``exempt`` is left out
    of the student's result for that subject."""

    scored = "scored"
    absent = "absent"
    exempt = "exempt"


class ReportStatus(str, enum.Enum):
    draft = "draft"
    published = "published"


class CommentKind(str, enum.Enum):
    class_teacher = "class_teacher"
    head = "head"


class TimetableStatus(str, enum.Enum):
    """A draft is seen by staff only; a published timetable is on the
    invigilators' calendars and in the portal."""

    draft = "draft"
    published = "published"


# ── Configuration ─────────────────────────────────────────────────────────────


class ExmSettings(BaseModel):
    """One row per company, created on first read with the usual 30/70."""

    __tablename__ = "exm_settings"

    class_score_weight = Column(
        SmallInteger, nullable=False, default=30, server_default="30"
    )
    exam_weight = Column(SmallInteger, nullable=False, default=70, server_default="70")
    pass_mark = Column(Numeric(5, 2), nullable=False, default=50, server_default="50")
    default_scale_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exm_grading_scales.id", ondelete="SET NULL"),
        nullable=True,
    )

    #: Print the student's School photo on report cards.
    report_card_photos = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    default_scale = relationship("ExmGradingScale", lazy="joined")

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_exm_settings_company"),
        CheckConstraint(
            "class_score_weight >= 0 AND exam_weight >= 0 "
            "AND class_score_weight + exam_weight = 100",
            name="ck_exm_settings_weights",
        ),
        CheckConstraint(
            "pass_mark >= 0 AND pass_mark <= 100", name="ck_exm_settings_pass_mark"
        ),
    )


class ExmAssessmentType(BaseModel):
    """ "Class test", "Project", "End of term"."""

    __tablename__ = "exm_assessment_types"

    name = Column(String(64), nullable=False)
    component = Column(
        Enum(Component, name="exm_component", native_enum=True), nullable=False
    )
    sequence = Column(Integer, nullable=False, default=10, server_default="10")
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    __table_args__ = (
        Index(
            "uq_exm_assessment_types_name",
            "company_id",
            text("lower(name)"),
            unique=True,
        ),
    )


exm_scale_aggregate_subjects = Table(
    "exm_scale_aggregate_subjects",
    Base.metadata,
    Column(
        "scale_id",
        UUID(as_uuid=True),
        ForeignKey("exm_grading_scales.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "subject_id",
        UUID(as_uuid=True),
        ForeignKey("sch_subjects.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class ExmGradingScale(Chattered, BaseModel):
    """A set of grade bands. With ``show_aggregate``, a report adds up the
    points of ``aggregate_subjects`` and of the best ``aggregate_best_of``
    other subjects (fewest points), Ghana's BECE/WASSCE aggregate: lower is
    better."""

    __tablename__ = "exm_grading_scales"
    __chatter_model__ = "exm_grading_scales"
    __chatter_track__ = {
        "name": "Name",
        "show_aggregate": "Show aggregate",
        "aggregate_best_of": "Best other subjects counted",
    }

    name = Column(String(64), nullable=False)
    description = Column(String(255), nullable=True)
    show_aggregate = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    aggregate_best_of = Column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )

    bands = relationship(
        "ExmGradeBand",
        back_populates="scale",
        cascade="all, delete-orphan",
        order_by="ExmGradeBand.min_score.desc()",
    )
    aggregate_subjects = relationship(
        "SchSubject", secondary=exm_scale_aggregate_subjects, order_by="SchSubject.name"
    )
    grade_level_links = relationship(
        "ExmScaleGradeLevel", back_populates="scale", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index(
            "uq_exm_grading_scales_name", "company_id", text("lower(name)"), unique=True
        ),
        CheckConstraint(
            "aggregate_best_of >= 0 AND aggregate_best_of <= 20",
            name="ck_exm_grading_scales_best_of",
        ),
    )


register_chatter_model(
    ExmGradingScale, app_name="exams", title_field="name", label="Grading scale"
)


class ExmGradeBand(BaseModel):
    """A grade from ``min_score`` up to the next band's ``min_score`` (the top
    band up to 100). One band of each scale starts at 0."""

    __tablename__ = "exm_grade_bands"

    scale_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exm_grading_scales.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    grade = Column(String(8), nullable=False)
    min_score = Column(Numeric(5, 2), nullable=False)
    interpretation = Column(String(64), nullable=True)
    points = Column(Numeric(4, 1), nullable=True)

    scale = relationship("ExmGradingScale", back_populates="bands")

    __table_args__ = (
        UniqueConstraint("scale_id", "min_score", name="uq_exm_grade_bands_min"),
        Index(
            "uq_exm_grade_bands_grade", "scale_id", text("lower(grade)"), unique=True
        ),
        CheckConstraint(
            "min_score >= 0 AND min_score < 100", name="ck_exm_grade_bands_min"
        ),
        CheckConstraint(
            "points IS NULL OR (points >= 0 AND points <= 100)",
            name="ck_exm_grade_bands_points",
        ),
    )


class ExmScaleGradeLevel(BaseModel):
    """The scale a grade level's classes are graded on (one per level)."""

    __tablename__ = "exm_scale_grade_levels"

    scale_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exm_grading_scales.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    grade_level_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_grade_levels.id", ondelete="CASCADE"),
        nullable=False,
    )

    scale = relationship("ExmGradingScale", back_populates="grade_level_links")
    grade_level = relationship("SchGradeLevel", lazy="joined")

    __table_args__ = (
        UniqueConstraint("grade_level_id", name="uq_exm_scale_grade_levels_level"),
    )


class ExmCommentTemplate(BaseModel):
    """A comment the class teacher or the head can put on a report whose
    average is between ``min_average`` and ``max_average`` (both included)."""

    __tablename__ = "exm_comment_templates"

    kind = Column(
        Enum(CommentKind, name="exm_comment_kind", native_enum=True), nullable=False
    )
    min_average = Column(Numeric(5, 2), nullable=False)
    max_average = Column(Numeric(5, 2), nullable=False)
    body = Column(String(500), nullable=False)
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    __table_args__ = (
        CheckConstraint(
            "min_average >= 0 AND max_average <= 100 AND max_average >= min_average",
            name="ck_exm_comment_templates_range",
        ),
    )


# ── Assessments and scores ────────────────────────────────────────────────────


class ExmAssessment(Chattered, BaseModel):
    """One assessment of a class subject in a term, out of ``max_marks``.
    ``class_id`` repeats the class subject's class for filters."""

    __tablename__ = "exm_assessments"
    __chatter_model__ = "exm_assessments"
    __chatter_track__ = {
        "name": "Name",
        "type_id": "Type",
        "date": "Date",
        "max_marks": "Out of",
        "description": "Description",
    }

    class_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_classes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    class_subject_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_class_subjects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    term_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_terms.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exm_assessment_types.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name = Column(String(100), nullable=False)
    date = Column(Date, nullable=True)
    max_marks = Column(Numeric(6, 2), nullable=False)
    description = Column(String(500), nullable=True)

    school_class = relationship("SchClass", lazy="joined")
    class_subject = relationship("SchClassSubject", lazy="joined")
    term = relationship("SchTerm", lazy="joined")
    type = relationship("ExmAssessmentType", lazy="joined")
    scores = relationship(
        "ExmScore",
        back_populates="assessment",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        Index(
            "uq_exm_assessments_name",
            "class_subject_id",
            "term_id",
            text("lower(name)"),
            unique=True,
        ),
        Index("ix_exm_assessments_class_term", "class_id", "term_id"),
        CheckConstraint(
            f"max_marks > 0 AND max_marks <= {MAX_MARKS}",
            name="ck_exm_assessments_max_marks",
        ),
    )

    @property
    def title(self) -> str:
        """ "Primary 3A · Mathematics · Class test 1": its name on its thread."""
        cls = self.school_class
        cs = self.class_subject
        subject = cs.subject.name if cs is not None and cs.subject else ""
        return " · ".join(
            p for p in ((cls.name if cls else ""), subject, self.name or "") if p
        )


register_chatter_model(
    ExmAssessment, app_name="exams", title_field="title", label="Assessment"
)


class ExmScore(BaseModel):
    """A student's result on an assessment."""

    __tablename__ = "exm_scores"

    assessment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exm_assessments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_students.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status = Column(
        Enum(ScoreStatus, name="exm_score_status", native_enum=True),
        nullable=False,
        default=ScoreStatus.scored,
    )
    score = Column(Numeric(6, 2), nullable=True)
    remark = Column(String(255), nullable=True)

    assessment = relationship("ExmAssessment", back_populates="scores")

    __table_args__ = (
        UniqueConstraint(
            "assessment_id", "student_id", name="uq_exm_scores_assessment_student"
        ),
        CheckConstraint(
            "(status = 'scored') = (score IS NOT NULL)",
            name="ck_exm_scores_status_score",
        ),
        CheckConstraint(
            f"score IS NULL OR (score >= 0 AND score <= {MAX_MARKS})",
            name="ck_exm_scores_score",
        ),
    )


# ── Term reports ──────────────────────────────────────────────────────────────


class ExmReportSet(Chattered, BaseModel):
    """A class's term reports. Publishing freezes each student's figures and
    locks the class's scores for the term; reopening (with a reason) unlocks
    them."""

    __tablename__ = "exm_report_sets"
    __chatter_model__ = "exm_report_sets"

    class_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_classes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    term_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_terms.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status = Column(
        Enum(ReportStatus, name="exm_report_status", native_enum=True),
        nullable=False,
        default=ReportStatus.draft,
        server_default=ReportStatus.draft.value,
    )
    published_at = Column(DateTime(timezone=True), nullable=True)
    published_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    school_class = relationship("SchClass", lazy="joined")
    term = relationship("SchTerm", lazy="joined")
    published_by = relationship("User", lazy="joined")
    reports = relationship(
        "ExmStudentReport",
        back_populates="report_set",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("class_id", "term_id", name="uq_exm_report_sets_class_term"),
    )

    @property
    def title(self) -> str:
        """ "Primary 3A — Term 1 (2025/26)"."""
        cls = self.school_class
        term = self.term
        year = (
            term.academic_year.name if term is not None and term.academic_year else ""
        )
        when = f"{term.name} ({year})" if term is not None else ""
        return f"{cls.name if cls else 'Class'} — {when}".strip(" —")


register_chatter_model(
    ExmReportSet, app_name="exams", title_field="title", label="Term reports"
)


class ExmStudentReport(BaseModel):
    """One student's report in a report set: what people write on it, and,
    once published, the figures as they were (``snapshot``)."""

    __tablename__ = "exm_student_reports"

    report_set_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exm_report_sets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_students.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    conduct = Column(String(100), nullable=True)
    attitude = Column(String(100), nullable=True)
    interest = Column(String(100), nullable=True)
    class_teacher_comment = Column(String(500), nullable=True)
    head_comment = Column(String(500), nullable=True)
    #: The student's results as published (subjects, totals, position,
    #: aggregate, attendance); NULL while the set is a draft.
    snapshot = Column(JSONB(none_as_null=True), nullable=True)
    #: When the report card was emailed to the guardians; set once.
    emailed_at = Column(DateTime(timezone=True), nullable=True)

    report_set = relationship("ExmReportSet", back_populates="reports")
    student = relationship("SchStudent", lazy="joined")

    __table_args__ = (
        UniqueConstraint(
            "report_set_id", "student_id", name="uq_exm_student_reports_set_student"
        ),
    )


# Records other modules' rows point at can't be deleted: say why.
register_constraint_message(
    "exm_assessments_class_subject_id_fkey",
    "This subject has assessments in Exams, so it can't be taken off the class.",
)
register_constraint_message(
    "exm_assessments_class_id_fkey",
    "This class has assessments in Exams and can't be deleted.",
)
register_constraint_message(
    "exm_assessments_term_id_fkey",
    "Assessments were set in this term, so it can't be removed.",
)
register_constraint_message(
    "exm_scores_student_id_fkey",
    "This student has exam scores and can't be deleted.",
)
# ── Exam timetables ───────────────────────────────────────────────────────────


class ExmTimetable(Chattered, BaseModel):
    """A term's exam timetable ("End of term examinations"): its sittings run
    from ``start_date`` to ``end_date``. ``assessment_type`` is the type its
    papers are marked under, used to link each class to its assessment."""

    __tablename__ = "exm_timetables"
    __chatter_model__ = "exm_timetables"
    __chatter_track__ = {
        "name": "Name",
        "start_date": "Starts",
        "end_date": "Ends",
        "assessment_type_id": "Assessment type",
        "notes": "Notes",
    }

    term_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_terms.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name = Column(String(100), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    assessment_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exm_assessment_types.id", ondelete="SET NULL"),
        nullable=True,
    )
    status = Column(
        Enum(TimetableStatus, name="exm_timetable_status", native_enum=True),
        nullable=False,
        default=TimetableStatus.draft,
        server_default=TimetableStatus.draft.value,
    )
    published_at = Column(DateTime(timezone=True), nullable=True)
    published_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: A sitting changed after the last publish: the calendars are behind.
    needs_publish = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    notes = Column(String(500), nullable=True)

    term = relationship("SchTerm", lazy="joined")
    assessment_type = relationship("ExmAssessmentType", lazy="joined")
    published_by = relationship("User", lazy="joined")
    sittings = relationship(
        "ExmSitting",
        back_populates="timetable",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="(ExmSitting.date, ExmSitting.start_time)",
    )

    __table_args__ = (
        Index(
            "uq_exm_timetables_name",
            "term_id",
            text("lower(name)"),
            unique=True,
        ),
        CheckConstraint("end_date >= start_date", name="ck_exm_timetables_dates"),
    )

    @property
    def title(self) -> str:
        """ "End of term examinations — Term 1 (2025/26)"."""
        term = self.term
        if term is None:
            return self.name or ""
        year = term.academic_year.name if term.academic_year else ""
        return f"{self.name} — {term.name} ({year})"


register_chatter_model(
    ExmTimetable, app_name="exams", title_field="title", label="Exam timetable"
)


class ExmSitting(BaseModel):
    """One paper on a date from ``start_time`` to ``end_time``, written by
    the classes on its lines, in their rooms, watched by its invigilators."""

    __tablename__ = "exm_sittings"

    timetable_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exm_timetables.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subject_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_subjects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    paper = Column(String(64), nullable=True)
    date = Column(Date, nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    notes = Column(String(255), nullable=True)

    timetable = relationship("ExmTimetable", back_populates="sittings")
    subject = relationship("SchSubject", lazy="joined")
    classes = relationship(
        "ExmSittingClass",
        back_populates="sitting",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )
    invigilators = relationship(
        "ExmSittingInvigilator",
        back_populates="sitting",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )

    __table_args__ = (
        CheckConstraint("end_time > start_time", name="ck_exm_sittings_times"),
        Index("ix_exm_sittings_company_date", "company_id", "date"),
    )

    @property
    def label(self) -> str:
        """ "Mathematics Paper 2"."""
        subject = self.subject.name if self.subject is not None else "Subject"
        return f"{subject} {self.paper}" if self.paper else subject


class ExmSittingClass(BaseModel):
    """A class writing a sitting: its class subject for the paper, the
    assessment the paper counts towards, and its room."""

    __tablename__ = "exm_sitting_classes"

    sitting_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exm_sittings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    class_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_classes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    class_subject_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_class_subjects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    assessment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exm_assessments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_rooms.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    sitting = relationship("ExmSitting", back_populates="classes")
    school_class = relationship("SchClass", lazy="joined")
    class_subject = relationship("SchClassSubject", lazy="joined")
    assessment = relationship("ExmAssessment", lazy="joined")
    room = relationship("SchRoom", lazy="joined")

    __table_args__ = (
        UniqueConstraint("sitting_id", "class_id", name="uq_exm_sitting_classes_class"),
    )


class ExmSittingInvigilator(BaseModel):
    """A teacher watching a sitting, in one of its rooms or across it."""

    __tablename__ = "exm_sitting_invigilators"

    sitting_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exm_sittings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    teacher_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_teachers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_rooms.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    sitting = relationship("ExmSitting", back_populates="invigilators")
    teacher = relationship("SchTeacher", lazy="joined")
    room = relationship("SchRoom", lazy="joined")

    __table_args__ = (
        UniqueConstraint(
            "sitting_id", "teacher_id", name="uq_exm_sitting_invigilators_teacher"
        ),
    )


register_constraint_message(
    "uq_exm_timetables_name", "This term already has an exam timetable with that name."
)
register_constraint_message(
    "ck_exm_timetables_dates", "End date must be on or after Start date."
)
register_constraint_message(
    "ck_exm_sittings_times", "End time must be after Start time."
)
register_constraint_message(
    "exm_timetables_term_id_fkey",
    "This term has exam timetables, so it can't be removed.",
)
register_constraint_message(
    "exm_sittings_subject_id_fkey",
    "This subject is on an exam timetable and can't be deleted.",
)
register_constraint_message(
    "exm_sitting_classes_class_id_fkey",
    "This class is on an exam timetable and can't be deleted.",
)
register_constraint_message(
    "exm_sitting_classes_class_subject_id_fkey",
    "This class subject is on an exam timetable and can't be removed.",
)
register_constraint_message(
    "exm_sitting_invigilators_teacher_id_fkey",
    "This teacher invigilates on an exam timetable and can't be deleted.",
)
register_constraint_message(
    "exm_report_sets_class_id_fkey",
    "This class has term reports and can't be deleted.",
)
register_constraint_message(
    "exm_report_sets_term_id_fkey",
    "Term reports were made for this term, so it can't be removed.",
)
register_constraint_message(
    "exm_student_reports_student_id_fkey",
    "This student has term reports and can't be deleted.",
)
register_constraint_message(
    "exm_assessments_type_id_fkey",
    "This assessment type is used by assessments and can't be deleted. "
    "Make it inactive instead.",
)
register_constraint_message(
    "uq_exm_assessments_name",
    "This subject already has an assessment with that name in the term.",
)
register_constraint_message(
    "uq_exm_report_sets_class_term",
    "This class already has term reports for the term.",
)
register_constraint_message(
    "uq_exm_scale_grade_levels_level",
    "That grade level already uses another grading scale.",
)
