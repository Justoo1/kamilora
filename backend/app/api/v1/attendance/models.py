"""Attendance — ORM models (tables ``att_*``).

EduTrac kept attendance as one row per student per day with the class and
the teacher on every row. Here the day's register is its own record (one
class, one date, who took it, the term it falls in) with a line per
student, so "has 3A's register been taken today?" is one row, a register
has an audit trail, and a correction is an edit of that register.
"""

import enum

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.db import register_constraint_message
from core.model import BaseModel

#: The longest a student can be marked late, in minutes (a school day).
MAX_MINUTES_LATE = 600


class AttendanceStatus(str, enum.Enum):
    present = "present"
    absent = "absent"
    late = "late"
    excused = "excused"


class AttRegister(Chattered, BaseModel):
    """One class's register for one school day."""

    __tablename__ = "att_registers"
    __chatter_model__ = "att_registers"

    class_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_classes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    date = Column(Date, nullable=False)
    #: The term the date falls in (a register is only taken in term time).
    term_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_terms.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    #: Who first took the register, and when. Corrections are in its
    #: audit trail (and ``updated_at``).
    taken_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    taken_at = Column(DateTime(timezone=True), nullable=False)
    notes = Column(String(500), nullable=True)

    school_class = relationship("SchClass", lazy="joined")
    term = relationship("SchTerm", lazy="joined")
    taken_by = relationship("User", lazy="joined")
    lines = relationship(
        "AttLine",
        back_populates="register",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("class_id", "date", name="uq_att_registers_class_date"),
    )

    @property
    def title(self) -> str:
        """ "Primary 3A — 15 Jan 2026", the register's name on its thread."""
        cls = self.school_class
        day = f"{self.date.day} {self.date:%b %Y}" if self.date else ""
        return f"{cls.name if cls else 'Register'} — {day}"


register_chatter_model(
    AttRegister, app_name="attendance", title_field="title", label="Register"
)


class AttLine(BaseModel):
    """A student's mark on a register."""

    __tablename__ = "att_lines"

    register_id = Column(
        UUID(as_uuid=True),
        ForeignKey("att_registers.id", ondelete="CASCADE"),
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
        Enum(AttendanceStatus, name="att_status", native_enum=True),
        nullable=False,
    )
    minutes_late = Column(SmallInteger, nullable=True)
    reason = Column(String(255), nullable=True)
    # When the student's guardians were emailed about this absence; set once.
    guardian_notified_at = Column(DateTime(timezone=True), nullable=True)

    register = relationship("AttRegister", back_populates="lines")
    student = relationship("SchStudent", lazy="joined")

    __table_args__ = (
        UniqueConstraint(
            "register_id", "student_id", name="uq_att_lines_register_student"
        ),
        CheckConstraint(
            f"minutes_late IS NULL OR (minutes_late >= 0 AND minutes_late <= {MAX_MINUTES_LATE})",
            name="ck_att_lines_minutes_late",
        ),
        CheckConstraint(
            "minutes_late IS NULL OR status = 'late'",
            name="ck_att_lines_minutes_late_status",
        ),
    )


# A school record that registers point at can't be deleted: say why, in the
# school's words, instead of the generic "used by other records".
register_constraint_message(
    "att_registers_class_id_fkey",
    "This class has attendance registers and can't be deleted.",
)
register_constraint_message(
    "att_registers_term_id_fkey",
    "Attendance registers were taken in this term, so it can't be removed.",
)
register_constraint_message(
    "att_lines_student_id_fkey",
    "This student has attendance records and can't be deleted.",
)
register_constraint_message(
    "uq_att_registers_class_date",
    "The register for this class and day has already been taken.",
)
