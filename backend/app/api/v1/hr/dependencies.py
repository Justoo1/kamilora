from collections.abc import Iterable
from uuid import UUID

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from api.v1.auth.dependencies import get_current_user, require_permission
from api.v1.auth.schemas import TokenData
from api.v1.users.models import User
from core.cache import get_user_groups_cache
from core.db import get_db
from core.dependencies import CurrentCompany

# Sub-app: employee records, employee directory, and the org chart.
require_employees_read = require_permission("hr_employees", ["read"])
require_employees_create = require_permission("hr_employees", ["create"])
require_employees_update = require_permission("hr_employees", ["update"])
require_employees_delete = require_permission("hr_employees", ["delete"])
require_employees_sign_org_chart = require_permission(
    "hr_employees", ["sign_org_chart"]
)

# Sub-app: HR configuration — job positions/titles, work locations, activity
# types, onboarding templates.
require_configuration_read = require_permission("hr_configuration", ["read"])
require_configuration_create = require_permission("hr_configuration", ["create"])
require_configuration_update = require_permission("hr_configuration", ["update"])
require_configuration_delete = require_permission("hr_configuration", ["delete"])

# Sub-app: training configuration — skills, species, trainings catalogs.
require_training_config_read = require_permission("hr_training_config", ["read"])
require_training_config_create = require_permission("hr_training_config", ["create"])
require_training_config_update = require_permission("hr_training_config", ["update"])
require_training_config_delete = require_permission("hr_training_config", ["delete"])

# Sub-app: training records (hands-on competency, approvals, e-signatures).
require_training_read = require_permission("hr_training", ["read"])
require_training_create = require_permission("hr_training", ["create"])
require_training_update = require_permission("hr_training", ["update"])
require_training_delete = require_permission("hr_training", ["delete"])
require_training_approve_perform = require_permission(
    "hr_training", ["approve_perform"]
)
require_training_approve_train = require_permission("hr_training", ["approve_train"])
require_training_approve_session = require_permission(
    "hr_training", ["approve_session"]
)
require_training_sign_approver = require_permission("hr_training", ["sign_approver"])

# Sub-app: curriculum approvals (separable from hr_training record management).
require_curriculum_approve_perform = require_permission(
    "hr_curriculum", ["approve_perform"]
)
require_curriculum_approve_train = require_permission(
    "hr_curriculum", ["approve_train"]
)

# (app_name, permission) grants that confer VIEW access to a record. Beyond plain
# `read`, every approval/signing duty implies visibility — you cannot approve or
# sign what you cannot see — so an Approver/signer with no `read` must still reach
# the records they act on. Training and curriculum approvals are SEPARATE duties
# in separate apps, so their grants are kept distinct: a Training Approver is not a
# Curriculum Approver and must not be treated as one.
TRAINING_RECORD_VIEW_GRANTS: tuple[tuple[str, str], ...] = (
    ("hr_training", "read"),
    ("hr_training", "approve_perform"),
    ("hr_training", "approve_train"),
    ("hr_training", "approve_session"),
    ("hr_training", "sign_approver"),
)

# Curriculum records are managed under hr_training CRUD (so an hr_training reader
# sees them), but their approvals are the dedicated hr_curriculum duty.
CURRICULUM_VIEW_GRANTS: tuple[tuple[str, str], ...] = (
    ("hr_training", "read"),
    ("hr_curriculum", "approve_perform"),
    ("hr_curriculum", "approve_train"),
    ("hr_curriculum", "sign_approver"),
)

# The base employee record fetch every detail-page tab depends on. A plain
# hr_employees reader sees it, and so must anyone with a training/curriculum
# approval-or-signing duty — they can't act on tabs they can't even open the
# page to reach.
EMPLOYEE_RECORD_VIEW_GRANTS: tuple[tuple[str, str], ...] = (
    ("hr_employees", "read"),
    *TRAINING_RECORD_VIEW_GRANTS,
    *CURRICULUM_VIEW_GRANTS,
)

# Sub-app: departments.
require_departments_read = require_permission("hr_departments", ["read"])
require_departments_create = require_permission("hr_departments", ["create"])
require_departments_update = require_permission("hr_departments", ["update"])
require_departments_delete = require_permission("hr_departments", ["delete"])

# Sub-app: payroll. (No payroll routes yet — wire these up when they land.)
require_payroll_read = require_permission("hr_payroll", ["read"])
require_payroll_create = require_permission("hr_payroll", ["create"])
require_payroll_update = require_permission("hr_payroll", ["update"])
require_payroll_delete = require_permission("hr_payroll", ["delete"])

# Sub-app: time off. (No time-off routes yet — wire these up when they land.)
require_time_off_read = require_permission("hr_time_off", ["read"])
require_time_off_create = require_permission("hr_time_off", ["create"])
require_time_off_update = require_permission("hr_time_off", ["update"])
require_time_off_delete = require_permission("hr_time_off", ["delete"])


def _holds_any_grant(
    user: "User",
    current_user: "TokenData",
    grants: Iterable[tuple[str, str]],
) -> bool:
    """True if `user` holds ANY of the (app_name, permission) `grants`.
    Admins are not special-cased here — callers bypass for them first."""
    user_groups = get_user_groups_cache(current_user.user_id)
    if user_groups is None:
        user_groups = [
            {"app_name": g.app_name, "permissions": g.permissions} for g in user.groups
        ]

    perms_by_app: dict[str, set[str]] = {}
    for g in user_groups:
        perms_by_app.setdefault(g["app_name"], set()).update(
            g["permissions"].split(",")
        )

    return any(perm in perms_by_app.get(app, ()) for app, perm in grants)


def _check_own_employee_or_permission(
    db: Session,
    user: "User",
    current_user: "TokenData",
    employee_id: UUID,
    grants: Iterable[tuple[str, str]],
    error_detail: str,
) -> None:
    """Shared guard: passes if the user holds ANY of the (app_name, permission)
    `grants` OR owns the employee record."""
    if user.is_admin:
        return

    if _holds_any_grant(user, current_user, grants):
        return

    from api.v1.hr.models import Employee

    emp = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.user_id == current_user.user_id)
        .first()
    )
    if emp:
        return

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=error_detail)


async def require_own_employee_or_employees_update(
    employee_id: UUID,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Passes if the caller holds hr_employees update permission OR is updating their own employee record."""
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    _check_own_employee_or_permission(
        db,
        user,
        current_user,
        employee_id,
        [("hr_employees", "update")],
        "You can only update your own employee record",
    )


async def require_own_employee_or_employees_read(
    employee_id: UUID,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Passes if the caller holds hr_employees read permission OR is reading their own employee record."""
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    _check_own_employee_or_permission(
        db,
        user,
        current_user,
        employee_id,
        [("hr_employees", "read")],
        "You can only view your own onboarding checklist",
    )


async def require_own_employee_or_employees_or_training_read(
    employee_id: UUID,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Passes if the caller holds hr_employees read, any training/curriculum
    approval-or-signing duty, OR is viewing their own employee record. This
    guards the base employee fetch every detail-page tab depends on before
    that tab's own narrower guard runs."""
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    _check_own_employee_or_permission(
        db,
        user,
        current_user,
        employee_id,
        EMPLOYEE_RECORD_VIEW_GRANTS,
        "You do not have access to view this employee record",
    )


async def require_own_employee_or_training_read(
    employee_id: UUID,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Passes if the caller can view training records (plain read, or any
    hr_training approval/signing duty), OR is reading their own records."""
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    _check_own_employee_or_permission(
        db,
        user,
        current_user,
        employee_id,
        TRAINING_RECORD_VIEW_GRANTS,
        "You can only view your own training records",
    )


async def require_own_employee_or_training_create(
    employee_id: UUID,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Passes if the caller holds hr_training create permission (Training
    Admin/Manager), OR is creating a hands-on/session/curriculum record for
    their own employee record — every employee can log their own training."""
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    _check_own_employee_or_permission(
        db,
        user,
        current_user,
        employee_id,
        [("hr_training", "create")],
        "You can only add your own training records",
    )


# An employee keeps their own CV, training and curriculum up to date without a
# training group (Nii, 2026-11-12: "the only tab each employee should not be
# able to edit is the Job & Position"). The guards below pass for the holder
# of the hr_training grant or for the owner of the record, and say which: an
# owner may delete only a row nobody has approved yet (services.py).


def _caller_or_401(db: Session, current_user: TokenData) -> User:
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    return user


def _holds_grant_or_owns(
    db: Session,
    current_user: TokenData,
    employee_id: UUID | None,
    grants: Iterable[tuple[str, str]],
    error_detail: str,
) -> bool:
    """True for an admin or a holder of any of `grants`; False for a caller who
    passes only because the employee record is their own; 403 for anyone else."""
    user = _caller_or_401(db, current_user)
    if user.is_admin or _holds_any_grant(user, current_user, grants):
        return True
    _check_own_employee_or_permission(
        db, user, current_user, employee_id, (), error_detail
    )
    return False


async def require_own_employee_or_training_update(
    employee_id: UUID,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> bool:
    """The CV: hr_training update, or the employee's own."""
    return _holds_grant_or_owns(
        db,
        current_user,
        employee_id,
        [("hr_training", "update")],
        "You can only edit your own CV",
    )


def _own_record_or_training(model_name: str, permission: str, error_detail: str):
    """Dependency factory for a route keyed by `record_id`: passes for a holder
    of hr_training `permission` (returns True) or for the employee the record
    belongs to (returns False)."""

    async def check(
        record_id: UUID,
        current_user: TokenData = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> bool:
        from api.v1.hr import models

        model = getattr(models, model_name)
        employee_id = db.query(model.employee_id).filter(model.id == record_id).scalar()
        return _holds_grant_or_owns(
            db,
            current_user,
            employee_id,
            [("hr_training", permission)],
            error_detail,
        )

    return check


_OWN_TRAINING_ONLY = "You can only change your own training records"
_OWN_CURRICULUM_ONLY = "You can only change your own curriculum records"

require_own_handson_or_training_edit = _own_record_or_training(
    "HandsOnRecord", "update", _OWN_TRAINING_ONLY
)
require_own_handson_or_training_delete = _own_record_or_training(
    "HandsOnRecord", "delete", _OWN_TRAINING_ONLY
)
require_own_session_or_training_edit = _own_record_or_training(
    "ClassroomSession", "update", _OWN_TRAINING_ONLY
)
require_own_session_or_training_delete = _own_record_or_training(
    "ClassroomSession", "delete", _OWN_TRAINING_ONLY
)
require_own_curriculum_or_training_edit = _own_record_or_training(
    "CurriculumRecord", "update", _OWN_CURRICULUM_ONLY
)
require_own_curriculum_or_training_delete = _own_record_or_training(
    "CurriculumRecord", "delete", _OWN_CURRICULUM_ONLY
)


# The print links on the Employees kanban card (SOPs Read, Hands-on Training,
# Training Sessions Attended, Job Description, CV, Curriculum) open for ANY
# employee to anyone who is themselves staff — linked to an active employee
# record in the company — or holds the External User group (an auditor or
# sponsor reviewing training files, who has no employee record of their own).
# These are the read-only, rendered reports only; the records behind them stay
# behind the hr_training / hr_curriculum grants.
EMPLOYEE_REPORT_PRINT_GROUPS: tuple[tuple[str, str], ...] = (
    ("users", "External User"),
)


def can_print_employee_reports(db: Session, user: "User", company_id: UUID) -> bool:
    """True if `user` may print any employee's kanban-card reports."""
    if user.is_admin:
        return True

    if any((g.app_name, g.name) in EMPLOYEE_REPORT_PRINT_GROUPS for g in user.groups):
        return True

    from api.v1.hr.models import Employee, EmployeeStatus

    return (
        db.query(Employee.id)
        .filter(
            Employee.user_id == user.id,
            Employee.company_id == company_id,
            Employee.status != EmployeeStatus.inactive,
        )
        .first()
        is not None
    )


def _require_report_print_or(grants: Iterable[tuple[str, str]], error_detail: str):
    """Dependency factory: passes if the caller may print employee reports
    (`can_print_employee_reports`), else falls back to the record-level rule —
    own employee, or ANY of `grants`."""

    async def check(
        employee_id: UUID,
        company_id: CurrentCompany,
        current_user: TokenData = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> None:
        user = db.query(User).filter(User.id == current_user.user_id).first()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
            )
        if can_print_employee_reports(db, user, company_id):
            return
        _check_own_employee_or_permission(
            db, user, current_user, employee_id, grants, error_detail
        )

    return check


require_training_report_print = _require_report_print_or(
    TRAINING_RECORD_VIEW_GRANTS, "You can only view your own training records"
)
require_curriculum_report_print = _require_report_print_or(
    CURRICULUM_VIEW_GRANTS, "You can only view your own curriculum records"
)


async def require_own_employee_or_curriculum_read(
    employee_id: UUID,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Passes if the caller can view curriculum records (hr_training read, or an
    hr_curriculum approval/signing duty), OR is reading their own records."""
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    _check_own_employee_or_permission(
        db,
        user,
        current_user,
        employee_id,
        CURRICULUM_VIEW_GRANTS,
        "You can only view your own curriculum records",
    )


# Competency Search ("who is approved to perform/train skill X?") is a look-up
# every employee needs — finding a qualified colleague, not managing training
# records — so a plain Employee User (hr_employees read) may run it, as well as
# anyone who can already read training records. It returns names, the skill
# and the approval date only; the records themselves stay behind hr_training.
COMPETENCY_SEARCH_GRANTS: tuple[tuple[str, str], ...] = (
    ("hr_employees", "read"),
    ("hr_training", "read"),
)


async def require_competency_search_read(
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Passes for admins and holders of any COMPETENCY_SEARCH_GRANTS."""
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    if user.is_admin or _holds_any_grant(user, current_user, COMPETENCY_SEARCH_GRANTS):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have access to Competency Search",
    )


async def has_employees_update_permission(
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> bool:
    """Returns True if the caller holds hr_employees:update (or is admin).

    Never raises — used to decide whether an update is a privileged HR edit
    (full schema) or a self-service edit (personal fields only).
    """
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        return False
    if user.is_admin:
        return True
    user_groups = get_user_groups_cache(current_user.user_id)
    if user_groups is None:
        user_groups = [
            {"app_name": g.app_name, "permissions": g.permissions} for g in user.groups
        ]
    return any(
        "update" in g["permissions"].split(",")
        for g in user_groups
        if g["app_name"] == "hr_employees"
    )


async def can_see_hr_personal_data(
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> bool:
    """Returns True if the caller holds seepersonaldata on hr_employees, False otherwise.

    Never raises — used to branch response schema, not to gate access.
    """
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        return False
    if user.is_admin:
        return True
    user_groups = get_user_groups_cache(current_user.user_id)
    if user_groups is None:
        user_groups = [
            {"app_name": g.app_name, "permissions": g.permissions} for g in user.groups
        ]
    return any(
        "seepersonaldata" in g["permissions"].split(",")
        for g in user_groups
        if g["app_name"] == "hr_employees"
    )


INACTIVE_FILTER_REFUSED = (
    "Only the Employee Inactive Viewer group can filter for inactive employees."
)


async def can_view_inactive_employees(
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> bool:
    """True if the caller holds view_inactive on hr_employees (the Employee
    Inactive Viewer group) or is a system admin. Never raises — the register
    endpoints refuse or narrow the request with it."""
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        return False
    if user.is_admin:
        return True
    user_groups = get_user_groups_cache(current_user.user_id)
    if user_groups is None:
        user_groups = [
            {"app_name": g.app_name, "permissions": g.permissions} for g in user.groups
        ]
    return any(
        "view_inactive" in g["permissions"].split(",")
        for g in user_groups
        if g["app_name"] == "hr_employees"
    )
