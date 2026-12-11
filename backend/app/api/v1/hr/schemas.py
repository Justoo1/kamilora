import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.org_chart_layout import OrgChartLayoutMode
from core.validators import check_date_order, clean_text, normalize_name

from .models import (
    ApprovalState,
    DocumentType,
    EmployeeStatus,
    EmploymentType,
    LeaveStatus,
    OnboardingPhase,
    OnboardingStatus,
    WorkLocationType,
)


def _name(value):
    """Required names: trimmed, inner whitespace collapsed (QA CB-13). A
    whitespace-only value becomes "" so ``min_length=1`` reports "is required"."""
    if isinstance(value, str):
        return normalize_name(value) or ""
    return value


def _text(value):
    """Optional text: trimmed; whitespace-only becomes None (cleared)."""
    if isinstance(value, str):
        return clean_text(value)
    return value


# Scheduling caps are hours in one day / one week.
MAX_DAILY_HOURS = Decimal("24")
MAX_WEEKLY_HOURS = Decimal("168")


_EMPLOYEE_TEXT_FIELDS = (
    "preferred_name",
    "employee_number",
    "job_title",
    "job_function",
    "work_email",
    "work_phone",
    "personal_email",
    "personal_phone",
    "gender",
    "nationality",
    "notes",
)


class ManagerInfo(BaseModel):
    id: UUID
    name: str
    job_title: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ManagerSummary(BaseModel):
    id: UUID
    first_name: str
    last_name: str
    job_title: str | None = None
    avatar: str | None = None

    model_config = ConfigDict(from_attributes=True)


class LinkedUserSummary(BaseModel):
    id: UUID
    email: str | None = None
    full_name: str | None = None
    picture: str | None = None


class EmployeeReportAccess(BaseModel):
    can_print: bool


class LinkableUser(BaseModel):
    id: UUID
    email: str | None = None
    full_name: str | None = None


class TrainerOption(BaseModel):
    user_id: UUID
    first_name: str
    last_name: str
    preferred_name: str | None = None


class EmployeeSummary(BaseModel):
    id: UUID
    name: str
    status: EmployeeStatus

    model_config = ConfigDict(from_attributes=True)


class DepartmentBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    parent_id: UUID | None = None
    manager_id: UUID | None = None

    _clean_name = field_validator("name", mode="before")(_name)
    _clean_text = field_validator("description", mode="before")(_text)


class DepartmentCreate(DepartmentBase):
    pass


class DepartmentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    parent_id: UUID | None = None
    manager_id: UUID | None = None

    _clean_name = field_validator("name", mode="before")(_name)
    _clean_text = field_validator("description", mode="before")(_text)


class DepartmentListItem(BaseModel):
    id: UUID
    name: str
    description: str | None = None
    parent_id: UUID | None = None
    manager_id: UUID | None = None
    headcount: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DepartmentSummary(BaseModel):
    id: UUID
    name: str

    model_config = ConfigDict(from_attributes=True)


class DepartmentDetail(BaseModel):
    id: UUID
    name: str
    description: str | None = None
    parent_id: UUID | None = None
    manager_id: UUID | None = None
    manager: ManagerInfo | None = None
    parent: DepartmentSummary | None = None
    employees: list[EmployeeSummary] = []
    headcount: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class JobPositionSummary(BaseModel):
    id: UUID
    name: str

    model_config = ConfigDict(from_attributes=True)


class JobPositionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    department_id: UUID | None = None

    _clean_name = field_validator("name", mode="before")(_name)
    _clean_text = field_validator("description", mode="before")(_text)


class JobPositionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    department_id: UUID | None = None

    _clean_name = field_validator("name", mode="before")(_name)
    _clean_text = field_validator("description", mode="before")(_text)


class JobPositionResponse(BaseModel):
    id: UUID
    name: str
    description: str | None = None
    department_id: UUID | None = None
    department: DepartmentSummary | None = None
    employee_count: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class EmployeeBase(BaseModel):
    first_name: str = Field(min_length=1, max_length=128)
    last_name: str = Field(min_length=1, max_length=128)
    preferred_name: str | None = Field(default=None, max_length=128)
    employee_number: str | None = Field(default=None, max_length=64)
    employment_type: EmploymentType = EmploymentType.full_time
    department_id: UUID | None = None
    job_position_id: UUID | None = None
    manager_id: UUID | None = None
    job_function_manager_id: UUID | None = None
    user_id: UUID | None = None
    partner_id: UUID | None = None

    @field_validator(
        "department_id",
        "job_position_id",
        "manager_id",
        "job_function_manager_id",
        "user_id",
        "partner_id",
        mode="before",
    )
    @classmethod
    def empty_str_to_none(cls, v):
        return None if v == "" else v

    job_title: str | None = Field(default=None, max_length=255)
    job_function: str | None = Field(default=None, max_length=255)
    work_email: str | None = Field(default=None, max_length=255)
    work_phone: str | None = Field(default=None, max_length=64)
    avatar: str | None = None
    end_date: date | None = None
    date_of_birth: date | None = None
    personal_email: str | None = Field(default=None, max_length=255)
    personal_phone: str | None = Field(default=None, max_length=64)
    gender: str | None = Field(default=None, max_length=32)
    nationality: str | None = Field(default=None, max_length=128)
    notes: str | None = None
    # Scheduling limits Facility's over-scheduling check evaluates against —
    # see models.py::Employee for why these default rather than fall back.
    max_daily_hours: Decimal = Field(
        default=Decimal("8.00"), gt=0, le=MAX_DAILY_HOURS, decimal_places=2
    )
    max_weekly_hours: Decimal = Field(
        default=Decimal("40.00"), gt=0, le=MAX_WEEKLY_HOURS, decimal_places=2
    )

    _clean_names = field_validator("first_name", "last_name", mode="before")(_name)
    _clean_text = field_validator(*_EMPLOYEE_TEXT_FIELDS, mode="before")(_text)


class EmployeeCreate(EmployeeBase):
    pass


class EmployeeUpdate(BaseModel):
    first_name: str | None = Field(default=None, min_length=1, max_length=128)
    last_name: str | None = Field(default=None, min_length=1, max_length=128)
    preferred_name: str | None = Field(default=None, max_length=128)
    employee_number: str | None = Field(default=None, max_length=64)
    employment_type: EmploymentType | None = None
    status: EmployeeStatus | None = None
    department_id: UUID | None = None
    job_position_id: UUID | None = None
    manager_id: UUID | None = None
    job_function_manager_id: UUID | None = None
    user_id: UUID | None = None
    partner_id: UUID | None = None
    job_title: str | None = Field(default=None, max_length=255)
    job_function: str | None = Field(default=None, max_length=255)
    work_email: str | None = Field(default=None, max_length=255)
    work_phone: str | None = Field(default=None, max_length=64)
    avatar: str | None = None
    end_date: date | None = None
    date_of_birth: date | None = None
    personal_email: str | None = Field(default=None, max_length=255)
    personal_phone: str | None = Field(default=None, max_length=64)
    gender: str | None = Field(default=None, max_length=32)
    nationality: str | None = Field(default=None, max_length=128)
    notes: str | None = None
    max_daily_hours: Decimal | None = Field(
        default=None, gt=0, le=MAX_DAILY_HOURS, decimal_places=2
    )
    max_weekly_hours: Decimal | None = Field(
        default=None, gt=0, le=MAX_WEEKLY_HOURS, decimal_places=2
    )

    _clean_names = field_validator("first_name", "last_name", mode="before")(_name)
    _clean_text = field_validator(*_EMPLOYEE_TEXT_FIELDS, mode="before")(_text)

    @field_validator(
        "department_id",
        "job_position_id",
        "manager_id",
        "job_function_manager_id",
        "user_id",
        "partner_id",
        mode="before",
    )
    @classmethod
    def empty_str_to_none(cls, v):
        return None if v == "" else v


class LinkUserRequest(BaseModel):
    user_id: UUID


class LinkPartnerRequest(BaseModel):
    partner_id: UUID


class EmployeeListItem(BaseModel):
    id: UUID
    first_name: str
    last_name: str
    preferred_name: str | None = None
    employee_number: str | None = None
    employment_type: EmploymentType
    status: EmployeeStatus
    job_title: str | None = None
    avatar: str | None = None
    work_email: str | None = None
    work_phone: str | None = None
    department: DepartmentSummary | None = None
    # Linked user account (if any) — enables "message this employee" from lists.
    user_id: UUID | None = None
    # Linked user's profile picture — takes priority over `avatar` for display.
    user_picture: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class EmployeeListSummary(BaseModel):
    total: int
    active: int
    new_this_month: int
    department_count: int
    # department id → employees matching the other filters
    by_department: dict[str, int]


class EmployeeBulkDeleteRequest(BaseModel):
    employee_ids: list[UUID] = Field(min_length=1)


class BulkDeleteFailure(BaseModel):
    id: UUID
    reason: str


class BulkDeleteResult(BaseModel):
    deleted_ids: list[UUID]
    failed: list[BulkDeleteFailure]


class EmployeeDetail(BaseModel):
    id: UUID
    first_name: str
    last_name: str
    employee_number: str | None = None
    employment_type: EmploymentType
    status: EmployeeStatus
    job_title: str | None = None
    job_function: str | None = None
    work_email: str | None = None
    work_phone: str | None = None
    avatar: str | None = None
    end_date: date | None = None
    department_id: UUID | None = None
    job_position_id: UUID | None = None
    manager_id: UUID | None = None
    job_function_manager_id: UUID | None = None
    user_id: UUID | None = None
    partner_id: UUID | None = None
    department: DepartmentSummary | None = None
    job_position: JobPositionSummary | None = None
    manager: ManagerSummary | None = None
    job_function_manager: ManagerSummary | None = None
    linked_user: LinkedUserSummary | None = None
    direct_reports_count: int
    max_daily_hours: Decimal
    max_weekly_hours: Decimal
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class EmployeePublicResponse(BaseModel):
    """Directory-safe employee view: no personal data, no internal IDs (user_id, partner_id)."""

    id: UUID
    employee_number: str | None = None
    first_name: str
    last_name: str
    preferred_name: str | None = None
    job_title: str | None = None
    department: DepartmentSummary | None = None
    work_email: str | None = None
    work_phone: str | None = None
    avatar: str | None = None

    model_config = ConfigDict(from_attributes=True)


class EmployeeResponse(EmployeeDetail):
    """Full employee response including personal/sensitive fields.

    Returned only to roles with seepersonaldata permission (HR Admin, HR Manager, Employee Admin, Employee Manager).
    """

    date_of_birth: date | None = None
    personal_email: str | None = None
    personal_phone: str | None = None
    gender: str | None = None
    nationality: str | None = None
    notes: str | None = None


class OrgTreeNode(BaseModel):
    id: UUID
    name: str
    job_title: str | None = None
    department: DepartmentSummary | None = None
    avatar: str | None = None

    model_config = ConfigDict(from_attributes=True)


class OrgTreeDirectReport(OrgTreeNode):
    direct_reports_count: int


class OrgTreeResponse(BaseModel):
    employee: OrgTreeNode
    manager_chain: list[OrgTreeNode]
    direct_reports: list[OrgTreeDirectReport]


# ── Job Titles ────────────────────────────────────────────────────────────────

# The standard job-description sections a job title carries, in printed order
# (printed on every holder's Job Description). Text columns; the cap only
# keeps a pasted document from growing without bound — the longest Odoo job
# description was ~7,700 characters in total.
JOB_DESCRIPTION_SECTIONS = (
    "job_summary",
    "supervisor_responsibilities",
    "essential_functions",
    "required_skills",
    "education_experience",
    "physical_demands",
    "work_environment",
    "equal_opportunity_statement",
)
JOB_DESCRIPTION_SECTION_MAX = 10000

_SectionText = Annotated[str | None, Field(max_length=JOB_DESCRIPTION_SECTION_MAX)]


class _JobDescriptionSectionsIn(BaseModel):
    job_summary: _SectionText = None
    supervisor_responsibilities: _SectionText = None
    essential_functions: _SectionText = None
    required_skills: _SectionText = None
    education_experience: _SectionText = None
    physical_demands: _SectionText = None
    work_environment: _SectionText = None
    equal_opportunity_statement: _SectionText = None

    _clean_sections = field_validator(*JOB_DESCRIPTION_SECTIONS, mode="before")(_text)


class _JobDescriptionSectionsOut(BaseModel):
    job_summary: str | None = None
    supervisor_responsibilities: str | None = None
    essential_functions: str | None = None
    required_skills: str | None = None
    education_experience: str | None = None
    physical_demands: str | None = None
    work_environment: str | None = None
    equal_opportunity_statement: str | None = None


# A one-line note shown in the Job Titles list (QA: a 300-character
# description pushed the list's columns and actions off screen). The column
# is Text, so this is the cap; the job description itself lives in the
# sections above.
JOB_TITLE_DESCRIPTION_MAX = 255


class JobTitleCreate(_JobDescriptionSectionsIn):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=JOB_TITLE_DESCRIPTION_MAX)

    _clean_name = field_validator("name", mode="before")(_name)
    _clean_text = field_validator("description", mode="before")(_text)


class JobTitleUpdate(_JobDescriptionSectionsIn):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=JOB_TITLE_DESCRIPTION_MAX)

    _clean_name = field_validator("name", mode="before")(_name)
    _clean_text = field_validator("description", mode="before")(_text)


class JobTitleResponse(_JobDescriptionSectionsOut):
    id: UUID
    name: str
    description: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── HR Settings ─────────────────────────────────────────────────────────────────


class HrSettingsUpdate(BaseModel):
    # Printed on every job description unless the job title overrides it.
    equal_opportunity_statement: _SectionText = None

    _clean_text = field_validator("equal_opportunity_statement", mode="before")(_text)


class HrSettingsResponse(BaseModel):
    equal_opportunity_statement: str | None = None


# ── Training configuration catalogs (Skills / Species / Trainings) ──────────────
# Identical shape (name-only lookups); kept as distinct classes so each gets its
# own OpenAPI schema and validation.


class TrainingSkillCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)

    _clean_name = field_validator("name", mode="before")(_name)


class TrainingSkillUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)

    _clean_name = field_validator("name", mode="before")(_name)


class TrainingSkillResponse(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SpeciesCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)

    _clean_name = field_validator("name", mode="before")(_name)


class SpeciesUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)

    _clean_name = field_validator("name", mode="before")(_name)


class SpeciesResponse(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TrainingCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)

    _clean_name = field_validator("name", mode="before")(_name)


class TrainingUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)

    _clean_name = field_validator("name", mode="before")(_name)


class TrainingResponse(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CurriculumSkillCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)

    _clean_name = field_validator("name", mode="before")(_name)


class CurriculumSkillUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)

    _clean_name = field_validator("name", mode="before")(_name)


class CurriculumSkillResponse(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Hands-On Training ────────────────────────────────────────────────────────────


class TrainingCatalogRef(BaseModel):
    """Lightweight {id, name} reference for nested skill/species in responses."""

    id: UUID
    name: str

    model_config = ConfigDict(from_attributes=True)


class TrainingUserSummary(BaseModel):
    """Lightweight user reference for trainer/approver fields."""

    id: UUID
    email: str | None = None
    # Who to show: the user's profile name, else their employee record's
    # name; None when neither is set (the screen shows the email then).
    name: str | None = None

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="before")
    @classmethod
    def _name_from_user(cls, data):
        if isinstance(data, dict):
            return data
        profile = getattr(data, "profile", None)
        name = (getattr(profile, "full_name", None) or "").strip()
        if not name:
            employee = getattr(data, "employee", None)
            if employee is not None:
                name = f"{employee.first_name or ''} {employee.last_name or ''}"
                name = " ".join(name.split())
        return {"id": data.id, "email": data.email, "name": name or None}


class HandsOnPracticeCreate(BaseModel):
    practiced_on: date | None = None
    comment: str | None = None


class HandsOnPracticeUpdate(BaseModel):
    practiced_on: date | None = None
    comment: str | None = None


class HandsOnPracticeResponse(BaseModel):
    id: UUID
    practiced_on: date | None = None
    comment: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class HandsOnCreate(BaseModel):
    skill_id: UUID
    species_id: UUID
    trainer_id: UUID
    description: str | None = None


class HandsOnUpdate(BaseModel):
    skill_id: UUID | None = None
    species_id: UUID | None = None
    trainer_id: UUID | None = None
    description: str | None = None


class CompetencySearchResult(BaseModel):
    """One approved hands-on competency match, employee-centric, for the
    'who is qualified to perform skill X (× species)?' search."""

    employee_id: UUID
    employee_name: str
    skill: TrainingCatalogRef | None = None
    species: TrainingCatalogRef | None = None
    track: str
    date_signed: date | None = None
    approver: TrainingUserSummary | None = None

    model_config = ConfigDict(from_attributes=True)


class HandsOnResponse(BaseModel):
    id: UUID
    employee_id: UUID
    skill: TrainingCatalogRef | None = None
    species: TrainingCatalogRef | None = None
    trainer: TrainingUserSummary | None = None
    description: str | None = None

    state_perform: ApprovalState
    date_signed_perform: date | None = None
    approver_perform: TrainingUserSummary | None = None

    state_train: ApprovalState
    date_signed_train: date | None = None
    approver_train: TrainingUserSummary | None = None

    sent: bool
    sent_at: datetime | None = None

    practices: list[HandsOnPracticeResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Training Sessions Attended ───────────────────────────────────────────────────


class SessionCreate(BaseModel):
    training_id: UUID
    date_attended: date | None = None
    trainer_name: str | None = Field(default=None, max_length=255)

    _clean_text = field_validator("trainer_name", mode="before")(_text)


class SessionUpdate(BaseModel):
    training_id: UUID | None = None
    date_attended: date | None = None
    trainer_name: str | None = Field(default=None, max_length=255)

    _clean_text = field_validator("trainer_name", mode="before")(_text)


class SessionResponse(BaseModel):
    id: UUID
    employee_id: UUID
    training: TrainingCatalogRef | None = None
    date_attended: date | None = None
    trainer_name: str | None = None

    state: ApprovalState
    reviewer: TrainingUserSummary | None = None

    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Curriculum Vitae ─────────────────────────────────────────────────────────────
# A CV is edited and saved as one document (replace-all): the input mirrors the
# output, each section an ordered list. Row ids are returned for reference but not
# required on save (array order defines sequence).


class CvExperienceRoleIO(BaseModel):
    name: str | None = None
    model_config = ConfigDict(from_attributes=True)


class CvExperienceIO(BaseModel):
    company_name: str | None = None
    location: str | None = None
    job_position: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    roles: list[CvExperienceRoleIO] = []
    model_config = ConfigDict(from_attributes=True)


class CvEducationIO(BaseModel):
    certificate: str | None = None
    institution: str | None = None
    year: str | None = None
    model_config = ConfigDict(from_attributes=True)


class CvNamedEntryIO(BaseModel):
    """Shared shape for the single-text sections (orgs, publications, courses)."""

    name: str | None = None
    model_config = ConfigDict(from_attributes=True)


class CvDocument(BaseModel):
    """Full CV — returned by GET and accepted (replace-all) by PUT."""

    experience: list[CvExperienceIO] = []
    education: list[CvEducationIO] = []
    professional_orgs: list[CvNamedEntryIO] = []
    publications: list[CvNamedEntryIO] = []
    courses: list[CvNamedEntryIO] = []


# ── Job Description ──────────────────────────────────────────────────────────────


class JobTitleDescription(_JobDescriptionSectionsOut):
    """The standard job description an employee inherits from their job title."""

    job_title_id: UUID
    name: str


class JobDescriptionResponse(BaseModel):
    employee_id: UUID
    job_position: TrainingCatalogRef | None = None  # the employee's position
    job_title: str | None = None
    job_description: str | None = None
    # Set when the employee's job title carries a standard job description;
    # it is then what the tab shows and prints, and job_description is unused.
    from_job_title: JobTitleDescription | None = None
    # The statement this job description prints (job title's own, else the
    # company-wide one) and where it came from.
    equal_opportunity_statement: str | None = None
    equal_opportunity_statement_source: Literal["job_title", "company"] | None = None


class JobDescriptionUpdate(BaseModel):
    job_description: str | None = None


# ── SOP Reading ──────────────────────────────────────────────────────────────────
# Read-only: rows are derived from sop_tracker's Reading-Group system (group
# membership + document assignment), not entered manually here.


class SopReadingResponse(BaseModel):
    id: UUID
    employee_id: UUID
    document_id: UUID
    sop_reference: str
    sop_title: str | None = None
    date_read: datetime | None = None
    read_status: str
    is_printed: bool
    # False once the SOP was archived or the employee left its reading group.
    active: bool = True

    model_config = ConfigDict(from_attributes=True)


# ── Curriculum ───────────────────────────────────────────────────────────────────


class CurriculumSessionCreate(BaseModel):
    session_date: date | None = None
    comment: str | None = None


class CurriculumSessionUpdate(BaseModel):
    session_date: date | None = None
    comment: str | None = None


class CurriculumSessionResponse(BaseModel):
    id: UUID
    session_date: date | None = None
    comment: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CurriculumCreate(BaseModel):
    skill_id: UUID
    trainer_id: UUID
    description: str | None = None


class CurriculumUpdate(BaseModel):
    skill_id: UUID | None = None
    trainer_id: UUID | None = None
    description: str | None = None


class CurriculumResponse(BaseModel):
    id: UUID
    employee_id: UUID
    skill: TrainingCatalogRef | None = None
    trainer: TrainingUserSummary | None = None
    description: str | None = None

    state_perform: ApprovalState
    date_signed_perform: date | None = None
    approver_perform: TrainingUserSummary | None = None

    state_train: ApprovalState
    date_signed_train: date | None = None
    approver_train: TrainingUserSummary | None = None

    sent: bool
    sent_at: datetime | None = None

    sessions: list[CurriculumSessionResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Document sign-off & version history ──────────────────────────────────────────


class EmployeeSignRequest(BaseModel):
    document_type: DocumentType
    source_record_id: UUID
    signature: str = Field(min_length=1)
    # Re-authentication: the signer's signature PIN (21 CFR Part 11).
    pin: str = Field(min_length=1, max_length=6)


# Document types with independent Perform/Train approver signatures.
_DUAL_TRACK_DOCUMENT_TYPES = {DocumentType.handson, DocumentType.curriculum}


def _validate_track(document_type: DocumentType, track: str | None) -> str | None:
    if document_type in _DUAL_TRACK_DOCUMENT_TYPES:
        if track not in ("perform", "train"):
            raise ValueError(
                "track must be 'perform' or 'train' for this document type"
            )
    elif track is not None:
        raise ValueError("track is not applicable to this document type")
    return track


class ApproverSignRequest(BaseModel):
    document_type: DocumentType
    source_record_id: UUID
    signature: str = Field(min_length=1)
    # Re-authentication: the approver's own signature PIN (21 CFR Part 11).
    pin: str = Field(min_length=1, max_length=6)
    # Required ("perform" | "train") for handson/curriculum; must be omitted
    # for every other document type, which has no track concept.
    track: str | None = None

    @model_validator(mode="after")
    def _check_track(self):
        _validate_track(self.document_type, self.track)
        return self


class NotifyApproverRequest(BaseModel):
    document_type: DocumentType
    source_record_id: UUID
    track: str | None = None

    @model_validator(mode="after")
    def _check_track(self):
        _validate_track(self.document_type, self.track)
        return self


class ApprovalTrackRouteResponse(BaseModel):
    """Who applies one approver signature — `track` is "perform"/"train" on a
    dual-track document, else None."""

    track: str | None = None
    # The direct manager's user id, when they can apply this signature.
    approver_id: UUID | None = None
    # When nobody can: why, and what an administrator should change.
    blocker: str | None = None
    fix: str | None = None


class ApprovalRouteResponse(BaseModel):
    manager_user_id: UUID | None = None
    manager_name: str | None = None
    tracks: list[ApprovalTrackRouteResponse] = []


class SignableDocumentResponse(BaseModel):
    id: UUID
    employee_id: UUID
    document_type: DocumentType
    source_record_id: UUID

    employee_signed_by: TrainingUserSummary | None = None
    employee_signed_date: datetime | None = None
    employee_signature: str | None = None

    approver: TrainingUserSummary | None = None
    approver_signed_date: datetime | None = None
    approver_signature: str | None = None

    # Train-track approver signature — populated only for handson/curriculum.
    approver_train: TrainingUserSummary | None = None
    approver_train_signed_date: datetime | None = None
    approver_train_signature: str | None = None

    is_updated: bool
    approval_required: bool

    # Only the employee's direct manager approves; see signoff_notify.
    approval_route: ApprovalRouteResponse | None = None

    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentHistoryItem(BaseModel):
    id: UUID
    employee_id: UUID | None = None
    document_type: DocumentType
    source_record_id: UUID
    version_number: int

    signed_by_id: UUID | None = None
    signed_date: datetime | None = None
    approved_by_id: UUID | None = None
    approval_date: datetime | None = None
    track: str | None = None

    pdf_filename: str | None = None
    pdf_checksum: str | None = None
    has_pdf: bool = False

    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Work Locations ────────────────────────────────────────────────────────────


class WorkLocationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    location_type: WorkLocationType = WorkLocationType.office
    address: str | None = None

    _clean_name = field_validator("name", mode="before")(_name)
    _clean_text = field_validator("address", mode="before")(_text)


class WorkLocationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    location_type: WorkLocationType | None = None
    address: str | None = None

    _clean_name = field_validator("name", mode="before")(_name)
    _clean_text = field_validator("address", mode="before")(_text)


class WorkLocationResponse(BaseModel):
    id: UUID
    name: str
    location_type: WorkLocationType
    address: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Org Chart ─────────────────────────────────────────────────────────────────


class OrgChartVariant(str, enum.Enum):
    standard = "standard"
    with_images = "with_images"
    redacted = "redacted"
    # Employees with a job function, linked by job function manager.
    job_function = "job_function"


class OrgChartEmployee(BaseModel):
    id: str
    name: str
    job_title: str | None = None
    avatar: str | None = None
    manager_id: str | None = None
    department_name: str | None = None
    job_function: str | None = None
    job_function_manager_id: str | None = None


class OrgChartDataResponse(BaseModel):
    variant: OrgChartVariant
    records: list | None = None
    # "rules": records were laid out from the layout rules, not a saved
    # layout — there is nothing to drag or rebuild.
    layout_mode: OrgChartLayoutMode = OrgChartLayoutMode.manual


class OrgChartSaveRequest(BaseModel):
    records: list


class OrgChartSignatureResponse(BaseModel):
    signed: bool
    signed_by_name: str | None = None
    signed_by_title: str | None = None
    signed_at: datetime | None = None
    signature: str | None = None


class OrgChartSignRequest(BaseModel):
    signature: str = Field(min_length=1)
    pin: str = Field(min_length=4, max_length=6)


# ── Activity Types ────────────────────────────────────────────────────────────


class ActivityTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    icon: str | None = Field(default=None, max_length=64)
    default_note: str | None = None

    _clean_name = field_validator("name", mode="before")(_name)
    _clean_text = field_validator("icon", "default_note", mode="before")(_text)


class ActivityTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    icon: str | None = Field(default=None, max_length=64)
    default_note: str | None = None

    _clean_name = field_validator("name", mode="before")(_name)
    _clean_text = field_validator("icon", "default_note", mode="before")(_text)


class ActivityTypeResponse(BaseModel):
    id: UUID
    name: str
    icon: str | None = None
    default_note: str | None = None
    created_at: datetime
    updated_at: datetime


# ── Onboarding Templates ───────────────────────────────────────────────────────


class OnboardingTemplateTaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None
    phase: OnboardingPhase = OnboardingPhase.day_one
    sort_order: int = 0
    assigned_to: str = Field(default="any", pattern="^(hr|employee|any)$")


class OnboardingTemplateTaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    phase: OnboardingPhase | None = None
    sort_order: int | None = None
    assigned_to: str | None = Field(default=None, pattern="^(hr|employee|any)$")


class OnboardingTemplateTaskResponse(BaseModel):
    id: UUID
    title: str
    description: str | None = None
    phase: OnboardingPhase
    sort_order: int
    assigned_to: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OnboardingTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    is_default: bool = False


class OnboardingTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    is_default: bool | None = None


class OnboardingTemplateSummary(BaseModel):
    id: UUID
    name: str
    is_default: bool
    task_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class OnboardingTemplateResponse(BaseModel):
    id: UUID
    name: str
    description: str | None = None
    is_default: bool
    tasks: list[OnboardingTemplateTaskResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Onboarding Checklists ──────────────────────────────────────────────────────


class StartOnboardingRequest(BaseModel):
    template_id: UUID | None = None


class ToggleTaskRequest(BaseModel):
    is_completed: bool


class OnboardingChecklistTaskResponse(BaseModel):
    id: UUID
    checklist_id: UUID
    title: str
    description: str | None = None
    phase: OnboardingPhase
    sort_order: int
    assigned_to: str
    is_completed: bool
    completed_at: datetime | None = None
    completed_by_user_id: UUID | None = None
    completed_by_name: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OnboardingChecklistResponse(BaseModel):
    id: UUID
    employee_id: UUID | None = None
    template_id: UUID | None = None
    status: OnboardingStatus
    completed_at: datetime | None = None
    tasks: list[OnboardingChecklistTaskResponse] = []
    total_tasks: int = 0
    completed_tasks: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OnboardingDashboardItem(BaseModel):
    checklist_id: UUID
    employee_id: UUID
    employee_name: str
    employee_avatar: str | None = None
    employee_job_title: str | None = None
    department_name: str | None = None
    status: OnboardingStatus
    total_tasks: int
    completed_tasks: int
    started_at: datetime
    completed_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


# ── Leave / PTO ──────────────────────────────────────────────────────────────────


class EmployeeLeaveCreate(BaseModel):
    employee_id: UUID
    leave_type: str | None = Field(default=None, max_length=64)
    start_date: date
    end_date: date
    notes: str | None = None

    _clean_text = field_validator("leave_type", "notes", mode="before")(_text)

    @model_validator(mode="after")
    def end_not_before_start(self):
        check_date_order(
            self.start_date,
            self.end_date,
            start_label="Start date",
            end_label="End date",
            end_field="end_date",
        )
        return self


class EmployeeLeaveStatusUpdate(BaseModel):
    status: LeaveStatus


class EmployeeLeaveResponse(BaseModel):
    id: UUID
    employee_id: UUID
    leave_type: str | None
    start_date: date
    end_date: date
    status: LeaveStatus
    notes: str | None

    model_config = ConfigDict(from_attributes=True)
