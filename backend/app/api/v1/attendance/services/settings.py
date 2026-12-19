"""Attendance settings (how the school takes the register) and the caller:
what the signed-in user may do, and the teacher records that are theirs."""

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.hr.models import Employee
from api.v1.school.models import SchTeacher
from api.v1.users.models import User
from core.db import safe_commit

from ..models import AttendanceMode, AttSettings
from ..permissions import ATTENDANCE_VERBS
from ..schemas import AttSettingsIn, AttSettingsOut

APP = "attendance"

MODE_LABELS = AttSettings.__chatter_labels__["mode"]


def settings_row(db: Session, company_id: UUID) -> AttSettings:
    """The company's settings, created with the defaults on first read."""
    row = db.query(AttSettings).filter(AttSettings.company_id == company_id).first()
    if row is None:
        row = AttSettings(company_id=company_id, mode=AttendanceMode.daily)
        db.add(row)
        safe_commit(db)
        db.refresh(row)
    return row


def mode_of(db: Session, company_id: UUID) -> AttendanceMode:
    """The mode without creating a row (a read that writes nothing)."""
    mode = (
        db.query(AttSettings.mode).filter(AttSettings.company_id == company_id).scalar()
    )
    return mode or AttendanceMode.daily


def get_settings(db: Session, *, company_id: UUID) -> AttSettingsOut:
    row = settings_row(db, company_id)
    return AttSettingsOut(id=row.id, mode=row.mode)


def update_settings(
    db: Session, data: AttSettingsIn, *, company_id: UUID
) -> AttSettingsOut:
    """Change the mode. The change is tracked on the settings' thread
    (``__chatter_track__``); nothing already taken is rewritten."""
    row = settings_row(db, company_id)
    if row.mode != data.mode:
        row.mode = data.mode
        safe_commit(db)
        db.refresh(row)
    return AttSettingsOut(id=row.id, mode=row.mode)


# ── The caller ────────────────────────────────────────────────────────────────


@dataclass
class Caller:
    user_id: UUID | None
    verbs: set[str] = field(default_factory=set)
    teacher_ids: set[UUID] = field(default_factory=set)

    def has(self, verb: str) -> bool:
        return verb in self.verbs

    @property
    def any_lesson(self) -> bool:
        return "any_lesson" in self.verbs

    def teaches(self, teacher_id: UUID | None) -> bool:
        return teacher_id is not None and teacher_id in self.teacher_ids

    def may_take(self, teacher_id: UUID | None) -> bool:
        """Take or correct the register of a lesson ``teacher_id`` teaches
        (the verb, ``create`` or ``update``, is checked on its own)."""
        return self.any_lesson or self.teaches(teacher_id)


def caller_for(db: Session, company_id: UUID, user_id: UUID | None) -> Caller:
    user = db.get(User, user_id) if user_id else None
    if user is None:
        return Caller(user_id=user_id)
    if user.is_admin:
        verbs = set(ATTENDANCE_VERBS)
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


def mode_label(mode: AttendanceMode) -> str:
    return MODE_LABELS[mode.value]
