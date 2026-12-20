"""What a school's plan allows, and the checks that enforce it (Phase 15).

Four limits, each optional on a plan: active students, active staff accounts,
stored files (MB) and which apps. A school with no plan has none.

Students live in School, which this package does not import: School registers
(``school/tenant_hooks.py``) a counter (``register_counter("students", fn)``) and calls ``check`` before it
adds or reactivates a student, as Admissions does when it enrols one. Staff
and storage are counted here (``users`` and ``tnt_storage_objects`` are
platform tables). Apps narrow the company's Settings → Apps choice through
``plan_apps`` (``company/services.installed_apps_for``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from .models import TntAccount, TntPlan, TntStorageObject

MB = 1024 * 1024

_COUNTERS: dict[str, Callable[[Session, UUID], int]] = {}


def register_counter(kind: str, fn: Callable[[Session, UUID], int]) -> None:
    """A module that owns what a limit counts registers how to count it."""
    _COUNTERS[kind] = fn


def load_hooks() -> None:
    """School registers its counter and opening step on import; a worker
    may not have loaded it yet."""
    if "students" not in _COUNTERS:
        import api.v1.school.tenant_hooks  # noqa: F401


_load_counters = load_hooks


@dataclass
class Usage:
    students: int
    staff: int
    storage_bytes: int


def plan_of(db: Session, school_id: UUID) -> TntPlan | None:
    return (
        db.query(TntPlan)
        .join(TntAccount, TntAccount.plan_id == TntPlan.id)
        .filter(TntAccount.school_id == school_id)
        .first()
    )


def count_staff(db: Session, school_id: UUID) -> int:
    """Staff sign-ins not switched off: active ones and invitations not yet
    accepted (an invitation becomes an active account without asking)."""
    from sqlalchemy import or_

    from api.v1.users.models import User

    return (
        db.query(func.count(User.id))
        .filter(
            User.company_id == school_id,
            User.portal_kind.is_(None),
            User.is_support.is_(False),
            or_(User.active.is_(True), User.email_verified.is_not(True)),
        )
        .scalar()
        or 0
    )


def storage_bytes(db: Session, school_id: UUID) -> int:
    return int(
        db.query(func.coalesce(func.sum(TntStorageObject.size), 0))
        .filter(TntStorageObject.school_id == school_id)
        .scalar()
        or 0
    )


def count_students(db: Session, school_id: UUID) -> int:
    _load_counters()
    counter = _COUNTERS.get("students")
    return counter(db, school_id) if counter else 0


def usage(db: Session, school_id: UUID) -> Usage:
    return Usage(
        students=count_students(db, school_id),
        staff=count_staff(db, school_id),
        storage_bytes=storage_bytes(db, school_id),
    )


def _refuse(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={"code": "plan_limit", "message": message},
    )


def check_students(db: Session, school_id: UUID, adding: int = 1) -> None:
    """Refuse taking the school's active students past its plan."""
    plan = plan_of(db, school_id)
    if plan is None or plan.max_students is None or adding <= 0:
        return
    current = count_students(db, school_id)
    if current + adding > plan.max_students:
        raise _refuse(
            f"Your plan allows {plan.max_students} active students and the school "
            f"has {current}. Change plan in Settings → Subscription to add more."
        )


def check_staff(db: Session, school_id: UUID, adding: int = 1) -> None:
    """Refuse taking the school's active staff sign-ins past its plan."""
    plan = plan_of(db, school_id)
    if plan is None or plan.max_staff is None or adding <= 0:
        return
    current = count_staff(db, school_id)
    if current + adding > plan.max_staff:
        raise _refuse(
            f"Your plan allows {plan.max_staff} staff accounts and the school has "
            f"{current} (invitations included). Switch someone off, or change plan "
            "in Settings → Subscription."
        )


def storage_room(db: Session, school_id: UUID) -> int | None:
    """Bytes the school may still store; None = no limit."""
    plan = plan_of(db, school_id)
    if plan is None or plan.max_storage_mb is None:
        return None
    return max(plan.max_storage_mb * MB - storage_bytes(db, school_id), 0)


def check_storage(db: Session, school_id: UUID, size: int) -> None:
    room = storage_room(db, school_id)
    if room is None or size <= room:
        return
    plan = plan_of(db, school_id)
    raise _refuse(
        f"Your plan allows {plan.max_storage_mb} MB of files and this one does not "
        "fit. Delete files you no longer need, or change plan in Settings → "
        "Subscription."
    )


def plan_apps(db: Session, school_id: UUID | None) -> list[str] | None:
    """The launcher ids the school's plan includes; None = every app."""
    if school_id is None:
        return None
    plan = plan_of(db, school_id)
    return None if plan is None else plan.apps
