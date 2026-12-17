import enum
import uuid

from sqlalchemy import (
    JSON,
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
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel


class EmploymentType(str, enum.Enum):
    full_time = "full_time"
    part_time = "part_time"
    contractor = "contractor"
    intern = "intern"


class EmployeeStatus(str, enum.Enum):
    active = "active"
    inactive = "inactive"
    on_leave = "on_leave"


class Department(BaseModel):
    __tablename__ = "departments"

    name = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)

    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("departments.id", ondelete="SET NULL"),
        nullable=True,
    )

    # use_alter=True defers this FK to a separate ALTER TABLE ADD CONSTRAINT
    # after employees is created, breaking the circular dependency.
    manager_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "employees.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_departments_manager_id",
        ),
        nullable=True,
    )

    manager = relationship(
        "Employee",
        foreign_keys=[manager_id],
        back_populates="managed_department",
        passive_deletes=True,
    )
    employees = relationship(
        "Employee",
        foreign_keys="Employee.department_id",
        back_populates="department",
        passive_deletes=True,
    )
    job_positions = relationship(
        "JobPosition",
        back_populates="department",
        passive_deletes=True,
    )
    parent = relationship(
        "Department",
        remote_side="Department.id",
        foreign_keys=[parent_id],
        back_populates="children",
        passive_deletes=True,
    )
    children = relationship(
        "Department",
        foreign_keys="Department.parent_id",
        back_populates="parent",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_department_name_per_company"),
    )


class JobPosition(BaseModel):
    __tablename__ = "job_positions"

    name = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)

    department_id = Column(
        UUID(as_uuid=True),
        ForeignKey("departments.id", ondelete="SET NULL"),
        nullable=True,
    )

    department = relationship(
        "Department",
        back_populates="job_positions",
        passive_deletes=True,
    )
    employees = relationship(
        "Employee",
        back_populates="job_position",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_job_position_name_per_company"),
    )


class WorkLocationType(str, enum.Enum):
    office = "office"
    remote = "remote"
    hybrid = "hybrid"


class JobTitle(BaseModel):
    __tablename__ = "hr_job_titles"

    name = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)

    # Standard job description shared by every employee holding this title
    # (matched on Employee.job_title, case-insensitive). When any section is
    # set it replaces the employee's own Employee.job_description on the Job
    # Description tab and printout — Odoo printed hr.job.description the same
    # way. Editing a section voids those employees' signed job descriptions.
    # Sections in printed order (headings: hr/reports.py).
    job_summary = Column(Text, nullable=True)
    supervisor_responsibilities = Column(Text, nullable=True)
    essential_functions = Column(Text, nullable=True)
    required_skills = Column(Text, nullable=True)
    education_experience = Column(Text, nullable=True)  # "...Preferred"
    physical_demands = Column(Text, nullable=True)
    work_environment = Column(Text, nullable=True)
    # Overrides HrSettings.equal_opportunity_statement (the company-wide one)
    # for this title's holders; blank prints the company-wide statement.
    equal_opportunity_statement = Column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_hr_job_title_name_per_company"),
    )


class HrSettings(BaseModel):
    """Company-wide HR settings — one row per company, created on first save
    (no row reads as every setting unset)."""

    __tablename__ = "hr_settings"

    # Printed on every job description. A job title's own
    # JobTitle.equal_opportunity_statement overrides it for that title's
    # holders. Changing it voids the signed job descriptions that print it.
    equal_opportunity_statement = Column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("company_id", name="uq_hr_settings_company"),)


class WorkLocation(BaseModel):
    __tablename__ = "hr_work_locations"

    name = Column(String(255), nullable=False, index=True)
    location_type = Column(
        Enum(WorkLocationType, name="work_location_type", native_enum=True),
        nullable=False,
        default=WorkLocationType.office,
    )
    address = Column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_hr_work_location_name_per_company"
        ),
    )


class ActivityType(BaseModel):
    __tablename__ = "hr_activity_types"

    name = Column(String(255), nullable=False, index=True)
    icon = Column(String(64), nullable=True)
    default_note = Column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_hr_activity_type_name_per_company"
        ),
    )


# ── Training configuration catalogs ─────────────────────────────────────────────
# Simple per-company lookup lists referenced by hands-on training records. Ported
# from the Odoo `hr.handson.handson_skill`, `hr.handson.handson_species`, and
# `hr.handson.handson_training` config models.


class TrainingSkill(BaseModel):
    __tablename__ = "hr_training_skills"

    name = Column(String(255), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_hr_training_skill_name_per_company"
        ),
    )


class Species(BaseModel):
    __tablename__ = "hr_species"

    name = Column(String(255), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_hr_species_name_per_company"),
    )


class Training(BaseModel):
    __tablename__ = "hr_trainings"

    name = Column(String(255), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_hr_training_name_per_company"),
    )


class CurriculumSkill(BaseModel):
    """A skill catalog distinct from `TrainingSkill`: hands-on skills are
    animal-handling competencies, curriculum skills are broader role/study
    competencies (e.g. "Study Oversight", "Protocol Development"). Ported from
    Odoo's separate `curriculum.training.skill` model — the two were never the
    same list and must not share a table.
    """

    __tablename__ = "hr_curriculum_skills"

    name = Column(String(255), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_hr_curriculum_skill_name_per_company"
        ),
    )


class Employee(Chattered, BaseModel):
    __tablename__ = "employees"

    # Chatter opt-in: an employee record gets a discussion thread + followers, and
    # changes to the tracked fields below are auto-logged to that thread, authored by
    # the acting HR user (e.g. "Status: active → on_leave").
    __chatter_model__ = "employees"
    __chatter_track__ = {
        "status": "Status",
        "employment_type": "Employment Type",
        "job_title": "Job Title",
        "work_email": "Work Email",
        "manager_id": "Manager",
        "department_id": "Department",
        "job_function": "Job Function",
        "job_function_manager_id": "Job Function Manager",
    }
    __chatter_labels__ = {
        "status": {"on_leave": "On Leave"},
        "employment_type": {"full_time": "Full Time", "part_time": "Part Time"},
    }

    first_name = Column(String(128), nullable=False)
    last_name = Column(String(128), nullable=False)
    preferred_name = Column(String(128), nullable=True)
    employee_number = Column(String(64), nullable=True)

    employment_type = Column(
        Enum(EmploymentType, name="employment_type", native_enum=True),
        nullable=False,
    )
    status = Column(
        Enum(EmployeeStatus, name="employee_status", native_enum=True),
        nullable=False,
        default=EmployeeStatus.active,
    )

    department_id = Column(
        UUID(as_uuid=True),
        ForeignKey("departments.id", ondelete="SET NULL"),
        nullable=True,
    )
    job_position_id = Column(
        UUID(as_uuid=True),
        ForeignKey("job_positions.id", ondelete="SET NULL"),
        nullable=True,
    )
    manager_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="SET NULL"),
        nullable=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )

    date_of_birth = Column(Date, nullable=True)
    personal_email = Column(String(255), nullable=True)
    personal_phone = Column(String(64), nullable=True)
    gender = Column(String(32), nullable=True)
    nationality = Column(String(128), nullable=True)
    notes = Column(Text, nullable=True)
    # Per-employee job-description text, signed via document_type='job_description'
    # (ported from the Odoo hr_extra_tabs Job Description tab).
    job_description = Column(Text, nullable=True)

    job_title = Column(String(255), nullable=True)
    # The employee's function in the organisation (e.g. "Study Director –
    # Toxicology") and who they report to in that function — a reporting line
    # separate from `manager_id`. Together they draw the org chart's Job
    # Function view (ported from the legacy Odoo organizational-chart addon's
    # job_function / job_manager).
    job_function = Column(String(255), nullable=True)
    job_function_manager_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="SET NULL"),
        nullable=True,
    )
    work_email = Column(String(255), nullable=True)
    work_phone = Column(String(64), nullable=True)
    avatar = Column(Text, nullable=True)
    end_date = Column(Date, nullable=True)

    # Scheduling limits (ERP-500 Over-Scheduling Alerts): the caps Facility's
    # hour-cap check (services.py::_check_and_flag_hour_caps) evaluates a
    # scheduled assignment against, per employee rather than one shared
    # company-wide value — legacy parity with hr.employee.base's
    # max_daily_hours/max_weekly_hours. Every employee gets a concrete value
    # at creation (not nullable falling back to a default elsewhere), so a
    # manager can raise or lower one person's cap without a separate
    # per-employee "override enabled" flag.
    max_daily_hours = Column(Numeric(5, 2), nullable=False, default=8)
    max_weekly_hours = Column(Numeric(5, 2), nullable=False, default=40)

    department = relationship(
        "Department",
        foreign_keys=[department_id],
        back_populates="employees",
        passive_deletes=True,
    )
    job_position = relationship(
        "JobPosition",
        back_populates="employees",
        passive_deletes=True,
    )
    manager = relationship(
        "Employee",
        remote_side="Employee.id",
        foreign_keys=[manager_id],
        back_populates="direct_reports",
        passive_deletes=True,
    )
    direct_reports = relationship(
        "Employee",
        foreign_keys="Employee.manager_id",
        back_populates="manager",
        passive_deletes=True,
    )
    job_function_manager = relationship(
        "Employee",
        remote_side="Employee.id",
        foreign_keys=[job_function_manager_id],
        passive_deletes=True,
    )
    managed_department = relationship(
        "Department",
        foreign_keys="Department.manager_id",
        back_populates="manager",
        passive_deletes=True,
    )
    user = relationship(
        "User",
        back_populates="employee",
        passive_deletes=True,
    )
    partner = relationship(
        "Partner",
        back_populates="employee",
        passive_deletes=True,
    )
    onboarding_checklist = relationship(
        "OnboardingChecklist",
        back_populates="employee",
        uselist=False,
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "employee_number",
            name="uq_employee_number_per_company",
        ),
        UniqueConstraint("user_id", name="uq_employee_user_id"),
        Index("ix_employees_company_status", "company_id", "status"),
        Index("ix_employees_company_department", "company_id", "department_id"),
    )


# Register Employee as Chatter-enabled. Chatter endpoints for res_model="employees"
# inherit the "hr_employees" app RBAC — a user who can read an employee can read its
# thread, and one who can update employees can post to it.
register_chatter_model(Employee, app_name="hr_employees", title_field="work_email")


# ── Leave / PTO ──────────────────────────────────────────────────────────────────
# Minimal date-ranged leave record — a Sprint 4 (Facility ERP-514) prerequisite so
# personnel-assignment checks have real approved leave to query against. Gated by
# the pre-existing "hr_time_off" app (see permissions.py); no approval-workflow
# automation or notifications here — that's a future Time Off module.


class LeaveStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    cancelled = "cancelled"


class EmployeeLeave(BaseModel):
    __tablename__ = "hr_employee_leaves"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    leave_type = Column(String(64), nullable=True)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    status = Column(
        Enum(LeaveStatus, name="hr_leave_status", native_enum=True),
        nullable=False,
        default=LeaveStatus.pending,
    )
    notes = Column(Text, nullable=True)

    employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint(
            "end_date >= start_date", name="ck_hr_employee_leaves_end_after_start"
        ),
        Index(
            "ix_hr_employee_leaves_company_employee_status",
            "company_id",
            "employee_id",
            "status",
        ),
    )


class HrOrgChartData(BaseModel):
    __tablename__ = "hr_org_chart_data"

    # Serialized DHTMLX records arrays (nodes + connection edges) per variant.
    # One row per company (enforced by unique constraint on company_id).
    data = Column(JSON, nullable=True)  # standard (no images)
    data_img = Column(JSON, nullable=True)  # with images (img-card nodes)
    redacted_data = Column(JSON, nullable=True)  # job title only, no names
    job_data = Column(JSON, nullable=True)  # job function chart
    # "manual" draws the saved layouts above; "rules" ignores them and lays
    # the live chart out from layout_rules (core/org_chart_layout.py), so a
    # switch back to manual finds the hand-arranged layouts untouched.
    layout_mode = Column(String(16), nullable=False, server_default="manual")
    layout_rules = Column(JSON, nullable=True)

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_hr_org_chart_data_company"),
    )


class HrOrgChartSignature(BaseModel):
    """Current sign-off state for the HR org chart, one row per company.

    Unsigned/invalidated = signed_by_id/signed_at/signature are all NULL. Wiped
    whenever Employee.manager_id changes (see invalidate_hr_org_chart_signature
    in services.py), which also triggers a re-sign notification email to
    whoever holds sign_org_chart on hr_employees.
    """

    __tablename__ = "hr_org_chart_signatures"

    signed_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    signed_at = Column(DateTime(timezone=True), nullable=True)
    signature = Column(Text, nullable=True)  # base64 PNG/JPEG data URL

    signed_by = relationship("User", foreign_keys=[signed_by_id])

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_hr_org_chart_signature_company"),
    )


# ── Onboarding ────────────────────────────────────────────────────────────────


class OnboardingPhase(str, enum.Enum):
    pre_arrival = "pre_arrival"
    day_one = "day_one"
    first_week = "first_week"
    first_month = "first_month"


class OnboardingStatus(str, enum.Enum):
    in_progress = "in_progress"
    completed = "completed"
    cancelled = "cancelled"


class OnboardingTemplate(BaseModel):
    __tablename__ = "hr_onboarding_templates"

    name = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)
    is_default = Column(Boolean, nullable=False, default=False)

    tasks = relationship(
        "OnboardingTemplateTask",
        back_populates="template",
        passive_deletes=True,
        order_by="OnboardingTemplateTask.sort_order",
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_hr_onboarding_template_name_per_company"
        ),
    )


class OnboardingTemplateTask(BaseModel):
    __tablename__ = "hr_onboarding_template_tasks"

    template_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_onboarding_templates.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    phase = Column(
        Enum(OnboardingPhase, name="onboarding_phase", native_enum=True),
        nullable=False,
        default=OnboardingPhase.day_one,
    )
    sort_order = Column(Integer, nullable=False, default=0)
    assigned_to = Column(String(16), nullable=False, default="any")

    template = relationship(
        "OnboardingTemplate",
        back_populates="tasks",
        passive_deletes=True,
    )


class OnboardingChecklist(BaseModel):
    __tablename__ = "hr_onboarding_checklists"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    template_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_onboarding_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    status = Column(
        Enum(OnboardingStatus, name="onboarding_status", native_enum=True),
        nullable=False,
        default=OnboardingStatus.in_progress,
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)

    employee = relationship(
        "Employee",
        back_populates="onboarding_checklist",
        passive_deletes=True,
    )
    tasks = relationship(
        "OnboardingChecklistTask",
        back_populates="checklist",
        passive_deletes=True,
        order_by="(OnboardingChecklistTask.phase, OnboardingChecklistTask.sort_order)",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "employee_id", name="uq_hr_onboarding_checklist_per_employee"
        ),
    )


class OnboardingChecklistTask(BaseModel):
    __tablename__ = "hr_onboarding_checklist_tasks"

    checklist_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_onboarding_checklists.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    phase = Column(
        Enum(OnboardingPhase, name="onboarding_phase", native_enum=True),
        nullable=False,
        default=OnboardingPhase.day_one,
    )
    sort_order = Column(Integer, nullable=False, default=0)
    assigned_to = Column(String(16), nullable=False, default="any")

    is_completed = Column(Boolean, nullable=False, default=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    completed_by_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    checklist = relationship(
        "OnboardingChecklist",
        back_populates="tasks",
        passive_deletes=True,
    )


# ── Hands-On Training ────────────────────────────────────────────────────────────
# Ported from the Odoo `hr.handson` model. A hands-on training record captures an
# employee's competency on a specific skill × species, routed through two
# independent approval tracks (Perform and Train) and backed by practice sessions.


class ApprovalState(str, enum.Enum):
    submitted = "submitted"
    approved = "approved"
    rejected = "rejected"


class HandsOnRecord(BaseModel):
    __tablename__ = "hr_handson_records"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # RESTRICT (not the usual SET NULL): a compliance training record must never
    # silently lose the skill/species it certifies, so a referenced catalog row
    # cannot be deleted while records point at it.
    skill_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_training_skills.id", ondelete="RESTRICT"),
        nullable=False,
    )
    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_species.id", ondelete="RESTRICT"),
        nullable=False,
    )
    trainer_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    description = Column(Text, nullable=True)

    # Perform competency track
    state_perform = Column(
        Enum(ApprovalState, name="approval_state", native_enum=True),
        nullable=False,
        default=ApprovalState.submitted,
    )
    date_signed_perform = Column(Date, nullable=True)
    approver_perform_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Train competency track
    state_train = Column(
        Enum(ApprovalState, name="approval_state", native_enum=True),
        nullable=False,
        default=ApprovalState.submitted,
    )
    date_signed_train = Column(Date, nullable=True)
    approver_train_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Notify-trainer state (the Odoo `sent` flag)
    sent = Column(Boolean, nullable=False, default=False)
    sent_at = Column(DateTime(timezone=True), nullable=True)

    employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )
    skill = relationship("TrainingSkill", foreign_keys=[skill_id])
    species = relationship("Species", foreign_keys=[species_id])
    trainer = relationship("User", foreign_keys=[trainer_id])
    approver_perform = relationship("User", foreign_keys=[approver_perform_id])
    approver_train = relationship("User", foreign_keys=[approver_train_id])
    practices = relationship(
        "HandsOnPractice",
        back_populates="record",
        passive_deletes=True,
        cascade="all, delete-orphan",
        order_by="HandsOnPractice.practiced_on",
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "employee_id",
            "skill_id",
            "species_id",
            name="uq_handson_employee_skill_species",
        ),
        Index("ix_handson_company_employee", "company_id", "employee_id"),
    )


class HandsOnPractice(BaseModel):
    __tablename__ = "hr_handson_practices"

    handson_record_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_handson_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    practiced_on = Column(Date, nullable=True)
    comment = Column(Text, nullable=True)

    record = relationship(
        "HandsOnRecord",
        back_populates="practices",
        passive_deletes=True,
    )


# ── Training Sessions Attended ───────────────────────────────────────────────────
# Ported from the Odoo `hr.classroom_session` model. A per-employee log of training
# sessions attended (e.g. a vendor-led course), reviewed ("approved") by a proctor.
# Unlike hands-on, the trainer is free text (a vendor/instructor name, not a user)
# and there is a single review track rather than dual Perform/Train approvals.


class ClassroomSession(BaseModel):
    __tablename__ = "hr_classroom_sessions"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # RESTRICT (not the usual SET NULL): a compliance attendance record must never
    # silently lose the training it references, so a referenced catalog row cannot
    # be deleted while sessions point at it.
    training_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_trainings.id", ondelete="RESTRICT"),
        nullable=False,
    )
    date_attended = Column(Date, nullable=True)
    # Free text (e.g. "Stericycle") — the instructor/vendor, NOT a system user.
    trainer_name = Column(String(255), nullable=True)

    # Single review track ("Reviewed" = approved). Reuses the hands-on enum.
    state = Column(
        Enum(ApprovalState, name="approval_state", native_enum=True),
        nullable=False,
        default=ApprovalState.submitted,
    )
    # The proctor who reviewed the session.
    reviewer_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )
    training = relationship("Training", foreign_keys=[training_id])
    reviewer = relationship("User", foreign_keys=[reviewer_id])

    __table_args__ = (
        # No unique constraint — Odoo allows attending the same training repeatedly.
        Index("ix_classroom_company_employee", "company_id", "employee_id"),
    )


# ── Curriculum Vitae ─────────────────────────────────────────────────────────────
# Ported from the Odoo `hr_extra_tabs` CV tab. A per-employee CV is a set of ordered
# sections (experience, education, professional organisations, publications, external
# courses) edited as one document and signed via the generic dual e-signature core
# (document_type='cv'). Dates are free text (e.g. "2015", "Jan 2015") to match Odoo.


class CvExperience(BaseModel):
    __tablename__ = "hr_cv_experiences"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    company_name = Column(String(255), nullable=True)
    location = Column(String(255), nullable=True)
    job_position = Column(String(255), nullable=True)
    date_from = Column(String(64), nullable=True)  # free text ("From")
    date_to = Column(String(64), nullable=True)  # free text ("To")
    sequence = Column(Integer, nullable=False, default=0)

    employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )
    roles = relationship(
        "CvExperienceRole",
        back_populates="experience",
        passive_deletes=True,
        cascade="all, delete-orphan",
        order_by="CvExperienceRole.sequence",
    )

    __table_args__ = (
        Index("ix_cv_experience_company_employee", "company_id", "employee_id"),
    )


class CvExperienceRole(BaseModel):
    __tablename__ = "hr_cv_experience_roles"

    cv_experience_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_cv_experiences.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(Text, nullable=True)
    sequence = Column(Integer, nullable=False, default=0)

    experience = relationship(
        "CvExperience", back_populates="roles", passive_deletes=True
    )


class CvEducation(BaseModel):
    __tablename__ = "hr_cv_educations"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    certificate = Column(String(255), nullable=True)  # Degree/Certificate
    institution = Column(String(255), nullable=True)
    year = Column(String(64), nullable=True)  # free text ("Year")
    sequence = Column(Integer, nullable=False, default=0)

    employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )

    __table_args__ = (
        Index("ix_cv_education_company_employee", "company_id", "employee_id"),
    )


class CvProfessionalOrg(BaseModel):
    __tablename__ = "hr_cv_professional_orgs"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=True)
    sequence = Column(Integer, nullable=False, default=0)

    employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )

    __table_args__ = (
        Index("ix_cv_prof_org_company_employee", "company_id", "employee_id"),
    )


class CvPublication(BaseModel):
    __tablename__ = "hr_cv_publications"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(Text, nullable=True)  # Publications / Presentations
    sequence = Column(Integer, nullable=False, default=0)

    employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )

    __table_args__ = (
        Index("ix_cv_publication_company_employee", "company_id", "employee_id"),
    )


class CvCourse(BaseModel):
    __tablename__ = "hr_cv_courses"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(Text, nullable=True)  # External Courses / Meetings Attended
    sequence = Column(Integer, nullable=False, default=0)

    employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )

    __table_args__ = (
        Index("ix_cv_course_company_employee", "company_id", "employee_id"),
    )


# ── SOP Reading ──────────────────────────────────────────────────────────────────
# Ported from the Odoo `hr_extra_tabs` SOP Reading tab. A per-employee log of SOPs
# the employee has read (free-text reference + title + date), signed as one document
# via the generic dual e-signature core (document_type='sop'). The source list comes
# from an external SOP_tracker module in Odoo; here it is captured directly.


class SopReading(BaseModel):
    __tablename__ = "hr_sop_readings"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sop_reference = Column(String(255), nullable=False)  # e.g. "SOP-001"
    sop_title = Column(String(255), nullable=True)
    date_read = Column(Date, nullable=True)

    employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )

    __table_args__ = (
        Index("ix_sop_reading_company_employee", "company_id", "employee_id"),
    )


# ── Curriculum ───────────────────────────────────────────────────────────────────
# Ported from the Odoo `hr_extra_tabs` Curriculum tab. A per-employee competency
# curriculum: one record per training skill, routed through the same two independent
# approval tracks as Hands-On (Perform and Train), with training-session child rows.
# Signed per employee via the generic dual e-signature core (document_type='curriculum').


class CurriculumRecord(BaseModel):
    __tablename__ = "hr_curriculum_records"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # RESTRICT: a compliance curriculum record must never silently lose the skill
    # it certifies. Curriculum has its own skill catalog, distinct from hands-on's.
    skill_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_curriculum_skills.id", ondelete="RESTRICT"),
        nullable=False,
    )
    trainer_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    description = Column(Text, nullable=True)

    # Perform competency track
    state_perform = Column(
        Enum(ApprovalState, name="approval_state", native_enum=True),
        nullable=False,
        default=ApprovalState.submitted,
    )
    date_signed_perform = Column(Date, nullable=True)
    approver_perform_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Train competency track
    state_train = Column(
        Enum(ApprovalState, name="approval_state", native_enum=True),
        nullable=False,
        default=ApprovalState.submitted,
    )
    date_signed_train = Column(Date, nullable=True)
    approver_train_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Notify-trainer state (the Odoo `sent` flag)
    sent = Column(Boolean, nullable=False, default=False)
    sent_at = Column(DateTime(timezone=True), nullable=True)

    employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )
    skill = relationship("CurriculumSkill", foreign_keys=[skill_id])
    trainer = relationship("User", foreign_keys=[trainer_id])
    approver_perform = relationship("User", foreign_keys=[approver_perform_id])
    approver_train = relationship("User", foreign_keys=[approver_train_id])
    sessions = relationship(
        "CurriculumSession",
        back_populates="record",
        passive_deletes=True,
        cascade="all, delete-orphan",
        order_by="CurriculumSession.session_date",
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "employee_id",
            "skill_id",
            name="uq_curriculum_employee_skill",
        ),
        Index("ix_curriculum_company_employee", "company_id", "employee_id"),
    )


class CurriculumSession(BaseModel):
    __tablename__ = "hr_curriculum_sessions"

    curriculum_record_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_curriculum_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_date = Column(Date, nullable=True)
    comment = Column(Text, nullable=True)

    record = relationship(
        "CurriculumRecord",
        back_populates="sessions",
        passive_deletes=True,
    )


# ── Document sign-off & version history (21 CFR Part 11) ─────────────────────────
# A generic, reusable dual e-signature layer: the employee signs, then an approver
# re-authenticates and signs, producing an immutable versioned audit snapshot.
# Hands-on training is the first consumer; CV, training sessions, job descriptions,
# SOP reading and curriculum reuse these tables unchanged (keyed by document_type).


class DocumentType(str, enum.Enum):
    handson = "handson"
    cv = "cv"
    session = "session"
    job_description = "job_description"
    sop = "sop"
    curriculum = "curriculum"


class HrSignableDocument(BaseModel):
    """Mutable, current signing state for one (document_type, source_record).

    `source_record_id` is a soft pointer (not an FK) to the content row being
    signed — its table varies by document_type, so it cannot be a single FK.
    """

    __tablename__ = "hr_signable_documents"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_type = Column(
        Enum(DocumentType, name="document_type", native_enum=True),
        nullable=False,
        index=True,
    )
    source_record_id = Column(UUID(as_uuid=True), nullable=False)

    # Employee side
    employee_signed_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    employee_signed_date = Column(DateTime(timezone=True), nullable=True)
    employee_signature = Column(Text, nullable=True)  # base64 PNG/JPEG data URL

    # Approver side. For document_type in (handson, curriculum) this is the
    # Perform-track approver's signature; a second, independent Train-track
    # signature lives in approver_train_*. Every other document_type has no
    # track concept and this remains its one and only approver signature.
    approver_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approver_signed_date = Column(DateTime(timezone=True), nullable=True)
    approver_signature = Column(Text, nullable=True)

    # Train-track approver's signature (handson/curriculum only).
    approver_train_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approver_train_signed_date = Column(DateTime(timezone=True), nullable=True)
    approver_train_signature = Column(Text, nullable=True)

    # One ID per signing, printed under the signature on the PDF (DocuSign
    # style) so a printed signature can be traced back to this row. The three
    # signatures share one row here, so unlike sop_signatures / qadm_signature
    # they have no row id of their own. Never set by hand: the listener below
    # issues a new one whenever the matching *_signature column is written and
    # clears it when the signature is cleared.
    employee_signature_uuid = Column(UUID(as_uuid=True), nullable=True)
    approver_signature_uuid = Column(UUID(as_uuid=True), nullable=True)
    approver_train_signature_uuid = Column(UUID(as_uuid=True), nullable=True)

    # Compliance flags (Odoo is_updated / new_appr_reqired)
    is_updated = Column(Boolean, nullable=False, default=True)
    approval_required = Column(Boolean, nullable=False, default=True)

    # "<version>:<sha256>" of what the document printed when the employee
    # signed (services._content_fingerprint). A mismatch when the document is
    # next shown, printed or approved voids its signatures — this catches
    # content written outside HR (SOP readings) that no HR edit hook sees.
    content_fingerprint = Column(String(80), nullable=True)

    employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )
    employee_signed_by = relationship("User", foreign_keys=[employee_signed_by_id])
    approver = relationship("User", foreign_keys=[approver_id])
    approver_train = relationship("User", foreign_keys=[approver_train_id])

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "document_type",
            "source_record_id",
            name="uq_signable_doc_source",
        ),
        Index(
            "ix_signable_doc_employee_type",
            "company_id",
            "employee_id",
            "document_type",
        ),
    )


def _issue_signature_uuid(uuid_attr: str):
    def _on_set(target, value, _oldvalue, _initiator):
        setattr(target, uuid_attr, uuid.uuid4() if value else None)

    return _on_set


# Every writer of a signature (signing, re-signing, voiding, the Odoo import
# scripts) gets a fresh ID without having to remember to set one.
for _sig_attr in ("employee", "approver", "approver_train"):
    event.listen(
        getattr(HrSignableDocument, f"{_sig_attr}_signature"),
        "set",
        _issue_signature_uuid(f"{_sig_attr}_signature_uuid"),
    )


class HrDocumentHistory(BaseModel):
    """Immutable, append-only audit snapshot — one row per approver signature.

    Never updated or deleted. Employee/user FKs use SET NULL so the audit trail
    survives employee or user deletion. The PDF columns are populated later
    (Phase 5) and stay null until then.
    """

    __tablename__ = "hr_document_history"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    document_type = Column(
        Enum(DocumentType, name="document_type", native_enum=True),
        nullable=False,
        index=True,
    )
    source_record_id = Column(UUID(as_uuid=True), nullable=False)
    version_number = Column(Integer, nullable=False)

    signed_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    signed_date = Column(DateTime(timezone=True), nullable=True)
    approved_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approval_date = Column(DateTime(timezone=True), nullable=True)
    # Which approval track this snapshot belongs to ("perform" | "train"), for
    # document types with independent Perform/Train approver signatures
    # (handson, curriculum). Null for every other document type, and for
    # history rows predating the Perform/Train signature split.
    track = Column(String(16), nullable=True)

    # PDF snapshot. The signed PDF is generated once at approval time and stored
    # as bytes in the DB (a small one-page compliance artifact that must travel
    # with the immutable audit row). pdf_storage_path is reserved for a future
    # filesystem/object-store backend.
    pdf_filename = Column(String(255), nullable=True)
    pdf_storage_path = Column(String(512), nullable=True)
    pdf_data = Column(LargeBinary, nullable=True)
    pdf_checksum = Column(String(64), nullable=True)  # SHA-256 hex

    signed_by = relationship("User", foreign_keys=[signed_by_id])
    approved_by = relationship("User", foreign_keys=[approved_by_id])

    @property
    def has_pdf(self) -> bool:
        return self.pdf_data is not None

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "document_type",
            "source_record_id",
            "version_number",
            name="uq_doc_history_version",
        ),
        Index(
            "ix_doc_history_employee_type",
            "company_id",
            "employee_id",
            "document_type",
        ),
    )
