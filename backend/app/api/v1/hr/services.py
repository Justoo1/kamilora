import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.orm.attributes import flag_modified

from api.v1.auth.schemas import TokenData
from api.v1.sop_tracker.services.pin import verify_user_pin
from api.v1.users.models import User
from core.db import register_constraint_message, safe_commit
from core.delete_guard import assert_not_referenced
from core.esignature import reauthenticate_pin
from core.org_chart_layout import (
    OrgChartLayoutMode,
    OrgChartSettings,
    apply_layout_rules,
    dump_rules,
    load_settings,
)
from core.org_chart_notify import notify_org_chart_needs_resign
from core.search import LIKE_ESCAPE, contains_pattern, ilike_any
from core.signer_identity import resolve_signer_identity
from core.sorting import apply_sort
from core.validators import (
    check_not_future,
    clean_code,
    company_today,
    company_zone,
    field_error,
    name_taken,
    normalize_name,
)

from .dependencies import (
    CURRICULUM_VIEW_GRANTS,
    TRAINING_RECORD_VIEW_GRANTS,
    _check_own_employee_or_permission,
)
from .models import (
    ActivityType,
    ApprovalState,
    ClassroomSession,
    CurriculumRecord,
    CurriculumSession,
    CurriculumSkill,
    CvCourse,
    CvEducation,
    CvExperience,
    CvExperienceRole,
    CvProfessionalOrg,
    CvPublication,
    Department,
    DocumentType,
    Employee,
    EmployeeLeave,
    EmployeeStatus,
    EmploymentType,
    HandsOnPractice,
    HandsOnRecord,
    HrDocumentHistory,
    HrOrgChartData,
    HrOrgChartSignature,
    HrSettings,
    HrSignableDocument,
    JobPosition,
    JobTitle,
    LeaveStatus,
    OnboardingChecklist,
    OnboardingChecklistTask,
    OnboardingPhase,
    OnboardingStatus,
    OnboardingTemplate,
    OnboardingTemplateTask,
    Species,
    Training,
    TrainingSkill,
    WorkLocation,
)
from .schemas import (
    JOB_DESCRIPTION_SECTIONS,
    ActivityTypeCreate,
    ActivityTypeUpdate,
    ApprovalRouteResponse,
    ApprovalTrackRouteResponse,
    ApproverSignRequest,
    BulkDeleteFailure,
    BulkDeleteResult,
    CurriculumCreate,
    CurriculumSessionCreate,
    CurriculumSessionUpdate,
    CurriculumSkillCreate,
    CurriculumSkillUpdate,
    CurriculumUpdate,
    CvDocument,
    DepartmentCreate,
    DepartmentUpdate,
    EmployeeCreate,
    EmployeeLeaveCreate,
    EmployeeLeaveResponse,
    EmployeeSignRequest,
    EmployeeUpdate,
    HandsOnCreate,
    HandsOnPracticeCreate,
    HandsOnPracticeUpdate,
    HandsOnUpdate,
    HrSettingsResponse,
    HrSettingsUpdate,
    JobDescriptionUpdate,
    JobPositionCreate,
    JobPositionUpdate,
    JobTitleCreate,
    JobTitleUpdate,
    OnboardingChecklistResponse,
    OnboardingChecklistTaskResponse,
    OnboardingDashboardItem,
    OnboardingTemplateCreate,
    OnboardingTemplateTaskCreate,
    OnboardingTemplateTaskUpdate,
    OnboardingTemplateUpdate,
    OrgChartDataResponse,
    OrgChartEmployee,
    OrgChartSignatureResponse,
    OrgChartVariant,
    SessionCreate,
    SessionUpdate,
    SignableDocumentResponse,
    SpeciesCreate,
    SpeciesUpdate,
    TrainingCreate,
    TrainingSkillCreate,
    TrainingSkillUpdate,
    TrainingUpdate,
    WorkLocationCreate,
    WorkLocationUpdate,
)
from .signoff_notify import approval_route, log_signatures_voided, notify_approvers
from .utils import generate_employee_number, validate_signature_data_url

logger = logging.getLogger(__name__)

register_constraint_message(
    "ck_hr_employee_leaves_end_after_start",
    "End date must be on or after Start date.",
)


def _validate_name_unique(
    db: Session,
    *,
    name: str,
    company_id: UUID,
    exclude_id: UUID | None = None,
) -> None:
    """Department names are unique per company ignoring case and extra spaces
    (QA CB-13) — "Toxicology" and " toxicology " are the same department."""
    if name_taken(
        db,
        Department.name,
        name,
        scope=(Department.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=Department.id,
    ):
        raise field_error(
            "name",
            f"A department named '{normalize_name(name)}' already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )


def _validate_parent_id(
    db: Session,
    *,
    parent_id: UUID | None,
    company_id: UUID,
    department_id: UUID | None = None,
) -> None:
    if parent_id is None:
        return
    exists = (
        db.query(Department)
        .filter(Department.id == parent_id, Department.company_id == company_id)
        .first()
    )
    if not exists:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="parent_id does not reference a department in this company",
        )
    if department_id is not None:
        if parent_id == department_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A department cannot be its own parent",
            )
        # Walk up the ancestor chain to detect cycles
        visited: set[UUID] = set()
        cursor_id: UUID | None = parent_id
        while cursor_id is not None:
            if cursor_id in visited:
                break
            if cursor_id == department_id:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Setting this parent would create a circular department hierarchy",
                )
            visited.add(cursor_id)
            row = (
                db.query(Department.parent_id)
                .filter(Department.id == cursor_id, Department.company_id == company_id)
                .first()
            )
            cursor_id = row[0] if row else None


def _validate_manager_id(
    db: Session,
    *,
    manager_id: UUID | None,
    company_id: UUID,
) -> None:
    if manager_id is None:
        return
    employee = (
        db.query(Employee)
        .filter(Employee.id == manager_id, Employee.company_id == company_id)
        .first()
    )
    if not employee:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="manager_id does not reference an employee in this company",
        )
    if employee.status != EmployeeStatus.active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The assigned manager must be an active employee",
        )


def _validate_job_function_manager_id(
    db: Session,
    *,
    employee_id: UUID | None,
    manager_id: UUID | None,
    company_id: UUID,
) -> None:
    """A Job Function Manager is another active employee of the company, and
    the functional reporting line never loops back on itself."""
    field = "job_function_manager_id"
    if manager_id is None:
        return
    if employee_id is not None and manager_id == employee_id:
        raise field_error(field, "An employee can't be their own Job Function Manager.")
    manager = (
        db.query(Employee)
        .filter(Employee.id == manager_id, Employee.company_id == company_id)
        .first()
    )
    if manager is None:
        raise field_error(field, "Job Function Manager must be an employee here.")
    if manager.status != EmployeeStatus.active:
        raise field_error(field, "Job Function Manager must be an active employee.")
    if employee_id is None:
        return
    # Walk up the chosen manager's own job-function line: meeting this
    # employee there would close a loop.
    seen: set[UUID] = set()
    current = manager
    while current is not None and current.job_function_manager_id is not None:
        if current.job_function_manager_id == employee_id:
            raise field_error(
                field,
                f"{current.first_name} {current.last_name} already reports to this "
                "employee in their job function, so this would create a loop.",
            )
        if current.id in seen:
            break
        seen.add(current.id)
        current = db.get(Employee, current.job_function_manager_id)


def list_departments(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    sort: str | None = None,
) -> list[tuple[Department, int]]:
    headcount_sq = (
        db.query(
            Employee.department_id.label("dept_id"),
            func.count(Employee.id).label("headcount"),
        )
        .filter(
            Employee.company_id == company_id,
            Employee.status == EmployeeStatus.active,
        )
        .group_by(Employee.department_id)
        .subquery()
    )
    headcount = func.coalesce(headcount_sq.c.headcount, 0)

    query = (
        db.query(Department, headcount.label("headcount"))
        .outerjoin(headcount_sq, Department.id == headcount_sq.c.dept_id)
        .filter(Department.company_id == company_id)
    )

    cond = ilike_any(search, Department.name, Department.description)
    if cond is not None:
        query = query.filter(cond)

    sort_columns = {
        "name": func.lower(Department.name),
        "headcount": headcount,
        "created_at": Department.created_at,
    }
    query = apply_sort(
        query,
        sort,
        sort_columns,
        default=func.lower(Department.name).asc(),
        tiebreak=Department.id,
    )
    rows = query.all()
    return [(row[0], row[1]) for row in rows]


def get_department(
    db: Session,
    department_id: UUID,
    *,
    company_id: UUID,
) -> tuple[Department, int]:
    dept = (
        db.query(Department)
        .options(
            joinedload(Department.manager).joinedload(Employee.job_position),
            joinedload(Department.employees),
            joinedload(Department.parent),
        )
        .filter(Department.id == department_id, Department.company_id == company_id)
        .first()
    )
    if not dept:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Department not found",
        )
    headcount = sum(1 for e in dept.employees if e.status == EmployeeStatus.active)
    return (dept, headcount)


def create_department(
    db: Session,
    data: DepartmentCreate,
    *,
    company_id: UUID,
) -> tuple[Department, int]:
    _validate_name_unique(db, name=data.name, company_id=company_id)
    _validate_parent_id(db, parent_id=data.parent_id, company_id=company_id)
    _validate_manager_id(db, manager_id=data.manager_id, company_id=company_id)

    payload = data.model_dump()
    payload["name"] = normalize_name(payload["name"])
    dept = Department(company_id=company_id, **payload)
    db.add(dept)
    safe_commit(db)
    db.refresh(dept)
    return get_department(db, dept.id, company_id=company_id)


def update_department(
    db: Session,
    department_id: UUID,
    data: DepartmentUpdate,
    *,
    company_id: UUID,
) -> tuple[Department, int]:
    dept = (
        db.query(Department)
        .filter(Department.id == department_id, Department.company_id == company_id)
        .first()
    )
    if not dept:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Department not found",
        )

    payload = data.model_dump(exclude_unset=True)

    if "name" in payload:
        payload["name"] = _required_name(payload["name"])
        _validate_name_unique(
            db, name=payload["name"], company_id=company_id, exclude_id=department_id
        )
    if "parent_id" in payload:
        _validate_parent_id(
            db,
            parent_id=payload["parent_id"],
            company_id=company_id,
            department_id=department_id,
        )
    if "manager_id" in payload:
        _validate_manager_id(
            db, manager_id=payload["manager_id"], company_id=company_id
        )

    for field, value in payload.items():
        setattr(dept, field, value)

    safe_commit(db)
    return get_department(db, department_id, company_id=company_id)


def delete_department(
    db: Session,
    department_id: UUID,
    *,
    company_id: UUID,
) -> None:
    dept = (
        db.query(Department)
        .filter(Department.id == department_id, Department.company_id == company_id)
        .first()
    )
    if not dept:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Department not found",
        )

    employee_count = (
        db.query(func.count(Employee.id))
        .filter(
            Employee.department_id == department_id,
            Employee.company_id == company_id,
        )
        .scalar()
    )
    if employee_count:
        noun = "employee" if employee_count == 1 else "employees"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This department is used by {employee_count} {noun} and can't be "
                "deleted. Reassign them first."
            ),
        )
    # Sub-departments point here with ON DELETE SET NULL, so deleting would
    # silently detach them from the hierarchy — refuse instead (QA CB-28).
    child_count = (
        db.query(func.count(Department.id))
        .filter(
            Department.parent_id == department_id,
            Department.company_id == company_id,
        )
        .scalar()
    )
    if child_count:
        noun = "sub-department" if child_count == 1 else "sub-departments"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This department is the parent of {child_count} {noun} and can't "
                "be deleted. Move them first."
            ),
        )
    # Job positions are reference data scoped to a department (SET NULL on
    # delete) — same rule.
    position_count = (
        db.query(func.count(JobPosition.id))
        .filter(
            JobPosition.department_id == department_id,
            JobPosition.company_id == company_id,
        )
        .scalar()
    )
    if position_count:
        noun = "job position" if position_count == 1 else "job positions"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This department is used by {position_count} {noun} and can't be "
                "deleted. Reassign them first."
            ),
        )

    db.delete(dept)
    safe_commit(db)


def _validate_employee_number_unique(
    db: Session,
    *,
    employee_number: str | None,
    company_id: UUID,
    exclude_id: UUID | None = None,
) -> None:
    """Employee numbers are a business key: unique per company, ignoring case
    (QA CB-14). The message names the employee already holding it."""
    if employee_number is None:
        return
    query = db.query(Employee).filter(
        Employee.company_id == company_id,
        func.lower(Employee.employee_number) == employee_number.lower(),
    )
    if exclude_id is not None:
        query = query.filter(Employee.id != exclude_id)
    holder = query.first()
    if holder:
        holder_name = f"{holder.first_name} {holder.last_name}".strip()
        raise field_error(
            "employee_number",
            f"Employee number '{employee_number}' is already used by {holder_name}.",
            status_code=status.HTTP_409_CONFLICT,
        )


def _clean_employee_number(value: str | None) -> str | None:
    """Codes accept letters, digits, '_' and '-' only, upper-cased (QA CB-12)."""
    try:
        return clean_code(value, label="Employee number")
    except ValueError as exc:
        raise field_error("employee_number", str(exc)) from exc


def _check_past_date(
    db: Session, value: date | None, *, company_id: UUID, label: str, field: str
) -> None:
    """Dates that record something that already happened — a birth, a practice
    performed, a session attended — can't be in the future, measured in the
    company's time zone (QA CB-02)."""
    if value is None:
        return
    check_not_future(
        value, today=company_today(db, company_id), label=label, field=field
    )


def _check_date_of_birth(db: Session, value: date | None, *, company_id: UUID) -> None:
    _check_past_date(
        db, value, company_id=company_id, label="Date of birth", field="date_of_birth"
    )


def _validate_department_id(
    db: Session,
    *,
    department_id: UUID | None,
    company_id: UUID,
) -> None:
    if department_id is None:
        return
    exists = (
        db.query(Department)
        .filter(Department.id == department_id, Department.company_id == company_id)
        .first()
    )
    if not exists:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="department_id does not reference a department in this company",
        )


def _validate_job_position_id(
    db: Session,
    *,
    job_position_id: UUID | None,
    company_id: UUID,
) -> None:
    if job_position_id is None:
        return
    exists = (
        db.query(JobPosition)
        .filter(JobPosition.id == job_position_id, JobPosition.company_id == company_id)
        .first()
    )
    if not exists:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="job_position_id does not reference a job position in this company",
        )


# Click-a-heading sort keys for the employee register (and the directory).
# The displayed name is the preferred name when set, else "First Last".
_EMPLOYEE_DISPLAY_NAME = func.lower(
    func.coalesce(
        func.nullif(func.trim(Employee.preferred_name), ""),
        Employee.first_name + " " + Employee.last_name,
    )
)
EMPLOYEE_SORT_COLUMNS = {
    "name": _EMPLOYEE_DISPLAY_NAME,
    "first_name": func.lower(Employee.first_name),
    "last_name": func.lower(Employee.last_name),
    "employee_number": func.lower(Employee.employee_number),
    "job_title": func.lower(Employee.job_title),
    "department": func.lower(Department.name),
    "work_email": func.lower(Employee.work_email),
    "work_phone": Employee.work_phone,
    "status": Employee.status,
    "employment_type": Employee.employment_type,
    "created_at": Employee.created_at,
}


def _employee_search(term: str | None, *, include_department: bool = False):
    columns = [
        Employee.first_name + " " + Employee.last_name,
        Employee.preferred_name,
        Employee.employee_number,
        Employee.work_email,
        Employee.job_title,
    ]
    if include_department:
        columns.append(Department.name)
    return ilike_any(term, *columns)


def _sort_employees(query, sort: str | None):
    # Department is outer-joined explicitly (the joinedload above uses its own
    # alias) so both the department search and the department sort can see it.
    # Default A–Z by the name the cards and rows show (preferred name, else
    # "First Last"), so an untouched register reads alphabetically.
    return apply_sort(
        query,
        sort,
        EMPLOYEE_SORT_COLUMNS,
        default=_EMPLOYEE_DISPLAY_NAME.asc(),
        tiebreak=Employee.id,
    )


# Group-by on the employee register orders by the group column first, so a
# page of a grouped list keeps each group's rows together.
EMPLOYEE_GROUP_COLUMNS = {
    "department": func.lower(func.coalesce(Department.name, "")),
    "status": Employee.status,
    "employment_type": Employee.employment_type,
}

_CUSTOM_FILTER_FIELDS = {"department", "status", "employment_type", "job_title"}


def _custom_filter_clause(raw: str | None):
    """The register's "Add Custom Filter" payload — ``{"conditions": [{field,
    operator, value}], "combinator": "and"|"or"}`` — as one SQL condition.
    Mirrors the matching the page used to do client-side over the whole list."""
    if not raw or not raw.strip():
        return None
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise field_error("filter", "The custom filter isn't valid.") from exc
    if not isinstance(payload, dict):
        raise field_error("filter", "The custom filter isn't valid.")
    clauses = []
    for cond in payload.get("conditions") or []:
        if not isinstance(cond, dict):
            continue
        field_name = cond.get("field")
        operator = cond.get("operator")
        value = cond.get("value")
        if not isinstance(value, str) or not value.strip():
            continue
        value = value.strip()
        if field_name not in _CUSTOM_FILTER_FIELDS:
            raise field_error("filter", f"Can't filter on '{field_name}'.")
        if field_name == "job_title":
            matched = ilike_any(value, func.coalesce(Employee.job_title, ""))
            if operator == "contains":
                clauses.append(matched)
            elif operator == "not_contains":
                clauses.append(not_(matched))  # type: ignore[arg-type]
            else:
                raise field_error("filter", f"Unknown operator '{operator}'.")
            continue
        if field_name == "department":
            column = func.lower(func.coalesce(Department.name, ""))
            target: object = value.lower()
        elif field_name == "status":
            column = Employee.status
            try:
                target = EmployeeStatus(value)
            except ValueError as exc:
                raise field_error("filter", f"Unknown status '{value}'.") from exc
        else:
            column = Employee.employment_type
            try:
                target = EmploymentType(value)
            except ValueError as exc:
                raise field_error(
                    "filter", f"Unknown employment type '{value}'."
                ) from exc
        if operator == "is":
            clauses.append(column == target)
        elif operator == "is_not":
            clauses.append(column != target)
        else:
            raise field_error("filter", f"Unknown operator '{operator}'.")
    if not clauses:
        return None
    return or_(*clauses) if payload.get("combinator") == "or" else and_(*clauses)


def _custom_status_values(raw: str | None) -> list[tuple[str, str]]:
    """The (operator, value) of each status condition in a custom filter;
    anything malformed is left for ``_custom_filter_clause`` to refuse."""
    try:
        payload = json.loads(raw) if raw and raw.strip() else None
    except ValueError:
        return []
    if not isinstance(payload, dict):
        return []
    return [
        (str(c.get("operator")), c["value"].strip())
        for c in payload.get("conditions") or []
        if isinstance(c, dict)
        and c.get("field") == "status"
        and isinstance(c.get("value"), str)
        and c["value"].strip()
    ]


def asks_for_inactive(status: EmployeeStatus | None, custom_filter: str | None) -> bool:
    """Whether a register request filters FOR inactive employees: Status is
    Inactive, as the status parameter or a custom-filter condition."""
    return status == EmployeeStatus.inactive or any(
        op == "is" and value == EmployeeStatus.inactive.value
        for op, value in _custom_status_values(custom_filter)
    )


def filters_on_status(status: EmployeeStatus | None, custom_filter: str | None) -> bool:
    return status is not None or bool(_custom_status_values(custom_filter))


def _employee_conditions(
    *,
    company_id: UUID,
    status: EmployeeStatus | None = None,
    department_id: UUID | None = None,
    employment_type: EmploymentType | None = None,
    manager_id: UUID | None = None,
    search: str | None = None,
    include_inactive: bool = True,
    custom_filter: str | None = None,
    hide_inactive: bool = False,
) -> list:
    conditions: list = [Employee.company_id == company_id]
    if status is not None:
        conditions.append(Employee.status == status)
    elif not include_inactive:
        conditions.append(Employee.status != EmployeeStatus.inactive)
    if hide_inactive:
        # Someone without the Employee Inactive Viewer group filtering on
        # status: "Status is not Active" must not bring inactive people back.
        conditions.append(Employee.status != EmployeeStatus.inactive)
    if department_id is not None:
        conditions.append(Employee.department_id == department_id)
    if employment_type is not None:
        conditions.append(Employee.employment_type == employment_type)
    if manager_id is not None:
        conditions.append(Employee.manager_id == manager_id)
    cond = _employee_search(search, include_department=True)
    if cond is not None:
        conditions.append(cond)
    custom = _custom_filter_clause(custom_filter)
    if custom is not None:
        conditions.append(custom)
    return conditions


def employees_select(
    *,
    company_id: UUID,
    status: EmployeeStatus | None = None,
    department_id: UUID | None = None,
    employment_type: EmploymentType | None = None,
    manager_id: UUID | None = None,
    search: str | None = None,
    sort: str | None = None,
    include_inactive: bool = True,
    custom_filter: str | None = None,
    group_by: str | None = None,
    hide_inactive: bool = False,
):
    """The employee register as a ``select`` the controller pages in SQL, so a
    page request reads one page of rows, not the whole roster."""
    stmt = (
        select(Employee)
        .outerjoin(Department, Employee.department_id == Department.id)
        .options(
            joinedload(Employee.department),
            joinedload(Employee.user).joinedload(User.profile),
        )
        .where(
            *_employee_conditions(
                company_id=company_id,
                status=status,
                department_id=department_id,
                employment_type=employment_type,
                manager_id=manager_id,
                search=search,
                include_inactive=include_inactive,
                custom_filter=custom_filter,
                hide_inactive=hide_inactive,
            )
        )
    )
    group_column = EMPLOYEE_GROUP_COLUMNS.get(group_by or "")
    if group_column is not None:
        stmt = stmt.order_by(group_column.asc())
    return _sort_employees(stmt, sort)


def list_employees(
    db: Session,
    *,
    company_id: UUID,
    status: EmployeeStatus | None = None,
    department_id: UUID | None = None,
    employment_type: EmploymentType | None = None,
    manager_id: UUID | None = None,
    search: str | None = None,
    sort: str | None = None,
    include_inactive: bool = True,
    custom_filter: str | None = None,
) -> list[Employee]:
    stmt = employees_select(
        company_id=company_id,
        status=status,
        department_id=department_id,
        employment_type=employment_type,
        manager_id=manager_id,
        search=search,
        sort=sort,
        include_inactive=include_inactive,
        custom_filter=custom_filter,
    )
    return list(db.execute(stmt).unique().scalars().all())


def employee_summary(
    db: Session,
    *,
    company_id: UUID,
    status: EmployeeStatus | None = None,
    department_id: UUID | None = None,
    employment_type: EmploymentType | None = None,
    manager_id: UUID | None = None,
    search: str | None = None,
    include_inactive: bool = True,
    custom_filter: str | None = None,
    hide_inactive: bool = False,
) -> dict:
    """Header figures for the paged register: totals over every matching row
    (not just the current page), and per-department counts computed with the
    same filters minus the department tab, so each tab's count is what that
    tab will show (QA CB-16)."""
    shared = {
        "company_id": company_id,
        "status": status,
        "employment_type": employment_type,
        "manager_id": manager_id,
        "search": search,
        "include_inactive": include_inactive,
        "custom_filter": custom_filter,
        "hide_inactive": hide_inactive,
    }
    where = _employee_conditions(department_id=department_id, **shared)
    month_start = datetime.combine(
        company_today(db, company_id).replace(day=1),
        datetime.min.time(),
        tzinfo=company_zone(db, company_id),
    )
    totals = db.execute(
        select(
            func.count(Employee.id),
            func.count(Employee.id).filter(Employee.status == EmployeeStatus.active),
            func.count(Employee.id).filter(Employee.created_at >= month_start),
            func.count(func.distinct(Employee.department_id)),
        )
        .select_from(Employee)
        .outerjoin(Department, Employee.department_id == Department.id)
        .where(*where)
    ).one()
    per_department = db.execute(
        select(Employee.department_id, func.count(Employee.id))
        .select_from(Employee)
        .outerjoin(Department, Employee.department_id == Department.id)
        .where(*_employee_conditions(**shared), Employee.department_id.isnot(None))
        .group_by(Employee.department_id)
    ).all()
    return {
        "total": totals[0],
        "active": totals[1],
        "new_this_month": totals[2],
        "department_count": totals[3],
        "by_department": {str(dept_id): n for dept_id, n in per_department},
    }


def list_trainer_options(db: Session, *, company_id: UUID) -> list[Employee]:
    """Employees eligible to be recorded as a hands-on/curriculum trainer —
    any employee with a linked user account (no training-role restriction;
    any employee can now be picked as the trainer on someone else's record)."""
    return (
        db.query(Employee)
        .filter(
            Employee.company_id == company_id,
            Employee.user_id.isnot(None),
        )
        .order_by(Employee.last_name.asc(), Employee.first_name.asc())
        .all()
    )


def list_directory(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    department_id: UUID | None = None,
    sort: str | None = None,
) -> list[Employee]:
    """Active-only employee list for the company-wide directory."""
    query = (
        db.query(Employee)
        .outerjoin(Department, Employee.department_id == Department.id)
        .options(joinedload(Employee.department))
        .filter(
            Employee.company_id == company_id,
            Employee.status == EmployeeStatus.active,
        )
    )
    if department_id is not None:
        query = query.filter(Employee.department_id == department_id)
    cond = _employee_search(q, include_department=True)
    if cond is not None:
        query = query.filter(cond)
    return _sort_employees(query, sort).all()


def get_employee(
    db: Session,
    employee_id: UUID,
    *,
    company_id: UUID,
) -> Employee:
    emp = (
        db.query(Employee)
        .options(
            joinedload(Employee.department),
            joinedload(Employee.job_position),
            joinedload(Employee.manager).joinedload(Employee.job_position),
            joinedload(Employee.job_function_manager),
            joinedload(Employee.direct_reports),
            joinedload(Employee.user).joinedload(User.profile),
        )
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found",
        )
    return emp


def get_linkable_users(db: Session, *, company_id: UUID) -> list[User]:
    """Available accounts for the employee link-account picker: users in this
    company, plus unclaimed accounts (no company yet — e.g. self-registered),
    excluding anyone already linked to another employee.

    Kept separate from the generic `/users/all` endpoint (gated on the `users`
    app) so hr_employees roles like Employee Admin/Manager — who have no
    `users`-app group — can still browse who to link.
    """
    return (
        db.query(User)
        .options(joinedload(User.profile))
        .filter(or_(User.company_id == company_id, User.company_id.is_(None)))
        .filter(User.portal_kind.is_(None))
        .filter(
            ~User.id.in_(select(Employee.user_id).where(Employee.user_id.is_not(None)))
        )
        .order_by(User.email)
        .all()
    )


def get_employee_by_user_id(
    db: Session,
    user_id: UUID,
    *,
    company_id: UUID,
) -> Employee:
    emp = (
        db.query(Employee)
        .options(
            joinedload(Employee.department),
            joinedload(Employee.job_position),
            joinedload(Employee.manager).joinedload(Employee.job_position),
            joinedload(Employee.direct_reports),
        )
        .filter(Employee.user_id == user_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No employee record is linked to your account",
        )
    return emp


def link_user(
    db: Session,
    employee_id: UUID,
    user_id: UUID,
    *,
    company_id: UUID,
) -> Employee:
    emp = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found"
        )

    _ensure_employee_active(emp)
    if emp.user_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This employee is already linked to a user",
        )

    user = (
        db.query(User)
        .filter(
            User.id == user_id,
            or_(User.company_id == company_id, User.company_id.is_(None)),
            User.portal_kind.is_(None),
        )
        .first()
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="User not found in this company",
        )

    conflicting = (
        db.query(Employee)
        .filter(Employee.user_id == user_id, Employee.id != employee_id)
        .first()
    )
    if conflicting:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This user is already linked to employee {conflicting.employee_number}",
        )

    # Claim an unclaimed (self-registered) account into this company at link time.
    if user.company_id is None:
        user.company_id = company_id

    emp.user_id = user_id
    safe_commit(db)
    return get_employee(db, employee_id, company_id=company_id)


def unlink_user(db: Session, employee_id: UUID, *, company_id: UUID) -> Employee:
    emp = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found"
        )

    if emp.user_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This employee is not linked to a user",
        )

    emp.user_id = None
    safe_commit(db)
    return get_employee(db, employee_id, company_id=company_id)


def link_partner(
    db: Session,
    employee_id: UUID,
    partner_id: UUID,
    *,
    company_id: UUID,
) -> Employee:
    emp = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found"
        )

    _ensure_employee_active(emp)
    if emp.partner_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This employee is already linked to a partner",
        )

    try:
        from api.v1.partners.models import Partner

        partner = (
            db.query(Partner)
            .filter(Partner.id == partner_id, Partner.company_id == company_id)
            .first()
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Partners module is not available",
        ) from exc

    if not partner:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Partner not found in this company",
        )

    emp.partner_id = partner_id
    safe_commit(db)
    return get_employee(db, employee_id, company_id=company_id)


def unlink_partner(db: Session, employee_id: UUID, *, company_id: UUID) -> Employee:
    emp = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found"
        )

    if emp.partner_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This employee is not linked to a partner",
        )

    emp.partner_id = None
    safe_commit(db)
    return get_employee(db, employee_id, company_id=company_id)


def create_employee(
    db: Session,
    data: EmployeeCreate,
    *,
    company_id: UUID,
) -> Employee:
    payload = data.model_dump()
    payload["employee_number"] = _clean_employee_number(payload["employee_number"])
    _validate_employee_number_unique(
        db, employee_number=payload["employee_number"], company_id=company_id
    )
    _check_date_of_birth(db, data.date_of_birth, company_id=company_id)
    _validate_department_id(db, department_id=data.department_id, company_id=company_id)
    _validate_job_position_id(
        db, job_position_id=data.job_position_id, company_id=company_id
    )
    _validate_manager_id(db, manager_id=data.manager_id, company_id=company_id)
    _validate_job_function_manager_id(
        db,
        employee_id=None,
        manager_id=data.job_function_manager_id,
        company_id=company_id,
    )

    if payload["employee_number"] is None:
        payload["employee_number"] = generate_employee_number(db, company_id=company_id)

    emp = Employee(company_id=company_id, **payload)
    db.add(emp)
    safe_commit(db)
    db.refresh(emp)

    # No org-chart cache patching needed here — get_org_chart_data reconciles
    # the saved layout against the live employee roster on every read, merging
    # in any new hire automatically (see _reconcile_saved_layout).
    if emp.manager_id or emp.job_function:
        invalidate_hr_org_chart_signature(db, company_id=company_id)

    return get_employee(db, emp.id, company_id=company_id)


# Fields an employee may edit on their OWN record without hr_employees:update.
# Everything else (status, job_title, manager/department, employment_type,
# employee_number, user_id/partner_id, names …) is privileged HR data and requires
# the update permission — otherwise an employee could self-promote or re-link their
# account. See qa/reports/2026-06-04-employees.md (HR-1, HR-2).
SELF_EDITABLE_EMPLOYEE_FIELDS = frozenset(
    {
        "preferred_name",
        "personal_email",
        "personal_phone",
        "date_of_birth",
        "gender",
        "nationality",
        "notes",
        "work_phone",
        "avatar",
    }
)


# The Job & Position tab: an employee's place in the organisation. Nobody
# changes these on their own record, whatever their HR permissions — HR (or
# another admin) does it for them.
OWN_RECORD_LOCKED_EMPLOYEE_FIELDS = {
    "job_title": "Job Title",
    "job_position_id": "Job Position",
    "department_id": "Department",
    "manager_id": "Reports To",
    "job_function": "Job Function",
    "job_function_manager_id": "Job Function Manager",
    "employment_type": "Employment Type",
    "status": "Status",
    "work_email": "Work Email",
    "work_phone": "Work Phone",
    "max_daily_hours": "Max Daily Hours",
    "max_weekly_hours": "Max Weekly Hours",
}

OWN_JOB_DETAILS_MESSAGE = (
    "You can't change your own job details. Ask HR to update them for you."
)


def _same_value(new, old) -> bool:
    """Equal as the employee record stores it: blank text is no value."""
    if isinstance(new, str):
        new = new.strip() or None
    if isinstance(old, str):
        old = old.strip() or None
    return new == old


def update_employee(
    db: Session,
    employee_id: UUID,
    data: EmployeeUpdate,
    *,
    company_id: UUID,
    restrict_to_personal: bool = False,
    actor_user_id: UUID | None = None,
) -> Employee:
    emp = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found",
        )

    payload = data.model_dump(exclude_unset=True)

    # Archived employees are read-only (QA CB-27): the only change allowed is
    # bringing them back (status → active / on leave).
    if emp.status == EmployeeStatus.inactive:
        reactivating = set(payload) == {"status"} and payload["status"] in (
            EmployeeStatus.active,
            EmployeeStatus.on_leave,
        )
        if not reactivating:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=INACTIVE_EMPLOYEE_MESSAGE
            )

    # On their own record nobody changes the Job & Position tab, even with HR
    # permissions. Unchanged values are fine: the form sends every field.
    if actor_user_id is not None and emp.user_id == actor_user_id:
        changed = [
            label
            for field, label in OWN_RECORD_LOCKED_EMPLOYEE_FIELDS.items()
            if field in payload and not _same_value(payload[field], getattr(emp, field))
        ]
        if changed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"{OWN_JOB_DETAILS_MESSAGE} ({', '.join(changed)})",
            )

    # Self-service edit (caller owns the record but lacks hr_employees:update):
    # only benign personal fields are writable.
    if restrict_to_personal:
        # The form sends every field: only one whose value changes counts,
        # and the unchanged rest are dropped rather than written back.
        disallowed = sorted(
            field
            for field in set(payload) - SELF_EDITABLE_EMPLOYEE_FIELDS
            if not _same_value(payload[field], getattr(emp, field))
        )
        payload = {
            field: value
            for field, value in payload.items()
            if field in SELF_EDITABLE_EMPLOYEE_FIELDS
        }
        if disallowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "You can only edit your own personal details. "
                    f"These fields require HR permission: {', '.join(disallowed)}"
                ),
            )

    if "employee_number" in payload:
        # An unchanged number is left alone even if it predates the code rule
        # (imported "EMP 0001"), so saving an unrelated field never fails on it.
        current = (emp.employee_number or "").lower()
        if (payload["employee_number"] or "").strip().lower() != current:
            payload["employee_number"] = _clean_employee_number(
                payload["employee_number"]
            )
            _validate_employee_number_unique(
                db,
                employee_number=payload["employee_number"],
                company_id=company_id,
                exclude_id=employee_id,
            )
        else:
            payload["employee_number"] = emp.employee_number
    if "date_of_birth" in payload:
        _check_date_of_birth(db, payload["date_of_birth"], company_id=company_id)
    if "department_id" in payload:
        _validate_department_id(
            db, department_id=payload["department_id"], company_id=company_id
        )
    if "job_position_id" in payload:
        _validate_job_position_id(
            db, job_position_id=payload["job_position_id"], company_id=company_id
        )
    if "manager_id" in payload:
        _validate_manager_id(
            db, manager_id=payload["manager_id"], company_id=company_id
        )
    if "job_function_manager_id" in payload:
        _validate_job_function_manager_id(
            db,
            employee_id=emp.id,
            manager_id=payload["job_function_manager_id"],
            company_id=company_id,
        )
    # The Job Function chart is drawn from these two, so a change to either
    # changes the signed org chart.
    job_function_changed = any(
        field in payload and not _same_value(payload[field], getattr(emp, field))
        for field in ("job_function", "job_function_manager_id")
    )

    # The job description prints the position and the title exactly as
    # stored (a change of case included), plus the title's standard text when
    # it has one — a change to any of them must be signed again.
    job_description_changed = (
        "job_title" in payload
        and (payload["job_title"] or "").strip() != (emp.job_title or "").strip()
    ) or (
        "job_position_id" in payload
        and payload["job_position_id"] != emp.job_position_id
    )

    for field, value in payload.items():
        setattr(emp, field, value)

    if job_description_changed:
        _mark_document_dirty(
            db, DocumentType.job_description, emp.id, company_id=company_id
        )

    safe_commit(db)

    if "manager_id" in payload or job_function_changed:
        # No org-chart cache patching needed — reconciliation on read always
        # recomputes edges fresh from the current manager_id, so this always
        # takes effect on the next chart load.
        invalidate_hr_org_chart_signature(db, company_id=company_id)

    return get_employee(db, employee_id, company_id=company_id)


def _validate_job_position_name_unique(
    db: Session,
    *,
    name: str,
    company_id: UUID,
    exclude_id: UUID | None = None,
) -> None:
    if name_taken(
        db,
        JobPosition.name,
        name,
        scope=(JobPosition.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=JobPosition.id,
    ):
        raise field_error(
            "name",
            f"A job position named '{normalize_name(name)}' already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )


def list_job_positions(
    db: Session,
    *,
    company_id: UUID,
    department_id: UUID | None = None,
    search: str | None = None,
    sort: str | None = None,
) -> list[tuple[JobPosition, int]]:
    employee_count_sq = (
        db.query(
            Employee.job_position_id.label("jp_id"),
            func.count(Employee.id).label("cnt"),
        )
        .filter(
            Employee.company_id == company_id,
            Employee.status == EmployeeStatus.active,
        )
        .group_by(Employee.job_position_id)
        .subquery()
    )

    employee_count = func.coalesce(employee_count_sq.c.cnt, 0)
    query = (
        db.query(JobPosition, employee_count.label("employee_count"))
        .options(joinedload(JobPosition.department))
        .outerjoin(employee_count_sq, JobPosition.id == employee_count_sq.c.jp_id)
        .outerjoin(Department, JobPosition.department_id == Department.id)
        .filter(JobPosition.company_id == company_id)
    )

    if department_id is not None:
        query = query.filter(JobPosition.department_id == department_id)
    cond = ilike_any(search, JobPosition.name, JobPosition.description, Department.name)
    if cond is not None:
        query = query.filter(cond)

    sort_columns = {
        "name": func.lower(JobPosition.name),
        "department": func.lower(Department.name),
        "employee_count": employee_count,
        "created_at": JobPosition.created_at,
    }
    query = apply_sort(
        query,
        sort,
        sort_columns,
        default=func.lower(JobPosition.name).asc(),
        tiebreak=JobPosition.id,
    )
    rows = query.all()
    return [(row[0], row[1]) for row in rows]


def get_job_position(
    db: Session,
    job_position_id: UUID,
    *,
    company_id: UUID,
) -> tuple[JobPosition, int]:
    jp = (
        db.query(JobPosition)
        .options(joinedload(JobPosition.department))
        .filter(JobPosition.id == job_position_id, JobPosition.company_id == company_id)
        .first()
    )
    if not jp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job position not found",
        )
    count = (
        db.query(func.count(Employee.id))
        .filter(
            Employee.job_position_id == job_position_id,
            Employee.status == EmployeeStatus.active,
        )
        .scalar()
    )
    return (jp, count)


def create_job_position(
    db: Session,
    data: JobPositionCreate,
    *,
    company_id: UUID,
) -> tuple[JobPosition, int]:
    _validate_job_position_name_unique(db, name=data.name, company_id=company_id)
    _validate_department_id(db, department_id=data.department_id, company_id=company_id)

    payload = data.model_dump()
    payload["name"] = normalize_name(payload["name"])
    jp = JobPosition(company_id=company_id, **payload)
    db.add(jp)
    safe_commit(db)
    db.refresh(jp)
    return get_job_position(db, jp.id, company_id=company_id)


def update_job_position(
    db: Session,
    job_position_id: UUID,
    data: JobPositionUpdate,
    *,
    company_id: UUID,
) -> tuple[JobPosition, int]:
    jp = (
        db.query(JobPosition)
        .filter(JobPosition.id == job_position_id, JobPosition.company_id == company_id)
        .first()
    )
    if not jp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job position not found",
        )

    payload = data.model_dump(exclude_unset=True)

    if "name" in payload:
        payload["name"] = _required_name(payload["name"])
        _validate_job_position_name_unique(
            db, name=payload["name"], company_id=company_id, exclude_id=job_position_id
        )
    if "department_id" in payload:
        _validate_department_id(
            db, department_id=payload["department_id"], company_id=company_id
        )

    for field, value in payload.items():
        setattr(jp, field, value)

    safe_commit(db)
    return get_job_position(db, job_position_id, company_id=company_id)


def delete_job_position(
    db: Session,
    job_position_id: UUID,
    *,
    company_id: UUID,
) -> None:
    jp = (
        db.query(JobPosition)
        .filter(JobPosition.id == job_position_id, JobPosition.company_id == company_id)
        .first()
    )
    if not jp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job position not found",
        )
    # Employees point here with ON DELETE SET NULL — deleting would silently
    # strip their position (including inactive employees, whom the list's
    # active-only count doesn't show). Refuse and say why (QA CB-28).
    in_use = (
        db.query(func.count(Employee.id))
        .filter(
            Employee.job_position_id == job_position_id,
            Employee.company_id == company_id,
        )
        .scalar()
    )
    if in_use:
        noun = "employee" if in_use == 1 else "employees"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This job position is used by {in_use} {noun} and can't be "
                "deleted. Reassign them first."
            ),
        )
    db.delete(jp)
    safe_commit(db)


def deactivate_employee(
    db: Session,
    employee_id: UUID,
    *,
    company_id: UUID,
) -> Employee:
    emp = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found",
        )
    if emp.status == EmployeeStatus.inactive:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Employee is already inactive",
        )
    emp.status = EmployeeStatus.inactive
    if emp.end_date is None:
        emp.end_date = company_today(db, company_id)

    db.query(Department).filter(
        Department.manager_id == employee_id,
        Department.company_id == company_id,
    ).update({"manager_id": None}, synchronize_session="fetch")

    db.query(Employee).filter(
        Employee.manager_id == employee_id,
        Employee.company_id == company_id,
    ).update({"manager_id": None}, synchronize_session="fetch")
    db.query(Employee).filter(
        Employee.job_function_manager_id == employee_id,
        Employee.company_id == company_id,
    ).update({"job_function_manager_id": None}, synchronize_session="fetch")

    safe_commit(db)
    # No org-chart cache patching needed — get_org_chart_employees only
    # returns active employees, so reconciliation on read already excludes
    # them from the saved layout.
    # Deactivation also reparents any direct reports to no manager (above) —
    # a structural change on its own, even for a manager-less deactivated employee.
    invalidate_hr_org_chart_signature(db, company_id=company_id)
    return get_employee(db, employee_id, company_id=company_id)


def bulk_deactivate_employees(
    db: Session, employee_ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    deleted_ids: list[UUID] = []
    failed: list[BulkDeleteFailure] = []
    for employee_id in employee_ids:
        try:
            deactivate_employee(db, employee_id, company_id=company_id)
            deleted_ids.append(employee_id)
        except HTTPException as exc:
            db.rollback()
            reason = exc.detail if isinstance(exc.detail, str) else "Failed to delete"
            failed.append(BulkDeleteFailure(id=employee_id, reason=reason))
    return BulkDeleteResult(deleted_ids=deleted_ids, failed=failed)


def activate_employee(
    db: Session,
    employee_id: UUID,
    *,
    company_id: UUID,
) -> Employee:
    emp = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found",
        )
    if emp.status == EmployeeStatus.active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Employee is already active",
        )
    emp.status = EmployeeStatus.active
    safe_commit(db)
    # No org-chart cache patching needed — reconciliation on read merges them
    # back in as soon as they're active again.
    if emp.manager_id:
        invalidate_hr_org_chart_signature(db, company_id=company_id)
    return get_employee(db, employee_id, company_id=company_id)


def get_org_tree(
    db: Session,
    employee_id: UUID,
    *,
    company_id: UUID,
) -> tuple[Employee, list[Employee], list[Employee], dict[UUID, int]]:
    employee = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .options(joinedload(Employee.department))
        .first()
    )
    if not employee:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found",
        )

    manager_chain: list[Employee] = []
    seen_ids: set[UUID] = {employee_id}
    current = employee
    depth = 0

    while current.manager_id is not None:
        if depth >= 10:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Manager chain exceeds maximum depth — possible circular reference",
            )
        if current.manager_id in seen_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Circular manager chain detected",
            )
        seen_ids.add(current.manager_id)
        mgr = (
            db.query(Employee)
            .filter(
                Employee.id == current.manager_id, Employee.company_id == company_id
            )
            .options(joinedload(Employee.department))
            .first()
        )
        if not mgr:
            break
        manager_chain.append(mgr)
        current = mgr
        depth += 1

    direct_reports = (
        db.query(Employee)
        .filter(
            Employee.manager_id == employee_id,
            Employee.status == EmployeeStatus.active,
            Employee.company_id == company_id,
        )
        .options(joinedload(Employee.department))
        .all()
    )

    report_counts: dict[UUID, int] = {}
    for r in direct_reports:
        count = (
            db.query(func.count(Employee.id))
            .filter(Employee.manager_id == r.id, Employee.company_id == company_id)
            .scalar()
        )
        report_counts[r.id] = count or 0

    return employee, manager_chain, direct_reports, report_counts


# ── Job Titles ────────────────────────────────────────────────────────────────


def _ensure_unique_name(
    db: Session,
    model,
    *,
    name: str,
    company_id: UUID,
    label: str,
    exclude_id: UUID | None = None,
) -> None:
    """Config/catalog names are unique per company ignoring case and extra
    spaces (QA CB-13). ``name_taken`` compares exactly, so a "%" or "_" in a
    name is no longer a LIKE wildcard either (CB-15)."""
    if name_taken(
        db,
        model.name,
        name,
        scope=(model.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=model.id,
    ):
        article = "An" if label[:1].lower() in "aeiou" else "A"
        raise field_error(
            "name",
            f"{article} {label} named '{normalize_name(name)}' already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )


def _required_name(name: str | None) -> str:
    cleaned = normalize_name(name)
    if not cleaned:
        raise field_error("name", "Name is required.")
    return cleaned


JOB_TITLE_SORT_COLUMNS = {
    "name": func.lower(JobTitle.name),
    "description": func.lower(JobTitle.description),
    "created_at": JobTitle.created_at,
}


def _validate_job_title_name_unique(
    db: Session, *, name: str, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    _ensure_unique_name(
        db,
        JobTitle,
        name=name,
        company_id=company_id,
        label="job title",
        exclude_id=exclude_id,
    )


def list_job_titles(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    sort: str | None = None,
) -> list[JobTitle]:
    q = db.query(JobTitle).filter(JobTitle.company_id == company_id)
    cond = ilike_any(search, JobTitle.name, JobTitle.description)
    if cond is not None:
        q = q.filter(cond)
    return apply_sort(
        q,
        sort,
        JOB_TITLE_SORT_COLUMNS,
        default=func.lower(JobTitle.name).asc(),
        tiebreak=JobTitle.id,
    ).all()


def get_job_title(db: Session, job_title_id: UUID, *, company_id: UUID) -> JobTitle:
    jt = (
        db.query(JobTitle)
        .filter(JobTitle.id == job_title_id, JobTitle.company_id == company_id)
        .first()
    )
    if not jt:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Job title not found"
        )
    return jt


def _employees_with_job_title(
    db: Session, name: str, *, company_id: UUID
) -> list[Employee]:
    """Employees holding a job title. Employee.job_title is a plain string (the
    title's name, picked from the config list), so the link is by name,
    ignoring case and surrounding spaces like the title's own uniqueness rule."""
    return (
        db.query(Employee)
        .filter(
            Employee.company_id == company_id,
            func.lower(func.trim(Employee.job_title)) == name.strip().lower(),
        )
        .all()
    )


def _employee_job_title_row(
    db: Session, employee: Employee, *, company_id: UUID
) -> JobTitle | None:
    """The configured job title the employee holds, matched by name."""
    if not (employee.job_title or "").strip():
        return None
    return (
        db.query(JobTitle)
        .filter(
            JobTitle.company_id == company_id,
            func.lower(JobTitle.name) == employee.job_title.strip().lower(),
        )
        .first()
    )


# The sections that make a job title's text the employee's job description.
# The Equal Opportunity Statement alone doesn't: it only overrides the
# company-wide statement printed under whatever description the employee has.
_JOB_DESCRIPTION_BODY_SECTIONS = tuple(
    f for f in JOB_DESCRIPTION_SECTIONS if f != "equal_opportunity_statement"
)


def job_title_for_employee(
    db: Session, employee: Employee, *, company_id: UUID
) -> JobTitle | None:
    """The configured job title whose standard job description this employee
    inherits — None when they have no title, it isn't in the config list, or
    it has no job-description section filled in."""
    jt = _employee_job_title_row(db, employee, company_id=company_id)
    if jt is None or not any(getattr(jt, f) for f in _JOB_DESCRIPTION_BODY_SECTIONS):
        return None
    return jt


def equal_opportunity_statement_for(
    db: Session, employee: Employee, *, company_id: UUID
) -> tuple[str | None, Literal["job_title", "company"] | None]:
    """(statement, source) printed on this employee's job description: their
    job title's own statement, else the company-wide one, else none."""
    jt = _employee_job_title_row(db, employee, company_id=company_id)
    if jt is not None and jt.equal_opportunity_statement:
        return jt.equal_opportunity_statement, "job_title"
    settings = _hr_settings_row(db, company_id=company_id)
    if settings is not None and settings.equal_opportunity_statement:
        return settings.equal_opportunity_statement, "company"
    return None, None


def create_job_title(
    db: Session, data: JobTitleCreate, *, company_id: UUID
) -> JobTitle:
    name = _required_name(data.name)
    _validate_job_title_name_unique(db, name=name, company_id=company_id)
    jt = JobTitle(
        company_id=company_id,
        name=name,
        description=data.description,
        **{f: getattr(data, f) for f in JOB_DESCRIPTION_SECTIONS},
    )
    db.add(jt)
    # Employees may already carry this title (typed before it was configured):
    # a description appearing on their printout voids their signed copy.
    if any(getattr(jt, f) for f in JOB_DESCRIPTION_SECTIONS):
        for emp in _employees_with_job_title(db, name, company_id=company_id):
            _mark_document_dirty(
                db, DocumentType.job_description, emp.id, company_id=company_id
            )
    safe_commit(db)
    db.refresh(jt)
    return jt


def update_job_title(
    db: Session, job_title_id: UUID, data: JobTitleUpdate, *, company_id: UUID
) -> JobTitle:
    jt = get_job_title(db, job_title_id, company_id=company_id)
    old_name = jt.name
    old_sections = {f: getattr(jt, f) for f in JOB_DESCRIPTION_SECTIONS}
    if data.name is not None:
        name = _required_name(data.name)
        _validate_job_title_name_unique(
            db, name=name, company_id=company_id, exclude_id=job_title_id
        )
        jt.name = name
    if "description" in data.model_fields_set:
        jt.description = data.description
    for f in JOB_DESCRIPTION_SECTIONS:
        if f in data.model_fields_set:
            setattr(jt, f, getattr(data, f))

    renamed = jt.name != old_name
    sections_changed = any(getattr(jt, f) != old for f, old in old_sections.items())
    if renamed or sections_changed:
        holders = _employees_with_job_title(db, old_name, company_id=company_id)
        for emp in holders:
            # Keep holders on the renamed title rather than orphaning them on
            # the old name (Chatter logs the change on each employee).
            if renamed:
                emp.job_title = jt.name
            # Their printed job description changed, so a signed one must be
            # signed again — same as editing an employee's own text.
            _mark_document_dirty(
                db, DocumentType.job_description, emp.id, company_id=company_id
            )
    safe_commit(db)
    db.refresh(jt)
    return jt


def delete_job_title(db: Session, job_title_id: UUID, *, company_id: UUID) -> None:
    jt = get_job_title(db, job_title_id, company_id=company_id)
    holders = len(_employees_with_job_title(db, jt.name, company_id=company_id))
    if holders:
        # QA CB-28: an in-use record can't be deleted. Deleting it would also
        # silently drop the job description its holders print.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"'{jt.name}' is the job title of {holders} "
                f"employee{'s' if holders != 1 else ''} and can't be deleted. "
                "Change their job title first."
            ),
        )
    db.delete(jt)
    safe_commit(db)


# ── HR Settings ───────────────────────────────────────────────────────────────


def _hr_settings_row(db: Session, *, company_id: UUID) -> HrSettings | None:
    return db.query(HrSettings).filter(HrSettings.company_id == company_id).first()


def get_hr_settings(db: Session, *, company_id: UUID) -> HrSettingsResponse:
    row = _hr_settings_row(db, company_id=company_id)
    return HrSettingsResponse(
        equal_opportunity_statement=row.equal_opportunity_statement if row else None
    )


def update_hr_settings(
    db: Session, data: HrSettingsUpdate, *, company_id: UUID
) -> HrSettingsResponse:
    row = _hr_settings_row(db, company_id=company_id)
    if row is None:
        row = HrSettings(company_id=company_id)
        db.add(row)
    old_statement = row.equal_opportunity_statement
    if "equal_opportunity_statement" in data.model_fields_set:
        row.equal_opportunity_statement = data.equal_opportunity_statement

    if row.equal_opportunity_statement != old_statement:
        # Every job description that prints the company-wide statement changed,
        # so a signed one must be signed again. Holders of a title with its own
        # statement print that instead and are left alone.
        overriding = {
            name.strip().lower()
            for (name,) in db.query(JobTitle.name).filter(
                JobTitle.company_id == company_id,
                JobTitle.equal_opportunity_statement.isnot(None),
            )
        }
        signed = (
            db.query(Employee)
            .join(HrSignableDocument, HrSignableDocument.employee_id == Employee.id)
            .filter(
                Employee.company_id == company_id,
                HrSignableDocument.document_type == DocumentType.job_description,
            )
            .all()
        )
        for emp in signed:
            if (emp.job_title or "").strip().lower() not in overriding:
                _mark_document_dirty(
                    db, DocumentType.job_description, emp.id, company_id=company_id
                )
    safe_commit(db)
    return get_hr_settings(db, company_id=company_id)


# ── Work Locations ────────────────────────────────────────────────────────────


WORK_LOCATION_SORT_COLUMNS = {
    "name": func.lower(WorkLocation.name),
    "location_type": WorkLocation.location_type,
    "address": func.lower(WorkLocation.address),
    "created_at": WorkLocation.created_at,
}


def _validate_work_location_name_unique(
    db: Session, *, name: str, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    _ensure_unique_name(
        db,
        WorkLocation,
        name=name,
        company_id=company_id,
        label="work location",
        exclude_id=exclude_id,
    )


def list_work_locations(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    sort: str | None = None,
) -> list[WorkLocation]:
    q = db.query(WorkLocation).filter(WorkLocation.company_id == company_id)
    cond = ilike_any(search, WorkLocation.name, WorkLocation.address)
    if cond is not None:
        q = q.filter(cond)
    return apply_sort(
        q,
        sort,
        WORK_LOCATION_SORT_COLUMNS,
        default=func.lower(WorkLocation.name).asc(),
        tiebreak=WorkLocation.id,
    ).all()


def get_work_location(
    db: Session, work_location_id: UUID, *, company_id: UUID
) -> WorkLocation:
    wl = (
        db.query(WorkLocation)
        .filter(
            WorkLocation.id == work_location_id, WorkLocation.company_id == company_id
        )
        .first()
    )
    if not wl:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Work location not found"
        )
    return wl


def create_work_location(
    db: Session, data: WorkLocationCreate, *, company_id: UUID
) -> WorkLocation:
    name = _required_name(data.name)
    _validate_work_location_name_unique(db, name=name, company_id=company_id)
    wl = WorkLocation(
        company_id=company_id,
        name=name,
        location_type=data.location_type,
        address=data.address,
    )
    db.add(wl)
    safe_commit(db)
    db.refresh(wl)
    return wl


def update_work_location(
    db: Session, work_location_id: UUID, data: WorkLocationUpdate, *, company_id: UUID
) -> WorkLocation:
    wl = get_work_location(db, work_location_id, company_id=company_id)
    if data.name is not None:
        name = _required_name(data.name)
        _validate_work_location_name_unique(
            db, name=name, company_id=company_id, exclude_id=work_location_id
        )
        wl.name = name
    if data.location_type is not None:
        wl.location_type = data.location_type
    if "address" in data.model_fields_set:
        wl.address = data.address
    safe_commit(db)
    db.refresh(wl)
    return wl


def delete_work_location(
    db: Session, work_location_id: UUID, *, company_id: UUID
) -> None:
    wl = get_work_location(db, work_location_id, company_id=company_id)
    db.delete(wl)
    safe_commit(db)


# ── Activity Types ────────────────────────────────────────────────────────────


ACTIVITY_TYPE_SORT_COLUMNS = {
    "name": func.lower(ActivityType.name),
    "icon": func.lower(ActivityType.icon),
    "default_note": func.lower(ActivityType.default_note),
    "created_at": ActivityType.created_at,
}


def _validate_activity_type_name_unique(
    db: Session, *, name: str, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    _ensure_unique_name(
        db,
        ActivityType,
        name=name,
        company_id=company_id,
        label="activity type",
        exclude_id=exclude_id,
    )


def list_activity_types(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    sort: str | None = None,
) -> list[ActivityType]:
    q = db.query(ActivityType).filter(ActivityType.company_id == company_id)
    cond = ilike_any(search, ActivityType.name, ActivityType.default_note)
    if cond is not None:
        q = q.filter(cond)
    return apply_sort(
        q,
        sort,
        ACTIVITY_TYPE_SORT_COLUMNS,
        default=func.lower(ActivityType.name).asc(),
        tiebreak=ActivityType.id,
    ).all()


def get_activity_type(
    db: Session, activity_type_id: UUID, *, company_id: UUID
) -> ActivityType:
    at = (
        db.query(ActivityType)
        .filter(
            ActivityType.id == activity_type_id, ActivityType.company_id == company_id
        )
        .first()
    )
    if not at:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Activity type not found"
        )
    return at


def create_activity_type(
    db: Session, data: ActivityTypeCreate, *, company_id: UUID
) -> ActivityType:
    name = _required_name(data.name)
    _validate_activity_type_name_unique(db, name=name, company_id=company_id)
    at = ActivityType(
        company_id=company_id,
        name=name,
        icon=data.icon,
        default_note=data.default_note,
    )
    db.add(at)
    safe_commit(db)
    db.refresh(at)
    return at


def update_activity_type(
    db: Session, activity_type_id: UUID, data: ActivityTypeUpdate, *, company_id: UUID
) -> ActivityType:
    at = get_activity_type(db, activity_type_id, company_id=company_id)
    if data.name is not None:
        name = _required_name(data.name)
        _validate_activity_type_name_unique(
            db, name=name, company_id=company_id, exclude_id=activity_type_id
        )
        at.name = name
    # Sent-but-null clears the field (the form sends null for an emptied input);
    # only an omitted key leaves it alone.
    if "icon" in data.model_fields_set:
        at.icon = data.icon
    if "default_note" in data.model_fields_set:
        at.default_note = data.default_note
    safe_commit(db)
    db.refresh(at)
    return at


def delete_activity_type(
    db: Session, activity_type_id: UUID, *, company_id: UUID
) -> None:
    at = get_activity_type(db, activity_type_id, company_id=company_id)
    db.delete(at)
    safe_commit(db)


# ── Org Chart ─────────────────────────────────────────────────────────────────


def get_org_chart_employees(db: Session, *, company_id: UUID) -> list[OrgChartEmployee]:
    rows = (
        db.query(Employee, Department.name.label("dept_name"))
        .outerjoin(Department, Employee.department_id == Department.id)
        .options(joinedload(Employee.user).joinedload(User.profile))
        .filter(
            Employee.company_id == company_id,
            Employee.status == EmployeeStatus.active,
        )
        .all()
    )
    result = []
    for emp, dept_name in rows:
        name = emp.preferred_name or f"{emp.first_name} {emp.last_name}"
        # Employees have no photo-upload feature of their own — fall back to the
        # picture on their linked user account (uploaded via Settings > Profile).
        avatar = emp.avatar or (
            emp.user.profile.picture if emp.user and emp.user.profile else None
        )
        result.append(
            OrgChartEmployee(
                id=str(emp.id),
                name=name,
                job_title=emp.job_title,
                avatar=avatar,
                manager_id=str(emp.manager_id) if emp.manager_id else None,
                department_name=dept_name,
                job_function=emp.job_function,
                job_function_manager_id=(
                    str(emp.job_function_manager_id)
                    if emp.job_function_manager_id
                    else None
                ),
            )
        )
    return result


# Where each view's saved layout lives on HrOrgChartData.
_ORG_CHART_FIELDS = {
    OrgChartVariant.standard: "data",
    OrgChartVariant.with_images: "data_img",
    OrgChartVariant.redacted: "redacted_data",
    OrgChartVariant.job_function: "job_data",
}


def _job_function_lines(
    employees: list[OrgChartEmployee],
) -> tuple[list[OrgChartEmployee], dict[str, str | None]]:
    """Who appears on the Job Function chart, and whom each hangs from.

    Everyone with a job function appears, under their Job Function Manager —
    or, when that is unset or has no job function of their own, under the top
    of the organisation (the head of the regular org chart), as the Odoo
    addon hung them under its CEO. The top always appears, so the chart is
    one tree."""
    by_id = {e.id: e for e in employees}
    reports: dict[str, list[str]] = {}
    for e in employees:
        if e.manager_id and e.manager_id in by_id:
            reports.setdefault(e.manager_id, []).append(e.id)

    def headcount(root_id: str) -> int:
        seen, stack = {root_id}, [root_id]
        while stack:
            for child in reports.get(stack.pop(), []):
                if child not in seen:
                    seen.add(child)
                    stack.append(child)
        return len(seen)

    tops = [e for e in employees if not (e.manager_id and e.manager_id in by_id)]
    top = max(tops, key=lambda e: headcount(e.id), default=None)

    members = [e for e in employees if e.job_function or (top and e.id == top.id)]
    member_ids = {e.id for e in members}
    parent_of: dict[str, str | None] = {}
    for e in members:
        if top and e.id == top.id:
            parent_of[e.id] = None
            continue
        manager = e.job_function_manager_id
        has_function = manager in member_ids and bool(by_id[manager].job_function)
        parent_of[e.id] = manager if has_function else (top.id if top else None)
    return members, parent_of


def get_org_chart_data(
    db: Session, *, company_id: UUID, variant: OrgChartVariant
) -> OrgChartDataResponse:
    row = (
        db.query(HrOrgChartData).filter(HrOrgChartData.company_id == company_id).first()
    )
    if not row:
        return OrgChartDataResponse(variant=variant, records=None)
    if row.layout_mode == OrgChartLayoutMode.rules:
        # Built fresh from the live roster on every read and never stored:
        # there are no positions to go stale.
        settings = load_settings(row.layout_mode, row.layout_rules)
        employees = get_org_chart_employees(db, company_id=company_id)
        records = apply_layout_rules(
            _reconcile_saved_layout([], employees, variant),
            settings.rules,
            names={e.id: e.name for e in employees},
        )
        return OrgChartDataResponse(
            variant=variant, records=records, layout_mode=OrgChartLayoutMode.rules
        )
    field = _ORG_CHART_FIELDS[variant]
    records = getattr(row, field)
    if records:
        employees = get_org_chart_employees(db, company_id=company_id)
        reconciled = _reconcile_saved_layout(records, employees, variant)
        if reconciled != records:
            setattr(row, field, reconciled)
            flag_modified(row, field)
            safe_commit(db)
            records = reconciled
    return OrgChartDataResponse(variant=variant, records=records)


def save_org_chart_data(
    db: Session,
    *,
    company_id: UUID,
    variant: OrgChartVariant,
    records: list,
) -> None:
    row = (
        db.query(HrOrgChartData).filter(HrOrgChartData.company_id == company_id).first()
    )
    if not row:
        row = HrOrgChartData(company_id=company_id)
        db.add(row)
    field = _ORG_CHART_FIELDS[variant]
    setattr(row, field, records)
    flag_modified(row, field)
    safe_commit(db)


def get_org_chart_settings(db: Session, *, company_id: UUID) -> OrgChartSettings:
    row = (
        db.query(HrOrgChartData).filter(HrOrgChartData.company_id == company_id).first()
    )
    if not row:
        return OrgChartSettings()
    return load_settings(row.layout_mode, row.layout_rules)


def save_org_chart_settings(
    db: Session, *, company_id: UUID, settings: OrgChartSettings
) -> OrgChartSettings:
    """One setting for all four views. The saved manual layouts are left as
    they are, so switching back to manual brings them back."""
    row = (
        db.query(HrOrgChartData).filter(HrOrgChartData.company_id == company_id).first()
    )
    if not row:
        row = HrOrgChartData(company_id=company_id)
        db.add(row)
    row.layout_mode = settings.layout_mode.value
    row.layout_rules = dump_rules(settings.rules)
    flag_modified(row, "layout_rules")
    safe_commit(db)
    return load_settings(row.layout_mode, row.layout_rules)


def _make_org_node(emp: OrgChartEmployee, variant: OrgChartVariant) -> dict:
    if variant == OrgChartVariant.with_images:
        return {
            "id": emp.id,
            "text": emp.job_title or "",
            "title": emp.name,
            "img": emp.avatar or "",
        }
    if variant == OrgChartVariant.redacted:
        return {"id": emp.id, "text": emp.job_title or "", "title": ""}
    if variant == OrgChartVariant.job_function:
        # Function first, then name — as the Odoo Job Function chart read.
        return {
            "id": emp.id,
            "text": f"{emp.job_function or emp.job_title or ''}\n{emp.name}",
        }
    return {"id": emp.id, "text": f"{emp.name}\n{emp.job_title or ''}"}


_NODE_WIDTH = 140
_NODE_HEIGHT = 90
_HORIZONTAL_NUDGE = 40
_VERTICAL_GAP = 40


def _fallback_position(
    sibling_positions: list[dict], parent_position: dict | None
) -> dict | None:
    """Where to place a node with no saved x/y.

    DHTMLX only auto-arranges the whole tree when *no* node has an explicit
    position. The moment a single node in the saved layout has been through
    "Edit Layout" -> "Apply", the rest render at whatever raw coordinate they
    lack — which for a coordinate-less node can land far outside the
    manually-arranged area, forcing a scroll to find it. Anchoring on the
    rightmost already-positioned sibling (or the parent, if this is its first
    positioned child) keeps new nodes visually near the existing layout — a
    small horizontal nudge plus a full row down — rather than off in open
    canvas space. Returns None when nothing nearby has a position yet, in
    which case the node is left coordinate-less for DHTMLX to auto-arrange.
    """
    if sibling_positions:
        anchor = max(sibling_positions, key=lambda p: p["x"])
        return {
            "x": anchor["x"] + _HORIZONTAL_NUDGE,
            "y": anchor["y"] + anchor.get("height", _NODE_HEIGHT) + _VERTICAL_GAP,
        }
    if parent_position:
        return {
            "x": parent_position["x"],
            "y": parent_position["y"]
            + parent_position.get("height", _NODE_HEIGHT)
            + _VERTICAL_GAP,
        }
    return None


def _reconcile_saved_layout(
    records: list, employees: list[OrgChartEmployee], variant: OrgChartVariant
) -> list:
    """Self-healing reconciliation, run on every read (get_org_chart_data).

    Rather than trying to hand-patch the saved layout at write time for every
    possible mutation (create/update/deactivate — the old apply_chart_sync
    approach), reconcile the saved node list against the live employee roster
    on every load:
      - an employee already present keeps their position — including any
        manually-dragged x/y from "Edit Layout" — but has their display
        text/title/img refreshed from the live record, so a rename always
        shows up without losing the manual layout;
      - a live employee missing from the saved layout (a new hire, or anyone
        write-time patching missed for any reason) is merged in. If nobody
        near them (their manager or a sibling) has an explicit position yet,
        they're left coordinate-less for DHTMLX's own auto-arrange; otherwise
        they're anchored near that neighbor (see _fallback_position) instead
        of landing wherever DHTMLX's per-node fallback puts a stray
        coordinate-less node in an otherwise manually-arranged tree;
      - anyone no longer active is dropped, as before.
    Edges are always recomputed fresh from the current manager_id values
    instead of being carried forward from the saved blob, so a manager
    reassignment can never silently fail to take effect — there is no stale
    edge state left over to go wrong.
    """
    if variant == OrgChartVariant.job_function:
        employees, parent_of = _job_function_lines(employees)
    else:
        parent_of = {emp.id: emp.manager_id for emp in employees}
    active_ids = {emp.id for emp in employees}
    existing_by_id = {
        r["id"]: r for r in records if "from" not in r and r.get("id") in active_ids
    }

    positioned_by_parent: dict[str | None, list[dict]] = {}
    for emp in employees:
        existing = existing_by_id.get(emp.id)
        if existing and "x" in existing and "y" in existing:
            positioned_by_parent.setdefault(parent_of[emp.id], []).append(existing)

    nodes = []
    for emp in employees:
        existing = existing_by_id.get(emp.id)
        fresh = _make_org_node(emp, variant)
        node = {**existing, **fresh} if existing else fresh
        if "x" not in node:
            parent_node = (
                existing_by_id.get(parent_of[emp.id]) if parent_of[emp.id] else None
            )
            if parent_node and ("x" not in parent_node or "y" not in parent_node):
                parent_node = None
            position = _fallback_position(
                positioned_by_parent.get(parent_of[emp.id], []), parent_node
            )
            if position:
                node = {**node, **position}
                positioned_by_parent.setdefault(parent_of[emp.id], []).append(node)
        nodes.append(node)
    node_ids = {n["id"] for n in nodes}
    edges = [
        {
            "id": f"{parent_of[emp.id]}-{emp.id}",
            "from": parent_of[emp.id],
            "to": emp.id,
            "type": "line",
        }
        for emp in employees
        if emp.id in node_ids and parent_of[emp.id] and parent_of[emp.id] in node_ids
    ]

    # DHTMLX's org-layout auto-arrange assumes a single-rooted tree and throws
    # (blanking the ENTIRE diagram) when the data forms a forest of more than
    # one disconnected root. That happens whenever more than one employee has
    # no manager_id — the org's real top-of-chart executive (who legitimately
    # has no manager) plus anyone who simply hasn't been assigned a manager
    # yet. Rather than inventing a placeholder node for the latter, leave them
    # off the board entirely: keep only the root with the most descendants
    # (the real org root) and its whole reporting tree; everyone else not yet
    # connected into it — and, since a forest is disjoint, anyone hanging off
    # them too — simply doesn't render until someone sets their manager
    # (mirrors the frontend fix in nodesToDhtmlx). The common single-root case
    # is left as-is.
    has_incoming = {e["to"] for e in edges}
    roots = [n["id"] for n in nodes if n["id"] not in has_incoming]
    if len(roots) > 1:
        children_by_parent: dict[str, list[str]] = {}
        for e in edges:
            children_by_parent.setdefault(e["from"], []).append(e["to"])

        def _reachable_from(root_id: str) -> set[str]:
            seen = {root_id}
            stack = [root_id]
            while stack:
                current = stack.pop()
                for child in children_by_parent.get(current, []):
                    if child not in seen:
                        seen.add(child)
                        stack.append(child)
            return seen

        visible_ids = max(
            (_reachable_from(root) for root in roots), key=len, default=node_ids
        )
        nodes = [n for n in nodes if n["id"] in visible_ids]
        edges = [
            e for e in edges if e["from"] in visible_ids and e["to"] in visible_ids
        ]

    return nodes + edges


# ── Org Chart signature sign-off ───────────────────────────────────────────────


def get_hr_org_chart_signature(
    db: Session, *, company_id: UUID
) -> OrgChartSignatureResponse:
    row = (
        db.query(HrOrgChartSignature)
        .filter(HrOrgChartSignature.company_id == company_id)
        .first()
    )
    if not row or not row.signed_at:
        return OrgChartSignatureResponse(signed=False)
    name, title = resolve_signer_identity(
        db, user_id=row.signed_by_id, company_id=company_id
    )
    return OrgChartSignatureResponse(
        signed=True,
        signed_by_name=name,
        signed_by_title=title,
        signed_at=row.signed_at,
        signature=row.signature,
    )


def sign_hr_org_chart(
    db: Session, *, company_id: UUID, user_id: UUID, signature: str, pin: str
) -> OrgChartSignatureResponse:
    validate_signature_data_url(signature)
    verify_user_pin(db, user_id, pin)

    row = (
        db.query(HrOrgChartSignature)
        .filter(HrOrgChartSignature.company_id == company_id)
        .first()
    )
    if not row:
        row = HrOrgChartSignature(company_id=company_id)
        db.add(row)
    row.signed_by_id = user_id
    row.signed_at = datetime.now(UTC)
    row.signature = signature
    safe_commit(db)
    return get_hr_org_chart_signature(db, company_id=company_id)


def invalidate_hr_org_chart_signature(db: Session, *, company_id: UUID) -> None:
    row = (
        db.query(HrOrgChartSignature)
        .filter(HrOrgChartSignature.company_id == company_id)
        .first()
    )
    if not row or not row.signed_at:
        return  # already unsigned — no-op, don't spam a re-sign email
    row.signed_by_id = None
    row.signed_at = None
    row.signature = None
    safe_commit(db)
    notify_org_chart_needs_resign(
        db, company_id=company_id, app_name="hr_employees", chart_label="HR"
    )


# ── Onboarding: default task seed ─────────────────────────────────────────────

_DEFAULT_TASKS: list[dict] = [
    # Pre-Arrival
    {
        "title": "Prepare workstation & equipment",
        "phase": OnboardingPhase.pre_arrival,
        "sort_order": 0,
        "assigned_to": "hr",
    },
    {
        "title": "Create work email account",
        "phase": OnboardingPhase.pre_arrival,
        "sort_order": 1,
        "assigned_to": "hr",
    },
    {
        "title": "Send welcome email with first-day agenda",
        "phase": OnboardingPhase.pre_arrival,
        "sort_order": 2,
        "assigned_to": "hr",
    },
    {
        "title": "Add to relevant communication channels",
        "phase": OnboardingPhase.pre_arrival,
        "sort_order": 3,
        "assigned_to": "hr",
    },
    # Day One
    {
        "title": "Sign employment contract & documentation",
        "phase": OnboardingPhase.day_one,
        "sort_order": 0,
        "assigned_to": "employee",
    },
    {
        "title": "Office / remote setup walkthrough",
        "phase": OnboardingPhase.day_one,
        "sort_order": 1,
        "assigned_to": "hr",
    },
    {
        "title": "Meet the team & manager introduction",
        "phase": OnboardingPhase.day_one,
        "sort_order": 2,
        "assigned_to": "hr",
    },
    {
        "title": "IT security & password setup",
        "phase": OnboardingPhase.day_one,
        "sort_order": 3,
        "assigned_to": "employee",
    },
    {
        "title": "Complete payroll & banking details",
        "phase": OnboardingPhase.day_one,
        "sort_order": 4,
        "assigned_to": "employee",
    },
    # First Week
    {
        "title": "Department orientation & tools overview",
        "phase": OnboardingPhase.first_week,
        "sort_order": 0,
        "assigned_to": "hr",
    },
    {
        "title": "Complete required compliance training",
        "phase": OnboardingPhase.first_week,
        "sort_order": 1,
        "assigned_to": "employee",
    },
    {
        "title": "Set 30/60/90-day goals with manager",
        "phase": OnboardingPhase.first_week,
        "sort_order": 2,
        "assigned_to": "employee",
    },
    # First Month
    {
        "title": "Benefits enrollment (if applicable)",
        "phase": OnboardingPhase.first_month,
        "sort_order": 0,
        "assigned_to": "employee",
    },
    {
        "title": "First performance check-in with manager",
        "phase": OnboardingPhase.first_month,
        "sort_order": 1,
        "assigned_to": "hr",
    },
]


def _ensure_default_template(db: Session, company_id: UUID) -> OnboardingTemplate:
    """Return the default template, creating one with seed tasks if none exist."""
    template = (
        db.query(OnboardingTemplate)
        .filter(
            OnboardingTemplate.company_id == company_id,
            OnboardingTemplate.is_default.is_(True),
        )
        .first()
    )
    if template:
        return template

    template = OnboardingTemplate(
        name="Standard Onboarding",
        description="Default new hire onboarding checklist",
        is_default=True,
        company_id=company_id,
    )
    db.add(template)
    db.flush()

    for t in _DEFAULT_TASKS:
        db.add(
            OnboardingTemplateTask(
                template_id=template.id,
                company_id=company_id,
                **t,
            )
        )

    db.flush()
    db.refresh(template)
    return template


# ── Onboarding: template CRUD ─────────────────────────────────────────────────


def list_onboarding_templates(
    db: Session, company_id: UUID
) -> list[OnboardingTemplate]:
    return (
        db.query(OnboardingTemplate)
        .filter(OnboardingTemplate.company_id == company_id)
        .order_by(OnboardingTemplate.name)
        .all()
    )


def get_onboarding_template(
    db: Session, template_id: UUID, company_id: UUID
) -> OnboardingTemplate:
    template = (
        db.query(OnboardingTemplate)
        .filter(
            OnboardingTemplate.id == template_id,
            OnboardingTemplate.company_id == company_id,
        )
        .options(joinedload(OnboardingTemplate.tasks))
        .first()
    )
    if not template:
        raise HTTPException(status_code=404, detail="Onboarding template not found")
    return template


def create_onboarding_template(
    db: Session, data: OnboardingTemplateCreate, company_id: UUID
) -> OnboardingTemplate:
    existing = (
        db.query(OnboardingTemplate)
        .filter(
            OnboardingTemplate.company_id == company_id,
            OnboardingTemplate.name == data.name,
        )
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=409, detail=f"A template named '{data.name}' already exists"
        )

    if data.is_default:
        db.query(OnboardingTemplate).filter(
            OnboardingTemplate.company_id == company_id,
            OnboardingTemplate.is_default.is_(True),
        ).update({"is_default": False})

    template = OnboardingTemplate(company_id=company_id, **data.model_dump())
    db.add(template)
    safe_commit(db)
    db.refresh(template)
    return template


def update_onboarding_template(
    db: Session, template_id: UUID, data: OnboardingTemplateUpdate, company_id: UUID
) -> OnboardingTemplate:
    template = get_onboarding_template(db, template_id, company_id)
    payload = data.model_dump(exclude_unset=True)

    if "name" in payload and payload["name"] != template.name:
        existing = (
            db.query(OnboardingTemplate)
            .filter(
                OnboardingTemplate.company_id == company_id,
                OnboardingTemplate.name == payload["name"],
                OnboardingTemplate.id != template_id,
            )
            .first()
        )
        if existing:
            raise HTTPException(
                status_code=409,
                detail=f"A template named '{payload['name']}' already exists",
            )

    if payload.get("is_default"):
        db.query(OnboardingTemplate).filter(
            OnboardingTemplate.company_id == company_id,
            OnboardingTemplate.is_default.is_(True),
            OnboardingTemplate.id != template_id,
        ).update({"is_default": False})

    for key, val in payload.items():
        setattr(template, key, val)

    safe_commit(db)
    db.refresh(template)
    return template


def delete_onboarding_template(
    db: Session, template_id: UUID, company_id: UUID
) -> None:
    template = get_onboarding_template(db, template_id, company_id)
    # OnboardingTemplateTask.template_id and OnboardingChecklist.template_id
    # are both ON DELETE SET NULL — with no check here, deleting a template
    # would silently orphan its tasks and strip the template reference off
    # any checklist (in progress or completed) that was built from it.
    assert_not_referenced(
        db, "hr_onboarding_templates", template.id, label="This onboarding template"
    )
    db.delete(template)
    safe_commit(db)


# ── Onboarding: template task CRUD ────────────────────────────────────────────


def add_template_task(
    db: Session, template_id: UUID, data: OnboardingTemplateTaskCreate, company_id: UUID
) -> OnboardingTemplateTask:
    get_onboarding_template(db, template_id, company_id)  # validates ownership
    task = OnboardingTemplateTask(
        template_id=template_id,
        company_id=company_id,
        **data.model_dump(),
    )
    db.add(task)
    safe_commit(db)
    db.refresh(task)
    return task


def update_template_task(
    db: Session,
    template_id: UUID,
    task_id: UUID,
    data: OnboardingTemplateTaskUpdate,
    company_id: UUID,
) -> OnboardingTemplateTask:
    get_onboarding_template(db, template_id, company_id)
    task = (
        db.query(OnboardingTemplateTask)
        .filter(
            OnboardingTemplateTask.id == task_id,
            OnboardingTemplateTask.template_id == template_id,
            OnboardingTemplateTask.company_id == company_id,
        )
        .first()
    )
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    for key, val in data.model_dump(exclude_unset=True).items():
        setattr(task, key, val)
    safe_commit(db)
    db.refresh(task)
    return task


def delete_template_task(
    db: Session, template_id: UUID, task_id: UUID, company_id: UUID
) -> None:
    get_onboarding_template(db, template_id, company_id)
    task = (
        db.query(OnboardingTemplateTask)
        .filter(
            OnboardingTemplateTask.id == task_id,
            OnboardingTemplateTask.template_id == template_id,
            OnboardingTemplateTask.company_id == company_id,
        )
        .first()
    )
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    db.delete(task)
    safe_commit(db)


# ── Onboarding: checklists ─────────────────────────────────────────────────────


def _build_checklist_response(
    checklist: OnboardingChecklist, db: Session
) -> OnboardingChecklistResponse:
    """Build the response, resolving completed_by_name for each task."""
    user_ids = [
        t.completed_by_user_id for t in checklist.tasks if t.completed_by_user_id
    ]
    user_map: dict[UUID, str] = {}
    if user_ids:
        users = db.query(User).filter(User.id.in_(user_ids)).all()
        for u in users:
            full_name = getattr(u.profile, "full_name", None) if u.profile else None
            user_map[u.id] = full_name or u.email

    tasks_out = []
    for t in sorted(checklist.tasks, key=lambda x: (x.phase.value, x.sort_order)):
        tasks_out.append(
            OnboardingChecklistTaskResponse(
                id=t.id,
                checklist_id=t.checklist_id,
                title=t.title,
                description=t.description,
                phase=t.phase,
                sort_order=t.sort_order,
                assigned_to=t.assigned_to,
                is_completed=t.is_completed,
                completed_at=t.completed_at,
                completed_by_user_id=t.completed_by_user_id,
                completed_by_name=user_map.get(t.completed_by_user_id)
                if t.completed_by_user_id
                else None,
                created_at=t.created_at,
                updated_at=t.updated_at,
            )
        )

    completed_count = sum(1 for t in checklist.tasks if t.is_completed)
    return OnboardingChecklistResponse(
        id=checklist.id,
        employee_id=checklist.employee_id,
        template_id=checklist.template_id,
        status=checklist.status,
        completed_at=checklist.completed_at,
        tasks=tasks_out,
        total_tasks=len(checklist.tasks),
        completed_tasks=completed_count,
        created_at=checklist.created_at,
        updated_at=checklist.updated_at,
    )


def list_onboarding_dashboard(
    db: Session, company_id: UUID, status: OnboardingStatus | None = None
) -> list[OnboardingDashboardItem]:
    query = (
        db.query(OnboardingChecklist)
        .filter(OnboardingChecklist.company_id == company_id)
        .options(
            joinedload(OnboardingChecklist.employee).joinedload(Employee.department),
            joinedload(OnboardingChecklist.tasks),
        )
    )
    if status:
        query = query.filter(OnboardingChecklist.status == status)

    checklists = query.order_by(OnboardingChecklist.created_at.desc()).all()

    items = []
    for cl in checklists:
        emp = cl.employee
        if not emp:
            continue
        completed = sum(1 for t in cl.tasks if t.is_completed)
        items.append(
            OnboardingDashboardItem(
                checklist_id=cl.id,
                employee_id=emp.id,
                employee_name=f"{emp.first_name} {emp.last_name}",
                employee_avatar=emp.avatar,
                employee_job_title=emp.job_title,
                department_name=emp.department.name if emp.department else None,
                status=cl.status,
                total_tasks=len(cl.tasks),
                completed_tasks=completed,
                started_at=cl.created_at,
                completed_at=cl.completed_at,
            )
        )
    return items


def get_employee_checklist(
    db: Session, employee_id: UUID, company_id: UUID
) -> OnboardingChecklist | None:
    return (
        db.query(OnboardingChecklist)
        .filter(
            OnboardingChecklist.employee_id == employee_id,
            OnboardingChecklist.company_id == company_id,
        )
        .options(joinedload(OnboardingChecklist.tasks))
        .first()
    )


def start_onboarding(
    db: Session, employee_id: UUID, template_id: UUID | None, company_id: UUID
) -> OnboardingChecklist:
    emp = get_employee(db, employee_id, company_id=company_id)

    existing = get_employee_checklist(db, employee_id, company_id)
    if existing:
        raise HTTPException(
            status_code=409,
            detail="An onboarding checklist already exists for this employee",
        )

    if template_id:
        template = get_onboarding_template(db, template_id, company_id)
    else:
        template = _ensure_default_template(db, company_id)

    checklist = OnboardingChecklist(
        employee_id=emp.id,
        template_id=template.id,
        status=OnboardingStatus.in_progress,
        company_id=company_id,
    )
    db.add(checklist)
    db.flush()

    for tmpl_task in sorted(
        template.tasks, key=lambda t: (t.phase.value, t.sort_order)
    ):
        db.add(
            OnboardingChecklistTask(
                checklist_id=checklist.id,
                company_id=company_id,
                title=tmpl_task.title,
                description=tmpl_task.description,
                phase=tmpl_task.phase,
                sort_order=tmpl_task.sort_order,
                assigned_to=tmpl_task.assigned_to,
            )
        )

    safe_commit(db)
    db.refresh(checklist)
    return checklist


def toggle_checklist_task(
    db: Session,
    employee_id: UUID,
    task_id: UUID,
    is_completed: bool,
    user_id: UUID,
    company_id: UUID,
) -> OnboardingChecklistTask:
    checklist = (
        db.query(OnboardingChecklist)
        .filter(
            OnboardingChecklist.employee_id == employee_id,
            OnboardingChecklist.company_id == company_id,
        )
        .first()
    )
    if not checklist:
        raise HTTPException(
            status_code=404, detail="No onboarding checklist found for this employee"
        )

    task = (
        db.query(OnboardingChecklistTask)
        .filter(
            OnboardingChecklistTask.id == task_id,
            OnboardingChecklistTask.checklist_id == checklist.id,
            OnboardingChecklistTask.company_id == company_id,
        )
        .first()
    )
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    task.is_completed = is_completed
    task.completed_at = datetime.now(UTC) if is_completed else None
    task.completed_by_user_id = user_id if is_completed else None

    safe_commit(db)
    db.refresh(task)
    return task


def complete_onboarding(
    db: Session, employee_id: UUID, company_id: UUID
) -> OnboardingChecklist:
    checklist = (
        db.query(OnboardingChecklist)
        .filter(
            OnboardingChecklist.employee_id == employee_id,
            OnboardingChecklist.company_id == company_id,
        )
        .options(joinedload(OnboardingChecklist.tasks))
        .first()
    )
    if not checklist:
        raise HTTPException(
            status_code=404, detail="No onboarding checklist found for this employee"
        )

    checklist.status = OnboardingStatus.completed
    checklist.completed_at = datetime.now(UTC)
    safe_commit(db)
    db.refresh(checklist)
    return checklist


def cancel_onboarding(
    db: Session, employee_id: UUID, company_id: UUID
) -> OnboardingChecklist:
    checklist = (
        db.query(OnboardingChecklist)
        .filter(
            OnboardingChecklist.employee_id == employee_id,
            OnboardingChecklist.company_id == company_id,
        )
        .options(joinedload(OnboardingChecklist.tasks))
        .first()
    )
    if not checklist:
        raise HTTPException(
            status_code=404, detail="No onboarding checklist found for this employee"
        )

    checklist.status = OnboardingStatus.cancelled
    safe_commit(db)
    db.refresh(checklist)
    return checklist

    safe_commit(db)


# ── Training configuration catalogs (Skills / Species / Trainings) ──────────────
# These three are identical name-only lookup lists. A small set of generic helpers
# (keyed by the SQLAlchemy model) backs explicit per-catalog public functions, so
# controllers stay simple and each catalog keeps a discoverable named API.

_CATALOG_LABELS = {
    TrainingSkill: "skill",
    Species: "species",
    Training: "training",
    CurriculumSkill: "curriculum skill",
}


def _validate_catalog_name_unique(
    db: Session, model, *, name: str, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    _ensure_unique_name(
        db,
        model,
        name=name,
        company_id=company_id,
        label=_CATALOG_LABELS[model],
        exclude_id=exclude_id,
    )


def _list_catalog(
    db: Session,
    model,
    *,
    company_id: UUID,
    search: str | None = None,
    sort: str | None = None,
):
    q = db.query(model).filter(model.company_id == company_id)
    cond = ilike_any(search, model.name)
    if cond is not None:
        q = q.filter(cond)
    sort_columns = {
        "name": func.lower(model.name),
        "created_at": model.created_at,
    }
    return apply_sort(
        q,
        sort,
        sort_columns,
        default=func.lower(model.name).asc(),
        tiebreak=model.id,
    ).all()


def _get_catalog(db: Session, model, item_id: UUID, *, company_id: UUID):
    obj = (
        db.query(model)
        .filter(model.id == item_id, model.company_id == company_id)
        .first()
    )
    if not obj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{_CATALOG_LABELS[model].capitalize()} not found",
        )
    return obj


def _create_catalog(db: Session, model, *, name: str, company_id: UUID):
    name = _required_name(name)
    _validate_catalog_name_unique(db, model, name=name, company_id=company_id)
    obj = model(company_id=company_id, name=name)
    db.add(obj)
    safe_commit(db)
    db.refresh(obj)
    return obj


def _update_catalog(
    db: Session, model, item_id: UUID, *, name: str | None, company_id: UUID
):
    obj = _get_catalog(db, model, item_id, company_id=company_id)
    if name is not None:
        name = _required_name(name)
        _validate_catalog_name_unique(
            db, model, name=name, company_id=company_id, exclude_id=item_id
        )
        obj.name = name
    safe_commit(db)
    db.refresh(obj)
    return obj


# In-module records that reference each catalog (all ON DELETE RESTRICT).
# References from other modules (Facility, Test Management, Products point at
# hr_species / hr_training_skills) can't be counted here without importing
# those modules; safe_commit's foreign-key message is the backstop for them.
_CATALOG_USAGES: dict[Any, list[tuple[Any, Any, str]]] = {
    TrainingSkill: [
        (HandsOnRecord, HandsOnRecord.skill_id, "hands-on training record")
    ],
    Species: [(HandsOnRecord, HandsOnRecord.species_id, "hands-on training record")],
    Training: [(ClassroomSession, ClassroomSession.training_id, "training session")],
    CurriculumSkill: [
        (CurriculumRecord, CurriculumRecord.skill_id, "curriculum record")
    ],
}


def _ensure_catalog_unused(db: Session, model, item_id: UUID, *, company_id: UUID):
    for ref_model, column, singular in _CATALOG_USAGES.get(model, []):
        used = (
            db.query(func.count(ref_model.id))
            .filter(column == item_id, ref_model.company_id == company_id)
            .scalar()
        )
        if used:
            noun = singular if used == 1 else f"{singular}s"
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"This {_CATALOG_LABELS[model]} is used by {used} {noun} "
                    "and can't be deleted."
                ),
            )


def _delete_catalog(db: Session, model, item_id: UUID, *, company_id: UUID) -> None:
    obj = _get_catalog(db, model, item_id, company_id=company_id)
    _ensure_catalog_unused(db, model, item_id, company_id=company_id)
    db.delete(obj)
    safe_commit(db)


# Training skills


def list_training_skills(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    sort: str | None = None,
) -> list[TrainingSkill]:
    return _list_catalog(
        db, TrainingSkill, company_id=company_id, search=search, sort=sort
    )


def get_training_skill(
    db: Session, skill_id: UUID, *, company_id: UUID
) -> TrainingSkill:
    return _get_catalog(db, TrainingSkill, skill_id, company_id=company_id)


def create_training_skill(
    db: Session, data: TrainingSkillCreate, *, company_id: UUID
) -> TrainingSkill:
    return _create_catalog(db, TrainingSkill, name=data.name, company_id=company_id)


def update_training_skill(
    db: Session, skill_id: UUID, data: TrainingSkillUpdate, *, company_id: UUID
) -> TrainingSkill:
    return _update_catalog(
        db, TrainingSkill, skill_id, name=data.name, company_id=company_id
    )


def delete_training_skill(db: Session, skill_id: UUID, *, company_id: UUID) -> None:
    _delete_catalog(db, TrainingSkill, skill_id, company_id=company_id)


# Curriculum skills — a separate catalog from hands-on's TrainingSkill (see the
# CurriculumSkill model docstring).


def list_curriculum_skills(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    sort: str | None = None,
) -> list[CurriculumSkill]:
    return _list_catalog(
        db, CurriculumSkill, company_id=company_id, search=search, sort=sort
    )


def get_curriculum_skill(
    db: Session, skill_id: UUID, *, company_id: UUID
) -> CurriculumSkill:
    return _get_catalog(db, CurriculumSkill, skill_id, company_id=company_id)


def create_curriculum_skill(
    db: Session, data: CurriculumSkillCreate, *, company_id: UUID
) -> CurriculumSkill:
    return _create_catalog(db, CurriculumSkill, name=data.name, company_id=company_id)


def update_curriculum_skill(
    db: Session, skill_id: UUID, data: CurriculumSkillUpdate, *, company_id: UUID
) -> CurriculumSkill:
    return _update_catalog(
        db, CurriculumSkill, skill_id, name=data.name, company_id=company_id
    )


def delete_curriculum_skill(db: Session, skill_id: UUID, *, company_id: UUID) -> None:
    _delete_catalog(db, CurriculumSkill, skill_id, company_id=company_id)


# Species


def list_species(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    sort: str | None = None,
) -> list[Species]:
    return _list_catalog(db, Species, company_id=company_id, search=search, sort=sort)


def get_species(db: Session, species_id: UUID, *, company_id: UUID) -> Species:
    return _get_catalog(db, Species, species_id, company_id=company_id)


def create_species(db: Session, data: SpeciesCreate, *, company_id: UUID) -> Species:
    return _create_catalog(db, Species, name=data.name, company_id=company_id)


def update_species(
    db: Session, species_id: UUID, data: SpeciesUpdate, *, company_id: UUID
) -> Species:
    return _update_catalog(
        db, Species, species_id, name=data.name, company_id=company_id
    )


def delete_species(db: Session, species_id: UUID, *, company_id: UUID) -> None:
    _delete_catalog(db, Species, species_id, company_id=company_id)


# Trainings


def list_trainings(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    sort: str | None = None,
) -> list[Training]:
    return _list_catalog(db, Training, company_id=company_id, search=search, sort=sort)


def get_training(db: Session, training_id: UUID, *, company_id: UUID) -> Training:
    return _get_catalog(db, Training, training_id, company_id=company_id)


def create_training(db: Session, data: TrainingCreate, *, company_id: UUID) -> Training:
    return _create_catalog(db, Training, name=data.name, company_id=company_id)


def update_training(
    db: Session, training_id: UUID, data: TrainingUpdate, *, company_id: UUID
) -> Training:
    return _update_catalog(
        db, Training, training_id, name=data.name, company_id=company_id
    )


def delete_training(db: Session, training_id: UUID, *, company_id: UUID) -> None:
    _delete_catalog(db, Training, training_id, company_id=company_id)


# ── Hands-On Training ────────────────────────────────────────────────────────────


_HANDSON_LOADS = (
    joinedload(HandsOnRecord.skill),
    joinedload(HandsOnRecord.species),
    joinedload(HandsOnRecord.trainer),
    joinedload(HandsOnRecord.approver_perform),
    joinedload(HandsOnRecord.approver_train),
    joinedload(HandsOnRecord.practices),
    joinedload(HandsOnRecord.employee),
)


def _get_company_employee(
    db: Session, employee_id: UUID, *, company_id: UUID
) -> Employee:
    emp = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found"
        )
    return emp


INACTIVE_EMPLOYEE_MESSAGE = (
    "This employee is inactive (archived) and read-only. Reactivate them first."
)


def _ensure_employee_active(emp: Employee) -> None:
    """Archived (inactive) employees are read-only and can't be used in new
    records (QA CB-27). Reactivation goes through /activate or a status-only
    update."""
    if emp.status == EmployeeStatus.inactive:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=INACTIVE_EMPLOYEE_MESSAGE
        )


def _get_active_company_employee(
    db: Session, employee_id: UUID, *, company_id: UUID
) -> Employee:
    emp = _get_company_employee(db, employee_id, company_id=company_id)
    _ensure_employee_active(emp)
    return emp


def _validate_catalog_ref(
    db: Session, model, item_id: UUID, *, company_id: UUID, label: str
) -> None:
    exists = (
        db.query(model)
        .filter(model.id == item_id, model.company_id == company_id)
        .first()
    )
    if not exists:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{label}_id does not reference a {label} in this company",
        )


def _validate_company_user(
    db: Session, user_id: UUID, *, company_id: UUID, label: str
) -> None:
    exists = (
        db.query(User).filter(User.id == user_id, User.company_id == company_id).first()
    )
    if not exists:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{label}_id does not reference a user in this company",
        )


def get_handson(db: Session, record_id: UUID, *, company_id: UUID) -> HandsOnRecord:
    record = (
        db.query(HandsOnRecord)
        .options(*_HANDSON_LOADS)
        .filter(HandsOnRecord.id == record_id, HandsOnRecord.company_id == company_id)
        .first()
    )
    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Hands-on record not found"
        )
    return record


def list_handson(
    db: Session, employee_id: UUID, *, company_id: UUID, search: str | None = None
) -> list[HandsOnRecord]:
    _get_company_employee(db, employee_id, company_id=company_id)
    query = (
        db.query(HandsOnRecord)
        .options(*_HANDSON_LOADS)
        .filter(
            HandsOnRecord.employee_id == employee_id,
            HandsOnRecord.company_id == company_id,
        )
    )
    if search and search.strip():
        pattern = contains_pattern(search)
        # `.has()` subqueries rather than joins, so the filter can't collide with
        # the joinedloads above.
        query = query.filter(
            or_(
                HandsOnRecord.skill.has(
                    TrainingSkill.name.ilike(pattern, escape=LIKE_ESCAPE)
                ),
                HandsOnRecord.species.has(
                    Species.name.ilike(pattern, escape=LIKE_ESCAPE)
                ),
                HandsOnRecord.trainer.has(
                    User.email.ilike(pattern, escape=LIKE_ESCAPE)
                ),
                HandsOnRecord.description.ilike(pattern, escape=LIKE_ESCAPE),
            )
        )
    return query.order_by(HandsOnRecord.created_at.desc()).all()


def search_competency(
    db: Session,
    *,
    company_id: UUID,
    skill_id: UUID,
    species_id: UUID | None = None,
    track: str = "perform",
) -> list:
    """Find employees with an APPROVED hands-on competency for a skill (× species).

    Answers "who is qualified to perform/train skill X?" — the port of the Odoo
    employee skills/species search wizard. Read-gated (cross-employee query).
    """
    from .schemas import (
        CompetencySearchResult,
        TrainingCatalogRef,
        TrainingUserSummary,
    )

    if track not in ("perform", "train"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="track must be 'perform' or 'train'",
        )
    _validate_catalog_ref(
        db, TrainingSkill, skill_id, company_id=company_id, label="skill"
    )
    if species_id is not None:
        _validate_catalog_ref(
            db, Species, species_id, company_id=company_id, label="species"
        )

    state_col = (
        HandsOnRecord.state_perform if track == "perform" else HandsOnRecord.state_train
    )
    q = (
        db.query(HandsOnRecord)
        .options(*_HANDSON_LOADS)
        .join(Employee, Employee.id == HandsOnRecord.employee_id)
        .filter(
            HandsOnRecord.company_id == company_id,
            HandsOnRecord.skill_id == skill_id,
            state_col == ApprovalState.approved,
            # An archived (inactive) employee isn't available to perform or
            # train anything, so their past approvals don't answer "who can?".
            Employee.status != EmployeeStatus.inactive,
        )
    )
    if species_id is not None:
        q = q.filter(HandsOnRecord.species_id == species_id)
    records = q.order_by(HandsOnRecord.created_at.desc()).all()

    results = []
    for r in records:
        emp = r.employee
        approver = r.approver_perform if track == "perform" else r.approver_train
        date_signed = (
            r.date_signed_perform if track == "perform" else r.date_signed_train
        )
        results.append(
            CompetencySearchResult(
                employee_id=r.employee_id,
                employee_name=f"{emp.first_name} {emp.last_name}" if emp else "—",
                skill=(
                    TrainingCatalogRef(id=r.skill.id, name=r.skill.name)
                    if r.skill
                    else None
                ),
                species=(
                    TrainingCatalogRef(id=r.species.id, name=r.species.name)
                    if r.species
                    else None
                ),
                track=track,
                date_signed=date_signed,
                approver=(
                    TrainingUserSummary(id=approver.id, email=approver.email)
                    if approver
                    else None
                ),
            )
        )
    return results


def create_handson(
    db: Session, employee_id: UUID, data: HandsOnCreate, *, company_id: UUID
) -> HandsOnRecord:
    _get_active_company_employee(db, employee_id, company_id=company_id)
    _validate_catalog_ref(
        db, TrainingSkill, data.skill_id, company_id=company_id, label="skill"
    )
    _validate_catalog_ref(
        db, Species, data.species_id, company_id=company_id, label="species"
    )
    _validate_company_user(db, data.trainer_id, company_id=company_id, label="trainer")

    # Friendly pre-check; the DB unique constraint is the race-safe backstop
    # (safe_commit turns its IntegrityError into a 409).
    duplicate = (
        db.query(HandsOnRecord)
        .filter(
            HandsOnRecord.company_id == company_id,
            HandsOnRecord.employee_id == employee_id,
            HandsOnRecord.skill_id == data.skill_id,
            HandsOnRecord.species_id == data.species_id,
        )
        .first()
    )
    if duplicate:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This skill/species already exists in this employee's hands-on training and cannot be duplicated",
        )

    record = HandsOnRecord(
        company_id=company_id,
        employee_id=employee_id,
        skill_id=data.skill_id,
        species_id=data.species_id,
        trainer_id=data.trainer_id,
        description=data.description,
    )
    db.add(record)
    _mark_document_dirty(db, DocumentType.handson, employee_id, company_id=company_id)
    safe_commit(db)
    return get_handson(db, record.id, company_id=company_id)


# ── Editing a reviewed row ───────────────────────────────────────────────────
# An approval (or a rejection) is a reviewer's word on the row as it stood. A
# change to the row sends it back to "submitted" for a fresh review, whoever
# makes it: employees edit their own rows (Nii, 2026-11-12: "approved rows
# should reset the approval on edit"). An approved row is edited, not deleted,
# by its owner; only an hr_training delete holder removes one.

APPROVED_ROW_DELETE_MESSAGE = (
    "This record is approved, so it can't be deleted. Edit it instead: "
    "the change sends it back for approval."
)


def _log_review_reset(
    db: Session, record, label: str, old: list[tuple[str, ApprovalState]]
) -> None:
    from api.v1.chatter.services import record_field_tracking
    from core.context import current_actor_id

    record_field_tracking(
        db,
        res_model="employees",
        res_id=record.employee_id,
        company_id=record.company_id,
        changes=[
            {
                "field_name": f"{record.__tablename__}_review",
                "field_label": f"{label} - {track}",
                "old_value": state.value.capitalize(),
                "new_value": "Submitted (the record was edited)",
                "field_type": "selection",
            }
            for track, state in old
        ],
        actor_id=current_actor_id.get(),
    )


def _reset_track_approvals(
    db: Session, record: HandsOnRecord | CurriculumRecord, label: str
) -> None:
    """Send both tracks of an edited row back for review. The caller commits."""
    old = []
    for track, name in (
        ("perform", "Approved to Perform"),
        ("train", "Approved to Train"),
    ):
        state = getattr(record, f"state_{track}")
        if state == ApprovalState.submitted:
            continue
        old.append((name, state))
        setattr(record, f"state_{track}", ApprovalState.submitted)
        setattr(record, f"date_signed_{track}", None)
        setattr(record, f"approver_{track}_id", None)
    if not old:
        return
    # The trainer is told again once the employee is done editing.
    record.sent = False
    record.sent_at = None
    _log_review_reset(db, record, label, old)


def _reset_session_review(db: Session, record: ClassroomSession) -> None:
    if record.state == ApprovalState.submitted:
        return
    old = [("Review", record.state)]
    record.state = ApprovalState.submitted
    record.reviewer_id = None
    _log_review_reset(db, record, "Training session", old)


def _row_changed(record, payload: dict, *, kept: tuple, cleared: tuple) -> bool:
    """Whether an update really changes the row. `kept` fields ignore a null
    (the update leaves them alone); `cleared` fields may be emptied."""
    return any(
        field in payload
        and payload[field] is not None
        and payload[field] != getattr(record, field)
        for field in kept
    ) or any(
        field in payload and not _same_value(payload[field], getattr(record, field))
        for field in cleared
    )


def _refuse_owner_delete_of_approved(states: list[ApprovalState]) -> None:
    if ApprovalState.approved in states:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=APPROVED_ROW_DELETE_MESSAGE
        )


def update_handson(
    db: Session, record_id: UUID, data: HandsOnUpdate, *, company_id: UUID
) -> HandsOnRecord:
    record = get_handson(db, record_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    changed = _row_changed(
        record,
        payload,
        kept=("skill_id", "species_id", "trainer_id"),
        cleared=("description",),
    )

    if "skill_id" in payload and payload["skill_id"] is not None:
        _validate_catalog_ref(
            db, TrainingSkill, payload["skill_id"], company_id=company_id, label="skill"
        )
        record.skill_id = payload["skill_id"]
    if "species_id" in payload and payload["species_id"] is not None:
        _validate_catalog_ref(
            db, Species, payload["species_id"], company_id=company_id, label="species"
        )
        record.species_id = payload["species_id"]
    if "trainer_id" in payload and payload["trainer_id"] is not None:
        _validate_company_user(
            db, payload["trainer_id"], company_id=company_id, label="trainer"
        )
        record.trainer_id = payload["trainer_id"]
    if "description" in payload:
        record.description = payload["description"]

    if changed:
        _reset_track_approvals(db, record, "Hands-on training")
    _mark_document_dirty(
        db, DocumentType.handson, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_handson(db, record_id, company_id=company_id)


def delete_handson(
    db: Session,
    record_id: UUID,
    *,
    company_id: UUID,
    approved_too: bool = True,
) -> None:
    record = get_handson(db, record_id, company_id=company_id)
    if not approved_too:
        _refuse_owner_delete_of_approved([record.state_perform, record.state_train])
    employee_id = record.employee_id
    db.delete(record)
    # Removing a skill changes the aggregate report → the employee's signed
    # hands-on document must be re-approved.
    _mark_document_dirty(db, DocumentType.handson, employee_id, company_id=company_id)
    safe_commit(db)


# Practice sessions (child rows)


def add_practice(
    db: Session, record_id: UUID, data: HandsOnPracticeCreate, *, company_id: UUID
) -> HandsOnRecord:
    record = get_handson(db, record_id, company_id=company_id)
    _get_active_company_employee(db, record.employee_id, company_id=company_id)
    _check_past_date(
        db, data.practiced_on, company_id=company_id, label="Date", field="practiced_on"
    )
    practice = HandsOnPractice(
        company_id=company_id,
        handson_record_id=record_id,
        practiced_on=data.practiced_on,
        comment=data.comment,
    )
    db.add(practice)
    _mark_document_dirty(
        db, DocumentType.handson, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_handson(db, record_id, company_id=company_id)


def _get_practice(
    db: Session, record_id: UUID, practice_id: UUID, *, company_id: UUID
) -> HandsOnPractice:
    practice = (
        db.query(HandsOnPractice)
        .filter(
            HandsOnPractice.id == practice_id,
            HandsOnPractice.handson_record_id == record_id,
            HandsOnPractice.company_id == company_id,
        )
        .first()
    )
    if not practice:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Practice session not found"
        )
    return practice


def update_practice(
    db: Session,
    record_id: UUID,
    practice_id: UUID,
    data: HandsOnPracticeUpdate,
    *,
    company_id: UUID,
) -> HandsOnRecord:
    record = get_handson(db, record_id, company_id=company_id)
    practice = _get_practice(db, record_id, practice_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    if "practiced_on" in payload:
        _check_past_date(
            db,
            payload["practiced_on"],
            company_id=company_id,
            label="Date",
            field="practiced_on",
        )
        practice.practiced_on = payload["practiced_on"]
    if "comment" in payload:
        practice.comment = payload["comment"]
    _reset_track_approvals(db, record, "Hands-on training")
    _mark_document_dirty(
        db, DocumentType.handson, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_handson(db, record_id, company_id=company_id)


def delete_practice(
    db: Session, record_id: UUID, practice_id: UUID, *, company_id: UUID
) -> HandsOnRecord:
    record = get_handson(db, record_id, company_id=company_id)
    practice = _get_practice(db, record_id, practice_id, company_id=company_id)
    db.delete(practice)
    _reset_track_approvals(db, record, "Hands-on training")
    _mark_document_dirty(
        db, DocumentType.handson, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_handson(db, record_id, company_id=company_id)


# Approval tracks (perform / train)


def _assert_not_self_approval(
    record: HandsOnRecord | ClassroomSession, current_user_id: UUID
) -> None:
    """Port of Odoo's `employee_id.user_id.id == env.uid` guard."""
    if (
        record.employee is not None
        and record.employee.user_id is not None
        and record.employee.user_id == current_user_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot approve, reject or cancel your own record. Please contact a supervisor.",
        )


def apply_handson_approval(
    db: Session,
    record_id: UUID,
    *,
    company_id: UUID,
    track: str,
    action: str,
    current_user_id: UUID,
) -> HandsOnRecord:
    """Apply an approve/reject/cancel action to the perform or train track."""
    record = get_handson(db, record_id, company_id=company_id)
    if action in ("approve", "reject"):
        _assert_not_self_approval(record, current_user_id)

    state_attr = f"state_{track}"
    date_attr = f"date_signed_{track}"
    approver_attr = f"approver_{track}_id"

    if action == "approve":
        setattr(record, state_attr, ApprovalState.approved)
        setattr(record, date_attr, datetime.now(UTC).date())
        setattr(record, approver_attr, current_user_id)
    elif action == "reject":
        setattr(record, state_attr, ApprovalState.rejected)
        setattr(record, date_attr, datetime.now(UTC).date())
        setattr(record, approver_attr, current_user_id)
    elif action == "cancel":
        setattr(record, state_attr, ApprovalState.submitted)
        setattr(record, date_attr, None)
        setattr(record, approver_attr, None)
    else:  # pragma: no cover - guarded by the router literals
        raise HTTPException(status_code=400, detail="Unknown approval action")

    # The approval columns appear in the aggregate report, but they are the
    # reviewer's decision, not what the employee attested to: only an
    # approver signature already applied is voided.
    _void_approver_signatures(
        db, DocumentType.handson, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_handson(db, record_id, company_id=company_id)


def notify_trainer(
    db: Session, record_id: UUID, *, company_id: UUID, current_user_id: UUID
) -> HandsOnRecord:
    """Flag the record as submitted-for-review and post a note to the employee's
    Chatter thread, mentioning the trainer (port of Odoo's `send_note`)."""
    from api.v1.chatter.schemas import MessageCreate
    from api.v1.chatter.services import post_message

    record = get_handson(db, record_id, company_id=company_id)
    employee = record.employee
    skill = record.skill.name if record.skill else "a skill"
    species = record.species.name if record.species else "a species"
    employee_name = (
        f"{employee.first_name} {employee.last_name}" if employee else "An employee"
    )

    body = (
        f"{employee_name} submitted a hands-on training skill "
        f"({skill} / {species}) that requires review and approval."
    )
    mentioned = [record.trainer_id] if record.trainer_id else []

    post_message(
        db,
        res_model="employees",
        res_id=record.employee_id,
        company_id=company_id,
        author_id=current_user_id,
        data=MessageCreate(body=body, is_internal=True, mentioned_user_ids=mentioned),
    )

    record.sent = True
    record.sent_at = datetime.now(UTC)
    safe_commit(db)
    return get_handson(db, record_id, company_id=company_id)


# ── Training Sessions Attended ───────────────────────────────────────────────────


_SESSION_LOADS = (
    joinedload(ClassroomSession.training),
    joinedload(ClassroomSession.reviewer),
    joinedload(ClassroomSession.employee),
)


def get_session(db: Session, record_id: UUID, *, company_id: UUID) -> ClassroomSession:
    record = (
        db.query(ClassroomSession)
        .options(*_SESSION_LOADS)
        .filter(
            ClassroomSession.id == record_id,
            ClassroomSession.company_id == company_id,
        )
        .first()
    )
    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Training session not found"
        )
    return record


def list_session(
    db: Session, employee_id: UUID, *, company_id: UUID, search: str | None = None
) -> list[ClassroomSession]:
    _get_company_employee(db, employee_id, company_id=company_id)
    query = (
        db.query(ClassroomSession)
        .options(*_SESSION_LOADS)
        .filter(
            ClassroomSession.employee_id == employee_id,
            ClassroomSession.company_id == company_id,
        )
    )
    if search and search.strip():
        pattern = contains_pattern(search)
        query = query.filter(
            or_(
                ClassroomSession.training.has(
                    Training.name.ilike(pattern, escape=LIKE_ESCAPE)
                ),
                ClassroomSession.reviewer.has(
                    User.email.ilike(pattern, escape=LIKE_ESCAPE)
                ),
                ClassroomSession.trainer_name.ilike(pattern, escape=LIKE_ESCAPE),
            )
        )
    return query.order_by(ClassroomSession.created_at.desc()).all()


def create_session(
    db: Session, employee_id: UUID, data: SessionCreate, *, company_id: UUID
) -> ClassroomSession:
    _get_active_company_employee(db, employee_id, company_id=company_id)
    _validate_catalog_ref(
        db, Training, data.training_id, company_id=company_id, label="training"
    )
    _check_past_date(
        db,
        data.date_attended,
        company_id=company_id,
        label="Date attended",
        field="date_attended",
    )

    record = ClassroomSession(
        company_id=company_id,
        employee_id=employee_id,
        training_id=data.training_id,
        date_attended=data.date_attended,
        trainer_name=data.trainer_name,
    )
    db.add(record)
    _mark_document_dirty(db, DocumentType.session, employee_id, company_id=company_id)
    safe_commit(db)
    return get_session(db, record.id, company_id=company_id)


def update_session(
    db: Session, record_id: UUID, data: SessionUpdate, *, company_id: UUID
) -> ClassroomSession:
    record = get_session(db, record_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    changed = _row_changed(
        record,
        payload,
        kept=("training_id",),
        cleared=("date_attended", "trainer_name"),
    )

    if "training_id" in payload and payload["training_id"] is not None:
        _validate_catalog_ref(
            db,
            Training,
            payload["training_id"],
            company_id=company_id,
            label="training",
        )
        record.training_id = payload["training_id"]
    if "date_attended" in payload:
        _check_past_date(
            db,
            payload["date_attended"],
            company_id=company_id,
            label="Date attended",
            field="date_attended",
        )
        record.date_attended = payload["date_attended"]
    if "trainer_name" in payload:
        record.trainer_name = payload["trainer_name"]

    if changed:
        _reset_session_review(db, record)
    _mark_document_dirty(
        db, DocumentType.session, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_session(db, record_id, company_id=company_id)


def delete_session(
    db: Session,
    record_id: UUID,
    *,
    company_id: UUID,
    approved_too: bool = True,
) -> None:
    record = get_session(db, record_id, company_id=company_id)
    if not approved_too:
        _refuse_owner_delete_of_approved([record.state])
    employee_id = record.employee_id
    db.delete(record)
    # Removing a session changes the aggregate report → the employee's signed
    # sessions document must be re-approved.
    _mark_document_dirty(db, DocumentType.session, employee_id, company_id=company_id)
    safe_commit(db)


def review_session(
    db: Session,
    record_id: UUID,
    *,
    company_id: UUID,
    action: str,
    current_user_id: UUID,
) -> ClassroomSession:
    """Apply a proctor review (reviewed/rejected/cancel) to a training session."""
    record = get_session(db, record_id, company_id=company_id)
    if action in ("reviewed", "rejected"):
        _assert_not_self_approval(record, current_user_id)

    if action == "reviewed":
        record.state = ApprovalState.approved
        record.reviewer_id = current_user_id
    elif action == "rejected":
        record.state = ApprovalState.rejected
        record.reviewer_id = current_user_id
    elif action == "cancel":
        record.state = ApprovalState.submitted
        record.reviewer_id = None
    else:  # pragma: no cover - guarded by the router literals
        raise HTTPException(status_code=400, detail="Unknown review action")

    # The review columns appear in the aggregate report, but they are the
    # proctor's decision, not what the employee attested to: only an approver
    # signature already applied is voided.
    _void_approver_signatures(
        db, DocumentType.session, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_session(db, record_id, company_id=company_id)


# ── Curriculum Vitae ─────────────────────────────────────────────────────────────
# A CV is edited and persisted as a single document: GET returns all sections,
# PUT replaces them wholesale (these are leaf rows with no external references, so
# replace-all is safe and far simpler than per-row CRUD across five sections).


def get_cv(db: Session, employee_id: UUID, *, company_id: UUID) -> CvDocument:
    from .schemas import (
        CvEducationIO,
        CvExperienceIO,
        CvExperienceRoleIO,
        CvNamedEntryIO,
    )

    _get_company_employee(db, employee_id, company_id=company_id)

    def _scoped(model):
        return (
            db.query(model)
            .filter(model.employee_id == employee_id, model.company_id == company_id)
            .order_by(model.sequence)
        )

    experiences = _scoped(CvExperience).options(joinedload(CvExperience.roles)).all()
    return CvDocument(
        experience=[
            CvExperienceIO(
                company_name=e.company_name,
                location=e.location,
                job_position=e.job_position,
                date_from=e.date_from,
                date_to=e.date_to,
                roles=[CvExperienceRoleIO(name=r.name) for r in e.roles],
            )
            for e in experiences
        ],
        education=[
            CvEducationIO(
                certificate=ed.certificate,
                institution=ed.institution,
                year=ed.year,
            )
            for ed in _scoped(CvEducation).all()
        ],
        professional_orgs=[
            CvNamedEntryIO(name=o.name) for o in _scoped(CvProfessionalOrg).all()
        ],
        publications=[
            CvNamedEntryIO(name=p.name) for p in _scoped(CvPublication).all()
        ],
        courses=[CvNamedEntryIO(name=c.name) for c in _scoped(CvCourse).all()],
    )


def replace_cv(
    db: Session, employee_id: UUID, data: CvDocument, *, company_id: UUID
) -> CvDocument:
    _get_active_company_employee(db, employee_id, company_id=company_id)

    # Wipe every section for this employee, then rebuild from the payload. Roles
    # cascade-delete with their experience rows.
    for model in (
        CvExperience,
        CvEducation,
        CvProfessionalOrg,
        CvPublication,
        CvCourse,
    ):
        for row in (
            db.query(model)
            .filter(model.employee_id == employee_id, model.company_id == company_id)
            .all()
        ):
            db.delete(row)
    db.flush()

    for idx, exp in enumerate(data.experience):
        record = CvExperience(
            company_id=company_id,
            employee_id=employee_id,
            company_name=exp.company_name,
            location=exp.location,
            job_position=exp.job_position,
            date_from=exp.date_from,
            date_to=exp.date_to,
            sequence=idx,
        )
        record.roles = [
            CvExperienceRole(company_id=company_id, name=role.name, sequence=ridx)
            for ridx, role in enumerate(exp.roles)
        ]
        db.add(record)

    for idx, ed in enumerate(data.education):
        db.add(
            CvEducation(
                company_id=company_id,
                employee_id=employee_id,
                certificate=ed.certificate,
                institution=ed.institution,
                year=ed.year,
                sequence=idx,
            )
        )
    for idx, org in enumerate(data.professional_orgs):
        db.add(
            CvProfessionalOrg(
                company_id=company_id,
                employee_id=employee_id,
                name=org.name,
                sequence=idx,
            )
        )
    for idx, pub in enumerate(data.publications):
        db.add(
            CvPublication(
                company_id=company_id,
                employee_id=employee_id,
                name=pub.name,
                sequence=idx,
            )
        )
    for idx, course in enumerate(data.courses):
        db.add(
            CvCourse(
                company_id=company_id,
                employee_id=employee_id,
                name=course.name,
                sequence=idx,
            )
        )

    # Editing the CV invalidates the employee's signed CV document.
    _mark_document_dirty(db, DocumentType.cv, employee_id, company_id=company_id)
    safe_commit(db)
    return get_cv(db, employee_id, company_id=company_id)


# ── Job Description ──────────────────────────────────────────────────────────────
# A per-employee job-description text, signed via document_type='job_description'.
# The job position is read from the employee record (managed on the Job tab).


def get_job_description(
    db: Session, employee_id: UUID, *, company_id: UUID
) -> Employee:
    return db.query(Employee).options(joinedload(Employee.job_position)).filter(
        Employee.id == employee_id, Employee.company_id == company_id
    ).first() or _get_company_employee(db, employee_id, company_id=company_id)


def update_job_description(
    db: Session,
    employee_id: UUID,
    data: JobDescriptionUpdate,
    *,
    company_id: UUID,
    actor_user_id: UUID | None = None,
) -> Employee:
    employee = _get_active_company_employee(db, employee_id, company_id=company_id)
    # Part of the Job & Position tab — never edited on one's own record.
    if actor_user_id is not None and employee.user_id == actor_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=OWN_JOB_DETAILS_MESSAGE
        )
    jt = job_title_for_employee(db, employee, company_id=company_id)
    if jt is not None:
        # The title's standard text is what prints; an edit here would be saved
        # but never shown, so refuse it and say where the text lives.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This job description comes from the job title '{jt.name}'. "
                "Edit it under HR Configuration › Job Titles."
            ),
        )
    payload = data.model_dump(exclude_unset=True)
    if "job_description" in payload:
        employee.job_description = payload["job_description"]
    # Editing the text invalidates the employee's signed job-description document.
    _mark_document_dirty(
        db, DocumentType.job_description, employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_job_description(db, employee_id, company_id=company_id)


# ── SOP Reading ──────────────────────────────────────────────────────────────────
# Read-only: derived from sop_tracker's Reading-Group system. A row here means
# the employee's linked user account has an active Reading obligation because
# they're a member of a reading group that the document is assigned to.


@dataclass
class EmployeeSopReadingItem:
    id: UUID
    employee_id: UUID
    document_id: UUID
    sop_reference: str
    sop_title: str | None
    date_read: datetime | None
    read_status: str
    is_printed: bool
    active: bool = True


def list_sop_reading(
    db: Session,
    employee_id: UUID,
    *,
    company_id: UUID,
    search: str | None = None,
    sort: str | None = None,
    state: str = "active",
) -> list[EmployeeSopReadingItem]:
    """An employee's SOP readings. ``state`` picks active (the default — what the
    employee must read now), archived (readings switched off when the SOP was
    archived or the employee left its reading group) or all."""
    from api.v1.sop_tracker.models import Document, Reading

    employee = _get_company_employee(db, employee_id, company_id=company_id)
    if employee.user_id is None:
        return []

    query = (
        db.query(Reading, Document.name)
        .join(Document, Document.id == Reading.document_id)
        .filter(
            Reading.user_id == employee.user_id,
            Reading.company_id == company_id,
        )
    )
    if state == "active":
        query = query.filter(Reading.active.is_(True))
    elif state == "archived":
        query = query.filter(Reading.active.is_(False))
    cond = ilike_any(search, Reading.version_code, Document.name)
    if cond is not None:
        query = query.filter(cond)
    sort_columns = {
        "reference": func.lower(Reading.version_code),
        "title": func.lower(Document.name),
        "status": Reading.read_status,
        "date_read": Reading.date_read,
    }
    rows = apply_sort(
        query,
        sort,
        sort_columns,
        default=Reading.version_code.asc().nulls_last(),
        tiebreak=Reading.id,
    ).all()
    return [
        EmployeeSopReadingItem(
            id=reading.id,
            employee_id=employee_id,
            document_id=reading.document_id,
            sop_reference=reading.version_code or "—",
            sop_title=doc_name,
            date_read=reading.date_read,
            read_status=reading.read_status.value,
            is_printed=reading.is_printed,
            active=reading.active,
        )
        for reading, doc_name in rows
    ]


# ── Curriculum ───────────────────────────────────────────────────────────────────
# Mirrors Hands-On: one record per training skill with Perform/Train approval tracks
# and training-session child rows, signed per employee (document_type='curriculum').


_CURRICULUM_LOADS = (
    joinedload(CurriculumRecord.skill),
    joinedload(CurriculumRecord.trainer),
    joinedload(CurriculumRecord.approver_perform),
    joinedload(CurriculumRecord.approver_train),
    joinedload(CurriculumRecord.sessions),
    joinedload(CurriculumRecord.employee),
)


def get_curriculum(
    db: Session, record_id: UUID, *, company_id: UUID
) -> CurriculumRecord:
    record = (
        db.query(CurriculumRecord)
        .options(*_CURRICULUM_LOADS)
        .filter(
            CurriculumRecord.id == record_id,
            CurriculumRecord.company_id == company_id,
        )
        .first()
    )
    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum record not found"
        )
    return record


def list_curriculum(
    db: Session, employee_id: UUID, *, company_id: UUID
) -> list[CurriculumRecord]:
    _get_company_employee(db, employee_id, company_id=company_id)
    return (
        db.query(CurriculumRecord)
        .options(*_CURRICULUM_LOADS)
        .filter(
            CurriculumRecord.employee_id == employee_id,
            CurriculumRecord.company_id == company_id,
        )
        .order_by(CurriculumRecord.created_at.desc())
        .all()
    )


def create_curriculum(
    db: Session, employee_id: UUID, data: CurriculumCreate, *, company_id: UUID
) -> CurriculumRecord:
    _get_active_company_employee(db, employee_id, company_id=company_id)
    _validate_catalog_ref(
        db, CurriculumSkill, data.skill_id, company_id=company_id, label="skill"
    )
    _validate_company_user(db, data.trainer_id, company_id=company_id, label="trainer")

    duplicate = (
        db.query(CurriculumRecord)
        .filter(
            CurriculumRecord.company_id == company_id,
            CurriculumRecord.employee_id == employee_id,
            CurriculumRecord.skill_id == data.skill_id,
        )
        .first()
    )
    if duplicate:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This skill already exists in this employee's curriculum and cannot be duplicated",
        )

    record = CurriculumRecord(
        company_id=company_id,
        employee_id=employee_id,
        skill_id=data.skill_id,
        trainer_id=data.trainer_id,
        description=data.description,
    )
    db.add(record)
    _mark_document_dirty(
        db, DocumentType.curriculum, employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_curriculum(db, record.id, company_id=company_id)


def update_curriculum(
    db: Session, record_id: UUID, data: CurriculumUpdate, *, company_id: UUID
) -> CurriculumRecord:
    record = get_curriculum(db, record_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    changed = _row_changed(
        record, payload, kept=("skill_id", "trainer_id"), cleared=("description",)
    )

    if "skill_id" in payload and payload["skill_id"] is not None:
        _validate_catalog_ref(
            db,
            CurriculumSkill,
            payload["skill_id"],
            company_id=company_id,
            label="skill",
        )
        record.skill_id = payload["skill_id"]
    if "trainer_id" in payload and payload["trainer_id"] is not None:
        _validate_company_user(
            db, payload["trainer_id"], company_id=company_id, label="trainer"
        )
        record.trainer_id = payload["trainer_id"]
    if "description" in payload:
        record.description = payload["description"]

    if changed:
        _reset_track_approvals(db, record, "Curriculum")
    _mark_document_dirty(
        db, DocumentType.curriculum, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_curriculum(db, record_id, company_id=company_id)


def delete_curriculum(
    db: Session,
    record_id: UUID,
    *,
    company_id: UUID,
    approved_too: bool = True,
) -> None:
    record = get_curriculum(db, record_id, company_id=company_id)
    if not approved_too:
        _refuse_owner_delete_of_approved([record.state_perform, record.state_train])
    employee_id = record.employee_id
    db.delete(record)
    _mark_document_dirty(
        db, DocumentType.curriculum, employee_id, company_id=company_id
    )
    safe_commit(db)


# Training sessions (child rows)


def add_curriculum_session(
    db: Session, record_id: UUID, data: CurriculumSessionCreate, *, company_id: UUID
) -> CurriculumRecord:
    record = get_curriculum(db, record_id, company_id=company_id)
    _get_active_company_employee(db, record.employee_id, company_id=company_id)
    _check_past_date(
        db, data.session_date, company_id=company_id, label="Date", field="session_date"
    )
    session = CurriculumSession(
        company_id=company_id,
        curriculum_record_id=record_id,
        session_date=data.session_date,
        comment=data.comment,
    )
    db.add(session)
    _mark_document_dirty(
        db, DocumentType.curriculum, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_curriculum(db, record_id, company_id=company_id)


def _get_curriculum_session(
    db: Session, record_id: UUID, session_id: UUID, *, company_id: UUID
) -> CurriculumSession:
    session = (
        db.query(CurriculumSession)
        .filter(
            CurriculumSession.id == session_id,
            CurriculumSession.curriculum_record_id == record_id,
            CurriculumSession.company_id == company_id,
        )
        .first()
    )
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Training session not found"
        )
    return session


def update_curriculum_session(
    db: Session,
    record_id: UUID,
    session_id: UUID,
    data: CurriculumSessionUpdate,
    *,
    company_id: UUID,
) -> CurriculumRecord:
    record = get_curriculum(db, record_id, company_id=company_id)
    session = _get_curriculum_session(db, record_id, session_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    if "session_date" in payload:
        _check_past_date(
            db,
            payload["session_date"],
            company_id=company_id,
            label="Date",
            field="session_date",
        )
        session.session_date = payload["session_date"]
    if "comment" in payload:
        session.comment = payload["comment"]
    _reset_track_approvals(db, record, "Curriculum")
    _mark_document_dirty(
        db, DocumentType.curriculum, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_curriculum(db, record_id, company_id=company_id)


def delete_curriculum_session(
    db: Session, record_id: UUID, session_id: UUID, *, company_id: UUID
) -> CurriculumRecord:
    record = get_curriculum(db, record_id, company_id=company_id)
    session = _get_curriculum_session(db, record_id, session_id, company_id=company_id)
    db.delete(session)
    _reset_track_approvals(db, record, "Curriculum")
    _mark_document_dirty(
        db, DocumentType.curriculum, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_curriculum(db, record_id, company_id=company_id)


def apply_curriculum_approval(
    db: Session,
    record_id: UUID,
    *,
    company_id: UUID,
    track: str,
    action: str,
    current_user_id: UUID,
) -> CurriculumRecord:
    """Apply an approve/reject/cancel action to the perform or train track."""
    record = get_curriculum(db, record_id, company_id=company_id)
    if action in ("approve", "reject"):
        _assert_not_self_approval(record, current_user_id)

    state_attr = f"state_{track}"
    date_attr = f"date_signed_{track}"
    approver_attr = f"approver_{track}_id"

    if action == "approve":
        setattr(record, state_attr, ApprovalState.approved)
        setattr(record, date_attr, datetime.now(UTC).date())
        setattr(record, approver_attr, current_user_id)
    elif action == "reject":
        setattr(record, state_attr, ApprovalState.rejected)
        setattr(record, date_attr, datetime.now(UTC).date())
        setattr(record, approver_attr, current_user_id)
    elif action == "cancel":
        setattr(record, state_attr, ApprovalState.submitted)
        setattr(record, date_attr, None)
        setattr(record, approver_attr, None)
    else:  # pragma: no cover - guarded by the router literals
        raise HTTPException(status_code=400, detail="Unknown approval action")

    # A reviewer's decision, not new content: see apply_handson_approval.
    _void_approver_signatures(
        db, DocumentType.curriculum, record.employee_id, company_id=company_id
    )
    safe_commit(db)
    return get_curriculum(db, record_id, company_id=company_id)


def notify_curriculum_trainer(
    db: Session, record_id: UUID, *, company_id: UUID, current_user_id: UUID
) -> CurriculumRecord:
    """Flag the record as submitted-for-review and post a note to the employee's
    Chatter thread, mentioning the trainer (mirrors the hands-on notify)."""
    from api.v1.chatter.schemas import MessageCreate
    from api.v1.chatter.services import post_message

    record = get_curriculum(db, record_id, company_id=company_id)
    employee = record.employee
    skill = record.skill.name if record.skill else "a skill"
    employee_name = (
        f"{employee.first_name} {employee.last_name}" if employee else "An employee"
    )

    body = (
        f"{employee_name} submitted a curriculum skill ({skill}) that requires "
        f"review and approval."
    )
    mentioned = [record.trainer_id] if record.trainer_id else []

    post_message(
        db,
        res_model="employees",
        res_id=record.employee_id,
        company_id=company_id,
        author_id=current_user_id,
        data=MessageCreate(body=body, is_internal=True, mentioned_user_ids=mentioned),
    )

    record.sent = True
    record.sent_at = datetime.now(UTC)
    safe_commit(db)
    return get_curriculum(db, record_id, company_id=company_id)


# ── Document sign-off & version history (21 CFR Part 11) ─────────────────────────


# Per-employee document types are signed at the employee level (the whole tab),
# so their HrSignableDocument.source_record_id is the employee id.
_PER_EMPLOYEE_DOC_TYPES = frozenset(
    {
        DocumentType.handson,
        DocumentType.session,
        DocumentType.cv,
        DocumentType.job_description,
        DocumentType.sop,
        DocumentType.curriculum,
    }
)


_SIGNABLE_LOADS = (
    joinedload(HrSignableDocument.employee_signed_by),
    joinedload(HrSignableDocument.approver),
)


def _resolve_signable_employee(
    db: Session,
    document_type: DocumentType,
    source_record_id: UUID,
    *,
    company_id: UUID,
) -> Employee:
    """Resolve the employee that a (document_type, source_record) belongs to.

    Per-employee document types (hands-on, training sessions) are signed at the
    EMPLOYEE level — the whole tab/report, mirroring the legacy Odoo reports — so
    `source_record_id` is the employee id. Other document types get a clear 422
    until their tabs are built and registered here.
    """
    if document_type in _PER_EMPLOYEE_DOC_TYPES:
        employee = (
            db.query(Employee)
            .filter(
                Employee.id == source_record_id,
                Employee.company_id == company_id,
            )
            .first()
        )
        if not employee:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Employee not found",
            )
        return employee

    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=f"Signing for document_type '{document_type.value}' is not yet supported",
    )


def _get_signable(
    db: Session,
    document_type: DocumentType,
    source_record_id: UUID,
    *,
    company_id: UUID,
) -> HrSignableDocument | None:
    return (
        db.query(HrSignableDocument)
        .options(*_SIGNABLE_LOADS)
        .filter(
            HrSignableDocument.company_id == company_id,
            HrSignableDocument.document_type == document_type,
            HrSignableDocument.source_record_id == source_record_id,
        )
        .first()
    )


def _assert_can_read_employee_docs(
    db: Session,
    current_user: TokenData,
    employee_id: UUID,
    document_type: DocumentType | None,
    *,
    company_id: UUID,
) -> None:
    """Least-privilege gate for the signing self-service reads.

    View access follows the document's approval duty (you can't approve or sign a
    document you can't see): curriculum routes to `hr_curriculum`, every other type
    to `hr_training`. So a record manager (read), the relevant Approver/signer, or
    the employee whose record it is may read it. All signable document types are
    per-employee, so the employee id is the scope. When `document_type` is None
    (an unscoped, cross-type history list) only a plain `hr_training` reader (or the
    employee) qualifies — approval grants are per-type and can't span an open list.
    """
    if document_type == DocumentType.curriculum:
        grants: tuple[tuple[str, str], ...] = CURRICULUM_VIEW_GRANTS
    elif document_type is None:
        grants = (("hr_training", "read"),)
    else:
        grants = TRAINING_RECORD_VIEW_GRANTS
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
        grants,
        "You can only view your own documents",
    )


def get_signable_document(
    db: Session,
    document_type: DocumentType,
    source_record_id: UUID,
    *,
    company_id: UUID,
    current_user: TokenData | None = None,
) -> HrSignableDocument:
    # source_record_id is the employee id for every (per-employee) document type.
    if current_user is not None:
        _assert_can_read_employee_docs(
            db, current_user, source_record_id, document_type, company_id=company_id
        )
    doc, _voided = load_verified_signable(
        db, document_type, source_record_id, company_id=company_id
    )
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No signable document found",
        )
    return doc


def signable_document_response(
    db: Session, doc: HrSignableDocument, *, company_id: UUID
) -> SignableDocumentResponse:
    """`doc` plus who may approve it (`approval_route`), for the sign-off
    panel to enable the approver button only for that person and say why
    nobody can approve when nobody can."""
    employee = (
        db.query(Employee)
        .filter(Employee.id == doc.employee_id, Employee.company_id == company_id)
        .one()
    )
    route = approval_route(db, employee, doc.document_type, company_id=company_id)
    return SignableDocumentResponse.model_validate(doc).model_copy(
        update={
            "approval_route": ApprovalRouteResponse(
                manager_user_id=route.manager_user_id,
                manager_name=route.manager_name,
                tracks=[
                    ApprovalTrackRouteResponse(
                        track=t.track,
                        approver_id=t.approver_id,
                        blocker=t.blocker,
                        fix=t.fix,
                    )
                    for t in route.tracks
                ],
            )
        }
    )


def employee_sign(
    db: Session, data: EmployeeSignRequest, *, company_id: UUID, current_user: TokenData
) -> HrSignableDocument:
    validate_signature_data_url(data.signature)
    employee = _resolve_signable_employee(
        db, data.document_type, data.source_record_id, company_id=company_id
    )

    # Only the employee signs as the employee: the signature attests that THEY
    # have read the document (21 CFR Part 11 §11.50/§11.200). Nobody signs for
    # them, whatever their grants: not hr_training update (a Training Manager),
    # not an approver, not a platform admin.
    if employee.user_id is None or employee.user_id != current_user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the employee can sign as the employee.",
        )
    # Re-authenticate whoever is signing with their signature PIN (21 CFR
    # Part 11): a session shows someone logged in, not who is signing now.
    reauthenticate_pin(db, current_user.user_id, data.pin)

    doc = _get_signable(
        db, data.document_type, data.source_record_id, company_id=company_id
    )
    if doc is None:
        doc = HrSignableDocument(
            company_id=company_id,
            employee_id=employee.id,
            document_type=data.document_type,
            source_record_id=data.source_record_id,
        )
        db.add(doc)

    log_signatures_voided(
        db,
        doc,
        document_type=data.document_type,
        company_id=company_id,
        reason="the employee signed again",
        include_employee=False,
    )
    now = datetime.now(UTC)
    doc.employee_signed_by_id = current_user.user_id
    doc.employee_signed_date = now
    doc.employee_signature = data.signature
    # What the employee is attesting to, re-checked before every view,
    # print and approval.
    doc.content_fingerprint = _content_fingerprint(
        db, data.document_type, employee, company_id=company_id
    )
    # A fresh employee signature voids any prior approval: the approver(s) must
    # re-sign. For handson/curriculum this clears BOTH independent tracks.
    doc.approver_id = None
    doc.approver_signed_date = None
    doc.approver_signature = None
    if data.document_type in _DUAL_TRACK_DOCUMENT_TYPES:
        doc.approver_train_id = None
        doc.approver_train_signed_date = None
        doc.approver_train_signature = None
    doc.is_updated = False
    doc.approval_required = True

    safe_commit(db)

    # Every approver signature was just cleared, so tell every track's
    # approvers. Best-effort: the signature is committed and must stand even
    # if the notice can't be posted.
    tracks: list[str | None] = (
        ["perform", "train"]
        if data.document_type in _DUAL_TRACK_DOCUMENT_TYPES
        else [None]
    )
    try:
        notify_approvers(
            db,
            employee=employee,
            document_type=data.document_type,
            tracks=tracks,
            actor_id=current_user.user_id,
            company_id=company_id,
        )
    except Exception:
        logger.exception(
            "hr sign-off: approver notice failed for %s/%s",
            data.document_type.value,
            data.source_record_id,
        )
        db.rollback()

    return get_signable_document(
        db, data.document_type, data.source_record_id, company_id=company_id
    )


def _user_has_permission(
    db: Session, current_user: TokenData, app_name: str, action: str
) -> bool:
    """True if the user is an admin, or holds `action` on `app_name`."""
    from core.cache import get_user_groups_cache

    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        return False
    if user.is_admin:
        return True
    groups = get_user_groups_cache(current_user.user_id)
    if groups is None:
        groups = [
            {"app_name": g.app_name, "permissions": g.permissions} for g in user.groups
        ]
    return any(
        action in g["permissions"].split(",")
        for g in groups
        if g["app_name"] == app_name
    )


_DUAL_TRACK_DOCUMENT_TYPES = {DocumentType.handson, DocumentType.curriculum}


def _assert_can_approver_sign(
    db: Session,
    current_user: TokenData,
    document_type: DocumentType,
    track: str | None,
) -> None:
    """Approver e-signature is a separated duty. Curriculum routes to its own
    sub-resource (`hr_curriculum`); every other document type uses `hr_training`.

    handson/curriculum have independent Perform/Train approver signatures, so
    signing one requires the track-specific `approve_perform`/`approve_train`
    permission rather than the generic `sign_approver` — a Perform-only
    approver must not be able to apply the Train-track signature and vice versa.
    """
    app_name = (
        "hr_curriculum" if document_type == DocumentType.curriculum else "hr_training"
    )
    if document_type in _DUAL_TRACK_DOCUMENT_TYPES:
        required_permission = f"approve_{track}"
    else:
        required_permission = "sign_approver"
    if not _user_has_permission(db, current_user, app_name, required_permission):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You'll need '{required_permission}' on '{app_name}': Contact your Administrator",
        )


def approver_sign(
    db: Session, data: ApproverSignRequest, *, company_id: UUID, current_user: TokenData
) -> HrSignableDocument:
    validate_signature_data_url(data.signature)
    _assert_can_approver_sign(db, current_user, data.document_type, data.track)
    employee = _resolve_signable_employee(
        db, data.document_type, data.source_record_id, company_id=company_id
    )

    doc, voided = load_verified_signable(
        db, data.document_type, data.source_record_id, company_id=company_id
    )
    if voided:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=_CONTENT_CHANGED_MESSAGE
        )
    if doc is None or not doc.employee_signed_date:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The employee must sign before the approver can sign",
        )

    # An approver may not sign their own document.
    if employee.user_id is not None and employee.user_id == current_user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot approve your own document. Please contact a supervisor.",
        )

    # Only the employee's direct manager approves, and only while they also
    # hold the approver role for this signature.
    (route,) = approval_route(
        db, employee, data.document_type, company_id=company_id, tracks=[data.track]
    ).tracks
    if route.approver_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"This document can't be approved yet. {route.blocker} "
                "Please contact your administrator."
            ),
        )
    if route.approver_id != current_user.user_id:
        manager_name = (
            f"{employee.manager.first_name} {employee.manager.last_name}".strip()
            if employee.manager is not None
            else "their direct manager"
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Only {manager_name}, {employee.first_name} "
                f"{employee.last_name}'s direct manager, can approve this document."
            ),
        )

    # Re-authenticate with the approver's signature PIN (21 CFR Part 11).
    user = reauthenticate_pin(db, current_user.user_id, data.pin)

    now = datetime.now(UTC)
    # Assign the relationship (not just the id) so the freshly-set approver is
    # available when we render the PDF below, without an extra refresh.
    if data.track == "train":
        doc.approver_train = user
        doc.approver_train_signed_date = now
        doc.approver_train_signature = data.signature
    else:
        doc.approver = user
        doc.approver_signed_date = now
        doc.approver_signature = data.signature
    doc.is_updated = False
    doc.approval_required = False

    # Append an immutable, versioned audit snapshot. handson/curriculum tag the
    # snapshot with which track was just signed — the two tracks sign
    # independently, so each gets its own history row.
    last_version = (
        db.query(func.max(HrDocumentHistory.version_number))
        .filter(
            HrDocumentHistory.company_id == company_id,
            HrDocumentHistory.document_type == data.document_type,
            HrDocumentHistory.source_record_id == data.source_record_id,
        )
        .scalar()
    )
    history = HrDocumentHistory(
        company_id=company_id,
        employee_id=employee.id,
        document_type=data.document_type,
        source_record_id=data.source_record_id,
        version_number=(last_version or 0) + 1,
        signed_by_id=doc.employee_signed_by_id,
        signed_date=doc.employee_signed_date,
        approved_by_id=current_user.user_id,
        approval_date=now,
        track=data.track,
    )
    _attach_pdf_snapshot(db, history, doc, company_id=company_id, generated_at=now)
    db.add(history)

    safe_commit(db)
    return get_signable_document(
        db, data.document_type, data.source_record_id, company_id=company_id
    )


def notify_approver(
    db: Session,
    document_type: DocumentType,
    source_record_id: UUID,
    *,
    company_id: UUID,
    current_user: TokenData,
    track: str | None = None,
) -> HrSignableDocument:
    """Re-send the "awaiting your signature" notice (in-app + email) to the
    approvers — the manual nudge behind the "Notify approver" button. The same
    notice already goes out automatically when the employee signs."""
    employee = _resolve_signable_employee(
        db, document_type, source_record_id, company_id=company_id
    )

    # The employee notifies approvers about their OWN signed document; a
    # privileged training user (update) may also do it on their behalf.
    # Reuses the shared ownership-or-permission guard (same as employee_sign).
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    _check_own_employee_or_permission(
        db,
        user,
        current_user,
        employee.id,
        [("hr_training", "update")],
        "You can only notify approvers about your own documents",
    )

    doc, voided = load_verified_signable(
        db, document_type, source_record_id, company_id=company_id
    )
    if voided:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=_CONTENT_CHANGED_MESSAGE
        )
    if doc is None or not doc.employee_signed_date:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The employee must sign before the approver can be notified",
        )

    notify_approvers(
        db,
        employee=employee,
        document_type=document_type,
        tracks=[track],
        actor_id=current_user.user_id,
        company_id=company_id,
    )

    return get_signable_document(
        db, document_type, source_record_id, company_id=company_id
    )


def _attach_pdf_snapshot(
    db: Session,
    history: HrDocumentHistory,
    doc: HrSignableDocument,
    *,
    company_id: UUID,
    generated_at,
) -> None:
    """Render and attach the signed PDF + SHA-256 checksum to a history snapshot.

    Generated once at approval time from the data as signed, so the artifact is
    immutable. Per-employee document types (hands-on, sessions) are wired today;
    other document types are skipped until their report templates land.
    """
    import hashlib

    if history.document_type not in _PER_EMPLOYEE_DOC_TYPES:
        return

    # Per-employee documents are signed per employee; source_record_id is the
    # employee id.
    employee = (
        db.query(Employee)
        .filter(
            Employee.id == history.source_record_id,
            Employee.company_id == company_id,
        )
        .first()
    )
    if not employee:
        return

    if history.document_type == DocumentType.session:
        pdf_bytes = _render_session_for_employee(
            db,
            employee,
            doc,
            company_id=company_id,
            version_number=history.version_number,
            generated_at=generated_at,
        )
        slug = "sessions"
    elif history.document_type == DocumentType.cv:
        pdf_bytes = _render_cv_for_employee(
            db,
            employee,
            doc,
            company_id=company_id,
            version_number=history.version_number,
            generated_at=generated_at,
        )
        slug = "cv"
    elif history.document_type == DocumentType.job_description:
        pdf_bytes = _render_job_description_for_employee(
            db,
            employee,
            doc,
            company_id=company_id,
            version_number=history.version_number,
            generated_at=generated_at,
        )
        slug = "job_description"
    elif history.document_type == DocumentType.sop:
        pdf_bytes = _render_sop_for_employee(
            db,
            employee,
            doc,
            company_id=company_id,
            version_number=history.version_number,
            generated_at=generated_at,
        )
        slug = "sop"
    elif history.document_type == DocumentType.curriculum:
        pdf_bytes = _render_curriculum_for_employee(
            db,
            employee,
            doc,
            company_id=company_id,
            version_number=history.version_number,
            generated_at=generated_at,
        )
        slug = "curriculum"
    else:
        pdf_bytes = _render_handson_for_employee(
            db,
            employee,
            doc,
            company_id=company_id,
            version_number=history.version_number,
            generated_at=generated_at,
        )
        slug = "handson"
    name = f"{employee.first_name}_{employee.last_name}".replace(" ", "_")
    history.pdf_data = pdf_bytes
    history.pdf_filename = f"{name}_{slug}_v{history.version_number}.pdf"
    history.pdf_checksum = hashlib.sha256(pdf_bytes).hexdigest()


def _render_handson_for_employee(
    db: Session,
    employee: Employee,
    signable,
    *,
    company_id: UUID,
    version_number: int,
    generated_at,
) -> bytes:
    """Aggregate an employee's hands-on records + signatures into report bytes.

    `signable` may be a real HrSignableDocument or any object exposing the
    signature/signer attributes (used by the unsigned live preview).
    """
    from api.v1.company.models import Company

    from .reports import render_handson_pdf

    records = list_handson(db, employee.id, company_id=company_id)
    company = db.query(Company).filter(Company.id == company_id).first()

    # Resolve approver/trainer/signer user ids to display names via their
    # employee record (Users only carry an email).
    user_ids: set[UUID] = set()
    for r in records:
        for u in (r.approver_perform, r.approver_train, r.trainer):
            if u:
                user_ids.add(u.id)
    for u in (
        getattr(signable, "employee_signed_by", None),
        getattr(signable, "approver", None),
    ):
        if u:
            user_ids.add(u.id)
    user_names: dict[UUID, str] = {}
    if user_ids:
        for e in (
            db.query(Employee)
            .filter(
                Employee.user_id.in_(user_ids),
                Employee.company_id == company_id,
            )
            .all()
        ):
            user_names[e.user_id] = f"{e.first_name} {e.last_name}"

    return render_handson_pdf(
        employee=employee,
        records=records,
        signable=signable,
        version_number=version_number,
        generated_at=generated_at,
        company=company,
        user_names=user_names,
    )


def render_handson_preview(
    db: Session, employee_id: UUID, *, company_id: UUID
) -> bytes:
    """Render the hands-on report from CURRENT data for on-demand preview/print.

    Reflects the live (possibly unsigned) state — not stored, not checksummed.
    """
    from types import SimpleNamespace

    employee = _get_company_employee(db, employee_id, company_id=company_id)
    signable = load_verified_signable(
        db, DocumentType.handson, employee_id, company_id=company_id
    )[0] or SimpleNamespace(
        employee_signature=None,
        approver_signature=None,
        employee_signed_by=None,
        employee_signed_date=None,
        approver=None,
        approver_signed_date=None,
    )
    return _render_handson_for_employee(
        db,
        employee,
        signable,
        company_id=company_id,
        version_number=0,
        generated_at=datetime.now(UTC),
    )


def _render_session_for_employee(
    db: Session,
    employee: Employee,
    signable,
    *,
    company_id: UUID,
    version_number: int,
    generated_at,
) -> bytes:
    """Aggregate an employee's training sessions + signatures into report bytes.

    `signable` may be a real HrSignableDocument or any object exposing the
    signature/signer attributes (used by the unsigned live preview).
    """
    from api.v1.company.models import Company

    from .reports import render_session_pdf

    sessions = list_session(db, employee.id, company_id=company_id)
    company = db.query(Company).filter(Company.id == company_id).first()

    # Resolve reviewer/signer user ids to display names via their employee
    # record (Users only carry an email).
    user_ids: set[UUID] = set()
    for s in sessions:
        if s.reviewer:
            user_ids.add(s.reviewer.id)
    for u in (
        getattr(signable, "employee_signed_by", None),
        getattr(signable, "approver", None),
    ):
        if u:
            user_ids.add(u.id)
    user_names: dict[UUID, str] = {}
    if user_ids:
        for e in (
            db.query(Employee)
            .filter(
                Employee.user_id.in_(user_ids),
                Employee.company_id == company_id,
            )
            .all()
        ):
            user_names[e.user_id] = f"{e.first_name} {e.last_name}"

    return render_session_pdf(
        employee=employee,
        sessions=sessions,
        signable=signable,
        version_number=version_number,
        generated_at=generated_at,
        company=company,
        user_names=user_names,
    )


def render_session_preview(
    db: Session, employee_id: UUID, *, company_id: UUID
) -> bytes:
    """Render the sessions report from CURRENT data for on-demand preview/print.

    Reflects the live (possibly unsigned) state — not stored, not checksummed.
    """
    from types import SimpleNamespace

    employee = _get_company_employee(db, employee_id, company_id=company_id)
    signable = load_verified_signable(
        db, DocumentType.session, employee_id, company_id=company_id
    )[0] or SimpleNamespace(
        employee_signature=None,
        approver_signature=None,
        employee_signed_by=None,
        employee_signed_date=None,
        approver=None,
        approver_signed_date=None,
    )
    return _render_session_for_employee(
        db,
        employee,
        signable,
        company_id=company_id,
        version_number=0,
        generated_at=datetime.now(UTC),
    )


def _render_cv_for_employee(
    db: Session,
    employee: Employee,
    signable,
    *,
    company_id: UUID,
    version_number: int,
    generated_at,
) -> bytes:
    """Aggregate an employee's CV sections + signatures into report bytes."""
    from api.v1.company.models import Company

    from .reports import render_cv_pdf

    cv = get_cv(db, employee.id, company_id=company_id)
    company = db.query(Company).filter(Company.id == company_id).first()

    # Resolve signer user ids to display names via their employee record.
    user_ids: set[UUID] = set()
    for u in (
        getattr(signable, "employee_signed_by", None),
        getattr(signable, "approver", None),
    ):
        if u:
            user_ids.add(u.id)
    user_names: dict[UUID, str] = {}
    if user_ids:
        for e in (
            db.query(Employee)
            .filter(
                Employee.user_id.in_(user_ids),
                Employee.company_id == company_id,
            )
            .all()
        ):
            user_names[e.user_id] = f"{e.first_name} {e.last_name}"

    return render_cv_pdf(
        employee=employee,
        cv=cv,
        signable=signable,
        version_number=version_number,
        generated_at=generated_at,
        company=company,
        user_names=user_names,
    )


def render_cv_preview(db: Session, employee_id: UUID, *, company_id: UUID) -> bytes:
    """Render the CV report from CURRENT data for on-demand preview/print.

    Reflects the live (possibly unsigned) state — not stored, not checksummed.
    """
    from types import SimpleNamespace

    employee = _get_company_employee(db, employee_id, company_id=company_id)
    signable = load_verified_signable(
        db, DocumentType.cv, employee_id, company_id=company_id
    )[0] or SimpleNamespace(
        employee_signature=None,
        approver_signature=None,
        employee_signed_by=None,
        employee_signed_date=None,
        approver=None,
        approver_signed_date=None,
    )
    return _render_cv_for_employee(
        db,
        employee,
        signable,
        company_id=company_id,
        version_number=0,
        generated_at=datetime.now(UTC),
    )


def _signer_names(db: Session, signable, *, company_id: UUID) -> dict:
    """Map signer user ids → employee display names for the signatures page."""
    user_ids: set[UUID] = set()
    for u in (
        getattr(signable, "employee_signed_by", None),
        getattr(signable, "approver", None),
    ):
        if u:
            user_ids.add(u.id)
    names: dict[UUID, str] = {}
    if user_ids:
        for e in (
            db.query(Employee)
            .filter(
                Employee.user_id.in_(user_ids),
                Employee.company_id == company_id,
            )
            .all()
        ):
            names[e.user_id] = f"{e.first_name} {e.last_name}"
    return names


def _render_job_description_for_employee(
    db: Session,
    employee: Employee,
    signable,
    *,
    company_id: UUID,
    version_number: int,
    generated_at,
) -> bytes:
    from api.v1.company.models import Company

    from .reports import render_job_description_pdf

    company = db.query(Company).filter(Company.id == company_id).first()
    position = employee.job_position.name if employee.job_position else None
    return render_job_description_pdf(
        employee=employee,
        position=position,
        job_title=employee.job_title,
        job_description=employee.job_description,
        from_job_title=job_title_for_employee(db, employee, company_id=company_id),
        equal_opportunity_statement=equal_opportunity_statement_for(
            db, employee, company_id=company_id
        )[0],
        signable=signable,
        version_number=version_number,
        generated_at=generated_at,
        company=company,
        user_names=_signer_names(db, signable, company_id=company_id),
    )


def render_job_description_preview(
    db: Session, employee_id: UUID, *, company_id: UUID
) -> bytes:
    """Render the job-description report from CURRENT data for preview/print."""
    from types import SimpleNamespace

    employee = get_job_description(db, employee_id, company_id=company_id)
    signable = load_verified_signable(
        db, DocumentType.job_description, employee_id, company_id=company_id
    )[0] or SimpleNamespace(
        employee_signature=None,
        approver_signature=None,
        employee_signed_by=None,
        employee_signed_date=None,
        approver=None,
        approver_signed_date=None,
    )
    return _render_job_description_for_employee(
        db,
        employee,
        signable,
        company_id=company_id,
        version_number=0,
        generated_at=datetime.now(UTC),
    )


def _render_sop_for_employee(
    db: Session,
    employee: Employee,
    signable,
    *,
    company_id: UUID,
    version_number: int,
    generated_at,
) -> bytes:
    from api.v1.company.models import Company

    from .reports import render_sop_pdf

    # The signed report lists what was read and when: a reading with no read
    # date (not read yet, or marked read by Odoo's historical back-fill
    # without one) is left off (2026-10-26).
    readings = [
        r
        for r in list_sop_reading(db, employee.id, company_id=company_id)
        if r.date_read is not None
    ]
    company = db.query(Company).filter(Company.id == company_id).first()
    return render_sop_pdf(
        employee=employee,
        readings=readings,
        signable=signable,
        version_number=version_number,
        generated_at=generated_at,
        company=company,
        user_names=_signer_names(db, signable, company_id=company_id),
    )


def render_sop_preview(db: Session, employee_id: UUID, *, company_id: UUID) -> bytes:
    """Render the SOP-reading report from CURRENT data for preview/print."""
    from types import SimpleNamespace

    employee = _get_company_employee(db, employee_id, company_id=company_id)
    signable = load_verified_signable(
        db, DocumentType.sop, employee_id, company_id=company_id
    )[0] or SimpleNamespace(
        employee_signature=None,
        approver_signature=None,
        employee_signed_by=None,
        employee_signed_date=None,
        approver=None,
        approver_signed_date=None,
    )
    return _render_sop_for_employee(
        db,
        employee,
        signable,
        company_id=company_id,
        version_number=0,
        generated_at=datetime.now(UTC),
    )


def _render_curriculum_for_employee(
    db: Session,
    employee: Employee,
    signable,
    *,
    company_id: UUID,
    version_number: int,
    generated_at,
) -> bytes:
    """Aggregate an employee's curriculum records + signatures into report bytes."""
    from api.v1.company.models import Company

    from .reports import render_curriculum_pdf

    records = list_curriculum(db, employee.id, company_id=company_id)
    company = db.query(Company).filter(Company.id == company_id).first()

    user_ids: set[UUID] = set()
    for r in records:
        for u in (r.approver_perform, r.approver_train, r.trainer):
            if u:
                user_ids.add(u.id)
    for u in (
        getattr(signable, "employee_signed_by", None),
        getattr(signable, "approver", None),
    ):
        if u:
            user_ids.add(u.id)
    user_names: dict[UUID, str] = {}
    if user_ids:
        for e in (
            db.query(Employee)
            .filter(
                Employee.user_id.in_(user_ids),
                Employee.company_id == company_id,
            )
            .all()
        ):
            user_names[e.user_id] = f"{e.first_name} {e.last_name}"

    return render_curriculum_pdf(
        employee=employee,
        records=records,
        signable=signable,
        version_number=version_number,
        generated_at=generated_at,
        company=company,
        user_names=user_names,
    )


def render_curriculum_preview(
    db: Session, employee_id: UUID, *, company_id: UUID
) -> bytes:
    """Render the curriculum report from CURRENT data for preview/print."""
    from types import SimpleNamespace

    employee = _get_company_employee(db, employee_id, company_id=company_id)
    signable = load_verified_signable(
        db, DocumentType.curriculum, employee_id, company_id=company_id
    )[0] or SimpleNamespace(
        employee_signature=None,
        approver_signature=None,
        employee_signed_by=None,
        employee_signed_date=None,
        approver=None,
        approver_signed_date=None,
    )
    return _render_curriculum_for_employee(
        db,
        employee,
        signable,
        company_id=company_id,
        version_number=0,
        generated_at=datetime.now(UTC),
    )


def _mark_document_dirty(
    db: Session,
    document_type: DocumentType,
    source_record_id: UUID,
    *,
    company_id: UUID,
) -> None:
    """Flag a signed document as needing re-signing after its content changed.

    No-op if nothing has been signed yet. Every signature on it — the
    employee's and both approver tracks — attested to content that no longer
    exists, so all of them are cleared: the employee signs again (which
    notifies the approvers), then the approvers do. Signed versions already
    approved stay in HrDocumentHistory; the voided signatures themselves are
    logged on the employee's timeline. The caller commits.
    """
    doc = _get_signable(db, document_type, source_record_id, company_id=company_id)
    if doc is None:
        return
    log_signatures_voided(db, doc, document_type=document_type, company_id=company_id)
    _clear_signatures(doc)


def _void_approver_signatures(
    db: Session,
    document_type: DocumentType,
    source_record_id: UUID,
    *,
    company_id: UUID,
) -> None:
    """A reviewer approved, rejected or cancelled one row of a signed document.

    That changes what the document prints (the row's approval columns) but
    not what the employee attested to — their records — so the employee's
    signature stands. An approver signature already applied attested to the
    old approvals, so it is voided (and logged) and the approver signs the
    updated document. No-op if nothing has been signed. The caller commits.
    """
    doc = _get_signable(db, document_type, source_record_id, company_id=company_id)
    if doc is None:
        return
    log_signatures_voided(
        db,
        doc,
        document_type=document_type,
        company_id=company_id,
        reason="a row's approval changed",
        include_employee=False,
    )
    doc.approver_id = None
    doc.approver_signed_date = None
    doc.approver_signature = None
    doc.approver_train_id = None
    doc.approver_train_signed_date = None
    doc.approver_train_signature = None
    if doc.employee_signed_date is not None:
        doc.approval_required = True


def _clear_signatures(doc: HrSignableDocument) -> None:
    """Void every signature on `doc` — the employee's and both approver
    tracks — so the employee signs again, then the approvers."""
    doc.is_updated = True
    doc.approval_required = True
    doc.employee_signed_by_id = None
    doc.employee_signed_date = None
    doc.employee_signature = None
    doc.approver_id = None
    doc.approver_signed_date = None
    doc.approver_signature = None
    doc.approver_train_id = None
    doc.approver_train_signed_date = None
    doc.approver_train_signature = None
    doc.content_fingerprint = None


# ── Signed-content fingerprint ───────────────────────────────────────────────
# HR's own edits void a signed document as they happen (_mark_document_dirty).
# Some content is written elsewhere, though — an employee's SOP readings come
# from the SOP Tracker's API, bulk updates and Celery reconciliation, which no
# HR hook sees. So the employee's signature also stores a fingerprint of what
# the document printed, and the document is re-checked before it is shown,
# printed, approved or announced: any difference voids its signatures.
#
# Each fingerprint covers what the employee attested to, by identity: catalog
# entries and people by id, not display name, so renaming a skill or a user
# doesn't void anyone's signature. A row's approval/review columns are left
# out — they are the reviewer's decision, recorded after the employee signs,
# and must not void the employee's signature (`_void_approver_signatures`).
# Changing what a fingerprint covers changes every stored one — bump that
# document type's version with it, so its existing fingerprints are
# re-baselined instead of all voiding at once. Versions are per type so a
# bump never re-baselines (and so stops checking) another type's documents.

_FINGERPRINT_VERSIONS: dict[DocumentType, str] = {
    DocumentType.handson: "2",
    DocumentType.session: "2",
    DocumentType.curriculum: "2",
    DocumentType.cv: "1",
    DocumentType.job_description: "1",
    DocumentType.sop: "1",
}


def _handson_content(db: Session, employee: Employee, company_id: UUID) -> list:
    return sorted(
        [str(r.id), str(r.skill_id), str(r.species_id)]
        for r in list_handson(db, employee.id, company_id=company_id)
    )


def _session_content(db: Session, employee: Employee, company_id: UUID) -> list:
    return sorted(
        [
            str(s.id),
            str(s.training_id),
            s.trainer_name or "",
            str(s.date_attended),
        ]
        for s in list_session(db, employee.id, company_id=company_id)
    )


def _curriculum_content(db: Session, employee: Employee, company_id: UUID) -> list:
    return sorted(
        [str(r.id), str(r.skill_id), str(r.trainer_id)]
        for r in list_curriculum(db, employee.id, company_id=company_id)
    )


def _cv_content(db: Session, employee: Employee, company_id: UUID) -> dict:
    return get_cv(db, employee.id, company_id=company_id).model_dump(mode="json")


def _job_description_content(db: Session, employee: Employee, company_id: UUID) -> dict:
    from .reports import JOB_DESCRIPTION_SECTION_LABELS

    jt = job_title_for_employee(db, employee, company_id=company_id)
    return {
        "position": str(employee.job_position_id),
        "job_title": employee.job_title,
        "job_description": employee.job_description,
        "sections": (
            {field: getattr(jt, field) for field, _ in JOB_DESCRIPTION_SECTION_LABELS}
            if jt is not None
            else None
        ),
        "equal_opportunity": equal_opportunity_statement_for(
            db, employee, company_id=company_id
        )[0],
    }


def _sop_content(db: Session, employee: Employee, company_id: UUID) -> dict:
    """Both renderings of the record: HR's signed PDF (active readings with a
    read date) and the SOP Tracker's "SOPs Read" print the tab opens."""
    from api.v1.sop_tracker.services.reports import employee_sop_read_report

    return {
        "hr": sorted(
            [str(r.document_id), r.sop_reference, str(r.date_read)]
            for r in list_sop_reading(db, employee.id, company_id=company_id)
            if r.date_read is not None
        ),
        "sop_tracker": sorted(
            [str(r["document_id"]), str(r["version_id"]), str(r["date_read"])]
            for r in employee_sop_read_report(
                db, employee=employee, company_id=company_id
            )
        ),
    }


_SIGNED_CONTENT = {
    DocumentType.handson: _handson_content,
    DocumentType.session: _session_content,
    DocumentType.curriculum: _curriculum_content,
    DocumentType.cv: _cv_content,
    DocumentType.job_description: _job_description_content,
    DocumentType.sop: _sop_content,
}

# Why a document's signatures were voided when the change came from outside
# HR's own edit paths (logged on the employee's timeline).
_OUTSIDE_CHANGE_REASONS = {DocumentType.sop: "the SOP readings changed"}


def _content_fingerprint(
    db: Session, document_type: DocumentType, employee: Employee, *, company_id: UUID
) -> str:
    import hashlib

    content = _SIGNED_CONTENT[document_type](db, employee, company_id)
    payload = json.dumps(content, sort_keys=True, default=str, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode()).hexdigest()
    return f"{_FINGERPRINT_VERSIONS[document_type]}:{digest}"


def _void_if_content_changed(
    db: Session, doc: HrSignableDocument, *, company_id: UUID
) -> Literal["unchanged", "baselined", "voided"]:
    """Compare a signed document's content with what the employee signed.

    Never commits. "baselined" stores a fingerprint for a signature made
    before fingerprints existed (or under an older fingerprint version).
    "voided" means the content changed since signing: the change is logged on
    the employee's timeline and every signature is cleared.
    """
    if doc.employee_signed_date is None:
        return "unchanged"
    employee = db.query(Employee).filter(Employee.id == doc.employee_id).first()
    if employee is None:
        return "unchanged"
    document_type = DocumentType(doc.document_type)
    current = _content_fingerprint(db, document_type, employee, company_id=company_id)
    stored = doc.content_fingerprint
    if (
        stored is None
        or stored.split(":", 1)[0] != _FINGERPRINT_VERSIONS[document_type]
    ):
        doc.content_fingerprint = current
        return "baselined"
    if stored == current:
        return "unchanged"
    log_signatures_voided(
        db,
        doc,
        document_type=document_type,
        company_id=company_id,
        reason=_OUTSIDE_CHANGE_REASONS.get(document_type, "content changed"),
        system=True,
    )
    _clear_signatures(doc)
    return "voided"


def load_verified_signable(
    db: Session,
    document_type: DocumentType,
    source_record_id: UUID,
    *,
    company_id: UUID,
) -> tuple[HrSignableDocument | None, bool]:
    """The document's sign-off, re-checked against its current content (see
    the fingerprint notes above) — what every read, print and approval goes
    through. Commits when the check changed anything. Returns
    (doc, voided-just-now)."""
    doc = _get_signable(db, document_type, source_record_id, company_id=company_id)
    if doc is None:
        return None, False
    outcome = _void_if_content_changed(db, doc, company_id=company_id)
    if outcome != "unchanged":
        safe_commit(db)
        db.refresh(doc)
    return doc, outcome == "voided"


_CONTENT_CHANGED_MESSAGE = (
    "This document changed after the employee signed it, so their signature "
    "was voided. The employee must sign it again."
)


def list_document_history(
    db: Session,
    *,
    company_id: UUID,
    employee_id: UUID | None = None,
    document_type: DocumentType | None = None,
    source_record_id: UUID | None = None,
    current_user: TokenData | None = None,
) -> list[HrDocumentHistory]:
    if current_user is not None:
        # Non-privileged callers (Trainees) must scope to their own employee;
        # an unscoped list, or another employee's, is denied. A holder of
        # hr_training `read` passes regardless of scope.
        target = employee_id or source_record_id or UUID(int=0)
        _assert_can_read_employee_docs(
            db, current_user, target, document_type, company_id=company_id
        )
    q = db.query(HrDocumentHistory).filter(HrDocumentHistory.company_id == company_id)
    if employee_id is not None:
        q = q.filter(HrDocumentHistory.employee_id == employee_id)
    if document_type is not None:
        q = q.filter(HrDocumentHistory.document_type == document_type)
    if source_record_id is not None:
        q = q.filter(HrDocumentHistory.source_record_id == source_record_id)
    return q.order_by(
        HrDocumentHistory.created_at.desc(),
        HrDocumentHistory.version_number.desc(),
    ).all()


def get_document_history_item(
    db: Session,
    version_id: UUID,
    *,
    company_id: UUID,
    current_user: TokenData | None = None,
) -> HrDocumentHistory:
    item = (
        db.query(HrDocumentHistory)
        .filter(
            HrDocumentHistory.id == version_id,
            HrDocumentHistory.company_id == company_id,
        )
        .first()
    )
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document version not found",
        )
    if current_user is not None:
        _assert_can_read_employee_docs(
            db,
            current_user,
            item.employee_id,
            item.document_type,
            company_id=company_id,
        )
    return item


# ── Leave / PTO ──────────────────────────────────────────────────────────────────
# Minimal CRUD + the overlap query Facility's ERP-514 personnel-availability check
# imports directly (get_approved_leave_overlap) — no approval-workflow automation
# or notifications here, that's a future Time Off module ticket.


def _get_employee_leave_or_404(
    db: Session, leave_id: UUID, *, company_id: UUID
) -> EmployeeLeave:
    leave = (
        db.query(EmployeeLeave)
        .filter(EmployeeLeave.id == leave_id, EmployeeLeave.company_id == company_id)
        .first()
    )
    if leave is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Leave record not found")
    return leave


def create_leave(
    db: Session, data: EmployeeLeaveCreate, *, company_id: UUID
) -> EmployeeLeaveResponse:
    # The employee must belong to the caller's company — the FK alone would
    # accept another tenant's employee id.
    _get_company_employee(db, data.employee_id, company_id=company_id)
    leave = EmployeeLeave(
        company_id=company_id,
        employee_id=data.employee_id,
        leave_type=data.leave_type,
        start_date=data.start_date,
        end_date=data.end_date,
        notes=data.notes,
    )
    db.add(leave)
    safe_commit(db)
    db.refresh(leave)
    return EmployeeLeaveResponse.model_validate(leave)


def list_leaves(
    db: Session,
    *,
    company_id: UUID,
    employee_id: UUID | None = None,
    leave_status: LeaveStatus | None = None,
    search: str | None = None,
    sort: str | None = None,
) -> list[EmployeeLeave]:
    query = db.query(EmployeeLeave).filter(EmployeeLeave.company_id == company_id)
    if employee_id is not None:
        query = query.filter(EmployeeLeave.employee_id == employee_id)
    if leave_status is not None:
        query = query.filter(EmployeeLeave.status == leave_status)
    cond = ilike_any(search, EmployeeLeave.leave_type, EmployeeLeave.notes)
    if cond is not None:
        query = query.filter(cond)
    sort_columns = {
        "leave_type": func.lower(EmployeeLeave.leave_type),
        "start_date": EmployeeLeave.start_date,
        "end_date": EmployeeLeave.end_date,
        "status": EmployeeLeave.status,
    }
    return apply_sort(
        query,
        sort,
        sort_columns,
        default=EmployeeLeave.start_date.desc(),
        tiebreak=EmployeeLeave.id,
    ).all()


def get_leave(
    db: Session, leave_id: UUID, *, company_id: UUID
) -> EmployeeLeaveResponse:
    return EmployeeLeaveResponse.model_validate(
        _get_employee_leave_or_404(db, leave_id, company_id=company_id)
    )


def update_leave_status(
    db: Session, leave_id: UUID, new_status: LeaveStatus, *, company_id: UUID
) -> EmployeeLeaveResponse:
    leave = _get_employee_leave_or_404(db, leave_id, company_id=company_id)
    leave.status = new_status
    safe_commit(db)
    db.refresh(leave)
    return EmployeeLeaveResponse.model_validate(leave)


def get_approved_leave_overlap(
    db: Session,
    *,
    company_id: UUID,
    employee_user_ids,
    date_from: date,
    date_to: date,
) -> list[EmployeeLeave]:
    """Approved EmployeeLeave rows for the given users (matched via
    Employee.user_id) overlapping [date_from, date_to] — half-open on neither
    end since leave dates are whole days, not timestamps. Called by Facility's
    check_personnel_availability() (ERP-514); not exposed as an HTTP endpoint.
    """
    if not employee_user_ids:
        return []
    return (
        db.query(EmployeeLeave)
        .join(Employee, EmployeeLeave.employee_id == Employee.id)
        .filter(
            EmployeeLeave.company_id == company_id,
            Employee.user_id.in_(employee_user_ids),
            EmployeeLeave.status == LeaveStatus.approved,
            EmployeeLeave.start_date <= date_to,
            EmployeeLeave.end_date >= date_from,
        )
        .all()
    )


def get_missing_competencies(
    db: Session,
    *,
    company_id: UUID,
    employee_user_ids,
    skill_id: UUID,
    species_id: UUID,
) -> list[UUID]:
    """The subset of `employee_user_ids` with NO approved hands-on record for
    (skill_id, species_id) — i.e. who is not certified to perform that work.

    Same cross-module read pattern as get_approved_leave_overlap above: users
    are matched through Employee.user_id, and this is called by Facility's
    check_task_competency() rather than exposed as an HTTP endpoint (a Facility
    Coordinator holds no HR permission).

    Only the Perform track counts (`state_perform`): the Train track certifies
    that someone may *teach* a skill, which is a different claim from being
    cleared to do the task. A user with no Employee record at all comes back as
    missing — there is no training data to clear them on.
    """
    if not employee_user_ids:
        return []
    certified = {
        user_id
        for (user_id,) in db.query(Employee.user_id)
        .join(HandsOnRecord, HandsOnRecord.employee_id == Employee.id)
        .filter(
            HandsOnRecord.company_id == company_id,
            Employee.user_id.in_(employee_user_ids),
            HandsOnRecord.skill_id == skill_id,
            HandsOnRecord.species_id == species_id,
            HandsOnRecord.state_perform == ApprovalState.approved,
        )
        .all()
    }
    missing: list[UUID] = []
    for user_id in employee_user_ids:
        if user_id not in certified and user_id not in missing:
            missing.append(user_id)
    return missing


def list_certified_user_ids(
    db: Session, *, company_id: UUID, skill_id: UUID, species_id: UUID
) -> list[UUID]:
    """Every user with an approved hands-on record for (skill_id, species_id) —
    the positive counterpart to get_missing_competencies above, for callers
    that need to offer only certified staff up front (Facility's personnel
    picker) rather than reject an uncertified pick after the fact. Same
    Perform-track-only, cross-module read pattern; called by Facility rather
    than exposed as an HTTP endpoint (a Facility Coordinator holds no HR
    permission)."""
    return [
        user_id
        for (user_id,) in db.query(Employee.user_id)
        .join(HandsOnRecord, HandsOnRecord.employee_id == Employee.id)
        .filter(
            HandsOnRecord.company_id == company_id,
            Employee.user_id.isnot(None),
            HandsOnRecord.skill_id == skill_id,
            HandsOnRecord.species_id == species_id,
            HandsOnRecord.state_perform == ApprovalState.approved,
        )
        .distinct()
        .all()
    ]
