"""Admissions tables (``adm_*``).

``adm_settings``      one row per company: whether applications are open,
                      for which intake, and what the form asks for.
``adm_applications``  one application: the child, the guardians (as they
                      were typed, kept as JSON until the child is enrolled
                      and they become contacts), where it stands, and the
                      student it became.
``adm_documents``     a file sent with an application. Stored like every
                      upload; read only through signed-in routes. On
                      enrolling they become the student's attachments.
"""

import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.db import register_constraint_message
from core.model import BaseModel

# Column lengths, shared with the schemas (CB-10). The child's and the
# guardians' fields match School's, so enrolling never has to cut a value.
NAME_PART_LEN = 100
PERSON_LEN = 255
PHONE_LEN = 32
EMAIL_LEN = 254
ADDRESS_LEN = 255
CITY_LEN = 100
SCHOOL_LEN = 200
NOTES_LEN = 5000
INTAKE_LEN = 100
INSTRUCTIONS_LEN = 4000
DECLARATION_LEN = 2000
DOC_KEY_LEN = 40
DOC_LABEL_LEN = 120
REFERENCE_LEN = 32
DECISION_NOTE_LEN = 1000


class ApplicationStatus(str, enum.Enum):
    submitted = "submitted"
    under_review = "under_review"
    offered = "offered"
    waitlisted = "waitlisted"
    declined = "declined"
    withdrawn = "withdrawn"
    enrolled = "enrolled"


class FeeState(str, enum.Enum):
    """The application fee (Phase 10)."""

    not_required = "not_required"
    unpaid = "unpaid"
    paid = "paid"
    waived = "waived"


FEE_STATE_LABELS = {
    "not_required": "No fee",
    "unpaid": "Unpaid",
    "paid": "Paid",
    "waived": "Waived",
}


class ApplicationSource(str, enum.Enum):
    online = "online"  # sent from the public site
    office = "office"  # entered by staff


class AdmSettings(BaseModel):
    __tablename__ = "adm_settings"

    #: The switch. Even when on, the dates below must include today.
    is_open = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    #: What the family is applying for, in the school's words: "2027/28".
    intake_label = Column(String(INTAKE_LEN), nullable=True)
    #: The year a place is for; the classes offered when enrolling.
    academic_year_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_academic_years.id", ondelete="SET NULL"),
        nullable=True,
    )
    opens_on = Column(Date, nullable=True)
    closes_on = Column(Date, nullable=True)
    #: Grade level ids (strings) applications are taken for; empty = every
    #: active level.
    grade_level_ids = Column(JSONB, nullable=False, default=list, server_default="[]")
    instructions = Column(Text, nullable=True)
    declaration = Column(Text, nullable=True)
    #: ``[{key, label, required}]``: the documents the form asks for.
    documents = Column(JSONB, nullable=False, default=list, server_default="[]")
    #: Who is told about a new application (when that email kind is on).
    notify_emails = Column(JSONB, nullable=False, default=list, server_default="[]")
    #: Charged to each application sent from the website, paid online from
    #: the family's status page (Phase 10). Blank or 0: no fee.
    application_fee = Column(Numeric(12, 2), nullable=True)
    #: Where a paid fee is booked.
    fee_income_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: True: an unpaid fee keeps an application from review and decisions.
    fee_before_review = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_adm_settings_company"),
        CheckConstraint(
            "application_fee IS NULL OR (application_fee >= 0 "
            "AND application_fee <= 9999999999.99)",
            name="ck_adm_settings_fee",
        ),
        CheckConstraint(
            "closes_on IS NULL OR opens_on IS NULL OR closes_on >= opens_on",
            name="ck_adm_settings_dates",
        ),
    )


class AdmApplication(Chattered, BaseModel):
    __tablename__ = "adm_applications"
    __chatter_model__ = "adm_applications"

    reference = Column(String(REFERENCE_LEN), nullable=False)
    status = Column(
        Enum(ApplicationStatus, name="adm_application_status", native_enum=True),
        nullable=False,
        default=ApplicationStatus.submitted,
        server_default=ApplicationStatus.submitted.value,
        index=True,
    )
    source = Column(
        Enum(ApplicationSource, name="adm_application_source", native_enum=True),
        nullable=False,
        default=ApplicationSource.online,
        server_default=ApplicationSource.online.value,
    )
    intake_label = Column(String(INTAKE_LEN), nullable=True)
    academic_year_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_academic_years.id", ondelete="SET NULL"),
        nullable=True,
    )
    grade_level_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_grade_levels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # The child.
    first_name = Column(String(NAME_PART_LEN), nullable=False)
    middle_name = Column(String(NAME_PART_LEN), nullable=True)
    last_name = Column(String(NAME_PART_LEN), nullable=False)
    #: ``male`` / ``female``, as School's own enum has it.
    gender = Column(String(10), nullable=True)
    date_of_birth = Column(Date, nullable=False)
    previous_school = Column(String(SCHOOL_LEN), nullable=True)
    address = Column(String(ADDRESS_LEN), nullable=True)
    city = Column(String(CITY_LEN), nullable=True)
    medical_notes = Column(Text, nullable=True)

    #: One or two guardians as typed: ``[{name, relationship, phone, email,
    #: address, occupation}]``. The first is the one the school writes to.
    guardians = Column(JSONB, nullable=False, default=list, server_default="[]")
    #: The first guardian's name and contact, copied out for search, the
    #: list, and emails.
    guardian_name = Column(String(PERSON_LEN), nullable=True)
    contact_email = Column(String(EMAIL_LEN), nullable=True)
    contact_phone = Column(String(PHONE_LEN), nullable=True)

    #: Who ticked the declaration, and when. Empty for an application the
    #: office entered from a paper form.
    declared_by = Column(String(PERSON_LEN), nullable=True)
    declared_at = Column(DateTime(timezone=True), nullable=True)

    #: Staff's own notes; never shown to the family.
    notes = Column(Text, nullable=True)
    #: What the family is told with the latest decision.
    decision_note = Column(String(DECISION_NOTE_LEN), nullable=True)
    decided_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at = Column(DateTime(timezone=True), nullable=True)
    status_changed_at = Column(DateTime(timezone=True), nullable=True)

    #: The student this application became.
    student_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_students.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    #: The secret half of the family's status link. Never listed to staff.
    access_token = Column(String(64), nullable=False)
    #: The application fee, as it stood when the application was sent.
    fee_state = Column(
        Enum(FeeState, name="adm_fee_state", native_enum=True),
        nullable=False,
        default=FeeState.not_required,
        server_default=FeeState.not_required.value,
    )
    fee_amount = Column(Numeric(12, 2), nullable=True)
    fee_paid_at = Column(DateTime(timezone=True), nullable=True)
    #: The online payment that paid it.
    fee_transaction_id = Column(
        UUID(as_uuid=True),
        ForeignKey("opay_transactions.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: The entry booking it: Dr clearing / Cr application fees.
    fee_move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )
    fee_waived_reason = Column(String(DECISION_NOTE_LEN), nullable=True)
    created_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    grade_level = relationship("SchGradeLevel", lazy="joined")
    documents = relationship(
        "AdmDocument",
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="AdmDocument.created_at",
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "reference", name="uq_adm_applications_reference"
        ),
        Index("ix_adm_applications_company_created", "company_id", "created_at"),
        Index("ix_adm_applications_child", "company_id", "last_name", "date_of_birth"),
    )

    @property
    def child_name(self) -> str:
        return " ".join(
            p for p in (self.first_name, self.middle_name, self.last_name) if p
        )

    @property
    def title(self) -> str:
        return f"{self.reference} {self.child_name}"


register_chatter_model(
    AdmApplication, app_name="admissions", title_field="title", label="Application"
)
register_constraint_message(
    "uq_adm_applications_reference",
    "An application with this reference already exists.",
)


class AdmDocument(BaseModel):
    __tablename__ = "adm_documents"

    application_id = Column(
        UUID(as_uuid=True),
        ForeignKey("adm_applications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #: Which of the documents asked for this is; ``other`` for an extra one.
    doc_key = Column(String(DOC_KEY_LEN), nullable=False)
    label = Column(String(DOC_LABEL_LEN), nullable=False)
    file_name = Column(String(255), nullable=False)
    mime_type = Column(String(100), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    storage_backend = Column(String(10), nullable=False)
    storage_key = Column(String(512), nullable=False)
    uploaded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    application = relationship("AdmApplication", back_populates="documents")
