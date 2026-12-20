"""Settings, applications, what may happen to one, and its documents."""

import hmac
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette import status as http

from api.v1.chatter.models import MessageType
from api.v1.chatter.schemas import MessageCreate
from api.v1.chatter.services import post_message
from api.v1.school.models import (
    EnrollmentStatus,
    SchAcademicYear,
    SchClass,
    SchEnrollment,
    SchGradeLevel,
    SchStudent,
)
from api.v1.sequences import services as sequences_services
from api.v1.users.models import User
from api.v1.website.services.common import site_url
from api.v1.website.services.common import user_ref as _website_user_ref
from core.db import safe_commit, safe_flush
from core.file_validation import validate_file_size, validate_upload
from core.search import ilike_any
from core.sorting import apply_sort
from core.storage import delete_stored, open_stored, store_bytes
from core.validators import company_today, field_error, normalize_name

from ..models import (
    AdmApplication,
    AdmDocument,
    AdmSettings,
    ApplicationSource,
    ApplicationStatus,
    FeeState,
)
from ..schemas import (
    MAX_AGE_YEARS,
    ApplicationCreate,
    ApplicationListItem,
    ApplicationOut,
    ApplicationUpdate,
    BulkFailure,
    BulkResult,
    ClassOption,
    DocumentKindOut,
    DocumentOut,
    Duplicate,
    GuardianOut,
    NextStep,
    Options,
    Ref,
    SettingsIn,
    SettingsOut,
    StatusChange,
    StatusCount,
)

RES_MODEL = "adm_applications"
SEQUENCE_CODE = "adm_application"

MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
MAX_DOCUMENTS = 12
DOCUMENT_MIMES = {"image/jpeg", "image/png", "application/pdf"}

DEFAULT_DECLARATION = (
    "I confirm that the information given in this application is true and "
    "complete, and that I am the child's parent or legal guardian."
)

S = ApplicationStatus
STATUS_LABELS = {
    S.submitted: "Submitted",
    S.under_review: "Under review",
    S.offered: "Offered",
    S.waitlisted: "Waiting list",
    S.declined: "Declined",
    S.withdrawn: "Withdrawn",
    S.enrolled: "Enrolled",
}
SOURCE_LABELS = {
    ApplicationSource.online: "Online",
    ApplicationSource.office: "Entered by the office",
}
RELATIONSHIP_LABELS = {
    "father": "Father",
    "mother": "Mother",
    "guardian": "Guardian",
    "grandparent": "Grandparent",
    "sibling": "Sibling",
    "other": "Other",
}
GENDER_LABELS = {"male": "Male", "female": "Female"}

# The one map of what may happen to an application (CB-27):
# from → {to: (verb, what the button says, whether a note is required)}.
# ``enrolled`` is reached only by enrolling, and nothing leaves it.
TRANSITIONS: dict[S, dict[S, tuple[str, str, bool]]] = {
    S.submitted: {
        S.under_review: ("update", "Start review", False),
        S.offered: ("decide", "Offer a place", False),
        S.waitlisted: ("decide", "Put on the waiting list", False),
        S.declined: ("decide", "Decline", False),
        S.withdrawn: ("update", "Family withdrew", False),
    },
    S.under_review: {
        S.offered: ("decide", "Offer a place", False),
        S.waitlisted: ("decide", "Put on the waiting list", False),
        S.declined: ("decide", "Decline", False),
        S.withdrawn: ("update", "Family withdrew", False),
    },
    S.waitlisted: {
        S.offered: ("decide", "Offer a place", False),
        S.declined: ("decide", "Decline", False),
        S.withdrawn: ("update", "Family withdrew", False),
    },
    S.offered: {
        S.waitlisted: ("decide", "Move to the waiting list", True),
        S.declined: ("decide", "Take the offer back", True),
        S.withdrawn: ("update", "Family turned the place down", False),
    },
    S.declined: {S.under_review: ("decide", "Reopen", True)},
    S.withdrawn: {S.under_review: ("update", "Reopen", True)},
    S.enrolled: {},
}
#: Statuses the family is written to about.
TOLD_TO_FAMILY = frozenset({S.offered, S.waitlisted, S.declined})

APPLICATION_SORT_COLUMNS = {
    "reference": func.lower(AdmApplication.reference),
    "child_name": func.lower(AdmApplication.last_name),
    "date_of_birth": AdmApplication.date_of_birth,
    "grade_level": SchGradeLevel.sequence,
    "status": AdmApplication.status,
    "fee_state": AdmApplication.fee_state,
    "guardian_name": func.lower(func.coalesce(AdmApplication.guardian_name, "")),
    "created_at": AdmApplication.created_at,
    "status_changed_at": AdmApplication.status_changed_at,
}


def now() -> datetime:
    return datetime.now(UTC)


def not_found(what: str = "Application") -> HTTPException:
    return HTTPException(http.HTTP_404_NOT_FOUND, f"{what} not found.")


def conflict(message: str) -> HTTPException:
    return HTTPException(http.HTTP_409_CONFLICT, message)


def note(
    db: Session, application: AdmApplication, actor_id: UUID | None, body: str
) -> None:
    """A system entry on the application's thread (undeletable, CB-26).
    ``post_message`` commits, so this also saves the change before it."""
    post_message(
        db,
        res_model=RES_MODEL,
        res_id=application.id,
        company_id=application.company_id,
        author_id=actor_id,
        data=MessageCreate(body=body, is_internal=True, message_type=MessageType.note),
        auto_follow=False,
        is_system=True,
    )


def user_ref(user: User | None) -> Ref | None:
    """A user by name, in this module's own ``Ref``."""
    found = _website_user_ref(user)
    return Ref(id=found.id, name=found.name) if found is not None else None


def fmt_date(value: date | None) -> str:
    return f"{value:%d %b %Y}" if value else "(empty)"


# ── Settings ──────────────────────────────────────────────────────────────────


def find_settings(db: Session, company_id: UUID) -> AdmSettings | None:
    return db.query(AdmSettings).filter(AdmSettings.company_id == company_id).first()


def active_levels(db: Session, company_id: UUID) -> list[SchGradeLevel]:
    return (
        db.query(SchGradeLevel)
        .filter(
            SchGradeLevel.company_id == company_id, SchGradeLevel.is_active.is_(True)
        )
        .order_by(SchGradeLevel.sequence, func.lower(SchGradeLevel.name))
        .all()
    )


def offered_levels(
    db: Session, company_id: UUID, settings: AdmSettings | None
) -> list[SchGradeLevel]:
    """The grade levels a family can apply for: the ones chosen in the
    settings that are still active, or every active level when none is."""
    levels = active_levels(db, company_id)
    chosen = set(settings.grade_level_ids or []) if settings else set()
    if not chosen:
        return levels
    return [level for level in levels if str(level.id) in chosen]


def document_kinds(settings: AdmSettings | None) -> list[DocumentKindOut]:
    return [
        DocumentKindOut(**kind) for kind in (settings.documents if settings else [])
    ]


def accepting(db: Session, company_id: UUID) -> tuple[bool, str | None, str | None]:
    """Whether a family could apply right now: ``(yes, why not for staff,
    why not for the family)``."""
    settings = find_settings(db, company_id)
    if settings is None or not settings.is_open:
        return (
            False,
            "Applications are switched off.",
            "The school is not taking applications at the moment.",
        )
    today = company_today(db, company_id)
    if settings.opens_on and today < settings.opens_on:
        day = fmt_date(settings.opens_on)
        return False, f"Applications open on {day}.", f"Applications open on {day}."
    if settings.closes_on and today > settings.closes_on:
        day = fmt_date(settings.closes_on)
        return False, f"Applications closed on {day}.", f"Applications closed on {day}."
    if not offered_levels(db, company_id, settings):
        return (
            False,
            "No grade level is active, so there is nothing to apply for. Add "
            "grade levels in School.",
            "The school is not taking applications at the moment.",
        )
    return True, None, None


def apply_url(db: Session, company_id: UUID) -> str | None:
    from api.v1.website.services.common import find_site

    site = find_site(db, company_id)
    if site is None or not site.is_published:
        return None
    return site_url(db, company_id, "/apply")


def settings_out(db: Session, company_id: UUID) -> SettingsOut:
    settings = find_settings(db, company_id)
    year = None
    if settings is not None and settings.academic_year_id is not None:
        year = db.get(SchAcademicYear, settings.academic_year_id)
    chosen = set(settings.grade_level_ids or []) if settings else set()
    levels = [lv for lv in active_levels(db, company_id) if str(lv.id) in chosen]
    yes, why, _ = accepting(db, company_id)
    return SettingsOut(
        is_open=bool(settings and settings.is_open),
        intake_label=settings.intake_label if settings else None,
        academic_year=Ref(id=year.id, name=year.name) if year else None,
        opens_on=settings.opens_on if settings else None,
        closes_on=settings.closes_on if settings else None,
        grade_levels=[Ref(id=lv.id, name=lv.name) for lv in levels],
        instructions=settings.instructions if settings else None,
        declaration=settings.declaration if settings else None,
        documents=document_kinds(settings),
        notify_emails=list(settings.notify_emails or []) if settings else [],
        accepting=yes,
        not_accepting_reason=why,
        apply_url=apply_url(db, company_id),
        application_fee=float(settings.application_fee)
        if settings and settings.application_fee
        else None,
        fee_income_account=_account_ref(db, settings.fee_income_account_id)
        if settings
        else None,
        fee_before_review=bool(settings and settings.fee_before_review),
        online_payments_ready=_online_ready(db, company_id),
    )


def _account_ref(db: Session, account_id: UUID | None) -> Ref | None:
    from api.v1.accounting.models import Account

    account = db.get(Account, account_id) if account_id else None
    return (
        Ref(id=account.id, name=f"{account.code} {account.name}") if account else None
    )


def _online_ready(db: Session, company_id: UUID) -> bool:
    from ..online import online_ready

    return online_ready(db, company_id)


def _income_accounts(db: Session, company_id: UUID) -> list[Ref]:
    from api.v1.accounting.models import Account, AccountType

    rows = (
        db.query(Account)
        .filter(
            Account.company_id == company_id,
            Account.type == AccountType.income,
            Account.is_active.is_(True),
        )
        .order_by(Account.code)
        .all()
    )
    return [Ref(id=a.id, name=f"{a.code} {a.name}") for a in rows]


#: "Set up" adds this income account when the chart has none with the code.
FEE_ACCOUNT = ("4180", "Application fees")


def setup_fee_account(db: Session, *, company_id: UUID) -> Ref:
    """The application fees income account: the chart's 4180, added if
    missing. The settings form fills it in; it is saved with the form."""
    from api.v1.accounting.models import Account, AccountType, CashFlowSection

    code, name = FEE_ACCOUNT
    account = (
        db.query(Account)
        .filter(Account.company_id == company_id, Account.code == code)
        .first()
    )
    if account is None:
        account = Account(
            company_id=company_id,
            code=code,
            name=name,
            type=AccountType.income,
            is_reconcilable=False,
            cash_flow_section=CashFlowSection.operating,
        )
        db.add(account)
        safe_commit(db)
    elif account.type != AccountType.income:
        raise conflict(
            f"Account {code} is {account.name}, not an income account. Pick an "
            "income account by hand."
        )
    return Ref(id=account.id, name=f"{account.code} {account.name}")


_SETTING_LABELS = {
    "is_open": "Applications open",
    "intake_label": "Intake",
    "opens_on": "Opening date",
    "closes_on": "Closing date",
    "instructions": "Instructions",
    "declaration": "Declaration",
}


def save_settings(db: Session, data: SettingsIn, *, company_id: UUID) -> SettingsOut:
    if data.academic_year_id is not None:
        year = db.get(SchAcademicYear, data.academic_year_id)
        if year is None or year.company_id != company_id:
            raise field_error("academic_year_id", "Academic year not found.")
    if data.grade_level_ids:
        known = {lv.id for lv in active_levels(db, company_id)}
        if any(level_id not in known for level_id in data.grade_level_ids):
            raise field_error(
                "grade_level_ids",
                "A grade level chosen no longer exists or is inactive.",
            )
    if data.is_open and not active_levels(db, company_id):
        raise field_error(
            "is_open",
            "Add grade levels in School before opening applications: there is "
            "nothing to apply for yet.",
        )
    settings = find_settings(db, company_id)
    if settings is None:
        settings = AdmSettings(company_id=company_id)
        db.add(settings)
    settings.is_open = data.is_open
    settings.intake_label = data.intake_label
    settings.academic_year_id = data.academic_year_id
    settings.opens_on = data.opens_on
    settings.closes_on = data.closes_on
    settings.grade_level_ids = [str(level_id) for level_id in data.grade_level_ids]
    settings.instructions = data.instructions
    settings.declaration = data.declaration
    settings.documents = [kind.model_dump() for kind in data.documents]
    settings.notify_emails = data.notify_emails
    known_accounts = {a.id for a in _income_accounts(db, company_id)}
    if (
        data.fee_income_account_id is not None
        and data.fee_income_account_id not in known_accounts
    ):
        raise field_error("fee_income_account_id", "Pick an active income account.")
    settings.application_fee = data.application_fee or None
    settings.fee_income_account_id = data.fee_income_account_id
    settings.fee_before_review = data.fee_before_review
    safe_commit(db)
    return settings_out(db, company_id)


def options(db: Session, company_id: UUID) -> Options:
    years = (
        db.query(SchAcademicYear)
        .filter(SchAcademicYear.company_id == company_id)
        .order_by(SchAcademicYear.start_date.desc())
        .all()
    )
    current = next((y.id for y in years if y.is_current), None)
    return Options(
        grade_levels=[
            Ref(id=lv.id, name=lv.name) for lv in active_levels(db, company_id)
        ],
        academic_years=[Ref(id=y.id, name=y.name) for y in years],
        current_year_id=current,
        income_accounts=_income_accounts(db, company_id),
    )


def class_options(
    db: Session, company_id: UUID, *, academic_year_id: UUID | None
) -> list[ClassOption]:
    """Classes a new student could join: of the given year, or of the
    current year and any later one."""
    query = (
        db.query(SchClass)
        .join(SchAcademicYear, SchAcademicYear.id == SchClass.academic_year_id)
        .filter(SchClass.company_id == company_id)
    )
    if academic_year_id is not None:
        query = query.filter(SchClass.academic_year_id == academic_year_id)
    else:
        query = query.filter(SchAcademicYear.end_date >= company_today(db, company_id))
    classes = query.order_by(
        SchAcademicYear.start_date, func.lower(SchClass.name)
    ).all()
    taken = dict(
        db.query(SchEnrollment.class_id, func.count(SchEnrollment.id))
        .filter(
            SchEnrollment.class_id.in_([c.id for c in classes]),
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .group_by(SchEnrollment.class_id)
        .all()
    ) if classes else {}  # fmt: skip
    return [
        ClassOption(
            id=c.id,
            name=c.name,
            academic_year=c.academic_year.name,
            grade_level_id=c.grade_level_id,
            places_left=(
                None if c.capacity is None else max(c.capacity - taken.get(c.id, 0), 0)
            ),
        )
        for c in classes
    ]


# ── Reading ───────────────────────────────────────────────────────────────────


def applications_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    status: ApplicationStatus | None = None,
    grade_level_id: UUID | None = None,
    source: ApplicationSource | None = None,
    fee_state: FeeState | None = None,
    sort: str | None = None,
):
    query = (
        db.query(AdmApplication)
        .join(SchGradeLevel, SchGradeLevel.id == AdmApplication.grade_level_id)
        .filter(AdmApplication.company_id == company_id)
    )
    if status is not None:
        query = query.filter(AdmApplication.status == status)
    if grade_level_id is not None:
        query = query.filter(AdmApplication.grade_level_id == grade_level_id)
    if source is not None:
        query = query.filter(AdmApplication.source == source)
    if fee_state is not None:
        query = query.filter(AdmApplication.fee_state == fee_state)
    search = ilike_any(
        q,
        AdmApplication.reference,
        AdmApplication.first_name,
        AdmApplication.middle_name,
        AdmApplication.last_name,
        AdmApplication.first_name + " " + AdmApplication.last_name,
        AdmApplication.guardian_name,
        AdmApplication.contact_email,
        AdmApplication.contact_phone,
    )
    if search is not None:
        query = query.filter(search)
    return apply_sort(
        query,
        sort,
        APPLICATION_SORT_COLUMNS,
        default=AdmApplication.created_at.desc(),
        tiebreak=AdmApplication.id,
    )


def _item(row: AdmApplication, document_count: int) -> dict:
    return {
        "id": row.id,
        "reference": row.reference,
        "status": row.status,
        "source": row.source,
        "child_name": row.child_name,
        "date_of_birth": row.date_of_birth,
        "grade_level": Ref(id=row.grade_level.id, name=row.grade_level.name),
        "intake_label": row.intake_label,
        "guardian_name": row.guardian_name,
        "contact_email": row.contact_email,
        "contact_phone": row.contact_phone,
        "document_count": document_count,
        "created_at": row.created_at,
        "status_changed_at": row.status_changed_at,
        "fee_state": row.fee_state,
        "fee_amount": float(row.fee_amount) if row.fee_amount is not None else None,
    }


def decorate(db: Session, rows: list[AdmApplication]) -> list[ApplicationListItem]:
    counts = dict(
        db.query(AdmDocument.application_id, func.count(AdmDocument.id))
        .filter(AdmDocument.application_id.in_([r.id for r in rows]))
        .group_by(AdmDocument.application_id)
        .all()
    ) if rows else {}  # fmt: skip
    return [ApplicationListItem(**_item(row, counts.get(row.id, 0))) for row in rows]


def status_counts(db: Session, company_id: UUID) -> list[StatusCount]:
    found = dict(
        db.query(AdmApplication.status, func.count(AdmApplication.id))
        .filter(AdmApplication.company_id == company_id)
        .group_by(AdmApplication.status)
        .all()
    )
    return [StatusCount(status=s, count=found.get(s, 0)) for s in ApplicationStatus]


def get_application(
    db: Session, application_id: UUID, company_id: UUID
) -> AdmApplication:
    row = (
        db.query(AdmApplication)
        .filter(
            AdmApplication.id == application_id, AdmApplication.company_id == company_id
        )
        .first()
    )
    if row is None:
        raise not_found()
    return row


def duplicates(db: Session, row: AdmApplication) -> list[Duplicate]:
    """Other applications and students with the same name and date of
    birth: the same child applying twice, or one already at the school."""
    first, last = row.first_name.lower(), row.last_name.lower()
    found: list[Duplicate] = []
    others = (
        db.query(AdmApplication)
        .filter(
            AdmApplication.company_id == row.company_id,
            AdmApplication.id != row.id,
            func.lower(AdmApplication.first_name) == first,
            func.lower(AdmApplication.last_name) == last,
            AdmApplication.date_of_birth == row.date_of_birth,
        )
        .order_by(AdmApplication.created_at.desc())
        .limit(5)
        .all()
    )
    for other in others:
        found.append(
            Duplicate(
                kind="application",
                id=other.id,
                label=f"Application {other.reference}",
                detail=f"{STATUS_LABELS[other.status]}, received {fmt_date(other.created_at.date())}",
            )
        )
    students = (
        db.query(SchStudent)
        .filter(
            SchStudent.company_id == row.company_id,
            SchStudent.id != row.student_id,
            func.lower(SchStudent.first_name) == first,
            func.lower(SchStudent.last_name) == last,
            SchStudent.date_of_birth == row.date_of_birth,
        )
        .limit(5)
        .all()
    )
    for student in students:
        found.append(
            Duplicate(
                kind="student",
                id=student.id,
                label=f"Student {student.student_number}",
                detail=f"{student.full_name}, {student.status.value}",
            )
        )
    return found


def document_out(doc: AdmDocument) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        doc_key=doc.doc_key,
        label=doc.label,
        file_name=doc.file_name,
        mime_type=doc.mime_type,
        size_bytes=doc.size_bytes,
        created_at=doc.created_at,
    )


def next_steps(row: AdmApplication) -> list[NextStep]:
    return [
        NextStep(status=to, label=label, verb=verb, needs_note=needs_note)
        for to, (verb, label, needs_note) in TRANSITIONS[row.status].items()
    ]


def application_out(db: Session, row: AdmApplication) -> ApplicationOut:
    settings = find_settings(db, row.company_id)
    have = {doc.doc_key for doc in row.documents}
    missing = [
        kind["label"]
        for kind in (settings.documents if settings else [])
        if kind.get("required") and kind["key"] not in have
    ]
    year = (
        db.get(SchAcademicYear, row.academic_year_id) if row.academic_year_id else None
    )
    student = db.get(SchStudent, row.student_id) if row.student_id else None
    decided_by = db.get(User, row.decided_by_id) if row.decided_by_id else None
    created_by = db.get(User, row.created_by_id) if row.created_by_id else None
    enrolled = row.status == S.enrolled
    return ApplicationOut(
        **_item(row, len(row.documents)),
        academic_year=Ref(id=year.id, name=year.name) if year else None,
        first_name=row.first_name,
        middle_name=row.middle_name,
        last_name=row.last_name,
        gender=row.gender,
        previous_school=row.previous_school,
        address=row.address,
        city=row.city,
        medical_notes=row.medical_notes,
        guardians=[GuardianOut(**g) for g in row.guardians or []],
        declared_by=row.declared_by,
        declared_at=row.declared_at,
        notes=row.notes,
        decision_note=row.decision_note,
        decided_by=user_ref(decided_by),
        decided_at=row.decided_at,
        student=(
            Ref(id=student.id, name=f"{student.student_number} {student.full_name}")
            if student
            else None
        ),
        created_by=user_ref(created_by),
        updated_at=row.updated_at,
        documents=[document_out(doc) for doc in row.documents],
        missing_documents=[] if enrolled else missing,
        possible_duplicates=duplicates(db, row),
        next_steps=_steps(db, row),
        editable=not enrolled,
        can_enrol=row.status == S.offered,
        fee_paid_at=row.fee_paid_at,
        fee_waived_reason=row.fee_waived_reason,
        fee_transaction_id=row.fee_transaction_id,
        fee_reference=_fee_reference(db, row),
        can_waive_fee=row.fee_state == FeeState.unpaid,
    )


def _steps(db: Session, row: AdmApplication) -> list[NextStep]:
    from ..online import review_blocked

    steps = next_steps(row)
    blocked = review_blocked(db, row)
    if blocked:
        for step in steps:
            if step.status in (S.under_review, S.offered, S.waitlisted):
                step.blocked = blocked
    return steps


def _fee_reference(db: Session, row: AdmApplication) -> str | None:
    from ..online import fee_reference

    return fee_reference(db, row)


# ── Writing ───────────────────────────────────────────────────────────────────


def check_birth_date(db: Session, company_id: UUID, day: date) -> None:
    today = company_today(db, company_id)
    if day > today:
        raise field_error("date_of_birth", "Date of birth can't be in the future.")
    if day.year < today.year - MAX_AGE_YEARS:
        raise field_error(
            "date_of_birth", "Date of birth is too long ago. Check the year."
        )


def load_level(
    db: Session, company_id: UUID, level_id: UUID, *, among: list[SchGradeLevel] | None
) -> SchGradeLevel:
    level = db.get(SchGradeLevel, level_id)
    if level is None or level.company_id != company_id:
        raise field_error("grade_level_id", "Grade level not found.")
    if among is not None and level.id not in {lv.id for lv in among}:
        raise field_error(
            "grade_level_id", f"Applications are not being taken for {level.name}."
        )
    return level


def draw_reference(db: Session, company_id: UUID) -> str:
    """The next ADM number. A company with no sequence still gets a
    reference (a random one), so a family is never turned away by set-up."""
    for _ in range(20):
        draw = sequences_services.next_by_code(db, company_id, SEQUENCE_CODE)
        reference = draw.formatted if draw else f"ADM-{secrets.token_hex(4).upper()}"
        taken = (
            db.query(AdmApplication.id)
            .filter(
                AdmApplication.company_id == company_id,
                func.upper(AdmApplication.reference) == reference.upper(),
            )
            .first()
        )
        if taken is None:
            return reference
    raise conflict("Couldn't find a free application reference. Please try again.")


def _guardian_dicts(guardians) -> list[dict]:
    return [g.model_dump() for g in guardians]


def _copy_contact(row: AdmApplication) -> None:
    first = (row.guardians or [{}])[0]
    row.guardian_name = first.get("name")
    row.contact_email = first.get("email")
    row.contact_phone = first.get("phone")


def new_application(
    db: Session,
    data,
    *,
    company_id: UUID,
    source: ApplicationSource,
    actor_id: UUID | None,
    among: list[SchGradeLevel] | None,
    declared_by: str | None = None,
    notes: str | None = None,
) -> AdmApplication:
    """Build and flush an application from the public form or the office's
    (not yet committed: the caller adds documents and writes the note)."""
    check_birth_date(db, company_id, data.date_of_birth)
    level = load_level(db, company_id, data.grade_level_id, among=among)
    settings = find_settings(db, company_id)
    from ..online import fee_for_new

    fee_state, fee_amount = fee_for_new(settings, source)
    row = AdmApplication(
        company_id=company_id,
        reference=draw_reference(db, company_id),
        status=S.submitted,
        source=source,
        intake_label=settings.intake_label if settings else None,
        academic_year_id=settings.academic_year_id if settings else None,
        grade_level_id=level.id,
        first_name=data.first_name,
        middle_name=data.middle_name,
        last_name=data.last_name,
        gender=data.gender,
        date_of_birth=data.date_of_birth,
        previous_school=data.previous_school,
        address=data.address,
        city=data.city,
        medical_notes=data.medical_notes,
        guardians=_guardian_dicts(data.guardians),
        declared_by=declared_by,
        declared_at=now() if declared_by else None,
        notes=notes,
        access_token=secrets.token_urlsafe(32),
        created_by_id=actor_id,
        status_changed_at=now(),
        fee_state=fee_state,
        fee_amount=fee_amount,
    )
    _copy_contact(row)
    db.add(row)
    safe_flush(db)
    return row


def create_application(
    db: Session, data: ApplicationCreate, *, company_id: UUID, actor_id: UUID
) -> ApplicationOut:
    """The office enters an application (a family who came in, a paper
    form). Not held to the opening dates or the levels on the public form."""
    row = new_application(
        db,
        data,
        company_id=company_id,
        source=ApplicationSource.office,
        actor_id=actor_id,
        among=None,
        notes=data.notes,
    )
    note(
        db,
        row,
        actor_id,
        f"Application {row.reference} entered by the office for {row.child_name}, "
        f"{row.grade_level.name}.",
    )
    db.refresh(row)
    return application_out(db, row)


_FIELD_LABELS = {
    "first_name": "First name",
    "middle_name": "Middle name",
    "last_name": "Last name",
    "gender": "Gender",
    "date_of_birth": "Date of birth",
    "previous_school": "Previous school",
    "address": "Address",
    "city": "Town or city",
    "medical_notes": "Medical notes",
    "notes": "Office notes",
}
_REQUIRED = ("grade_level_id", "first_name", "last_name", "date_of_birth", "guardians")
_GUARDIAN_LABELS = {
    "name": "name",
    "relationship": "relationship",
    "phone": "phone",
    "email": "email",
    "address": "address",
    "occupation": "occupation",
}


def _show(field: str, value) -> str:
    if value is None or value == "":
        return "(empty)"
    if field == "gender":
        return GENDER_LABELS.get(value, str(value))
    if isinstance(value, date):
        return fmt_date(value)
    return str(value)


def _guardian_changes(old: list[dict], new: list[dict]) -> list[str]:
    out: list[str] = []
    for i in range(max(len(old), len(new))):
        which = "First guardian" if i == 0 else "Second guardian"
        if i >= len(new):
            out.append(f"{which} removed ({old[i].get('name')})")
        elif i >= len(old):
            out.append(f"{which} added ({new[i].get('name')})")
        else:
            for key, label in _GUARDIAN_LABELS.items():
                a, b = old[i].get(key), new[i].get(key)
                if a != b:
                    if key == "relationship":
                        a, b = (
                            RELATIONSHIP_LABELS.get(a, a),
                            RELATIONSHIP_LABELS.get(b, b),
                        )
                    out.append(f"{which} {label}: {a or '(empty)'} → {b or '(empty)'}")
    return out


def update_application(
    db: Session,
    application_id: UUID,
    data: ApplicationUpdate,
    *,
    company_id: UUID,
    actor_id: UUID,
) -> ApplicationOut:
    row = get_application(db, application_id, company_id)
    if row.status == S.enrolled:
        raise conflict(
            "This application has become a student and can't be changed. "
            "Change the student's record in School."
        )
    values = data.model_dump(exclude_unset=True)
    for field in _REQUIRED:
        if field in values and values[field] is None:
            label = _FIELD_LABELS.get(field, field.replace("_", " ").capitalize())
            raise field_error(field, f"{label} is required.")
    changes: list[str] = []
    if "date_of_birth" in values and values["date_of_birth"] != row.date_of_birth:
        check_birth_date(db, company_id, values["date_of_birth"])
    if "grade_level_id" in values and values["grade_level_id"] != row.grade_level_id:
        level = load_level(db, company_id, values["grade_level_id"], among=None)
        changes.append(f"Grade level: {row.grade_level.name} → {level.name}")
        row.grade_level_id = level.id
    for field, label in _FIELD_LABELS.items():
        if field in values and values[field] != getattr(row, field):
            if field in ("medical_notes", "notes"):
                # Long, private text: say that it changed, not what it says.
                changes.append(f"{label} changed")
            else:
                old = _show(field, getattr(row, field))
                changes.append(f"{label}: {old} → {_show(field, values[field])}")
            setattr(row, field, values[field])
    if "guardians" in values:
        new = _guardian_dicts(data.guardians)
        changes.extend(_guardian_changes(row.guardians or [], new))
        row.guardians = new
        _copy_contact(row)
    if not changes:
        safe_commit(db)
        return application_out(db, row)
    safe_flush(db)
    note(db, row, actor_id, "Application changed. " + "; ".join(changes) + ".")
    db.refresh(row)
    return application_out(db, row)


def _move(
    db: Session,
    row: AdmApplication,
    to: ApplicationStatus,
    note_text: str | None,
    *,
    actor_id: UUID,
    has: Callable[[str], bool],
) -> str | None:
    """Apply one status change. Returns why it can't be done, or None after
    doing it (not yet committed)."""
    if to == row.status:
        return f"It is already {STATUS_LABELS[to].lower()}."
    if to == S.enrolled:
        return "Use Enrol to make an application a student."
    step = TRANSITIONS[row.status].get(to)
    if step is None:
        if row.status == S.enrolled:
            return "It has become a student, so its status can no longer change."
        return (
            f"An application that is {STATUS_LABELS[row.status].lower()} can't "
            f"be moved to {STATUS_LABELS[to].lower()}."
        )
    verb, _label, needs_note = step
    if not has(verb):
        return "You don't have permission to do this."
    if to in (S.under_review, S.offered, S.waitlisted):
        from ..online import review_blocked

        blocked = review_blocked(db, row)
        if blocked:
            return blocked
    if needs_note and not note_text:
        return "A reason is required."
    row.status = to
    row.status_changed_at = now()
    if verb == "decide":
        row.decided_by_id = actor_id
        row.decided_at = now()
    if to in TOLD_TO_FAMILY:
        row.decision_note = note_text
    elif to == S.under_review:
        row.decision_note = None
    return None


def _status_note(row: AdmApplication, old: ApplicationStatus, text: str | None) -> str:
    body = f"Status: {STATUS_LABELS[old]} → {STATUS_LABELS[row.status]}."
    if text:
        label = "Told to the family" if row.status in TOLD_TO_FAMILY else "Reason"
        body += f" {label}: {text}"
    return body


def change_status(
    db: Session,
    application_id: UUID,
    data: StatusChange,
    *,
    company_id: UUID,
    actor_id: UUID,
    has: Callable[[str], bool],
) -> ApplicationOut:
    from .notices import tell_family

    row = get_application(db, application_id, company_id)
    old = row.status
    problem = _move(db, row, data.status, data.note, actor_id=actor_id, has=has)
    if problem:
        if problem.startswith("You don't have permission"):
            raise HTTPException(http.HTTP_403_FORBIDDEN, problem)
        if problem == "A reason is required.":
            raise field_error("note", problem)
        raise conflict(problem)
    safe_flush(db)
    note(db, row, actor_id, _status_note(row, old, data.note))
    db.refresh(row)
    if row.status in TOLD_TO_FAMILY and tell_family(db, row):
        note(db, row, None, f"The family was emailed at {row.contact_email}.")
        db.refresh(row)
    return application_out(db, row)


def bulk_status(
    db: Session,
    ids: list[UUID],
    to: ApplicationStatus,
    note_text: str | None,
    *,
    company_id: UUID,
    actor_id: UUID,
    has: Callable[[str], bool],
) -> BulkResult:
    from .notices import tell_family

    rows = (
        db.query(AdmApplication)
        .filter(AdmApplication.company_id == company_id, AdmApplication.id.in_(ids))
        .order_by(AdmApplication.created_at)
        .all()
    )
    done = 0
    failed: list[BulkFailure] = []
    for row in rows:
        old = row.status
        problem = _move(db, row, to, note_text, actor_id=actor_id, has=has)
        if problem:
            failed.append(BulkFailure(id=row.id, label=row.title, reason=problem))
            continue
        safe_flush(db)
        note(db, row, actor_id, _status_note(row, old, note_text))
        db.refresh(row)
        if row.status in TOLD_TO_FAMILY and tell_family(db, row):
            note(db, row, None, f"The family was emailed at {row.contact_email}.")
        done += 1
    return BulkResult(done=done, failed=failed)


def _delete_problem(row: AdmApplication) -> str | None:
    if row.status == S.enrolled or row.student_id is not None:
        return (
            "This application became a student and is part of their record, so "
            "it can't be deleted."
        )
    return None


def _remove(db: Session, row: AdmApplication) -> list[tuple[str, str]]:
    files = [(doc.storage_backend, doc.storage_key) for doc in row.documents]
    db.delete(row)
    return files


def delete_application(db: Session, application_id: UUID, *, company_id: UUID) -> None:
    row = get_application(db, application_id, company_id)
    problem = _delete_problem(row)
    if problem:
        raise conflict(problem)
    files = _remove(db, row)
    safe_commit(db)
    for backend, key in files:
        delete_stored(backend, key)


def bulk_delete(db: Session, ids: list[UUID], *, company_id: UUID) -> BulkResult:
    rows = (
        db.query(AdmApplication)
        .filter(AdmApplication.company_id == company_id, AdmApplication.id.in_(ids))
        .all()
    )
    done = 0
    failed: list[BulkFailure] = []
    files: list[tuple[str, str]] = []
    for row in rows:
        problem = _delete_problem(row)
        if problem:
            failed.append(BulkFailure(id=row.id, label=row.title, reason=problem))
            continue
        files.extend(_remove(db, row))
        done += 1
    safe_commit(db)
    for backend, key in files:
        delete_stored(backend, key)
    return BulkResult(done=done, failed=failed)


# ── Documents ─────────────────────────────────────────────────────────────────


def _clean_file_name(raw: str | None, ext: str) -> str:
    base = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ch.isprintable())
    return (normalize_name(base) or f"document.{ext}")[:255]


def read_document(file: UploadFile, *, field: str) -> tuple[bytes, str, str]:
    """Check one uploaded file and return ``(bytes, mime, extension)``."""
    try:
        mime, ext = validate_upload(file, DOCUMENT_MIMES)
        validate_file_size(file, MAX_DOCUMENT_BYTES)
    except HTTPException as exc:
        name = _clean_file_name(file.filename, "file")
        if exc.status_code == http.HTTP_413_REQUEST_ENTITY_TOO_LARGE:
            raise field_error(field, f"{name} is larger than 5 MB.") from exc
        raise field_error(
            field, f"{name} can't be used: send a JPEG or PNG picture, or a PDF."
        ) from exc
    data = file.file.read()
    if not data:
        raise field_error(field, "The file is empty.")
    return data, mime, ext


def store_document(
    db: Session,
    row: AdmApplication,
    *,
    doc_key: str,
    label: str,
    file_name: str | None,
    data: bytes,
    mime: str,
    ext: str,
    actor_id: UUID | None,
) -> AdmDocument:
    backend, key = store_bytes(
        data,
        subdir=f"admissions/{row.company_id}/{row.id}",
        filename=f"{uuid.uuid4()}.{ext}",
        mime_type=mime,
        company_id=row.company_id,
    )
    doc = AdmDocument(
        company_id=row.company_id,
        application_id=row.id,
        doc_key=doc_key,
        label=label,
        file_name=_clean_file_name(file_name, ext),
        mime_type=mime,
        size_bytes=len(data),
        storage_backend=backend,
        storage_key=key,
        uploaded_by_id=actor_id,
    )
    db.add(doc)
    return doc


def add_document(
    db: Session,
    application_id: UUID,
    file: UploadFile,
    *,
    doc_key: str | None,
    label: str | None,
    company_id: UUID,
    actor_id: UUID,
) -> ApplicationOut:
    row = get_application(db, application_id, company_id)
    if row.status == S.enrolled:
        raise conflict(
            "This application has become a student. Attach the file to the "
            "student's record in School."
        )
    if len(row.documents) >= MAX_DOCUMENTS:
        raise conflict(f"An application can hold up to {MAX_DOCUMENTS} documents.")
    settings = find_settings(db, company_id)
    kinds = {k["key"]: k["label"] for k in (settings.documents if settings else [])}
    if doc_key and doc_key in kinds:
        key, name = doc_key, kinds[doc_key]
    else:
        key, name = "other", (normalize_name(label) or "")[:120]
        if not name:
            raise field_error("label", "Say what this document is.")
    data, mime, ext = read_document(file, field="file")
    doc = store_document(
        db, row, doc_key=key, label=name, file_name=file.filename, data=data,
        mime=mime, ext=ext, actor_id=actor_id,
    )  # fmt: skip
    safe_flush(db)
    note(db, row, actor_id, f"Document added: {name} ({doc.file_name}).")
    db.refresh(row)
    return application_out(db, row)


def get_document(
    db: Session, application_id: UUID, document_id: UUID, company_id: UUID
) -> AdmDocument:
    row = get_application(db, application_id, company_id)
    doc = next((d for d in row.documents if d.id == document_id), None)
    if doc is None:
        raise not_found("Document")
    return doc


def open_document(doc: AdmDocument):
    try:
        return open_stored(doc.storage_backend, doc.storage_key)
    except Exception as exc:  # missing object or a storage outage
        raise HTTPException(
            http.HTTP_404_NOT_FOUND,
            "The stored file could not be found. Ask an administrator to restore it.",
        ) from exc


def delete_document(
    db: Session,
    application_id: UUID,
    document_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
) -> ApplicationOut:
    doc = get_document(db, application_id, document_id, company_id)
    row = doc.application
    body = f"Document removed: {doc.label} ({doc.file_name})."
    backend, key = doc.storage_backend, doc.storage_key
    row.documents.remove(doc)
    safe_flush(db)
    note(db, row, actor_id, body)
    delete_stored(backend, key)
    db.refresh(row)
    return application_out(db, row)


def token_matches(row: AdmApplication, token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(row.access_token, token or "")
