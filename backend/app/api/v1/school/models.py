"""School — ORM models (tables ``sch_*``).

Field-by-field origin (EduTrac table → here), and what was merged:

- ``academicYears`` / ``academicTerms`` → ``SchAcademicYear`` / ``SchTerm``.
  EduTrac stored a ``status`` (upcoming/active/completed) that went stale the
  day a year ended; here it is computed from the dates on read. "Current" is
  still a stored flag, because a school decides when to switch years (the new
  year can start before the old one's paperwork is done).
- ``batches`` → ``SchGradeLevel``. A batch was "Primary 1 in 2024/25" with a
  capacity; a grade level is "Primary 1" with an order, and the year comes
  from the class. The order is what promotion uses to suggest the next level.
- ``courses`` → ``SchProgramme`` (General Science, Business…), with
  ``subjectCourses`` as ``sch_programme_subjects``. ``studentCourses`` is not
  a table: a senior high class belongs to one programme, so a student's
  programme is their class's.
- ``subjects`` → ``SchSubject``; ``classSubjects`` → ``SchClassSubject``,
  without EduTrac's year and term columns (the class already belongs to a
  year; a subject's teacher rarely changes between terms, and when it does
  the row is edited).
- ``staff`` → ``SchTeacher``, a link to an ``hr`` employee. Salary, contract,
  leave and documents stay in HR.
- ``students`` → ``SchStudent``. EduTrac's JSON ``guardian``,
  ``contactInfo`` and ``healthInfo`` became columns.
- ``guardians`` + ``guardian_students`` → a ``partners`` contact per guardian
  and ``SchGuardianLink``. A contact can be invoiced, which the fees app
  (Phase 5) needs; the primary guardian is the bill-to contact.
- ``classEnrollments`` + ``studentClassHistory`` → ``SchEnrollment``. Both
  said "this student was in this class"; history added how it ended. One row
  per student per class, with the outcome (promoted, repeated, …) and dates.
- ``schools`` → ``Company`` plus ``SchSettings`` for what a company has no
  column for (school type, motto, school code, region, district).
- ``periods`` / ``timetables`` → ``SchPeriod`` (the school day's bell times)
  and ``SchTimetableSlot`` (one lesson: a class, a term, a weekday and a
  period). A class's grid is saved whole per term; a teacher or a room is in
  one place at a time, which the service checks and two partial unique
  indexes back up.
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
    LargeBinary,
    SmallInteger,
    String,
    Table,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import deferred, relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import Base, BaseModel


class Gender(str, enum.Enum):
    male = "male"
    female = "female"


class StudentStatus(str, enum.Enum):
    """Where the student stands with the school. Anything but ``active`` is a
    student who has left: they keep their record and history, can't be
    enrolled in a class, and their open enrollment ends with them."""

    active = "active"
    graduated = "graduated"
    transferred = "transferred"
    withdrawn = "withdrawn"


class GuardianRelationship(str, enum.Enum):
    father = "father"
    mother = "mother"
    guardian = "guardian"
    grandparent = "grandparent"
    sibling = "sibling"
    other = "other"


class EnrollmentStatus(str, enum.Enum):
    """How a student's time in a class ended, or ``active`` while it lasts.

    - promoted   moved up to the next grade level for the next year
    - repeated   stays at the same grade level for the next year
    - moved      moved to another class in the same year
    - left       left the school (status transferred or withdrawn)
    - completed  finished the school's last grade level (graduated)
    """

    active = "active"
    promoted = "promoted"
    repeated = "repeated"
    moved = "moved"
    left = "left"
    completed = "completed"


# ── Calendar ──────────────────────────────────────────────────────────────────


class SchAcademicYear(BaseModel):
    __tablename__ = "sch_academic_years"

    name = Column(String(64), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    is_current = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    terms = relationship(
        "SchTerm",
        back_populates="academic_year",
        cascade="all, delete-orphan",
        order_by="SchTerm.sequence",
    )

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_sch_academic_years_name"),
        CheckConstraint("end_date > start_date", name="ck_sch_academic_years_dates"),
        Index(
            "uq_sch_academic_years_current",
            "company_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )


class SchTerm(BaseModel):
    """A term (or semester) of an academic year. Terms lie inside their year
    and do not overlap; ``sequence`` is the term number (1, 2, 3)."""

    __tablename__ = "sch_terms"

    academic_year_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_academic_years.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(64), nullable=False)
    sequence = Column(Integer, nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    is_current = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # When a lesson of this term's timetable last changed, and when the term's
    # lessons were last put on teachers' calendars: changed after published
    # means the calendars are out of date.
    timetable_changed_at = Column(DateTime(timezone=True), nullable=True)
    timetable_published_at = Column(DateTime(timezone=True), nullable=True)

    academic_year = relationship("SchAcademicYear", back_populates="terms")

    __table_args__ = (
        UniqueConstraint(
            "academic_year_id", "sequence", name="uq_sch_terms_year_sequence"
        ),
        UniqueConstraint("academic_year_id", "name", name="uq_sch_terms_year_name"),
        CheckConstraint("end_date > start_date", name="ck_sch_terms_dates"),
        CheckConstraint("sequence >= 1", name="ck_sch_terms_sequence"),
        Index(
            "uq_sch_terms_current",
            "company_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )


# ── Curriculum ────────────────────────────────────────────────────────────────


class SchGradeLevel(BaseModel):
    """ "Primary 1", "JHS 2", "Grade 7". ``sequence`` orders them; the next
    level up is the next active one by sequence."""

    __tablename__ = "sch_grade_levels"

    name = Column(String(64), nullable=False)
    sequence = Column(Integer, nullable=False, default=10, server_default="10")
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_sch_grade_levels_name"),
    )


sch_programme_subjects = Table(
    "sch_programme_subjects",
    Base.metadata,
    Column(
        "programme_id",
        UUID(as_uuid=True),
        ForeignKey("sch_programmes.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "subject_id",
        UUID(as_uuid=True),
        ForeignKey("sch_subjects.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class SchSubject(BaseModel):
    __tablename__ = "sch_subjects"

    name = Column(String(128), nullable=False)
    code = Column(String(20), nullable=False)
    description = Column(Text, nullable=True)
    #: Core subjects are taken by every student of a class; electives by some.
    is_core = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    programmes = relationship(
        "SchProgramme", secondary=sch_programme_subjects, back_populates="subjects"
    )

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_sch_subjects_code"),
    )


class SchProgramme(BaseModel):
    """A senior-high programme (General Science, Business, Visual Arts) or any
    other track a school groups classes and subjects into."""

    __tablename__ = "sch_programmes"

    name = Column(String(128), nullable=False)
    code = Column(String(20), nullable=False)
    department = Column(String(128), nullable=True)
    description = Column(Text, nullable=True)
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    subjects = relationship(
        "SchSubject",
        secondary=sch_programme_subjects,
        back_populates="programmes",
        order_by="SchSubject.name",
    )

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_sch_programmes_code"),
    )


# ── People ────────────────────────────────────────────────────────────────────


class SchTeacher(BaseModel):
    """An HR employee who teaches. Everything about them as an employee
    (contract, salary, leave, qualifications) stays in HR."""

    __tablename__ = "sch_teachers"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
    )
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    notes = Column(Text, nullable=True)

    employee = relationship("Employee", lazy="joined")

    __table_args__ = (
        UniqueConstraint("company_id", "employee_id", name="uq_sch_teachers_employee"),
    )

    @property
    def name(self) -> str:
        """The employee's name as HR shows it. Also what the class's audit
        trail prints for "Class teacher: …" (chatter's tracking reads ``name``)."""
        emp = self.employee
        if emp is None:
            return ""
        given = emp.preferred_name or emp.first_name
        return " ".join(p for p in (given, emp.last_name) if p)


class SchStudent(Chattered, BaseModel):
    __tablename__ = "sch_students"
    __chatter_model__ = "sch_students"
    __chatter_track__ = {
        "student_number": "Student number",
        "first_name": "First name",
        "middle_name": "Middle name",
        "last_name": "Last name",
        "gender": "Gender",
        "date_of_birth": "Date of birth",
        "admission_date": "Admission date",
        "status": "Status",
        "left_on": "Left on",
    }

    #: Drawn from the ``sch_student`` sequence when left blank; a school with
    #: its own numbering types it.
    student_number = Column(String(32), nullable=False)
    first_name = Column(String(100), nullable=False)
    middle_name = Column(String(100), nullable=True)
    last_name = Column(String(100), nullable=False)
    gender = Column(Enum(Gender, name="sch_gender", native_enum=True), nullable=True)
    date_of_birth = Column(Date, nullable=True)
    admission_date = Column(Date, nullable=True)
    status = Column(
        Enum(StudentStatus, name="sch_student_status", native_enum=True),
        nullable=False,
        default=StudentStatus.active,
        server_default=StudentStatus.active.value,
    )
    #: The day the student graduated, transferred or withdrew.
    left_on = Column(Date, nullable=True)

    email = Column(String(254), nullable=True)
    phone = Column(String(32), nullable=True)
    address = Column(String(255), nullable=True)
    city = Column(String(100), nullable=True)
    previous_school = Column(String(200), nullable=True)
    #: Allergies, conditions, medication: what a teacher on a trip must know.
    medical_notes = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    #: The student's own sign-in to the school portal (api/v1/portal), when
    #: staff invited them. Leaving school keeps it; the portal then shows
    #: nothing.
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: The photo (``services/photos.py``): the image itself in storage, at
    #: most 800 px, and a 200 px square JPEG kept here so lists, registers and
    #: the offline bundle never go to storage. ``photo_updated_at`` versions
    #: the browser's cached copy.
    photo_backend = Column(String(8), nullable=True)
    photo_key = Column(String(255), nullable=True)
    photo_thumb = deferred(Column(LargeBinary, nullable=True))
    photo_updated_at = Column(DateTime(timezone=True), nullable=True)

    guardian_links = relationship(
        "SchGuardianLink",
        back_populates="student",
        cascade="all, delete-orphan",
        order_by="SchGuardianLink.is_primary.desc()",
    )

    __table_args__ = (
        UniqueConstraint("company_id", "student_number", name="uq_sch_students_number"),
        Index("ix_sch_students_company_last_name", "company_id", "last_name"),
        Index("uq_sch_students_user", "user_id", unique=True),
    )

    @property
    def full_name(self) -> str:
        return " ".join(
            p for p in (self.first_name, self.middle_name, self.last_name) if p
        )


register_chatter_model(
    SchStudent, app_name="school", title_field="full_name", label="Student"
)


class SchGuardianLink(BaseModel):
    """A guardian (a ``partners`` contact) of a student. At most one primary
    guardian per student: the first one called, and the bill-to contact."""

    __tablename__ = "sch_guardian_links"

    student_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_students.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    relationship_type = Column(
        Enum(GuardianRelationship, name="sch_guardian_relationship", native_enum=True),
        nullable=False,
        default=GuardianRelationship.guardian,
    )
    is_primary = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_emergency_contact = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    student = relationship("SchStudent", back_populates="guardian_links")
    partner = relationship("Partner", lazy="joined")

    __table_args__ = (
        UniqueConstraint(
            "student_id", "partner_id", name="uq_sch_guardian_links_student_partner"
        ),
        Index(
            "uq_sch_guardian_links_primary",
            "student_id",
            unique=True,
            postgresql_where=text("is_primary"),
        ),
    )


# ── Classes ───────────────────────────────────────────────────────────────────


class SchClass(Chattered, BaseModel):
    """A class (form, stream, section) for one academic year: "Primary 3A
    2025/26". Next year's Primary 4A is a new class; promotion moves the
    students across and keeps this one as history."""

    __tablename__ = "sch_classes"
    __chatter_model__ = "sch_classes"
    __chatter_track__ = {
        "name": "Name",
        "grade_level_id": "Grade level",
        "programme_id": "Programme",
        "class_teacher_id": "Class teacher",
        "capacity": "Capacity",
        "room": "Room",
    }

    name = Column(String(64), nullable=False)
    academic_year_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_academic_years.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    grade_level_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_grade_levels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    programme_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_programmes.id", ondelete="SET NULL"),
        nullable=True,
    )
    class_teacher_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_teachers.id", ondelete="SET NULL"),
        nullable=True,
    )
    capacity = Column(Integer, nullable=True)
    room = Column(String(64), nullable=True)
    #: The class this one was copied from at year end (next year's Primary 3A
    #: remembers this year's): the timetable copy and the repeat target
    #: follow it.
    previous_class_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_classes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    academic_year = relationship("SchAcademicYear", lazy="joined")
    grade_level = relationship("SchGradeLevel", lazy="joined")
    programme = relationship("SchProgramme", lazy="joined")
    class_teacher = relationship("SchTeacher", lazy="joined")
    subjects = relationship(
        "SchClassSubject", back_populates="school_class", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "academic_year_id", "name", name="uq_sch_classes_year_name"
        ),
        CheckConstraint(
            "capacity IS NULL OR capacity >= 1", name="ck_sch_classes_capacity"
        ),
    )


register_chatter_model(SchClass, app_name="school", title_field="name", label="Class")


class SchClassSubject(BaseModel):
    """A subject taught in a class, and who teaches it there."""

    __tablename__ = "sch_class_subjects"

    class_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_classes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subject_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_subjects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    teacher_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_teachers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    periods_per_week = Column(Integer, nullable=True)
    #: How many of the week's periods are asked for as double periods (two
    #: lessons back to back). The generator tries to give them.
    double_periods = Column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    #: The room its lessons use (a lab, the ICT room); blank = the class's
    #: room. Stored normalised, like a lesson's room.
    room = Column(String(64), nullable=True)

    school_class = relationship("SchClass", back_populates="subjects")
    subject = relationship("SchSubject", lazy="joined")
    teacher = relationship("SchTeacher", lazy="joined")

    __table_args__ = (
        UniqueConstraint("class_id", "subject_id", name="uq_sch_class_subjects"),
        CheckConstraint(
            "periods_per_week IS NULL OR (periods_per_week >= 0 AND periods_per_week <= 60)",
            name="ck_sch_class_subjects_periods",
        ),
        CheckConstraint(
            "double_periods >= 0 AND double_periods <= 30",
            name="ck_sch_class_subjects_doubles",
        ),
    )


class SchStudentSubject(BaseModel):
    """A student taking an elective class subject. A core subject (its
    ``SchSubject.is_core``) is taken by everyone in the class and has no rows
    here; an elective is taken only by the students linked to it. Exams reads
    this to decide who is on a subject's score sheet and report."""

    __tablename__ = "sch_student_subjects"

    student_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_students.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    class_subject_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_class_subjects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    student = relationship("SchStudent", lazy="joined")
    class_subject = relationship("SchClassSubject", lazy="joined")

    __table_args__ = (
        UniqueConstraint(
            "student_id", "class_subject_id", name="uq_sch_student_subjects"
        ),
    )


class SchEnrollment(BaseModel):
    """A student's place in a class. ``academic_year_id`` repeats the class's
    year so the database itself can hold "one active class per student per
    year" (``uq_sch_enrollments_active``)."""

    __tablename__ = "sch_enrollments"

    class_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_classes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    student_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_students.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    academic_year_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_academic_years.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status = Column(
        Enum(EnrollmentStatus, name="sch_enrollment_status", native_enum=True),
        nullable=False,
        default=EnrollmentStatus.active,
        server_default=EnrollmentStatus.active.value,
    )
    enrolled_on = Column(Date, nullable=False)
    ended_on = Column(Date, nullable=True)
    notes = Column(String(500), nullable=True)

    school_class = relationship("SchClass", lazy="joined")
    student = relationship("SchStudent", lazy="joined")

    __table_args__ = (
        UniqueConstraint(
            "class_id", "student_id", name="uq_sch_enrollments_class_student"
        ),
        CheckConstraint(
            "ended_on IS NULL OR ended_on >= enrolled_on",
            name="ck_sch_enrollments_dates",
        ),
        Index(
            "uq_sch_enrollments_active",
            "student_id",
            "academic_year_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )


# ── School profile ────────────────────────────────────────────────────────────


DEFAULT_SCHOOL_DAYS = (0, 1, 2, 3, 4)  # Monday to Friday


class SchSettings(BaseModel):
    """What a school has that a company has no column for. One row per
    company, created on first save."""

    __tablename__ = "sch_settings"

    school_type = Column(String(64), nullable=True)
    school_code = Column(String(32), nullable=True)
    motto = Column(String(200), nullable=True)
    region = Column(String(100), nullable=True)
    district = Column(String(100), nullable=True)
    established_year = Column(Integer, nullable=True)
    # Weekdays the school teaches, 0 = Monday … 6 = Sunday. Timetables use
    # these columns; a register can only be taken on one of them.
    school_days = Column(
        ARRAY(SmallInteger),
        nullable=False,
        default=lambda: list(DEFAULT_SCHOOL_DAYS),
        server_default=text("'{0,1,2,3,4}'"),
    )

    __table_args__ = (UniqueConstraint("company_id", name="uq_sch_settings_company"),)


# ── Timetable ─────────────────────────────────────────────────────────────────


class SchPeriod(BaseModel):
    """A slot of the school day: "Period 1" 08:00–08:40, "Break". Periods
    don't overlap; a break takes no lessons."""

    __tablename__ = "sch_periods"

    name = Column(String(64), nullable=False)
    sequence = Column(Integer, nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    is_break = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_sch_periods_name"),
        UniqueConstraint("company_id", "sequence", name="uq_sch_periods_sequence"),
        CheckConstraint("sequence >= 1", name="ck_sch_periods_sequence"),
        CheckConstraint("end_time > start_time", name="ck_sch_periods_times"),
    )


class SchClosure(BaseModel):
    """Days the whole school is closed: a public holiday, a mid-term break, a
    closure. Both ends count. No register is taken on a closure day, and a
    term's lessons are not put on the Calendar on one."""

    __tablename__ = "sch_closures"

    name = Column(String(120), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    note = Column(String(255), nullable=True)

    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_sch_closures_dates"),
        Index("ix_sch_closures_dates", "company_id", "start_date", "end_date"),
    )


#: The most seats a room can have.
MAX_ROOM_SEATS = 10_000


class SchRoom(BaseModel):
    """A room in the register, with how many it seats (blank = not counted).
    Exam sittings pick rooms from here; classes and lessons still keep their
    room as text, and the room picker offers both."""

    __tablename__ = "sch_rooms"

    name = Column(String(64), nullable=False)
    seats = Column(Integer, nullable=True)
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    notes = Column(String(255), nullable=True)

    __table_args__ = (
        # Stored normalised (trimmed, inner spaces collapsed), so lower() is
        # the whole key, as for a lesson's room.
        Index("uq_sch_rooms_name", "company_id", text("lower(name)"), unique=True),
        CheckConstraint(
            f"seats IS NULL OR (seats >= 1 AND seats <= {MAX_ROOM_SEATS})",
            name="ck_sch_rooms_seats",
        ),
    )


class SchTimetableSlot(BaseModel):
    """One lesson in a class's weekly grid for a term: on ``weekday`` (0 =
    Monday) in ``period``, ``class_subject`` is taught by ``teacher`` in
    ``room``. The teacher starts as the class subject's teacher and the room
    as the class's room; either can differ for one lesson."""

    __tablename__ = "sch_timetable_slots"

    class_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_classes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    term_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_terms.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    weekday = Column(SmallInteger, nullable=False)
    period_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_periods.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    class_subject_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_class_subjects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    teacher_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_teachers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    room = Column(String(64), nullable=True)
    #: Kept where it is when the term's timetable is generated.
    pinned = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    school_class = relationship("SchClass", lazy="joined")
    term = relationship("SchTerm", lazy="joined")
    period = relationship("SchPeriod", lazy="joined")
    class_subject = relationship("SchClassSubject", lazy="joined")
    teacher = relationship("SchTeacher", lazy="joined")

    __table_args__ = (
        UniqueConstraint(
            "class_id",
            "term_id",
            "weekday",
            "period_id",
            name="uq_sch_timetable_slots_cell",
        ),
        CheckConstraint(
            "weekday >= 0 AND weekday <= 6", name="ck_sch_timetable_slots_weekday"
        ),
        # A teacher teaches one class at a time.
        Index(
            "uq_sch_timetable_slots_teacher",
            "term_id",
            "weekday",
            "period_id",
            "teacher_id",
            unique=True,
            postgresql_where=text("teacher_id IS NOT NULL"),
        ),
        # A room holds one class at a time. Rooms are stored normalised
        # (trimmed, inner spaces collapsed), so lower() is the whole key.
        Index(
            "uq_sch_timetable_slots_room",
            "company_id",
            "term_id",
            "weekday",
            "period_id",
            text("lower(room)"),
            unique=True,
            postgresql_where=text("room IS NOT NULL"),
        ),
    )


class SchTeacherUnavailable(BaseModel):
    """A time in the week a teacher can't teach: ``weekday`` (0 = Monday) in
    ``period``. The timetable generator never places their lessons then; a
    lesson placed there by hand is allowed and marked."""

    __tablename__ = "sch_teacher_unavailable"

    teacher_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_teachers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    weekday = Column(SmallInteger, nullable=False)
    period_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_periods.id", ondelete="CASCADE"),
        nullable=False,
    )

    period = relationship("SchPeriod", lazy="joined")

    __table_args__ = (
        UniqueConstraint(
            "teacher_id", "weekday", "period_id", name="uq_sch_teacher_unavailable"
        ),
        CheckConstraint(
            "weekday >= 0 AND weekday <= 6", name="ck_sch_teacher_unavailable_weekday"
        ),
    )


class TimetableRunStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"


class SchTimetableRun(BaseModel):
    """A term's generated timetable, waiting to be accepted or discarded (at
    most one a term). ``fingerprint`` is a hash of what it was made from (the
    term's lessons, the chosen classes' subjects, the teachers' times), so a
    proposal made from a timetable that has since changed can't be accepted.
    ``proposal`` holds the lessons it places (pinned ones stay as they are)
    and ``report`` how well the soft rules were met."""

    __tablename__ = "sch_timetable_runs"

    term_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_terms.id", ondelete="CASCADE"),
        nullable=False,
    )
    class_ids = Column(ARRAY(UUID(as_uuid=True)), nullable=False)
    options = Column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    status = Column(
        Enum(TimetableRunStatus, name="sch_timetable_run_status", native_enum=True),
        nullable=False,
        default=TimetableRunStatus.queued,
    )
    requested_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    fingerprint = Column(String(64), nullable=False)
    proposal = Column(JSONB, nullable=True)
    report = Column(JSONB, nullable=True)
    error = Column(Text, nullable=True)

    term = relationship("SchTerm", lazy="joined")

    __table_args__ = (UniqueConstraint("term_id", name="uq_sch_timetable_runs_term"),)
