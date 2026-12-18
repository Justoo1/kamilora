"""Request and response shapes for admissions."""

import datetime as dt
import re
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
    validate_email,
)

from api.v1.online_payments.schemas import PayerStatus
from core.validators import MAX_MONEY, FieldValueError, clean_text, normalize_name

from .models import (
    ADDRESS_LEN,
    CITY_LEN,
    DECISION_NOTE_LEN,
    DECLARATION_LEN,
    DOC_KEY_LEN,
    DOC_LABEL_LEN,
    EMAIL_LEN,
    INSTRUCTIONS_LEN,
    INTAKE_LEN,
    NAME_PART_LEN,
    NOTES_LEN,
    PERSON_LEN,
    PHONE_LEN,
    SCHOOL_LEN,
    ApplicationSource,
    ApplicationStatus,
    FeeState,
)

MAX_DOCUMENT_KINDS = 8
MAX_NOTIFY_EMAILS = 10
#: The oldest and youngest a child applying can be, as a sanity check on a
#: mistyped year, not a school's own age rule.
MAX_AGE_YEARS = 30

Gender = Literal["male", "female"]
Relationship = Literal[
    "father", "mother", "guardian", "grandparent", "sibling", "other"
]

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE = re.compile(r"^[0-9+()\-.\s]{5,32}$")
_DOC_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def _clean(value):
    """Trim a string; whitespace-only is no value at all."""
    if isinstance(value, str):
        return clean_text(value)
    return value


def clean_email(value: str | None, label: str = "Email") -> str | None:
    value = (value or "").strip().lower() or None
    if value is None:
        return None
    if len(value) > EMAIL_LEN or not _EMAIL.match(value):
        raise ValueError(f"{label} is not an email address.")
    try:
        # The same check School and Contacts make, so an address taken here
        # is never refused later, when the guardian becomes a contact.
        return validate_email(value)[1].lower()
    except ValueError as exc:
        raise ValueError(f"{label} is not an email address.") from exc


def clean_phone(value: str | None, label: str = "Phone") -> str | None:
    value = clean_text(value)
    if value is None:
        return None
    if not _PHONE.match(value) or sum(ch.isdigit() for ch in value) < 5:
        raise ValueError(f"{label} is not a phone number.")
    return value


class _In(BaseModel):
    """Request bodies: trim strings, refuse unknown fields."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def _trim(cls, value):
        return _clean(value)


class Ref(BaseModel):
    id: UUID
    name: str


class BulkIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class BulkFailure(BaseModel):
    id: UUID
    label: str
    reason: str


class BulkResult(BaseModel):
    #: How many were deleted or changed.
    done: int
    failed: list[BulkFailure] = Field(default_factory=list)


# ── Settings ──────────────────────────────────────────────────────────────────


class DocumentKind(_In):
    #: Stable name of the document; made from the label when left out.
    key: str | None = Field(default=None, max_length=DOC_KEY_LEN)
    label: str = Field(min_length=1, max_length=DOC_LABEL_LEN)
    required: bool = False

    @field_validator("key")
    @classmethod
    def _key(cls, value):
        if value is not None and not _DOC_KEY.match(value):
            raise ValueError("Key can only have lowercase letters, digits and _.")
        return value


def _document_kinds(kinds: list[DocumentKind]) -> list[DocumentKind]:
    given = {k.key for k in kinds if k.key}
    if len(given) != sum(1 for k in kinds if k.key):
        raise FieldValueError("documents", "Two documents have the same key.")
    labels: set[str] = set()
    for kind in kinds:
        label = normalize_name(kind.label) or ""
        if label.lower() in labels:
            raise FieldValueError(
                "documents",
                f"'{label}' is asked for twice. Each document needs its own name.",
            )
        labels.add(label.lower())
        kind.label = label
        if kind.key is None:
            base = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:32]
            if not base or not base[0].isalpha():
                base = f"doc_{base}".strip("_")[:32]
            key, n = base, 2
            while key in given:
                key, n = f"{base}_{n}", n + 1
            kind.key = key
            given.add(key)
    return kinds


def _emails(values: list[str]) -> list[str]:
    cleaned: list[str] = []
    for value in values:
        email = clean_email(value)
        if email and email not in cleaned:
            cleaned.append(email)
    return cleaned


class SettingsIn(_In):
    is_open: bool = False
    intake_label: str | None = Field(default=None, max_length=INTAKE_LEN)
    academic_year_id: UUID | None = None
    opens_on: dt.date | None = None
    closes_on: dt.date | None = None
    grade_level_ids: list[UUID] = Field(default_factory=list, max_length=100)
    instructions: str | None = Field(default=None, max_length=INSTRUCTIONS_LEN)
    declaration: str | None = Field(default=None, max_length=DECLARATION_LEN)
    documents: list[DocumentKind] = Field(
        default_factory=list, max_length=MAX_DOCUMENT_KINDS
    )
    notify_emails: list[str] = Field(default_factory=list, max_length=MAX_NOTIFY_EMAILS)
    #: Blank or 0: no application fee.
    application_fee: Decimal | None = Field(
        default=None, ge=0, le=MAX_MONEY, decimal_places=2
    )
    fee_income_account_id: UUID | None = None
    fee_before_review: bool = False

    @model_validator(mode="after")
    def _fee(self):
        if self.application_fee and not self.fee_income_account_id:
            raise FieldValueError(
                "fee_income_account_id",
                "Income account is required when there is an application fee.",
            )
        return self

    @field_validator("documents")
    @classmethod
    def _documents(cls, value):
        return _document_kinds(value)

    @field_validator("notify_emails")
    @classmethod
    def _notify(cls, value):
        return _emails(value)

    @field_validator("grade_level_ids")
    @classmethod
    def _levels(cls, value):
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def _dates(self):
        if self.opens_on and self.closes_on and self.closes_on < self.opens_on:
            raise FieldValueError(
                "closes_on", "Closing date must be on or after Opening date."
            )
        return self


class DocumentKindOut(BaseModel):
    key: str
    label: str
    required: bool


class SettingsOut(BaseModel):
    is_open: bool
    intake_label: str | None
    academic_year: Ref | None
    opens_on: dt.date | None
    closes_on: dt.date | None
    grade_levels: list[Ref]
    instructions: str | None
    declaration: str | None
    documents: list[DocumentKindOut]
    notify_emails: list[str]
    #: Whether a family could apply right now, and if not, why.
    accepting: bool
    not_accepting_reason: str | None
    #: Where the form is on the company's site, when it has one switched on.
    apply_url: str | None
    application_fee: float | None = None
    fee_income_account: Ref | None = None
    fee_before_review: bool = False
    #: The school takes payments online (Fees → Configuration → Online
    #: payments), so families can pay the fee from their status page.
    online_payments_ready: bool = False


class Options(BaseModel):
    """What the screens pick from."""

    grade_levels: list[Ref]
    academic_years: list[Ref]
    current_year_id: UUID | None
    #: Income accounts an application fee can be booked to.
    income_accounts: list[Ref] = []


class ClassOption(BaseModel):
    id: UUID
    name: str
    academic_year: str
    grade_level_id: UUID
    #: Places left, or None when the class has no capacity set.
    places_left: int | None


# ── Applications ──────────────────────────────────────────────────────────────


class GuardianIn(_In):
    name: str = Field(min_length=1, max_length=PERSON_LEN)
    relationship: Relationship = "guardian"
    phone: str | None = Field(default=None, max_length=PHONE_LEN)
    email: str | None = Field(default=None, max_length=EMAIL_LEN)
    address: str | None = Field(default=None, max_length=ADDRESS_LEN)
    occupation: str | None = Field(default=None, max_length=128)

    @field_validator("name")
    @classmethod
    def _name(cls, value):
        cleaned = normalize_name(value)
        if not cleaned:
            raise ValueError("Name is required.")
        return cleaned

    @field_validator("phone")
    @classmethod
    def _phone(cls, value):
        return clean_phone(value)

    @field_validator("email")
    @classmethod
    def _email(cls, value):
        return clean_email(value)


def _check_guardians(guardians: list[GuardianIn], *, need_email: bool) -> None:
    first = guardians[0]
    if need_email and not first.email:
        # The reference and every update go to this address.
        raise FieldValueError("guardians.0.email", "Email is required.")
    if not first.email and not first.phone:
        raise FieldValueError(
            "guardians.0.phone",
            "Give a phone number or an email for the first guardian.",
        )
    if len(guardians) == 2:
        a, b = (normalize_name(g.name).lower() for g in guardians)
        if a == b:
            raise FieldValueError(
                "guardians.1.name",
                "The second guardian is the same person as the first.",
            )


class _Child(_In):
    grade_level_id: UUID
    first_name: str = Field(min_length=1, max_length=NAME_PART_LEN)
    middle_name: str | None = Field(default=None, max_length=NAME_PART_LEN)
    last_name: str = Field(min_length=1, max_length=NAME_PART_LEN)
    gender: Gender | None = None
    date_of_birth: dt.date
    previous_school: str | None = Field(default=None, max_length=SCHOOL_LEN)
    address: str | None = Field(default=None, max_length=ADDRESS_LEN)
    city: str | None = Field(default=None, max_length=CITY_LEN)
    medical_notes: str | None = Field(default=None, max_length=NOTES_LEN)
    guardians: list[GuardianIn] = Field(min_length=1, max_length=2)

    @field_validator("first_name", "last_name")
    @classmethod
    def _names(cls, value):
        return normalize_name(value)


class ApplicationCreate(_Child):
    """An application the office enters by hand."""

    notes: str | None = Field(default=None, max_length=NOTES_LEN)

    @model_validator(mode="after")
    def _guardians(self):
        _check_guardians(self.guardians, need_email=False)
        return self


class PublicApplication(_Child):
    """An application sent from the public site."""

    declaration_accepted: bool = False
    #: The name the person filling the form in types under the declaration.
    declared_by: str = Field(min_length=1, max_length=PERSON_LEN)
    #: Proves the form was opened, and when (the website's spam guard).
    token: str = Field(max_length=200)
    #: Hidden from people: anything typed here marks a program.
    website: str | None = Field(default=None, max_length=200)
    turnstile_token: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def _checks(self):
        _check_guardians(self.guardians, need_email=True)
        if not self.declaration_accepted:
            raise FieldValueError(
                "declaration_accepted", "Tick the declaration to send the application."
            )
        return self


class ApplicationUpdate(_In):
    grade_level_id: UUID | None = None
    first_name: str | None = Field(default=None, min_length=1, max_length=NAME_PART_LEN)
    middle_name: str | None = Field(default=None, max_length=NAME_PART_LEN)
    last_name: str | None = Field(default=None, min_length=1, max_length=NAME_PART_LEN)
    gender: Gender | None = None
    date_of_birth: dt.date | None = None
    previous_school: str | None = Field(default=None, max_length=SCHOOL_LEN)
    address: str | None = Field(default=None, max_length=ADDRESS_LEN)
    city: str | None = Field(default=None, max_length=CITY_LEN)
    medical_notes: str | None = Field(default=None, max_length=NOTES_LEN)
    guardians: list[GuardianIn] | None = Field(default=None, min_length=1, max_length=2)
    notes: str | None = Field(default=None, max_length=NOTES_LEN)

    @field_validator("first_name", "last_name")
    @classmethod
    def _names(cls, value):
        return normalize_name(value) if value is not None else None

    @model_validator(mode="after")
    def _guardians(self):
        if self.guardians is not None:
            _check_guardians(self.guardians, need_email=False)
        return self


class StatusChange(_In):
    status: ApplicationStatus
    #: Told to the family with a decision; the reason when reopening.
    note: str | None = Field(default=None, max_length=DECISION_NOTE_LEN)


class BulkStatus(_In):
    ids: list[UUID] = Field(min_length=1, max_length=500)
    status: ApplicationStatus
    note: str | None = Field(default=None, max_length=DECISION_NOTE_LEN)


class Enrol(_In):
    #: The class to put the student in (optional: a class can be chosen later).
    class_id: UUID | None = None
    admission_date: dt.date | None = None
    #: Left blank, the next student number is drawn.
    student_number: str | None = Field(default=None, max_length=32)


class GuardianOut(BaseModel):
    name: str
    relationship: str
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    occupation: str | None = None


class DocumentOut(BaseModel):
    id: UUID
    doc_key: str
    label: str
    file_name: str
    mime_type: str
    size_bytes: int
    created_at: dt.datetime


class ApplicationListItem(BaseModel):
    id: UUID
    reference: str
    status: ApplicationStatus
    source: ApplicationSource
    child_name: str
    date_of_birth: dt.date
    grade_level: Ref
    intake_label: str | None
    guardian_name: str | None
    contact_email: str | None
    contact_phone: str | None
    document_count: int
    created_at: dt.datetime
    status_changed_at: dt.datetime | None
    fee_state: FeeState = FeeState.not_required
    fee_amount: float | None = None


class Duplicate(BaseModel):
    """Someone with the same name and date of birth."""

    kind: Literal["application", "student"]
    id: UUID
    label: str
    detail: str


class NextStep(BaseModel):
    status: ApplicationStatus
    label: str
    #: The verb the step needs.
    verb: str
    needs_note: bool
    #: Why the step can't be taken yet (an unpaid application fee).
    blocked: str | None = None


class ApplicationOut(ApplicationListItem):
    academic_year: Ref | None
    first_name: str
    middle_name: str | None
    last_name: str
    gender: str | None
    previous_school: str | None
    address: str | None
    city: str | None
    medical_notes: str | None
    guardians: list[GuardianOut]
    declared_by: str | None
    declared_at: dt.datetime | None
    notes: str | None
    decision_note: str | None
    decided_by: Ref | None
    decided_at: dt.datetime | None
    student: Ref | None
    created_by: Ref | None
    updated_at: dt.datetime | None
    documents: list[DocumentOut]
    #: Documents the form asks for that this application does not have.
    missing_documents: list[str]
    possible_duplicates: list[Duplicate]
    next_steps: list[NextStep]
    #: Whether its details can still be changed (not once enrolled).
    editable: bool
    can_enrol: bool
    fee_paid_at: dt.datetime | None = None
    fee_waived_reason: str | None = None
    fee_transaction_id: UUID | None = None
    fee_reference: str | None = None
    #: The fee is unpaid and can be waived.
    can_waive_fee: bool = False


class EnrolResult(BaseModel):
    application: ApplicationOut
    student: Ref
    student_number: str
    class_name: str | None
    #: "Ama Owusu (new contact)", "Kofi Owusu (already a contact)".
    guardians: list[str]
    documents_moved: int


class StatusCount(BaseModel):
    status: ApplicationStatus
    count: int


# ── Public ────────────────────────────────────────────────────────────────────


class PublicInfo(BaseModel):
    """What the form on the site needs. Public: nothing a stranger should
    not read."""

    school: str
    open: bool
    #: Why it is not open, in words for a family.
    message: str | None
    intake: str | None
    opens_on: dt.date | None
    closes_on: dt.date | None
    instructions: str | None
    declaration: str
    grade_levels: list[Ref]
    documents: list[DocumentKindOut]
    max_file_mb: int
    token: str
    turnstile_site_key: str | None
    #: The fee an application sent from the site is charged, told to the
    #: family before they send; None = no fee.
    application_fee: float | None = None
    currency: str | None = None
    #: The fee can be paid online from the status page (else at the school).
    fee_payable_online: bool = False


class PublicApplyResult(BaseModel):
    reference: str
    child_name: str
    #: Path on the site of the family's own status page.
    status_path: str
    emailed_to: str | None


class PublicStatus(BaseModel):
    reference: str
    child_name: str
    grade_level: str
    intake: str | None
    status: ApplicationStatus
    status_label: str
    #: What the status means for the family, and what happens next.
    message: str
    note: str | None
    submitted_on: dt.date
    updated_on: dt.date | None
    fee: "PublicFee | None" = None


class PublicFee(BaseModel):
    """The application fee, for the family's status page."""

    state: FeeState
    amount: float
    currency: str
    #: The fee can be paid online now.
    can_pay_online: bool
    #: The school's payments are in test mode (no real money).
    test_mode: bool
    payer_bears_charge: bool
    charge_percent: float
    #: The payment the family just came back from, checked with the gateway.
    payment: PayerStatus | None = None


class PublicPayIn(BaseModel):
    ref: str = Field(..., max_length=64)
    token: str = Field(..., max_length=128)
    #: For the gateway's receipt; blank = the first guardian's.
    email: str | None = Field(default=None, max_length=EMAIL_LEN)

    @field_validator("email", mode="before")
    @classmethod
    def _email(cls, value):
        return clean_email(value) if isinstance(value, str) else value


class WaiveFeeIn(BaseModel):
    reason: str = Field(..., min_length=1, max_length=DECISION_NOTE_LEN)

    @field_validator("reason", mode="before")
    @classmethod
    def _reason(cls, value):
        value = clean_text(value) if isinstance(value, str) else value
        if not value:
            raise ValueError("Reason is required.")
        return value


PublicStatus.model_rebuild()
