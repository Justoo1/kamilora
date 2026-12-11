import enum

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel

# Rebuilt from the Odoo `consultant_management` module. Consultants are kept as a
# standalone entity (not `hr.employee`) — they may optionally report to an HR
# employee (`manager_id`) and/or be engaged through a vendor/agency (`partner_id`),
# but nothing here reads or writes HR employee records.


class ConsultantStatus(str, enum.Enum):
    onboarding = "onboarding"
    active = "active"
    on_leave = "on_leave"
    contract_ended = "contract_ended"
    terminated = "terminated"


class Consultant(Chattered, BaseModel):
    __tablename__ = "consultants"

    __chatter_model__ = "consultants"
    # No automatic field tracking: services.py writes one audit entry per save
    # covering every field, CV line and tag change, with display labels rather
    # than enum codes (see services._record_audit). Tracking here as well would
    # log each manager/status change twice.
    __chatter_track__ = {}

    name = Column(String(255), nullable=False, index=True)
    work_email = Column(String(255), nullable=True)
    work_phone = Column(String(64), nullable=True)
    job_title = Column(String(255), nullable=True)

    # A consultant reports to exactly one of these two — an HR employee
    # (matching the old module's `parent_id -> hr.employee`) or another
    # consultant (e.g. a lead/senior consultant managing a small team).
    # Mutual exclusivity is enforced both at the DB level (CheckConstraint
    # below) and in the service layer (see _validate_manager_id /
    # _validate_consultant_manager_id in services.py).
    manager_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    consultant_manager_id = Column(
        UUID(as_uuid=True),
        ForeignKey("consultants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Optional link to a vendor/staffing-agency Partner record.
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    hourly_rate = Column(Float, nullable=True)
    daily_rate = Column(Float, nullable=True)
    currency = Column(String(3), nullable=False, default="USD")
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)

    status = Column(
        Enum(ConsultantStatus, name="consultant_status", native_enum=True),
        nullable=False,
        default=ConsultantStatus.onboarding,
    )
    notes = Column(Text, nullable=True)

    # Optional links to the same person elsewhere in the system — their user
    # account and/or HR employee record. Their photo is the consultant's photo
    # (see `photo`); one consultant per user and per employee (services.py).
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # A photo uploaded on the consultant itself (public URL) — only offered,
    # and only shown, when neither link supplies one.
    photo_upload = Column(String(2048), nullable=True)

    manager = relationship("Employee", foreign_keys=[manager_id], passive_deletes=True)
    linked_user = relationship("User", foreign_keys=[user_id])
    linked_employee = relationship(
        "Employee", foreign_keys=[employee_id], passive_deletes=True
    )
    consultant_manager = relationship(
        "Consultant",
        remote_side="Consultant.id",
        foreign_keys=[consultant_manager_id],
        back_populates="direct_consultant_reports",
        passive_deletes=True,
    )
    direct_consultant_reports = relationship(
        "Consultant",
        foreign_keys=[consultant_manager_id],
        back_populates="consultant_manager",
        passive_deletes=True,
    )
    partner = relationship("Partner", foreign_keys=[partner_id], passive_deletes=True)
    tags = relationship(
        "ConsultantTag",
        secondary="consultant_tag_links",
        back_populates="consultants",
        passive_deletes=True,
    )
    experience = relationship(
        "ConsultantCvExperience",
        back_populates="consultant",
        passive_deletes=True,
        cascade="all, delete-orphan",
        order_by="ConsultantCvExperience.sequence",
    )
    education = relationship(
        "ConsultantCvEducation",
        back_populates="consultant",
        passive_deletes=True,
        cascade="all, delete-orphan",
        order_by="ConsultantCvEducation.sequence",
    )
    professional_orgs = relationship(
        "ConsultantCvProfessionalOrg",
        back_populates="consultant",
        passive_deletes=True,
        cascade="all, delete-orphan",
        order_by="ConsultantCvProfessionalOrg.sequence",
    )
    publications = relationship(
        "ConsultantCvPublication",
        back_populates="consultant",
        passive_deletes=True,
        cascade="all, delete-orphan",
        order_by="ConsultantCvPublication.sequence",
    )
    courses = relationship(
        "ConsultantCvCourse",
        back_populates="consultant",
        passive_deletes=True,
        cascade="all, delete-orphan",
        order_by="ConsultantCvCourse.sequence",
    )

    # ── Photo ───────────────────────────────────────────────────────────────
    # Linked user's profile picture, else the linked employee's photo (their
    # own, else their user account's), else the one uploaded here.

    @property
    def linked_photo(self) -> str | None:
        user = self.linked_user
        if user is not None and user.profile is not None and user.profile.picture:
            return user.profile.picture
        emp = self.linked_employee
        if emp is not None:
            if emp.avatar:
                return emp.avatar
            if emp.user is not None and emp.user.profile is not None:
                return emp.user.profile.picture or None
        return None

    @property
    def photo(self) -> str | None:
        return self.linked_photo or self.photo_upload or None

    @property
    def photo_source(self) -> str | None:
        """ "user" | "employee" | "upload" | None — where `photo` comes from."""
        user = self.linked_user
        if user is not None and user.profile is not None and user.profile.picture:
            return "user"
        if self.linked_photo:
            return "employee"
        return "upload" if self.photo_upload else None

    @property
    def linked_user_ref(self) -> dict | None:
        user = self.linked_user
        if user is None:
            return None
        name = (user.profile.full_name if user.profile else None) or user.email
        return {"id": user.id, "name": name, "email": user.email}

    @property
    def linked_employee_ref(self) -> dict | None:
        emp = self.linked_employee
        if emp is None:
            return None
        name = (emp.preferred_name or f"{emp.first_name} {emp.last_name}").strip()
        return {"id": emp.id, "name": name, "job_title": emp.job_title}

    __table_args__ = (
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name="ck_consultant_end_after_start",
        ),
        CheckConstraint(
            "manager_id IS NULL OR consultant_manager_id IS NULL",
            name="ck_consultant_single_manager_type",
        ),
        Index("ix_consultants_company_status", "company_id", "status"),
        Index("ix_consultants_company_manager", "company_id", "manager_id"),
        Index(
            "ix_consultants_company_consultant_manager",
            "company_id",
            "consultant_manager_id",
        ),
    )


register_chatter_model(Consultant, app_name="consultant_management", title_field="name")


class ConsultantCvExperience(BaseModel):
    __tablename__ = "consultant_cv_experiences"

    consultant_id = Column(
        UUID(as_uuid=True),
        ForeignKey("consultants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    company_name = Column(String(255), nullable=True)
    location = Column(String(255), nullable=True)
    job_position = Column(String(255), nullable=True)
    date_from = Column(String(64), nullable=True)  # free text ("Jan 2020")
    date_to = Column(String(64), nullable=True)  # free text ("Present")
    description = Column(Text, nullable=True)
    sequence = Column(Integer, nullable=False, default=0)

    consultant = relationship(
        "Consultant", back_populates="experience", passive_deletes=True
    )

    __table_args__ = (
        Index(
            "ix_consultant_cv_experience_company_consultant",
            "company_id",
            "consultant_id",
        ),
    )


class ConsultantCvEducation(BaseModel):
    __tablename__ = "consultant_cv_educations"

    consultant_id = Column(
        UUID(as_uuid=True),
        ForeignKey("consultants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    certificate = Column(String(255), nullable=True)  # Degree/Certificate
    institution = Column(String(255), nullable=True)
    year = Column(String(64), nullable=True)  # free text
    sequence = Column(Integer, nullable=False, default=0)

    consultant = relationship(
        "Consultant", back_populates="education", passive_deletes=True
    )

    __table_args__ = (
        Index(
            "ix_consultant_cv_education_company_consultant",
            "company_id",
            "consultant_id",
        ),
    )


class ConsultantCvProfessionalOrg(BaseModel):
    __tablename__ = "consultant_cv_professional_orgs"

    consultant_id = Column(
        UUID(as_uuid=True),
        ForeignKey("consultants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=True)
    sequence = Column(Integer, nullable=False, default=0)

    consultant = relationship(
        "Consultant", back_populates="professional_orgs", passive_deletes=True
    )

    __table_args__ = (
        Index(
            "ix_consultant_cv_prof_org_company_consultant",
            "company_id",
            "consultant_id",
        ),
    )


class ConsultantCvPublication(BaseModel):
    __tablename__ = "consultant_cv_publications"

    consultant_id = Column(
        UUID(as_uuid=True),
        ForeignKey("consultants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(Text, nullable=True)  # Publication / Presentation
    sequence = Column(Integer, nullable=False, default=0)

    consultant = relationship(
        "Consultant", back_populates="publications", passive_deletes=True
    )

    __table_args__ = (
        Index(
            "ix_consultant_cv_publication_company_consultant",
            "company_id",
            "consultant_id",
        ),
    )


class ConsultantCvCourse(BaseModel):
    __tablename__ = "consultant_cv_courses"

    consultant_id = Column(
        UUID(as_uuid=True),
        ForeignKey("consultants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(Text, nullable=True)  # External Course / Meeting Attended
    sequence = Column(Integer, nullable=False, default=0)

    consultant = relationship(
        "Consultant", back_populates="courses", passive_deletes=True
    )

    __table_args__ = (
        Index(
            "ix_consultant_cv_course_company_consultant", "company_id", "consultant_id"
        ),
    )


class ConsultantTag(BaseModel):
    __tablename__ = "consultant_tags"

    name = Column(String(64), nullable=False)
    color = Column(String(20), nullable=True)

    consultants = relationship(
        "Consultant",
        secondary="consultant_tag_links",
        back_populates="tags",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_consultant_tag_name_per_company"
        ),
    )


class ConsultantTagLink(BaseModel):
    __tablename__ = "consultant_tag_links"

    consultant_id = Column(
        UUID(as_uuid=True),
        ForeignKey("consultants.id", ondelete="CASCADE"),
        nullable=False,
    )
    tag_id = Column(
        UUID(as_uuid=True),
        ForeignKey("consultant_tags.id", ondelete="CASCADE"),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("consultant_id", "tag_id", name="uq_consultant_tag_link"),
    )


class ConsultantOrgChartData(BaseModel):
    __tablename__ = "consultant_org_chart_data"

    # Serialized DHTMLX records arrays (nodes + connection edges) per variant.
    # One row per company (enforced by unique constraint on company_id).
    data = Column(JSON, nullable=True)  # standard (no images)
    data_img = Column(JSON, nullable=True)  # with images (img-card nodes)
    redacted_data = Column(JSON, nullable=True)  # job title only, no names
    # "manual" draws the saved layouts above; "rules" ignores them and lays
    # the live chart out from layout_rules (core/org_chart_layout.py), so a
    # switch back to manual finds the hand-arranged layouts untouched.
    layout_mode = Column(String(16), nullable=False, server_default="manual")
    layout_rules = Column(JSON, nullable=True)

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_consultant_org_chart_data_company"),
    )


class ConsultantOrgChartSignature(BaseModel):
    """Current sign-off state for the consultant org chart, one row per company.

    Unsigned/invalidated = signed_by_id/signed_at/signature are all NULL. Wiped
    whenever the underlying reporting structure changes (see
    invalidate_consultant_org_chart_signature in services.py), which also
    triggers a re-sign notification email to whoever holds sign_org_chart.
    """

    __tablename__ = "consultant_org_chart_signatures"

    signed_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    signed_at = Column(DateTime(timezone=True), nullable=True)
    signature = Column(Text, nullable=True)  # base64 PNG/JPEG data URL

    signed_by = relationship("User", foreign_keys=[signed_by_id])

    __table_args__ = (
        UniqueConstraint(
            "company_id", name="uq_consultant_org_chart_signature_company"
        ),
    )
