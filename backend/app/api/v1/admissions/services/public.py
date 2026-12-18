"""The public side: what the form on a school's site needs, taking an
application, and the family's own status page.

Everything here is reached without a sign-in, through a site's hostname.
It gives out only what a stranger may read, and the status page only to
someone holding both the reference and the secret half of the link.
"""

from datetime import timedelta
from uuid import UUID

from fastapi import HTTPException, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette import status as http

from api.v1.website import spam
from api.v1.website.models import WebSite
from core.config import config
from core.db import safe_flush

from ..models import AdmApplication, ApplicationSource
from ..schemas import (
    PublicApplication,
    PublicApplyResult,
    PublicInfo,
    PublicStatus,
    Ref,
)
from . import notices
from .applications import (
    DEFAULT_DECLARATION,
    MAX_DOCUMENT_BYTES,
    MAX_DOCUMENTS,
    accepting,
    document_kinds,
    find_settings,
    new_application,
    note,
    now,
    offered_levels,
    read_document,
    store_document,
    token_matches,
)

#: The same child sent again within this long is one family pressing Send
#: twice, not two applications.
RESEND_WINDOW = timedelta(minutes=10)


def _subject(company_id: UUID) -> str:
    return f"admissions:{company_id}"


def unprocessable(message: str) -> HTTPException:
    return HTTPException(http.HTTP_422_UNPROCESSABLE_ENTITY, message)


def info(db: Session, site: WebSite) -> PublicInfo:
    from api.v1.online_payments.services.common import currency, is_ready

    from ..online import fee_for_new

    company_id = site.company_id
    settings = find_settings(db, company_id)
    is_open, _, message = accepting(db, company_id)
    levels = offered_levels(db, company_id, settings) if is_open else []
    _, fee = fee_for_new(settings, ApplicationSource.online)
    fee = fee if is_open else None
    return PublicInfo(
        application_fee=float(fee) if fee is not None else None,
        currency=currency(db, company_id) if fee is not None else None,
        fee_payable_online=fee is not None and is_ready(db, company_id),
        school=site.name,
        open=is_open,
        message=message,
        intake=settings.intake_label if settings else None,
        opens_on=settings.opens_on if settings else None,
        closes_on=settings.closes_on if settings else None,
        instructions=settings.instructions if settings and is_open else None,
        declaration=(settings.declaration if settings else None) or DEFAULT_DECLARATION,
        grade_levels=[Ref(id=lv.id, name=lv.name) for lv in levels],
        documents=document_kinds(settings) if is_open else [],
        max_file_mb=MAX_DOCUMENT_BYTES // (1024 * 1024),
        token=spam.issue_token(_subject(company_id)),
        turnstile_site_key=config.TURNSTILE_SITE_KEY
        if spam.turnstile_enabled()
        else None,
    )


def apply(
    db: Session,
    site: WebSite,
    data: PublicApplication,
    files: dict[str, UploadFile],
    *,
    ip_address: str | None,
) -> PublicApplyResult:
    company_id = site.company_id
    is_open, _, message = accepting(db, company_id)
    if not is_open:
        raise HTTPException(http.HTTP_409_CONFLICT, message)

    age = spam.token_age(_subject(company_id), data.token)
    if age is None:
        raise unprocessable("This form has expired. Reload the page and try again.")
    if not spam.turnstile_passes(data.turnstile_token, ip_address):
        raise unprocessable(
            "Please complete the visitor check and send the form again."
        )
    # A program is told nothing it can adapt to; a person never trips these.
    if spam.spam_reason(trap=data.website, age_seconds=age, texts=[]):
        raise unprocessable(
            "We couldn't take the application. Reload the page and try again."
        )

    settings = find_settings(db, company_id)
    kinds = {k.key: k for k in document_kinds(settings)}
    unknown = [key for key in files if key not in kinds]
    if unknown or len(files) > MAX_DOCUMENTS:
        raise unprocessable("A file was sent that this form does not ask for.")
    missing = {
        f"doc_{key}": f"{kind.label} is required."
        for key, kind in kinds.items()
        if kind.required and key not in files
    }
    if missing:
        raise HTTPException(
            http.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Some documents are missing.", "fields": missing},
        )

    # The same family pressing Send twice.
    again = (
        db.query(AdmApplication.id)
        .filter(
            AdmApplication.company_id == company_id,
            func.lower(AdmApplication.first_name) == data.first_name.lower(),
            func.lower(AdmApplication.last_name) == data.last_name.lower(),
            AdmApplication.date_of_birth == data.date_of_birth,
            AdmApplication.contact_email == data.guardians[0].email,
            AdmApplication.created_at >= now() - RESEND_WINDOW,
        )
        .first()
    )
    if again is not None:
        raise HTTPException(
            http.HTTP_409_CONFLICT,
            "An application for this child was sent a few minutes ago. Check "
            "your email for its reference before sending another.",
        )

    # Read every file before writing anything, so a bad one costs nothing.
    read = {
        key: (file, *read_document(file, field=f"doc_{key}"))
        for key, file in files.items()
    }
    row = new_application(
        db,
        data,
        company_id=company_id,
        source=ApplicationSource.online,
        actor_id=None,
        among=offered_levels(db, company_id, settings),
        declared_by=data.declared_by,
    )
    for key, (file, content, mime, ext) in read.items():
        store_document(
            db, row, doc_key=key, label=kinds[key].label, file_name=file.filename,
            data=content, mime=mime, ext=ext, actor_id=None,
        )  # fmt: skip
    safe_flush(db)
    body = (
        f"Application {row.reference} received from the website for "
        f"{row.child_name}, {row.grade_level.name}. Declaration accepted by "
        f"{row.declared_by}."
    )
    if read:
        body += f" Documents: {', '.join(kinds[key].label for key in read)}."
    note(db, row, None, body)
    db.refresh(row)

    emailed = notices.confirm_to_family(db, row)
    told = notices.tell_office(
        db, row, list(settings.notify_emails or []) if settings else []
    )
    if emailed or told:
        parts = []
        if emailed:
            parts.append(f"the family was emailed at {row.contact_email}")
        if told:
            parts.append(
                f"the office was told ({told} address{'' if told == 1 else 'es'})"
            )
        note(db, row, None, (" and ".join(parts) + ".").capitalize())
        db.refresh(row)
    return PublicApplyResult(
        reference=row.reference,
        child_name=row.child_name,
        status_path=notices.status_path(row),
        emailed_to=row.contact_email if emailed else None,
    )


def status(
    db: Session,
    site: WebSite,
    reference: str,
    token: str,
    payment: str | None = None,
) -> PublicStatus:
    row = (
        db.query(AdmApplication)
        .filter(
            AdmApplication.company_id == site.company_id,
            func.upper(AdmApplication.reference) == reference.strip().upper(),
        )
        .first()
    )
    # The same answer for a wrong reference and a wrong token.
    if row is None or not token_matches(row, token):
        raise HTTPException(
            http.HTTP_404_NOT_FOUND,
            "We couldn't find that application. Check the link in the email "
            "the school sent you.",
        )
    changed = row.status_changed_at.date() if row.status_changed_at else None
    return PublicStatus(
        reference=row.reference,
        child_name=row.child_name,
        grade_level=row.grade_level.name,
        intake=row.intake_label,
        status=row.status,
        status_label=notices.FAMILY_STATUS_LABELS[row.status],
        message=notices.family_message(row),
        note=row.decision_note if row.status in _SHOW_NOTE else None,
        submitted_on=row.created_at.date(),
        updated_on=changed if changed and changed != row.created_at.date() else None,
        fee=_fee(db, row, payment),
    )


def _fee(db: Session, row, payment: str | None):
    from ..online import public_fee

    return public_fee(db, row, payment)


from ..models import ApplicationStatus as _S  # noqa: E402

_SHOW_NOTE = frozenset({_S.offered, _S.waitlisted, _S.declined})
