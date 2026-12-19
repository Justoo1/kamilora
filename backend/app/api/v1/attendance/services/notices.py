"""Absence notices: email the guardians of a student marked absent.

Runs after a register is saved (``registers.save_sheet``), and only for
today's register in the company's time zone: a register entered later for
an earlier day tells nobody, because the news would be stale. Only Absent
counts (Late and Excused send nothing), and only when an administrator has
the "Absence notices to guardians" email switched on
(``core.email_settings.ATTENDANCE_ABSENCE_NOTICES``).

Each guardian contact with an email address gets one email about the
student, one per address (two guardians sharing an address get one email).
The line's ``guardian_notified_at`` is stamped when the email is queued and
never cleared, so a line is notified at most once: saving again, or marking
the student present and then absent again, sends nothing new. A student
with no guardian address is left unstamped (a guardian added later is
emailed at the next save of that day's register) and is named on the
register's audit trail when the absence is first recorded.
"""

import html
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session
from tasks.email import send_email_task

from api.v1.company.models import Company
from api.v1.partners.models import Partner
from api.v1.school.models import SchClass, SchGuardianLink, SchStudent
from api.v1.school.services.common import post_note
from core.email_settings import (
    ATTENDANCE_ABSENCE_NOTICES,
    ATTENDANCE_SKIPPED_LESSONS,
    email_enabled,
)
from core.report_engine import _filter_format_date

from ..models import (
    AttendanceStatus,
    AttLessonLine,
    AttLessonRegister,
    AttLine,
    AttRegister,
)
from .common import today

_log = logging.getLogger(__name__)


@dataclass
class NoticeResult:
    #: Emails queued (one per guardian address per student).
    emails: int = 0
    #: Students whose guardians were emailed.
    students: int = 0


def notices_enabled(db: Session, company_id: UUID) -> bool:
    return email_enabled(ATTENDANCE_ABSENCE_NOTICES, company_id, db=db)


def _day_text(day: date, company: Company | None) -> str:
    """ "Thursday, 01/15/2026": the weekday and the company's date format."""
    fmt = (company.date_format if company else None) or "MM/DD/YYYY"
    tz = company.timezone if company else None
    return f"{day:%A}, {_filter_format_date(day, fmt, tz)}"


def absence_email(
    *,
    student: str,
    class_name: str,
    day_text: str,
    school: str,
    guardians: list[str],
) -> str:
    """The email body. Every value is escaped: names are typed by people."""
    e = html.escape
    greeting = " and ".join(e(name) for name in guardians if name) or (
        "parent or guardian"
    )
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <p>Dear {greeting},</p>
      <p><strong>{e(student)}</strong> ({e(class_name)}) was marked absent from
      school on {e(day_text)}.</p>
      <p>If you think this is a mistake, please contact {e(school)}.</p>
      <p>{e(school)}</p>
    </div>
    """


def guardian_addresses(
    db: Session, student_ids: list[UUID]
) -> dict[UUID, dict[str, tuple[str, list[str]]]]:
    """student → {address (lower-cased): (address, [guardian names])}: each
    active guardian contact with an email, one entry per address."""
    addresses: dict[UUID, dict[str, tuple[str, list[str]]]] = {}
    if not student_ids:
        return addresses
    links = (
        db.query(SchGuardianLink.student_id, Partner.name, Partner.email)
        .join(Partner, Partner.id == SchGuardianLink.partner_id)
        .filter(
            SchGuardianLink.student_id.in_(student_ids),
            Partner.is_active.is_(True),
            Partner.email.isnot(None),
        )
        .order_by(SchGuardianLink.is_primary.desc(), func.lower(Partner.name))
        .all()
    )
    for student_id, name, email in links:
        address = (email or "").strip()
        if not address:
            continue
        per_student = addresses.setdefault(student_id, {})
        entry = per_student.setdefault(address.lower(), (address, []))
        if name and name not in entry[1]:
            entry[1].append(name)
    return addresses


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _names(students: list[SchStudent]) -> str:
    return ", ".join(s.full_name for s in students)


def send_absence_notices(
    db: Session,
    cls: SchClass,
    day: date,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    already_absent: set[UUID],
) -> NoticeResult:
    """Email the guardians of the students absent on ``cls``'s register for
    ``day`` who have not been notified yet. Call after the register is saved
    (committed). ``already_absent`` is who was absent before this save: a
    student with no guardian address is named on the audit trail only when
    their absence is new, not on every later save."""
    result = NoticeResult()
    if day != today(db, company_id) or not notices_enabled(db, company_id):
        return result
    register = (
        db.query(AttRegister)
        .filter(
            AttRegister.company_id == company_id,
            AttRegister.class_id == cls.id,
            AttRegister.date == day,
        )
        .first()
    )
    if register is None:
        return result

    # Lock the unnotified absent lines, so two saves at once can't both email.
    pending = (
        db.query(AttLine.id, AttLine.student_id)
        .filter(
            AttLine.register_id == register.id,
            AttLine.status == AttendanceStatus.absent,
            AttLine.guardian_notified_at.is_(None),
        )
        .with_for_update()
        .all()
    )
    if not pending:
        db.rollback()
        return result
    line_of = {student_id: line_id for line_id, student_id in pending}

    students = (
        db.query(SchStudent)
        .filter(SchStudent.id.in_(line_of))
        .order_by(
            func.lower(SchStudent.last_name),
            func.lower(SchStudent.first_name),
            SchStudent.student_number,
        )
        .all()
    )
    addresses = guardian_addresses(db, list(line_of))

    company = db.get(Company, company_id)
    school = (company.company_name if company else None) or "the school"
    day_text = _day_text(day, company)
    subject_day = _filter_format_date(
        day,
        (company.date_format if company else None) or "MM/DD/YYYY",
        company.timezone if company else None,
    )

    emailed: list[SchStudent] = []
    no_address: list[SchStudent] = []
    now = datetime.now(UTC)
    try:
        for student in students:
            to = addresses.get(student.id)
            if not to:
                if student.id not in already_absent:
                    no_address.append(student)
                continue
            subject = _one_line(
                f"{student.full_name} was absent from school on {subject_day}"
            )
            for address, guardian_names in to.values():
                send_email_task.delay(
                    address,
                    subject,
                    absence_email(
                        student=student.full_name,
                        class_name=cls.name,
                        day_text=day_text,
                        school=school,
                        guardians=guardian_names,
                    ),
                    category=ATTENDANCE_ABSENCE_NOTICES,
                    company_id=str(company_id),
                )
                result.emails += 1
            emailed.append(student)
        if emailed:
            db.query(AttLine).filter(
                AttLine.id.in_([line_of[s.id] for s in emailed])
            ).update({AttLine.guardian_notified_at: now}, synchronize_session=False)
        db.commit()
    except Exception:
        # The register itself is saved; an email that could not be queued
        # leaves its line unstamped, so the next save tries again.
        db.rollback()
        _log.exception("attendance: absence notices for register %s", register.id)
        return NoticeResult()
    result.students = len(emailed)

    parts = []
    if emailed:
        n = len(emailed)
        parts.append(
            f"Absence notice emailed to the guardians of {n} "
            f"{'student' if n == 1 else 'students'}: {_names(emailed)}."
        )
    if no_address:
        parts.append(f"No guardian email address for: {_names(no_address)}.")
    if parts:
        post_note(
            db,
            res_model=AttRegister.__chatter_model__,
            res_id=register.id,
            company_id=company_id,
            actor_id=actor_id,
            body="\n".join(parts),
        )
    return result


# ── Skipped lessons ───────────────────────────────────────────────────────────


def skip_notices_enabled(db: Session, company_id: UUID) -> bool:
    return email_enabled(ATTENDANCE_SKIPPED_LESSONS, company_id, db=db)


def skip_email(
    *,
    student: str,
    class_name: str,
    day_text: str,
    lesson: str,
    school: str,
    guardians: list[str],
) -> str:
    """The email body. Every value is escaped: names are typed by people."""
    e = html.escape
    greeting = " and ".join(e(name) for name in guardians if name) or (
        "parent or guardian"
    )
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <p>Dear {greeting},</p>
      <p><strong>{e(student)}</strong> ({e(class_name)}) was at school on
      {e(day_text)} but was marked absent from {e(lesson)}.</p>
      <p>If you think this is a mistake, please contact {e(school)}.</p>
      <p>{e(school)}</p>
    </div>
    """


def send_skip_notices(
    db: Session, register_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> NoticeResult:
    """Email the guardians of each student marked Absent on today's lesson
    register ``register_id`` whose mark for the day is Present or Late (they
    came to school and missed this lesson). Call after the register is saved
    (committed). A student absent for the day gets the absence notice
    instead; in the "by lesson" mode that is the case when this lesson set
    their day mark. A line is emailed once (``guardian_notified_at``); one
    whose day mark is not Present or Late yet is left for a later save."""
    result = NoticeResult()
    register = db.get(AttLessonRegister, register_id)
    if (
        register is None
        or register.date != today(db, company_id)
        or not skip_notices_enabled(db, company_id)
    ):
        return result
    pending = (
        db.query(AttLessonLine.id, AttLessonLine.student_id)
        .filter(
            AttLessonLine.register_id == register.id,
            AttLessonLine.status == AttendanceStatus.absent,
            AttLessonLine.guardian_notified_at.is_(None),
        )
        .with_for_update()
        .all()
    )
    if not pending:
        db.rollback()
        return result
    at_school = {
        student_id
        for (student_id,) in db.query(AttLine.student_id)
        .join(AttRegister, AttRegister.id == AttLine.register_id)
        .filter(
            AttRegister.company_id == company_id,
            AttRegister.class_id == register.class_id,
            AttRegister.date == register.date,
            AttLine.status.in_((AttendanceStatus.present, AttendanceStatus.late)),
        )
        .all()
    }
    line_of = {sid: lid for lid, sid in pending if sid in at_school}
    if not line_of:
        db.rollback()
        return result

    students = (
        db.query(SchStudent)
        .filter(SchStudent.id.in_(line_of))
        .order_by(
            func.lower(SchStudent.last_name),
            func.lower(SchStudent.first_name),
            SchStudent.student_number,
        )
        .all()
    )
    addresses = guardian_addresses(db, list(line_of))
    company = db.get(Company, company_id)
    school = (company.company_name if company else None) or "the school"
    day_text = _day_text(register.date, company)
    period = register.period
    times = f"{period.start_time:%H:%M}–{period.end_time:%H:%M}"
    lesson = f"{register.subject_name} ({period.name}, {times})"
    class_name = register.school_class.name

    emailed: list[SchStudent] = []
    no_address: list[SchStudent] = []
    now = datetime.now(UTC)
    try:
        for student in students:
            to = addresses.get(student.id)
            if not to:
                no_address.append(student)
                continue
            subject = _one_line(
                f"{student.full_name} missed {register.subject_name} today"
            )
            for address, guardian_names in to.values():
                send_email_task.delay(
                    address,
                    subject,
                    skip_email(
                        student=student.full_name,
                        class_name=class_name,
                        day_text=day_text,
                        lesson=lesson,
                        school=school,
                        guardians=guardian_names,
                    ),
                    category=ATTENDANCE_SKIPPED_LESSONS,
                    company_id=str(company_id),
                )
                result.emails += 1
            emailed.append(student)
        # A student with no address is stamped too: nobody can be told, and
        # the note below says so once.
        done = emailed + no_address
        if done:
            db.query(AttLessonLine).filter(
                AttLessonLine.id.in_([line_of[s.id] for s in done])
            ).update(
                {AttLessonLine.guardian_notified_at: now}, synchronize_session=False
            )
        db.commit()
    except Exception:
        db.rollback()
        _log.exception("attendance: skipped-lesson notices for %s", register_id)
        return NoticeResult()
    result.students = len(emailed)

    parts = []
    if emailed:
        n = len(emailed)
        parts.append(
            f"Skipped-lesson notice emailed to the guardians of {n} "
            f"{'student' if n == 1 else 'students'}: {_names(emailed)}."
        )
    if no_address:
        parts.append(f"No guardian email address for: {_names(no_address)}.")
    if parts:
        post_note(
            db,
            res_model=AttLessonRegister.__chatter_model__,
            res_id=register_id,
            company_id=company_id,
            actor_id=actor_id,
            body="\n".join(parts),
        )
    return result
