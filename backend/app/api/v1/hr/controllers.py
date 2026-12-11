from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi_pagination import Page, paginate
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.auth.dependencies import CurrentUser
from api.v1.users.models import User
from core.dependencies import CurrentCompany, DbSession
from core.org_chart_layout import OrgChartSettings
from core.report_engine import pdf_response

from .dependencies import (
    INACTIVE_FILTER_REFUSED,
    can_print_employee_reports,
    can_see_hr_personal_data,
    can_view_inactive_employees,
    has_employees_update_permission,
    require_competency_search_read,
    require_configuration_create,
    require_configuration_delete,
    require_configuration_read,
    require_configuration_update,
    require_curriculum_approve_perform,
    require_curriculum_approve_train,
    require_curriculum_report_print,
    require_departments_create,
    require_departments_delete,
    require_departments_read,
    require_departments_update,
    require_employees_create,
    require_employees_delete,
    require_employees_read,
    require_employees_sign_org_chart,
    require_employees_update,
    require_own_curriculum_or_training_delete,
    require_own_curriculum_or_training_edit,
    require_own_employee_or_curriculum_read,
    require_own_employee_or_employees_or_training_read,
    require_own_employee_or_employees_read,
    require_own_employee_or_employees_update,
    require_own_employee_or_training_create,
    require_own_employee_or_training_read,
    require_own_employee_or_training_update,
    require_own_handson_or_training_delete,
    require_own_handson_or_training_edit,
    require_own_session_or_training_delete,
    require_own_session_or_training_edit,
    require_time_off_create,
    require_time_off_read,
    require_time_off_update,
    require_training_approve_perform,
    require_training_approve_session,
    require_training_approve_train,
    require_training_config_create,
    require_training_config_delete,
    require_training_config_read,
    require_training_config_update,
    require_training_read,
    require_training_report_print,
    require_training_update,
)
from .filters import EmployeeFilter
from .models import DocumentType, LeaveStatus
from .schemas import (
    JOB_DESCRIPTION_SECTIONS,
    ActivityTypeCreate,
    ActivityTypeResponse,
    ActivityTypeUpdate,
    ApproverSignRequest,
    BulkDeleteResult,
    CompetencySearchResult,
    CurriculumCreate,
    CurriculumResponse,
    CurriculumSessionCreate,
    CurriculumSessionUpdate,
    CurriculumSkillCreate,
    CurriculumSkillResponse,
    CurriculumSkillUpdate,
    CurriculumUpdate,
    CvDocument,
    DepartmentCreate,
    DepartmentDetail,
    DepartmentListItem,
    DepartmentSummary,
    DepartmentUpdate,
    DocumentHistoryItem,
    EmployeeBulkDeleteRequest,
    EmployeeCreate,
    EmployeeDetail,
    EmployeeLeaveCreate,
    EmployeeLeaveResponse,
    EmployeeLeaveStatusUpdate,
    EmployeeListItem,
    EmployeeListSummary,
    EmployeePublicResponse,
    EmployeeReportAccess,
    EmployeeResponse,
    EmployeeSignRequest,
    EmployeeSummary,
    EmployeeUpdate,
    HandsOnCreate,
    HandsOnPracticeCreate,
    HandsOnPracticeUpdate,
    HandsOnResponse,
    HandsOnUpdate,
    HrSettingsResponse,
    HrSettingsUpdate,
    JobDescriptionResponse,
    JobDescriptionUpdate,
    JobPositionCreate,
    JobPositionResponse,
    JobPositionSummary,
    JobPositionUpdate,
    JobTitleCreate,
    JobTitleDescription,
    JobTitleResponse,
    JobTitleUpdate,
    LinkableUser,
    LinkedUserSummary,
    LinkPartnerRequest,
    LinkUserRequest,
    ManagerInfo,
    ManagerSummary,
    NotifyApproverRequest,
    OnboardingChecklistResponse,
    OnboardingChecklistTaskResponse,
    OnboardingDashboardItem,
    OnboardingTemplateCreate,
    OnboardingTemplateResponse,
    OnboardingTemplateSummary,
    OnboardingTemplateTaskCreate,
    OnboardingTemplateTaskResponse,
    OnboardingTemplateTaskUpdate,
    OnboardingTemplateUpdate,
    OrgChartDataResponse,
    OrgChartEmployee,
    OrgChartSaveRequest,
    OrgChartSignatureResponse,
    OrgChartSignRequest,
    OrgChartVariant,
    OrgTreeDirectReport,
    OrgTreeNode,
    OrgTreeResponse,
    SessionCreate,
    SessionResponse,
    SessionUpdate,
    SignableDocumentResponse,
    SopReadingResponse,
    SpeciesCreate,
    SpeciesResponse,
    SpeciesUpdate,
    StartOnboardingRequest,
    ToggleTaskRequest,
    TrainerOption,
    TrainingCatalogRef,
    TrainingCreate,
    TrainingResponse,
    TrainingSkillCreate,
    TrainingSkillResponse,
    TrainingSkillUpdate,
    TrainingUpdate,
    WorkLocationCreate,
    WorkLocationResponse,
    WorkLocationUpdate,
)
from .services import (
    _build_checklist_response,
    activate_employee,
    add_curriculum_session,
    add_practice,
    add_template_task,
    apply_curriculum_approval,
    apply_handson_approval,
    approver_sign,
    asks_for_inactive,
    bulk_deactivate_employees,
    cancel_onboarding,
    complete_onboarding,
    create_activity_type,
    create_curriculum,
    create_curriculum_skill,
    create_department,
    create_employee,
    create_handson,
    create_job_position,
    create_job_title,
    create_leave,
    create_onboarding_template,
    create_session,
    create_species,
    create_training,
    create_training_skill,
    create_work_location,
    deactivate_employee,
    delete_activity_type,
    delete_curriculum,
    delete_curriculum_session,
    delete_curriculum_skill,
    delete_department,
    delete_handson,
    delete_job_position,
    delete_job_title,
    delete_onboarding_template,
    delete_practice,
    delete_session,
    delete_species,
    delete_template_task,
    delete_training,
    delete_training_skill,
    delete_work_location,
    employee_sign,
    employee_summary,
    employees_select,
    equal_opportunity_statement_for,
    filters_on_status,
    get_activity_type,
    get_curriculum,
    get_curriculum_skill,
    get_cv,
    get_department,
    get_document_history_item,
    get_employee,
    get_employee_by_user_id,
    get_employee_checklist,
    get_handson,
    get_hr_org_chart_signature,
    get_hr_settings,
    get_job_description,
    get_job_position,
    get_job_title,
    get_leave,
    get_linkable_users,
    get_onboarding_template,
    get_org_chart_data,
    get_org_chart_employees,
    get_org_chart_settings,
    get_org_tree,
    get_session,
    get_signable_document,
    get_species,
    get_training,
    get_training_skill,
    get_work_location,
    job_title_for_employee,
    link_partner,
    link_user,
    list_activity_types,
    list_curriculum,
    list_curriculum_skills,
    list_departments,
    list_directory,
    list_document_history,
    list_handson,
    list_job_positions,
    list_job_titles,
    list_leaves,
    list_onboarding_dashboard,
    list_onboarding_templates,
    list_session,
    list_sop_reading,
    list_species,
    list_trainer_options,
    list_training_skills,
    list_trainings,
    list_work_locations,
    notify_approver,
    notify_curriculum_trainer,
    notify_trainer,
    render_curriculum_preview,
    render_cv_preview,
    render_handson_preview,
    render_job_description_preview,
    render_session_preview,
    render_sop_preview,
    replace_cv,
    review_session,
    save_org_chart_data,
    save_org_chart_settings,
    search_competency,
    sign_hr_org_chart,
    signable_document_response,
    start_onboarding,
    toggle_checklist_task,
    unlink_partner,
    unlink_user,
    update_activity_type,
    update_curriculum,
    update_curriculum_session,
    update_curriculum_skill,
    update_department,
    update_employee,
    update_handson,
    update_hr_settings,
    update_job_description,
    update_job_position,
    update_job_title,
    update_leave_status,
    update_onboarding_template,
    update_practice,
    update_session,
    update_species,
    update_template_task,
    update_training,
    update_training_skill,
    update_work_location,
)

router = APIRouter()


def _to_list_item(dept, headcount: int) -> DepartmentListItem:
    return DepartmentListItem(
        id=dept.id,
        name=dept.name,
        description=dept.description,
        parent_id=dept.parent_id,
        manager_id=dept.manager_id,
        headcount=headcount,
        created_at=dept.created_at,
        updated_at=dept.updated_at,
    )


def _to_detail(dept, headcount: int) -> DepartmentDetail:
    manager_info = None
    if dept.manager:
        m = dept.manager
        job_title = m.job_position.name if m.job_position else None
        manager_info = ManagerInfo(
            id=m.id,
            name=f"{m.first_name} {m.last_name}",
            job_title=job_title,
        )

    employee_summaries = [
        EmployeeSummary(
            id=e.id,
            name=f"{e.first_name} {e.last_name}",
            status=e.status,
        )
        for e in dept.employees
    ]

    parent_summary = None
    if dept.parent:
        parent_summary = DepartmentSummary(id=dept.parent.id, name=dept.parent.name)

    return DepartmentDetail(
        id=dept.id,
        name=dept.name,
        description=dept.description,
        parent_id=dept.parent_id,
        manager_id=dept.manager_id,
        manager=manager_info,
        parent=parent_summary,
        employees=employee_summaries,
        headcount=headcount,
        created_at=dept.created_at,
        updated_at=dept.updated_at,
    )


@router.get("/departments", response_model=Page[DepartmentListItem])
def list_departments_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    sort: str | None = Query(default=None, max_length=64),
    _=Depends(require_departments_read),
):
    rows = list_departments(db, company_id=company_id, search=q, sort=sort)
    return paginate([_to_list_item(dept, headcount) for dept, headcount in rows])


@router.get("/departments/{department_id}", response_model=DepartmentDetail)
def get_department_endpoint(
    department_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_departments_read),
):
    dept, headcount = get_department(db, department_id, company_id=company_id)
    return _to_detail(dept, headcount)


@router.post(
    "/departments",
    response_model=DepartmentDetail,
    status_code=status.HTTP_201_CREATED,
)
def create_department_endpoint(
    data: DepartmentCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_departments_create),
):
    dept, headcount = create_department(db, data, company_id=company_id)
    return _to_detail(dept, headcount)


@router.put("/departments/{department_id}", response_model=DepartmentDetail)
def update_department_endpoint(
    department_id: UUID,
    data: DepartmentUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_departments_update),
):
    dept, headcount = update_department(db, department_id, data, company_id=company_id)
    return _to_detail(dept, headcount)


@router.delete(
    "/departments/{department_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_department_endpoint(
    department_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_departments_delete),
):
    delete_department(db, department_id, company_id=company_id)


def _build_manager_summary(emp) -> ManagerSummary | None:
    return _summary_of(emp.manager)


def _summary_of(m) -> ManagerSummary | None:
    if not m:
        return None
    return ManagerSummary(
        id=m.id,
        first_name=m.first_name,
        last_name=m.last_name,
        job_title=m.job_title,
        avatar=m.avatar,
    )


def _build_linked_user_summary(emp) -> LinkedUserSummary | None:
    if not emp.user:
        return None
    u = emp.user
    return LinkedUserSummary(
        id=u.id,
        email=u.email,
        full_name=u.profile.full_name if u.profile else None,
        picture=u.profile.picture if u.profile else None,
    )


def _to_employee_list_item(emp) -> EmployeeListItem:
    return EmployeeListItem(
        id=emp.id,
        first_name=emp.first_name,
        last_name=emp.last_name,
        employee_number=emp.employee_number,
        employment_type=emp.employment_type,
        status=emp.status,
        job_title=emp.job_title,
        avatar=emp.avatar,
        work_email=emp.work_email,
        work_phone=emp.work_phone,
        department=DepartmentSummary(id=emp.department.id, name=emp.department.name)
        if emp.department
        else None,
        user_id=emp.user_id,
        user_picture=emp.user.profile.picture
        if emp.user and emp.user.profile
        else None,
        created_at=emp.created_at,
        updated_at=emp.updated_at,
    )


def _to_employee_detail(emp) -> EmployeeDetail:
    return EmployeeDetail(
        id=emp.id,
        first_name=emp.first_name,
        last_name=emp.last_name,
        employee_number=emp.employee_number,
        employment_type=emp.employment_type,
        status=emp.status,
        job_title=emp.job_title,
        job_function=emp.job_function,
        work_email=emp.work_email,
        work_phone=emp.work_phone,
        avatar=emp.avatar,
        end_date=emp.end_date,
        department_id=emp.department_id,
        job_position_id=emp.job_position_id,
        manager_id=emp.manager_id,
        job_function_manager_id=emp.job_function_manager_id,
        user_id=emp.user_id,
        partner_id=emp.partner_id,
        department=DepartmentSummary(id=emp.department.id, name=emp.department.name)
        if emp.department
        else None,
        job_position=JobPositionSummary(
            id=emp.job_position.id, name=emp.job_position.name
        )
        if emp.job_position
        else None,
        manager=_build_manager_summary(emp),
        job_function_manager=_summary_of(emp.job_function_manager),
        linked_user=_build_linked_user_summary(emp),
        direct_reports_count=len(emp.direct_reports),
        max_daily_hours=emp.max_daily_hours,
        max_weekly_hours=emp.max_weekly_hours,
        created_at=emp.created_at,
        updated_at=emp.updated_at,
    )


def _to_employee_response(emp, include_personal: bool) -> EmployeeResponse:
    return EmployeeResponse(
        id=emp.id,
        first_name=emp.first_name,
        last_name=emp.last_name,
        employee_number=emp.employee_number,
        employment_type=emp.employment_type,
        status=emp.status,
        job_title=emp.job_title,
        job_function=emp.job_function,
        work_email=emp.work_email,
        work_phone=emp.work_phone,
        avatar=emp.avatar,
        end_date=emp.end_date,
        department_id=emp.department_id,
        job_position_id=emp.job_position_id,
        manager_id=emp.manager_id,
        job_function_manager_id=emp.job_function_manager_id,
        user_id=emp.user_id,
        partner_id=emp.partner_id,
        department=DepartmentSummary(id=emp.department.id, name=emp.department.name)
        if emp.department
        else None,
        job_position=JobPositionSummary(
            id=emp.job_position.id, name=emp.job_position.name
        )
        if emp.job_position
        else None,
        manager=_build_manager_summary(emp),
        job_function_manager=_summary_of(emp.job_function_manager),
        linked_user=_build_linked_user_summary(emp),
        direct_reports_count=len(emp.direct_reports),
        max_daily_hours=emp.max_daily_hours,
        max_weekly_hours=emp.max_weekly_hours,
        created_at=emp.created_at,
        updated_at=emp.updated_at,
        date_of_birth=emp.date_of_birth if include_personal else None,
        personal_email=emp.personal_email if include_personal else None,
        personal_phone=emp.personal_phone if include_personal else None,
        gender=emp.gender if include_personal else None,
        nationality=emp.nationality if include_personal else None,
        notes=emp.notes if include_personal else None,
    )


def _hide_inactive(filters: EmployeeFilter, can_view_inactive: bool) -> bool:
    """Filtering for inactive employees is the Employee Inactive Viewer
    group's alone: anyone else asking for them is refused, and anyone else
    filtering on status gets only active and on-leave people back."""
    if can_view_inactive:
        return False
    if asks_for_inactive(filters.status, filters.filter):
        raise HTTPException(status.HTTP_403_FORBIDDEN, INACTIVE_FILTER_REFUSED)
    return filters_on_status(filters.status, filters.filter)


@router.get("/employees", response_model=Page[EmployeeListItem])
def list_employees_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    filters: EmployeeFilter = Depends(),
    _=Depends(require_employees_read),
    can_view_inactive: bool = Depends(can_view_inactive_employees),
):
    # Paged in SQL — the register grows with the company, so a page request
    # must not load the whole roster.
    stmt = employees_select(
        company_id=company_id,
        status=filters.status,
        department_id=filters.department_id,
        employment_type=filters.employment_type,
        manager_id=filters.manager_id,
        search=filters.q,
        sort=filters.sort,
        include_inactive=filters.include_inactive,
        custom_filter=filters.filter,
        group_by=filters.group_by,
        hide_inactive=_hide_inactive(filters, can_view_inactive),
    )
    return paginate_query(
        db,
        stmt,
        transformer=lambda rows: [_to_employee_list_item(emp) for emp in rows],
    )


@router.get("/employees/summary", response_model=EmployeeListSummary)
def employee_summary_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    filters: EmployeeFilter = Depends(),
    _=Depends(require_employees_read),
    can_view_inactive: bool = Depends(can_view_inactive_employees),
):
    """Totals for the register header over every matching row, plus
    per-department counts for the department tabs."""
    return employee_summary(
        db,
        company_id=company_id,
        status=filters.status,
        department_id=filters.department_id,
        employment_type=filters.employment_type,
        manager_id=filters.manager_id,
        search=filters.q,
        include_inactive=filters.include_inactive,
        custom_filter=filters.filter,
        hide_inactive=_hide_inactive(filters, can_view_inactive),
    )


@router.post("/employees/bulk-delete", response_model=BulkDeleteResult)
def bulk_delete_employees_endpoint(
    data: EmployeeBulkDeleteRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_delete),
):
    return bulk_deactivate_employees(db, data.employee_ids, company_id=company_id)


@router.get("/employees/me", response_model=EmployeeResponse)
def get_my_employee_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    emp = get_employee_by_user_id(db, current_user.user_id, company_id=company_id)
    # Always the caller's own record — they may see their own personal data.
    return _to_employee_response(emp, include_personal=True)


@router.get("/employees/report-access", response_model=EmployeeReportAccess)
def get_employee_report_access_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Whether the caller may print any employee's kanban-card reports — the
    same rule those report endpoints enforce, so the card shows the links
    exactly when they will work."""
    user = db.query(User).filter(User.id == current_user.user_id).first()
    return EmployeeReportAccess(
        can_print=bool(user) and can_print_employee_reports(db, user, company_id)
    )


@router.get("/employees/linkable-users", response_model=list[LinkableUser])
def list_linkable_users_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_update),
):
    users = get_linkable_users(db, company_id=company_id)
    return [
        LinkableUser(
            id=u.id,
            email=u.email,
            full_name=u.profile.full_name if u.profile else None,
        )
        for u in users
    ]


@router.get("/employees/trainers", response_model=list[TrainerOption])
def list_trainer_options_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
):
    # Every employee can now log their own training records and needs to
    # pick a trainer from this list, so it is not gated behind hr_training
    # read — any authenticated company member can fetch it.
    employees = list_trainer_options(db, company_id=company_id)
    return [
        TrainerOption(
            user_id=emp.user_id,
            first_name=emp.first_name,
            last_name=emp.last_name,
            preferred_name=emp.preferred_name,
        )
        for emp in employees
    ]


@router.get("/employees/{employee_id}", response_model=EmployeeResponse)
def get_employee_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_own_employee_or_employees_or_training_read),
    can_see_personal: bool = Depends(can_see_hr_personal_data),
):
    emp = get_employee(db, employee_id, company_id=company_id)
    # Personal fields are shown to callers with `seepersonaldata`, or to a user
    # viewing their own employee record.
    is_own = emp.user_id is not None and str(emp.user_id) == str(current_user.user_id)
    return _to_employee_response(emp, include_personal=can_see_personal or is_own)


def _to_org_tree_node(emp) -> OrgTreeNode:
    return OrgTreeNode(
        id=emp.id,
        name=f"{emp.first_name} {emp.last_name}",
        job_title=emp.job_title,
        department=DepartmentSummary(id=emp.department.id, name=emp.department.name)
        if emp.department
        else None,
        avatar=emp.avatar,
    )


def _to_org_tree_direct_report(emp, count: int) -> OrgTreeDirectReport:
    return OrgTreeDirectReport(
        id=emp.id,
        name=f"{emp.first_name} {emp.last_name}",
        job_title=emp.job_title,
        department=DepartmentSummary(id=emp.department.id, name=emp.department.name)
        if emp.department
        else None,
        avatar=emp.avatar,
        direct_reports_count=count,
    )


@router.get("/employees/{employee_id}/org-tree", response_model=OrgTreeResponse)
def get_org_tree_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_read),
):
    employee, manager_chain, direct_reports, report_counts = get_org_tree(
        db, employee_id, company_id=company_id
    )
    return OrgTreeResponse(
        employee=_to_org_tree_node(employee),
        manager_chain=[_to_org_tree_node(m) for m in manager_chain],
        direct_reports=[
            _to_org_tree_direct_report(r, report_counts[r.id]) for r in direct_reports
        ],
    )


@router.post(
    "/employees",
    response_model=EmployeeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_employee_endpoint(
    data: EmployeeCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_create),
    can_see_personal: bool = Depends(can_see_hr_personal_data),
):
    emp = create_employee(db, data, company_id=company_id)
    return _to_employee_response(emp, include_personal=can_see_personal)


@router.put("/employees/{employee_id}", response_model=EmployeeResponse)
def update_employee_endpoint(
    employee_id: UUID,
    data: EmployeeUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_own_employee_or_employees_update),
    can_see_personal: bool = Depends(can_see_hr_personal_data),
    has_update: bool = Depends(has_employees_update_permission),
):
    # Callers without hr_employees:update reach here only by owning the record;
    # restrict them to personal fields so they can't change privileged HR data.
    emp = update_employee(
        db,
        employee_id,
        data,
        company_id=company_id,
        restrict_to_personal=not has_update,
        actor_user_id=current_user.user_id,
    )
    # Mirror the GET endpoint: a user may see their own personal data back.
    is_own = emp.user_id is not None and str(emp.user_id) == str(current_user.user_id)
    return _to_employee_response(emp, include_personal=can_see_personal or is_own)


@router.delete("/employees/{employee_id}", response_model=EmployeeResponse)
def deactivate_employee_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_delete),
    can_see_personal: bool = Depends(can_see_hr_personal_data),
):
    emp = deactivate_employee(db, employee_id, company_id=company_id)
    return _to_employee_response(emp, include_personal=can_see_personal)


@router.post("/employees/{employee_id}/activate", response_model=EmployeeResponse)
def activate_employee_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_update),
    can_see_personal: bool = Depends(can_see_hr_personal_data),
):
    emp = activate_employee(db, employee_id, company_id=company_id)
    return _to_employee_response(emp, include_personal=can_see_personal)


@router.post("/employees/{employee_id}/link-user", response_model=EmployeeResponse)
def link_user_endpoint(
    employee_id: UUID,
    data: LinkUserRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_delete),
    can_see_personal: bool = Depends(can_see_hr_personal_data),
):
    emp = link_user(db, employee_id, data.user_id, company_id=company_id)
    return _to_employee_response(emp, include_personal=can_see_personal)


@router.delete("/employees/{employee_id}/link-user", response_model=EmployeeResponse)
def unlink_user_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_delete),
    can_see_personal: bool = Depends(can_see_hr_personal_data),
):
    emp = unlink_user(db, employee_id, company_id=company_id)
    return _to_employee_response(emp, include_personal=can_see_personal)


@router.post("/employees/{employee_id}/link-partner", response_model=EmployeeResponse)
def link_partner_endpoint(
    employee_id: UUID,
    data: LinkPartnerRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_delete),
    can_see_personal: bool = Depends(can_see_hr_personal_data),
):
    emp = link_partner(db, employee_id, data.partner_id, company_id=company_id)
    return _to_employee_response(emp, include_personal=can_see_personal)


@router.delete("/employees/{employee_id}/link-partner", response_model=EmployeeResponse)
def unlink_partner_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_delete),
    can_see_personal: bool = Depends(can_see_hr_personal_data),
):
    emp = unlink_partner(db, employee_id, company_id=company_id)
    return _to_employee_response(emp, include_personal=can_see_personal)


def _to_employee_public_response(emp) -> EmployeePublicResponse:
    return EmployeePublicResponse(
        id=emp.id,
        employee_number=emp.employee_number,
        first_name=emp.first_name,
        last_name=emp.last_name,
        preferred_name=emp.preferred_name,
        job_title=emp.job_title,
        department=DepartmentSummary(id=emp.department.id, name=emp.department.name)
        if emp.department
        else None,
        work_email=emp.work_email,
        work_phone=emp.work_phone,
        avatar=emp.avatar,
    )


@router.get("/directory", response_model=Page[EmployeePublicResponse])
def list_directory_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    department_id: UUID | None = None,
    sort: str | None = Query(default=None, max_length=64),
):
    employees = list_directory(
        db, company_id=company_id, q=q, department_id=department_id, sort=sort
    )
    return paginate([_to_employee_public_response(emp) for emp in employees])


def _to_job_position_response(jp, employee_count: int) -> JobPositionResponse:
    return JobPositionResponse(
        id=jp.id,
        name=jp.name,
        description=jp.description,
        department_id=jp.department_id,
        department=DepartmentSummary(id=jp.department.id, name=jp.department.name)
        if jp.department
        else None,
        employee_count=employee_count,
        created_at=jp.created_at,
        updated_at=jp.updated_at,
    )


@router.get("/job-positions", response_model=Page[JobPositionResponse])
def list_job_positions_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    department_id: UUID | None = None,
    sort: str | None = Query(default=None, max_length=64),
    _=Depends(require_configuration_read),
):
    rows = list_job_positions(
        db, company_id=company_id, department_id=department_id, search=q, sort=sort
    )
    return paginate([_to_job_position_response(jp, cnt) for jp, cnt in rows])


@router.get("/job-positions/{job_position_id}", response_model=JobPositionResponse)
def get_job_position_endpoint(
    job_position_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_read),
):
    jp, cnt = get_job_position(db, job_position_id, company_id=company_id)
    return _to_job_position_response(jp, cnt)


@router.post(
    "/job-positions",
    response_model=JobPositionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_job_position_endpoint(
    data: JobPositionCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_create),
):
    jp, cnt = create_job_position(db, data, company_id=company_id)
    return _to_job_position_response(jp, cnt)


@router.put("/job-positions/{job_position_id}", response_model=JobPositionResponse)
def update_job_position_endpoint(
    job_position_id: UUID,
    data: JobPositionUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_update),
):
    jp, cnt = update_job_position(db, job_position_id, data, company_id=company_id)
    return _to_job_position_response(jp, cnt)


@router.delete(
    "/job-positions/{job_position_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_job_position_endpoint(
    job_position_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_delete),
):
    delete_job_position(db, job_position_id, company_id=company_id)


# ── Job Titles ────────────────────────────────────────────────────────────────


@router.get("/job-titles", response_model=Page[JobTitleResponse])
def list_job_titles_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    sort: str | None = Query(default=None, max_length=64),
    _=Depends(require_configuration_read),
):
    return paginate(list_job_titles(db, company_id=company_id, search=q, sort=sort))


@router.get("/job-titles/{job_title_id}", response_model=JobTitleResponse)
def get_job_title_endpoint(
    job_title_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_read),
):
    return get_job_title(db, job_title_id, company_id=company_id)


@router.post(
    "/job-titles", response_model=JobTitleResponse, status_code=status.HTTP_201_CREATED
)
def create_job_title_endpoint(
    data: JobTitleCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_create),
):
    return create_job_title(db, data, company_id=company_id)


@router.put("/job-titles/{job_title_id}", response_model=JobTitleResponse)
def update_job_title_endpoint(
    job_title_id: UUID,
    data: JobTitleUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_update),
):
    return update_job_title(db, job_title_id, data, company_id=company_id)


@router.get("/settings", response_model=HrSettingsResponse)
def get_hr_settings_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_read),
):
    return get_hr_settings(db, company_id=company_id)


@router.put("/settings", response_model=HrSettingsResponse)
def update_hr_settings_endpoint(
    data: HrSettingsUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_update),
):
    return update_hr_settings(db, data, company_id=company_id)


@router.delete("/job-titles/{job_title_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job_title_endpoint(
    job_title_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_delete),
):
    delete_job_title(db, job_title_id, company_id=company_id)


# ── Training catalogs: Skills ───────────────────────────────────────────────────


@router.get("/training-skills", response_model=Page[TrainingSkillResponse])
def list_training_skills_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    sort: str | None = Query(default=None, max_length=64),
    _=Depends(require_training_config_read),
):
    return paginate(
        list_training_skills(db, company_id=company_id, search=q, sort=sort)
    )


@router.get("/training-skills/{skill_id}", response_model=TrainingSkillResponse)
def get_training_skill_endpoint(
    skill_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_read),
):
    return get_training_skill(db, skill_id, company_id=company_id)


@router.post(
    "/training-skills",
    response_model=TrainingSkillResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_training_skill_endpoint(
    data: TrainingSkillCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_create),
):
    return create_training_skill(db, data, company_id=company_id)


@router.put("/training-skills/{skill_id}", response_model=TrainingSkillResponse)
def update_training_skill_endpoint(
    skill_id: UUID,
    data: TrainingSkillUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_update),
):
    return update_training_skill(db, skill_id, data, company_id=company_id)


@router.delete("/training-skills/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_training_skill_endpoint(
    skill_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_delete),
):
    delete_training_skill(db, skill_id, company_id=company_id)


# ── Curriculum skills ────────────────────────────────────────────────────────────
# A catalog separate from training-skills (above) — curriculum records certify a
# different set of competencies than hands-on training does.


@router.get("/curriculum-skills", response_model=Page[CurriculumSkillResponse])
def list_curriculum_skills_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    sort: str | None = Query(default=None, max_length=64),
    _=Depends(require_training_config_read),
):
    return paginate(
        list_curriculum_skills(db, company_id=company_id, search=q, sort=sort)
    )


@router.get("/curriculum-skills/{skill_id}", response_model=CurriculumSkillResponse)
def get_curriculum_skill_endpoint(
    skill_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_read),
):
    return get_curriculum_skill(db, skill_id, company_id=company_id)


@router.post(
    "/curriculum-skills",
    response_model=CurriculumSkillResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_curriculum_skill_endpoint(
    data: CurriculumSkillCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_create),
):
    return create_curriculum_skill(db, data, company_id=company_id)


@router.put("/curriculum-skills/{skill_id}", response_model=CurriculumSkillResponse)
def update_curriculum_skill_endpoint(
    skill_id: UUID,
    data: CurriculumSkillUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_update),
):
    return update_curriculum_skill(db, skill_id, data, company_id=company_id)


@router.delete("/curriculum-skills/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_curriculum_skill_endpoint(
    skill_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_delete),
):
    delete_curriculum_skill(db, skill_id, company_id=company_id)


# ── Training catalogs: Species ──────────────────────────────────────────────────


@router.get("/species", response_model=Page[SpeciesResponse])
def list_species_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    sort: str | None = Query(default=None, max_length=64),
    _=Depends(require_training_config_read),
):
    return paginate(list_species(db, company_id=company_id, search=q, sort=sort))


@router.get("/species/{species_id}", response_model=SpeciesResponse)
def get_species_endpoint(
    species_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_read),
):
    return get_species(db, species_id, company_id=company_id)


@router.post(
    "/species", response_model=SpeciesResponse, status_code=status.HTTP_201_CREATED
)
def create_species_endpoint(
    data: SpeciesCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_create),
):
    return create_species(db, data, company_id=company_id)


@router.put("/species/{species_id}", response_model=SpeciesResponse)
def update_species_endpoint(
    species_id: UUID,
    data: SpeciesUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_update),
):
    return update_species(db, species_id, data, company_id=company_id)


@router.delete("/species/{species_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_species_endpoint(
    species_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_delete),
):
    delete_species(db, species_id, company_id=company_id)


# ── Training catalogs: Trainings ────────────────────────────────────────────────


@router.get("/trainings", response_model=Page[TrainingResponse])
def list_trainings_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    sort: str | None = Query(default=None, max_length=64),
    _=Depends(require_training_config_read),
):
    return paginate(list_trainings(db, company_id=company_id, search=q, sort=sort))


@router.get("/trainings/{training_id}", response_model=TrainingResponse)
def get_training_endpoint(
    training_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_read),
):
    return get_training(db, training_id, company_id=company_id)


@router.post(
    "/trainings", response_model=TrainingResponse, status_code=status.HTTP_201_CREATED
)
def create_training_endpoint(
    data: TrainingCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_create),
):
    return create_training(db, data, company_id=company_id)


@router.put("/trainings/{training_id}", response_model=TrainingResponse)
def update_training_endpoint(
    training_id: UUID,
    data: TrainingUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_update),
):
    return update_training(db, training_id, data, company_id=company_id)


@router.delete("/trainings/{training_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_training_endpoint(
    training_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_config_delete),
):
    delete_training(db, training_id, company_id=company_id)


# ── Competency search ───────────────────────────────────────────────────────────


# The search's own skill/species pickers. The catalog endpoints above sit behind
# hr_training_config, which an Employee User doesn't hold; these hand out just
# {id, name} under the search's own guard instead of widening that one.
@router.get("/competency-search/skills", response_model=Page[TrainingCatalogRef])
def competency_search_skills_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    _=Depends(require_competency_search_read),
):
    return paginate(list_training_skills(db, company_id=company_id, search=q))


@router.get("/competency-search/species", response_model=Page[TrainingCatalogRef])
def competency_search_species_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    _=Depends(require_competency_search_read),
):
    return paginate(list_species(db, company_id=company_id, search=q))


@router.get("/competency-search", response_model=list[CompetencySearchResult])
def competency_search_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    skill_id: UUID,
    species_id: UUID | None = None,
    track: str = "perform",
    _=Depends(require_competency_search_read),
):
    """Employees with an APPROVED hands-on competency for a skill (× species).

    Open to every Employee User (hr_employees `read`) as well as hr_training
    readers — see COMPETENCY_SEARCH_GRANTS. A Trainee-only user (no read on
    either app) is still refused.
    """
    return search_competency(
        db,
        company_id=company_id,
        skill_id=skill_id,
        species_id=species_id,
        track=track,
    )


# ── Hands-On Training records ───────────────────────────────────────────────────


@router.get("/employees/{employee_id}/handson", response_model=Page[HandsOnResponse])
def list_handson_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    _=Depends(require_own_employee_or_training_read),
):
    return paginate(list_handson(db, employee_id, company_id=company_id, search=q))


@router.post(
    "/employees/{employee_id}/handson",
    response_model=HandsOnResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_handson_endpoint(
    employee_id: UUID,
    data: HandsOnCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_employee_or_training_create),
):
    return create_handson(db, employee_id, data, company_id=company_id)


@router.get("/handson/{record_id}", response_model=HandsOnResponse)
def get_handson_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_read),
):
    return get_handson(db, record_id, company_id=company_id)


@router.put("/handson/{record_id}", response_model=HandsOnResponse)
def update_handson_endpoint(
    record_id: UUID,
    data: HandsOnUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_handson_or_training_edit),
):
    return update_handson(db, record_id, data, company_id=company_id)


@router.delete("/handson/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_handson_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    may_delete_approved: bool = Depends(require_own_handson_or_training_delete),
):
    delete_handson(
        db,
        record_id,
        company_id=company_id,
        approved_too=may_delete_approved,
    )


# Practice sessions (nested under a record)


@router.post(
    "/handson/{record_id}/practices",
    response_model=HandsOnResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_practice_endpoint(
    record_id: UUID,
    data: HandsOnPracticeCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_handson_or_training_edit),
):
    return add_practice(db, record_id, data, company_id=company_id)


@router.put(
    "/handson/{record_id}/practices/{practice_id}", response_model=HandsOnResponse
)
def update_practice_endpoint(
    record_id: UUID,
    practice_id: UUID,
    data: HandsOnPracticeUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_handson_or_training_edit),
):
    return update_practice(db, record_id, practice_id, data, company_id=company_id)


@router.delete(
    "/handson/{record_id}/practices/{practice_id}",
    response_model=HandsOnResponse,
)
def delete_practice_endpoint(
    record_id: UUID,
    practice_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_handson_or_training_edit),
):
    return delete_practice(db, record_id, practice_id, company_id=company_id)


# Approval tracks (perform / train)


@router.post("/handson/{record_id}/perform/approve", response_model=HandsOnResponse)
def approve_perform_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_approve_perform),
):
    return apply_handson_approval(
        db,
        record_id,
        company_id=company_id,
        track="perform",
        action="approve",
        current_user_id=current_user.user_id,
    )


@router.post("/handson/{record_id}/perform/reject", response_model=HandsOnResponse)
def reject_perform_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_approve_perform),
):
    return apply_handson_approval(
        db,
        record_id,
        company_id=company_id,
        track="perform",
        action="reject",
        current_user_id=current_user.user_id,
    )


@router.post("/handson/{record_id}/perform/cancel", response_model=HandsOnResponse)
def cancel_perform_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_approve_perform),
):
    return apply_handson_approval(
        db,
        record_id,
        company_id=company_id,
        track="perform",
        action="cancel",
        current_user_id=current_user.user_id,
    )


@router.post("/handson/{record_id}/train/approve", response_model=HandsOnResponse)
def approve_train_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_approve_train),
):
    return apply_handson_approval(
        db,
        record_id,
        company_id=company_id,
        track="train",
        action="approve",
        current_user_id=current_user.user_id,
    )


@router.post("/handson/{record_id}/train/reject", response_model=HandsOnResponse)
def reject_train_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_approve_train),
):
    return apply_handson_approval(
        db,
        record_id,
        company_id=company_id,
        track="train",
        action="reject",
        current_user_id=current_user.user_id,
    )


@router.post("/handson/{record_id}/train/cancel", response_model=HandsOnResponse)
def cancel_train_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_approve_train),
):
    return apply_handson_approval(
        db,
        record_id,
        company_id=company_id,
        track="train",
        action="cancel",
        current_user_id=current_user.user_id,
    )


@router.post("/handson/{record_id}/notify-trainer", response_model=HandsOnResponse)
def notify_trainer_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_read),
):
    return notify_trainer(
        db, record_id, company_id=company_id, current_user_id=current_user.user_id
    )


@router.get("/employees/{employee_id}/handson/report")
def handson_report_preview_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_report_print),
):
    """On-demand preview of the hands-on training report from CURRENT data
    (served inline so the browser previews it). Not a signed/stored version."""
    pdf = render_handson_preview(db, employee_id, company_id=company_id)
    return Response(
        content=pdf,
        media_type="application/pdf",
    )


# ── Training Sessions Attended ───────────────────────────────────────────────────


@router.get("/employees/{employee_id}/sessions", response_model=Page[SessionResponse])
def list_sessions_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    _=Depends(require_own_employee_or_training_read),
):
    return paginate(list_session(db, employee_id, company_id=company_id, search=q))


@router.post(
    "/employees/{employee_id}/sessions",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_session_endpoint(
    employee_id: UUID,
    data: SessionCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_employee_or_training_create),
):
    return create_session(db, employee_id, data, company_id=company_id)


@router.get("/sessions/{record_id}", response_model=SessionResponse)
def get_session_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_read),
):
    return get_session(db, record_id, company_id=company_id)


@router.put("/sessions/{record_id}", response_model=SessionResponse)
def update_session_endpoint(
    record_id: UUID,
    data: SessionUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_session_or_training_edit),
):
    return update_session(db, record_id, data, company_id=company_id)


@router.delete("/sessions/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    may_delete_approved: bool = Depends(require_own_session_or_training_delete),
):
    delete_session(
        db,
        record_id,
        company_id=company_id,
        approved_too=may_delete_approved,
    )


# Proctor review (reviewed / rejected / cancel)


@router.post("/sessions/{record_id}/reviewed", response_model=SessionResponse)
def review_session_reviewed_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_approve_session),
):
    return review_session(
        db,
        record_id,
        company_id=company_id,
        action="reviewed",
        current_user_id=current_user.user_id,
    )


@router.post("/sessions/{record_id}/rejected", response_model=SessionResponse)
def review_session_rejected_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_approve_session),
):
    return review_session(
        db,
        record_id,
        company_id=company_id,
        action="rejected",
        current_user_id=current_user.user_id,
    )


@router.post("/sessions/{record_id}/cancel", response_model=SessionResponse)
def review_session_cancel_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_approve_session),
):
    return review_session(
        db,
        record_id,
        company_id=company_id,
        action="cancel",
        current_user_id=current_user.user_id,
    )


@router.get("/employees/{employee_id}/sessions/report")
def session_report_preview_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_report_print),
):
    """On-demand preview of the training-sessions report from CURRENT data
    (served inline so the browser previews it). Not a signed/stored version."""
    pdf = render_session_preview(db, employee_id, company_id=company_id)
    return Response(
        content=pdf,
        media_type="application/pdf",
    )


# ── Curriculum Vitae ─────────────────────────────────────────────────────────────


@router.get("/employees/{employee_id}/cv", response_model=CvDocument)
def get_cv_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_employee_or_training_read),
):
    return get_cv(db, employee_id, company_id=company_id)


@router.put("/employees/{employee_id}/cv", response_model=CvDocument)
def replace_cv_endpoint(
    employee_id: UUID,
    data: CvDocument,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_employee_or_training_update),
):
    """Replace the whole CV (all sections) in one shot and mark it for re-signing."""
    return replace_cv(db, employee_id, data, company_id=company_id)


@router.get("/employees/{employee_id}/cv/report")
def cv_report_preview_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_report_print),
):
    """On-demand preview of the CV report from CURRENT data (served inline so the
    browser previews it). Not a signed/stored version."""
    pdf = render_cv_preview(db, employee_id, company_id=company_id)
    return Response(
        content=pdf,
        media_type="application/pdf",
    )


# ── Job Description ──────────────────────────────────────────────────────────────


def _job_description_response(db, employee, *, company_id) -> JobDescriptionResponse:
    position = (
        {"id": employee.job_position.id, "name": employee.job_position.name}
        if employee.job_position
        else None
    )
    jt = job_title_for_employee(db, employee, company_id=company_id)
    statement, statement_source = equal_opportunity_statement_for(
        db, employee, company_id=company_id
    )
    return JobDescriptionResponse(
        employee_id=employee.id,
        job_position=position,
        job_title=employee.job_title,
        job_description=employee.job_description,
        from_job_title=(
            JobTitleDescription(
                job_title_id=jt.id,
                name=jt.name,
                **{f: getattr(jt, f) for f in JOB_DESCRIPTION_SECTIONS},
            )
            if jt is not None
            else None
        ),
        equal_opportunity_statement=statement,
        equal_opportunity_statement_source=statement_source,
    )


@router.get(
    "/employees/{employee_id}/job-description", response_model=JobDescriptionResponse
)
def get_job_description_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_employee_or_training_read),
):
    return _job_description_response(
        db,
        get_job_description(db, employee_id, company_id=company_id),
        company_id=company_id,
    )


@router.put(
    "/employees/{employee_id}/job-description", response_model=JobDescriptionResponse
)
def update_job_description_endpoint(
    employee_id: UUID,
    data: JobDescriptionUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_update),
):
    return _job_description_response(
        db,
        update_job_description(
            db,
            employee_id,
            data,
            company_id=company_id,
            actor_user_id=current_user.user_id,
        ),
        company_id=company_id,
    )


@router.get("/employees/{employee_id}/job-description/report")
def job_description_report_preview_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_report_print),
):
    """On-demand preview of the job-description report from CURRENT data."""
    pdf = render_job_description_preview(db, employee_id, company_id=company_id)
    return Response(
        content=pdf,
        media_type="application/pdf",
    )


# ── SOP Reading ──────────────────────────────────────────────────────────────────


@router.get(
    "/employees/{employee_id}/sop-readings", response_model=Page[SopReadingResponse]
)
def list_sop_readings_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    sort: str | None = Query(default=None, max_length=64),
    state: Literal["active", "archived", "all"] = Query(default="active"),
    _=Depends(require_own_employee_or_training_read),
):
    return paginate(
        list_sop_reading(
            db, employee_id, company_id=company_id, search=q, sort=sort, state=state
        )
    )


@router.get("/employees/{employee_id}/sop-readings/report")
def sop_report_preview_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_employee_or_training_read),
):
    """On-demand preview of the SOP-reading report from CURRENT data."""
    pdf = render_sop_preview(db, employee_id, company_id=company_id)
    return Response(
        content=pdf,
        media_type="application/pdf",
    )


# ── Curriculum ───────────────────────────────────────────────────────────────────


@router.get(
    "/employees/{employee_id}/curriculum", response_model=list[CurriculumResponse]
)
def list_curriculum_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_employee_or_curriculum_read),
):
    return list_curriculum(db, employee_id, company_id=company_id)


@router.post(
    "/employees/{employee_id}/curriculum",
    response_model=CurriculumResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_curriculum_endpoint(
    employee_id: UUID,
    data: CurriculumCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_employee_or_training_create),
):
    return create_curriculum(db, employee_id, data, company_id=company_id)


@router.get("/curriculum/{record_id}", response_model=CurriculumResponse)
def get_curriculum_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_training_read),
):
    return get_curriculum(db, record_id, company_id=company_id)


@router.put("/curriculum/{record_id}", response_model=CurriculumResponse)
def update_curriculum_endpoint(
    record_id: UUID,
    data: CurriculumUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_curriculum_or_training_edit),
):
    return update_curriculum(db, record_id, data, company_id=company_id)


@router.delete("/curriculum/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_curriculum_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    may_delete_approved: bool = Depends(require_own_curriculum_or_training_delete),
):
    delete_curriculum(
        db,
        record_id,
        company_id=company_id,
        approved_too=may_delete_approved,
    )


# Training sessions (nested under a curriculum record)


@router.post(
    "/curriculum/{record_id}/sessions",
    response_model=CurriculumResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_curriculum_session_endpoint(
    record_id: UUID,
    data: CurriculumSessionCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_curriculum_or_training_edit),
):
    return add_curriculum_session(db, record_id, data, company_id=company_id)


@router.put(
    "/curriculum/{record_id}/sessions/{session_id}",
    response_model=CurriculumResponse,
)
def update_curriculum_session_endpoint(
    record_id: UUID,
    session_id: UUID,
    data: CurriculumSessionUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_curriculum_or_training_edit),
):
    return update_curriculum_session(
        db, record_id, session_id, data, company_id=company_id
    )


@router.delete(
    "/curriculum/{record_id}/sessions/{session_id}",
    response_model=CurriculumResponse,
)
def delete_curriculum_session_endpoint(
    record_id: UUID,
    session_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_curriculum_or_training_edit),
):
    return delete_curriculum_session(db, record_id, session_id, company_id=company_id)


# Approval tracks (perform / train) — guarded per track, like hands-on.


@router.post(
    "/curriculum/{record_id}/perform/{action}", response_model=CurriculumResponse
)
def curriculum_perform_endpoint(
    record_id: UUID,
    action: str,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_curriculum_approve_perform),
):
    if action not in ("approve", "reject", "cancel"):
        raise HTTPException(status_code=404, detail="Unknown approval action")
    return apply_curriculum_approval(
        db,
        record_id,
        company_id=company_id,
        track="perform",
        action=action,
        current_user_id=current_user.user_id,
    )


@router.post(
    "/curriculum/{record_id}/train/{action}", response_model=CurriculumResponse
)
def curriculum_train_endpoint(
    record_id: UUID,
    action: str,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_curriculum_approve_train),
):
    if action not in ("approve", "reject", "cancel"):
        raise HTTPException(status_code=404, detail="Unknown approval action")
    return apply_curriculum_approval(
        db,
        record_id,
        company_id=company_id,
        track="train",
        action=action,
        current_user_id=current_user.user_id,
    )


@router.post(
    "/curriculum/{record_id}/notify-trainer", response_model=CurriculumResponse
)
def notify_curriculum_trainer_endpoint(
    record_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_training_read),
):
    return notify_curriculum_trainer(
        db, record_id, company_id=company_id, current_user_id=current_user.user_id
    )


@router.get("/employees/{employee_id}/curriculum/report")
def curriculum_report_preview_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_curriculum_report_print),
):
    """On-demand preview of the curriculum report from CURRENT data."""
    pdf = render_curriculum_preview(db, employee_id, company_id=company_id)
    return Response(
        content=pdf,
        media_type="application/pdf",
    )


# ── Document sign-off & version history ──────────────────────────────────────────


@router.get("/signable-documents", response_model=SignableDocumentResponse)
def get_signable_document_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    document_type: DocumentType,
    source_record_id: UUID,
    current_user: CurrentUser,
):
    # Authentication only at the edge (CurrentUser); the precise read permission is
    # document-type-aware (curriculum → hr_curriculum, else hr_training) and is
    # enforced in the service, so an Approver/signer with no plain `read` — and a
    # Curriculum Approver with no hr_training membership — is not blocked here.
    doc = get_signable_document(
        db,
        document_type,
        source_record_id,
        company_id=company_id,
        current_user=current_user,
    )
    return signable_document_response(db, doc, company_id=company_id)


@router.post(
    "/signable-documents/employee-sign", response_model=SignableDocumentResponse
)
def employee_sign_endpoint(
    data: EmployeeSignRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    # Authentication only at the edge (CurrentUser) — every employee can sign
    # their own document, which the ownership-or-permission guard inside
    # employee_sign() enforces (own employee record, or hr_training update).
    doc = employee_sign(db, data, company_id=company_id, current_user=current_user)
    return signable_document_response(db, doc, company_id=company_id)


@router.post(
    "/signable-documents/approver-sign", response_model=SignableDocumentResponse
)
def approver_sign_endpoint(
    data: ApproverSignRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    # Authentication only at the edge (CurrentUser). The precise approver
    # permission is document-type-aware — curriculum routes to hr_curriculum,
    # everything else to hr_training — and is enforced in the service so a
    # Curriculum Approver (no hr_training membership) is not blocked here.
    doc = approver_sign(db, data, company_id=company_id, current_user=current_user)
    return signable_document_response(db, doc, company_id=company_id)


@router.post(
    "/signable-documents/notify-approver", response_model=SignableDocumentResponse
)
def notify_approver_endpoint(
    data: NotifyApproverRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    # Authentication only at the edge (CurrentUser) — same ownership-or-
    # permission guard as employee_sign() is enforced inside notify_approver().
    doc = notify_approver(
        db,
        data.document_type,
        data.source_record_id,
        company_id=company_id,
        current_user=current_user,
        track=data.track,
    )
    return signable_document_response(db, doc, company_id=company_id)


@router.get("/document-history", response_model=list[DocumentHistoryItem])
def list_document_history_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    document_type: DocumentType | None = None,
    source_record_id: UUID | None = None,
    employee_id: UUID | None = None,
):
    # Authentication only at the edge; the read permission is document-type-aware
    # and enforced in the service (see get_signable_document_endpoint).
    return list_document_history(
        db,
        company_id=company_id,
        employee_id=employee_id,
        document_type=document_type,
        source_record_id=source_record_id,
        current_user=current_user,
    )


@router.get("/document-history/{version_id}/download")
def download_document_history_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    download: bool = False,
):
    """Serve a signed version's PDF.

    Default is inline (no Content-Disposition — see `core.report_engine.pdf_response`
    for why an inline PDF names no file); `?download=true` forces a file
    download (`attachment`).
    """
    item = get_document_history_item(
        db, version_id, company_id=company_id, current_user=current_user
    )
    if item.pdf_data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No signed PDF is available for this version yet",
        )
    filename = item.pdf_filename or f"document_v{item.version_number}.pdf"
    return pdf_response(bytes(item.pdf_data), filename, inline=not download)


# ── Work Locations ────────────────────────────────────────────────────────────


@router.get("/work-locations", response_model=Page[WorkLocationResponse])
def list_work_locations_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    sort: str | None = Query(default=None, max_length=64),
    _=Depends(require_configuration_read),
):
    return paginate(list_work_locations(db, company_id=company_id, search=q, sort=sort))


@router.get("/work-locations/{work_location_id}", response_model=WorkLocationResponse)
def get_work_location_endpoint(
    work_location_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_read),
):
    return get_work_location(db, work_location_id, company_id=company_id)


@router.post(
    "/work-locations",
    response_model=WorkLocationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_work_location_endpoint(
    data: WorkLocationCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_create),
):
    return create_work_location(db, data, company_id=company_id)


@router.put("/work-locations/{work_location_id}", response_model=WorkLocationResponse)
def update_work_location_endpoint(
    work_location_id: UUID,
    data: WorkLocationUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_update),
):
    return update_work_location(db, work_location_id, data, company_id=company_id)


@router.delete(
    "/work-locations/{work_location_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_work_location_endpoint(
    work_location_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_delete),
):
    delete_work_location(db, work_location_id, company_id=company_id)


# ── Activity Types ────────────────────────────────────────────────────────────


@router.get("/activity-types", response_model=Page[ActivityTypeResponse])
def list_activity_types_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    sort: str | None = Query(default=None, max_length=64),
    _=Depends(require_configuration_read),
):
    return paginate(list_activity_types(db, company_id=company_id, search=q, sort=sort))


@router.get("/activity-types/{activity_type_id}", response_model=ActivityTypeResponse)
def get_activity_type_endpoint(
    activity_type_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_read),
):
    return get_activity_type(db, activity_type_id, company_id=company_id)


@router.post(
    "/activity-types",
    response_model=ActivityTypeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_activity_type_endpoint(
    data: ActivityTypeCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_create),
):
    return create_activity_type(db, data, company_id=company_id)


@router.put("/activity-types/{activity_type_id}", response_model=ActivityTypeResponse)
def update_activity_type_endpoint(
    activity_type_id: UUID,
    data: ActivityTypeUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_update),
):
    return update_activity_type(db, activity_type_id, data, company_id=company_id)


@router.delete(
    "/activity-types/{activity_type_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_activity_type_endpoint(
    activity_type_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_delete),
):
    delete_activity_type(db, activity_type_id, company_id=company_id)


# ── Org Chart ─────────────────────────────────────────────────────────────────


@router.get("/org-chart/employees", response_model=list[OrgChartEmployee])
def get_org_chart_employees_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_read),
):
    return get_org_chart_employees(db, company_id=company_id)


@router.get("/org-chart", response_model=OrgChartDataResponse)
def get_org_chart_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    variant: OrgChartVariant = OrgChartVariant.standard,
    _=Depends(require_employees_read),
):
    return get_org_chart_data(db, company_id=company_id, variant=variant)


@router.put("/org-chart", status_code=status.HTTP_200_OK)
def save_org_chart_endpoint(
    body: OrgChartSaveRequest,
    db: DbSession,
    company_id: CurrentCompany,
    variant: OrgChartVariant = OrgChartVariant.standard,
    _=Depends(require_employees_update),
):
    save_org_chart_data(
        db, company_id=company_id, variant=variant, records=body.records
    )
    return {"status": "ok"}


@router.get("/org-chart/settings", response_model=OrgChartSettings)
def get_org_chart_settings_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_read),
):
    return get_org_chart_settings(db, company_id=company_id)


@router.put("/org-chart/settings", response_model=OrgChartSettings)
def save_org_chart_settings_endpoint(
    body: OrgChartSettings,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_update),
):
    # Same permission as saving a hand-arranged layout.
    return save_org_chart_settings(db, company_id=company_id, settings=body)


@router.get("/org-chart/signature", response_model=OrgChartSignatureResponse)
def get_org_chart_signature_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_read),
):
    return get_hr_org_chart_signature(db, company_id=company_id)


@router.post("/org-chart/signature", response_model=OrgChartSignatureResponse)
def sign_org_chart_endpoint(
    body: OrgChartSignRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_employees_sign_org_chart),
):
    return sign_hr_org_chart(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        signature=body.signature,
        pin=body.pin,
    )


# ── Onboarding Templates ───────────────────────────────────────────────────────


@router.get("/onboarding/templates", response_model=list[OnboardingTemplateSummary])
def list_onboarding_templates_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_read),
):
    templates = list_onboarding_templates(db, company_id=company_id)
    return [
        OnboardingTemplateSummary(
            id=t.id,
            name=t.name,
            is_default=t.is_default,
            task_count=len(t.tasks),
        )
        for t in templates
    ]


@router.post(
    "/onboarding/templates",
    response_model=OnboardingTemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_onboarding_template_endpoint(
    body: OnboardingTemplateCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_create),
):
    return create_onboarding_template(db, data=body, company_id=company_id)


@router.get(
    "/onboarding/templates/{template_id}", response_model=OnboardingTemplateResponse
)
def get_onboarding_template_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_read),
):
    return get_onboarding_template(db, template_id=template_id, company_id=company_id)


@router.put(
    "/onboarding/templates/{template_id}", response_model=OnboardingTemplateResponse
)
def update_onboarding_template_endpoint(
    template_id: UUID,
    body: OnboardingTemplateUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_update),
):
    return update_onboarding_template(
        db, template_id=template_id, data=body, company_id=company_id
    )


@router.delete(
    "/onboarding/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_onboarding_template_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_delete),
):
    delete_onboarding_template(db, template_id=template_id, company_id=company_id)


@router.post(
    "/onboarding/templates/{template_id}/tasks",
    response_model=OnboardingTemplateTaskResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_template_task_endpoint(
    template_id: UUID,
    body: OnboardingTemplateTaskCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_create),
):
    return add_template_task(
        db, template_id=template_id, data=body, company_id=company_id
    )


@router.put(
    "/onboarding/templates/{template_id}/tasks/{task_id}",
    response_model=OnboardingTemplateTaskResponse,
)
def update_template_task_endpoint(
    template_id: UUID,
    task_id: UUID,
    body: OnboardingTemplateTaskUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_update),
):
    return update_template_task(
        db, template_id=template_id, task_id=task_id, data=body, company_id=company_id
    )


@router.delete(
    "/onboarding/templates/{template_id}/tasks/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_template_task_endpoint(
    template_id: UUID,
    task_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_configuration_delete),
):
    delete_template_task(
        db, template_id=template_id, task_id=task_id, company_id=company_id
    )


# ── Onboarding Checklists ──────────────────────────────────────────────────────


@router.get("/onboarding", response_model=list[OnboardingDashboardItem])
def list_onboarding_dashboard_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    onboarding_status: str | None = Query(default=None, alias="status"),
    _=Depends(require_employees_read),
):
    import contextlib

    from .models import OnboardingStatus

    parsed_status = None
    if onboarding_status:
        with contextlib.suppress(ValueError):
            parsed_status = OnboardingStatus(onboarding_status)
    return list_onboarding_dashboard(db, company_id=company_id, status=parsed_status)


@router.post(
    "/employees/{employee_id}/onboarding",
    response_model=OnboardingChecklistResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_onboarding_endpoint(
    employee_id: UUID,
    body: StartOnboardingRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_create),
):
    checklist = start_onboarding(
        db, employee_id=employee_id, template_id=body.template_id, company_id=company_id
    )
    return _build_checklist_response(checklist, db)


@router.get(
    "/employees/{employee_id}/onboarding", response_model=OnboardingChecklistResponse
)
def get_employee_onboarding_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_employee_or_employees_read),
):
    checklist = get_employee_checklist(
        db, employee_id=employee_id, company_id=company_id
    )
    if not checklist:
        from fastapi import HTTPException

        raise HTTPException(
            status_code=404, detail="No onboarding checklist found for this employee"
        )
    return _build_checklist_response(checklist, db)


@router.patch(
    "/employees/{employee_id}/onboarding/tasks/{task_id}",
    response_model=OnboardingChecklistTaskResponse,
)
def toggle_task_endpoint(
    employee_id: UUID,
    task_id: UUID,
    body: ToggleTaskRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_own_employee_or_employees_update),
):
    task = toggle_checklist_task(
        db,
        employee_id=employee_id,
        task_id=task_id,
        is_completed=body.is_completed,
        user_id=current_user.user_id,
        company_id=company_id,
    )
    return OnboardingChecklistTaskResponse(
        id=task.id,
        checklist_id=task.checklist_id,
        title=task.title,
        description=task.description,
        phase=task.phase,
        sort_order=task.sort_order,
        assigned_to=task.assigned_to,
        is_completed=task.is_completed,
        completed_at=task.completed_at,
        completed_by_user_id=task.completed_by_user_id,
        completed_by_name=None,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


@router.post(
    "/employees/{employee_id}/onboarding/complete",
    response_model=OnboardingChecklistResponse,
)
def complete_onboarding_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_update),
):
    checklist = complete_onboarding(db, employee_id=employee_id, company_id=company_id)
    return _build_checklist_response(checklist, db)


@router.post(
    "/employees/{employee_id}/onboarding/cancel",
    response_model=OnboardingChecklistResponse,
)
def cancel_onboarding_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_employees_update),
):
    checklist = cancel_onboarding(db, employee_id=employee_id, company_id=company_id)
    return _build_checklist_response(checklist, db)


# ── Leave / PTO ──────────────────────────────────────────────────────────────────


@router.post(
    "/leaves", response_model=EmployeeLeaveResponse, status_code=status.HTTP_201_CREATED
)
def create_leave_endpoint(
    data: EmployeeLeaveCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_time_off_create),
):
    return create_leave(db, data, company_id=company_id)


@router.get("/leaves", response_model=list[EmployeeLeaveResponse])
def list_leaves_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    employee_id: UUID | None = None,
    leave_status: LeaveStatus | None = None,
    q: str | None = Query(default=None, max_length=255),
    sort: str | None = Query(default=None, max_length=64),
    _=Depends(require_time_off_read),
):
    return list_leaves(
        db,
        company_id=company_id,
        employee_id=employee_id,
        leave_status=leave_status,
        search=q,
        sort=sort,
    )


@router.get("/leaves/{leave_id}", response_model=EmployeeLeaveResponse)
def get_leave_endpoint(
    leave_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_time_off_read),
):
    return get_leave(db, leave_id, company_id=company_id)


@router.patch("/leaves/{leave_id}", response_model=EmployeeLeaveResponse)
def update_leave_status_endpoint(
    leave_id: UUID,
    data: EmployeeLeaveStatusUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_time_off_update),
):
    return update_leave_status(db, leave_id, data.status, company_id=company_id)
