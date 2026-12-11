from uuid import UUID

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from api.v1.auth.dependencies import get_current_user, require_permission
from api.v1.auth.schemas import TokenData
from core.db import get_db

require_facility_read = require_permission("facility", ["read"])
require_facility_create = require_permission("facility", ["create"])
require_facility_update = require_permission("facility", ["update"])
require_facility_delete = require_permission("facility", ["delete"])
require_facility_manage_config = require_permission("facility", ["manage_config"])
require_facility_delete_config = require_permission("facility", ["delete_config"])
require_facility_plan = require_permission("facility", ["plan"])
require_facility_approve_plan = require_permission("facility", ["approve_plan"])
# Invoicing a reservation is gated on Accounting, not Facility: it is for
# accountants only, so a Facility Manager/Admin without an Accounting role
# cannot raise one.
require_accounting_invoice = require_permission("accounting", ["create"])


def _holds_facility_manager_role(db: Session, user_id: UUID) -> bool:
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    user = db.query(User).filter(User.id == user_id).first()
    if user is not None and user.is_admin:
        return True
    return (
        db.query(SecurityGroup)
        .join(UserGroup, UserGroup.group_id == SecurityGroup.id)
        .filter(
            UserGroup.user_id == user_id,
            SecurityGroup.app_name == "facility",
            SecurityGroup.name.in_(["Facility Manager", "Facility Admin"]),
        )
        .first()
        is not None
    )


async def require_own_alert_or_facility_manager(
    alert_id: UUID,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Passes if the caller is the alert's manager_user_id OR holds the
    Facility Manager/Admin role — ERP-516's "act on your own team's alerts,
    or any as Facility Manager/Admin" gate."""
    from .models import FacilityEmployeeScheduleAlert

    alert = (
        db.query(FacilityEmployeeScheduleAlert)
        .filter(FacilityEmployeeScheduleAlert.id == alert_id)
        .first()
    )
    if alert is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Alert not found")
    if alert.manager_user_id == current_user.user_id:
        return
    if _holds_facility_manager_role(db, current_user.user_id):
        return
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        detail="You can only act on your own team's alerts",
    )


def _holds_facility_permission(db: Session, user_id: UUID, permission: str) -> bool:
    """Non-raising form of require_permission("facility", [permission]) — the
    endpoint-level dependency raises, and these "own record OR permission"
    gates need to test the same fact and fall through instead."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    user = db.query(User).filter(User.id == user_id).first()
    if user is not None and user.is_admin:
        return True
    groups = (
        db.query(SecurityGroup.permissions)
        .join(UserGroup, UserGroup.group_id == SecurityGroup.id)
        .filter(UserGroup.user_id == user_id, SecurityGroup.app_name == "facility")
        .all()
    )
    return any(
        permission in (permissions or "").split(",") for (permissions,) in groups
    )


def _assert_own_assignment_or_facility_update(
    db: Session, *, assigned_user_ids: set[UUID], current_user_id: UUID, subject: str
) -> None:
    """ERP-527's completion gate: the technician doing the work marks it done.

    A `Facility User` holds only facility.read, so a flat require_facility_update
    would lock the very people this dashboard is for out of their own tasks —
    but completion must still not be a free-for-all, hence the fallback to
    facility.update for coordinators cleaning up after the fact. Same
    "own record OR privileged role" shape as
    require_own_alert_or_facility_manager above."""
    if current_user_id in assigned_user_ids:
        return
    if _holds_facility_permission(db, current_user_id, "update"):
        return
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        detail=f"You can only complete a {subject} you are assigned to",
    )


async def require_own_task_assignment_or_facility_update(
    task_id: UUID,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    from .models import FacilityTask
    from .services import _get_task_attendee_user_ids

    task = db.query(FacilityTask).filter(FacilityTask.id == task_id).first()
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Task not found")
    _assert_own_assignment_or_facility_update(
        db,
        assigned_user_ids=set(_get_task_attendee_user_ids(db, task)),
        current_user_id=current_user.user_id,
        subject="task",
    )


async def require_own_child_task_assignment_or_facility_update(
    child_task_id: UUID,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """The child-task sibling of the above. Two dependencies rather than one
    shared function because a FastAPI dependency binds path params by name,
    and these routes name theirs differently ({task_id} vs {child_task_id});
    the authorization rule itself lives in one place, above. The assignment
    fact also differs by shape — CalendarAttendee rows for a task, personnel
    links for a child task (ERP-520)."""
    from .models import FacilityChildTask

    child_task = (
        db.query(FacilityChildTask)
        .filter(FacilityChildTask.id == child_task_id)
        .first()
    )
    if child_task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Child task not found")
    _assert_own_assignment_or_facility_update(
        db,
        assigned_user_ids={link.user_id for link in child_task.personnel_links},
        current_user_id=current_user.user_id,
        subject="child task",
    )
