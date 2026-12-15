"""Forms visitors fill in, and the inbox of what they sent.

A submission keeps each answer with the question it answered, so editing
or deleting a form later never rewrites what somebody sent. Submissions
have no audit trail of their own (they are the record); the form has one.
"""

import html
import re
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import String, cast, func, or_
from sqlalchemy.orm import Session
from tasks.email import send_email_task

from core.config import config
from core.context import current_actor_id
from core.db import safe_commit, safe_flush
from core.email_settings import WEBSITE_FORM_SUBMISSIONS
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error, name_taken, normalize_name

from .. import spam
from ..blocks import form_ids_in
from ..models import (
    SubmissionStatus,
    WebForm,
    WebFormSubmission,
    WebPage,
    WebSite,
)
from ..schemas import (
    Answer,
    BulkDeleteFailure,
    BulkDeleteResult,
    BulkStatusResult,
    FormField,
    FormIn,
    FormListItem,
    FormOut,
    FormUpdate,
    PublicForm,
    PublicSubmit,
    Ref,
    SubmissionListItem,
    SubmissionOut,
    SubmissionUpdate,
)
from .common import (
    changes_text,
    company_of,
    conflict,
    not_found,
    note,
    now,
    require_site,
    unprocessable,
    user_ref,
)

RES_MODEL = "web_forms"

STATUS_LABELS = {
    SubmissionStatus.new: "New",
    SubmissionStatus.read: "Read",
    SubmissionStatus.replied: "Replied",
    SubmissionStatus.spam: "Spam",
    SubmissionStatus.archived: "Archived",
}

FIELD_TYPE_LABELS = {
    "text": "Short text",
    "long_text": "Long text",
    "email": "Email",
    "phone": "Phone",
    "number": "Number",
    "date": "Date",
    "choice": "Choice",
    "checkbox": "Tick box",
    "consent": "Consent",
}

#: The longest answer each kind of question takes.
ANSWER_LIMITS = {"text": 300, "long_text": 5000, "email": 254, "phone": 40}

#: Spam is deleted after this long whatever the site's own retention says.
SPAM_RETENTION_DAYS = 30

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE = re.compile(r"^[0-9+()\-.\s]{5,40}$")
_NUMBER = re.compile(r"^-?\d{1,15}(\.\d{1,6})?$")

FORM_SORT_COLUMNS = {
    "name": func.lower(WebForm.name),
    "is_active": WebForm.is_active,
    "updated_at": WebForm.updated_at,
}

SUBMISSION_SORT_COLUMNS = {
    "created_at": WebFormSubmission.created_at,
    "submitter_name": func.lower(WebFormSubmission.submitter_name),
    "submitter_email": func.lower(WebFormSubmission.submitter_email),
    "status": WebFormSubmission.status,
}


# ── Forms ─────────────────────────────────────────────────────────────────────


def forms_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    active: bool | None = None,
    sort: str | None = None,
):
    query = db.query(WebForm).filter(WebForm.company_id == company_id)
    if active is not None:
        query = query.filter(WebForm.is_active.is_(active))
    search = ilike_any(q, WebForm.name)
    if search is not None:
        query = query.filter(search)
    return apply_sort(
        query, sort, FORM_SORT_COLUMNS, default=func.lower(WebForm.name),
        tiebreak=WebForm.id,
    )  # fmt: skip


def _counts(db: Session, form_ids: list[UUID]) -> dict[UUID, tuple[int, int]]:
    """{form id: (submissions that are not spam, new ones)}."""
    if not form_ids:
        return {}
    rows = (
        db.query(
            WebFormSubmission.form_id,
            func.count(WebFormSubmission.id).filter(
                WebFormSubmission.status != SubmissionStatus.spam
            ),
            func.count(WebFormSubmission.id).filter(
                WebFormSubmission.status == SubmissionStatus.new
            ),
        )
        .filter(WebFormSubmission.form_id.in_(form_ids))
        .group_by(WebFormSubmission.form_id)
        .all()
    )
    return {form_id: (total, new) for form_id, total, new in rows}


def used_on(
    db: Session, company_id: UUID, form_ids: list[UUID]
) -> dict[UUID, list[str]]:
    """{form id: titles of the pages that show it}."""
    used: dict[UUID, list[str]] = {form_id: [] for form_id in form_ids}
    if not form_ids:
        return used
    needles = [str(form_id) for form_id in form_ids]
    draft = cast(WebPage.draft_content, String)
    public = cast(WebPage.published_content, String)
    pages = db.query(WebPage).filter(
        WebPage.company_id == company_id,
        or_(
            *[draft.contains(needle) for needle in needles],
            *[public.contains(needle) for needle in needles],
        ),
    )
    for page in pages:
        found = form_ids_in(page.draft_content) | form_ids_in(page.published_content)
        for form_id in form_ids:
            if str(form_id) in found and page.title not in used[form_id]:
                used[form_id].append(page.title)
    return used


def _list_item(form: WebForm, counts, pages) -> FormListItem:
    total, new = counts.get(form.id, (0, 0))
    return FormListItem(
        id=form.id,
        name=form.name,
        is_active=form.is_active,
        field_count=len(form.fields or []),
        submission_count=total,
        new_count=new,
        used_on=pages.get(form.id, []),
        updated_at=form.updated_at,
    )


def decorate(db: Session, rows: list[WebForm]) -> list[FormListItem]:
    if not rows:
        return []
    ids = [row.id for row in rows]
    counts = _counts(db, ids)
    pages = used_on(db, rows[0].company_id, ids)
    return [_list_item(row, counts, pages) for row in rows]


def get_form(db: Session, form_id: UUID, company_id: UUID) -> WebForm:
    form = (
        db.query(WebForm)
        .filter(WebForm.id == form_id, WebForm.company_id == company_id)
        .first()
    )
    if form is None:
        raise not_found("Form")
    return form


def form_out(db: Session, form: WebForm) -> FormOut:
    item = _list_item(
        form, _counts(db, [form.id]), used_on(db, form.company_id, [form.id])
    )
    return FormOut(
        **item.model_dump(),
        fields=[FormField(**field) for field in form.fields or []],
        submit_label=form.submit_label,
        success_message=form.success_message,
        notify_emails=list(form.notify_emails or []),
    )


def form_options(db: Session, company_id: UUID) -> list[dict]:
    rows = (
        db.query(WebForm)
        .filter(WebForm.company_id == company_id)
        .order_by(func.lower(WebForm.name), WebForm.id)
        .all()
    )
    return [
        {"id": str(row.id), "name": row.name, "is_active": row.is_active}
        for row in rows
    ]


def _check_name(
    db: Session, company_id: UUID, name: str, exclude_id: UUID | None
) -> str:
    name = normalize_name(name)
    if name_taken(
        db,
        WebForm.name,
        name,
        scope=(WebForm.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=WebForm.id,
    ):
        raise field_error("name", f"A form named '{name}' already exists.")
    return name


def create_form(
    db: Session, data: FormIn, *, company_id: UUID, actor_id: UUID | None
) -> FormOut:
    require_site(db, company_id)
    form = WebForm(
        company_id=company_id,
        name=_check_name(db, company_id, data.name, None),
        fields=[field.model_dump() for field in data.fields],
        submit_label=data.submit_label,
        success_message=data.success_message,
        notify_emails=data.notify_emails,
        is_active=data.is_active,
    )
    db.add(form)
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=form.id, company_id=company_id,
        actor_id=actor_id,
        body=f"Form created with {len(data.fields)} question(s).",
    )  # fmt: skip
    db.refresh(form)
    return form_out(db, form)


def _field_changes(old: list[dict], new: list[dict]) -> list[str]:
    old_by_key = {f["key"]: f for f in old}
    new_by_key = {f["key"]: f for f in new}
    parts = []
    added = [f["label"] for f in new if f["key"] not in old_by_key]
    removed = [f["label"] for f in old if f["key"] not in new_by_key]
    changed = [
        f["label"] for f in new if f["key"] in old_by_key and old_by_key[f["key"]] != f
    ]
    if added:
        parts.append("added " + ", ".join(f"'{label}'" for label in added))
    if removed:
        parts.append("removed " + ", ".join(f"'{label}'" for label in removed))
    if changed:
        parts.append("changed " + ", ".join(f"'{label}'" for label in changed))
    kept_old = [f["key"] for f in old if f["key"] in new_by_key]
    kept_new = [f["key"] for f in new if f["key"] in old_by_key]
    if kept_old != kept_new:
        parts.append("reordered the questions")
    return parts


def update_form(
    db: Session, form_id: UUID, data: FormUpdate, *, company_id: UUID, actor_id: UUID
) -> FormOut:
    form = get_form(db, form_id, company_id)
    values = data.model_dump(exclude_unset=True)
    changes: list[tuple[str, object, object]] = []
    notes: list[str] = []

    for field, label in (
        ("name", "Name"),
        ("submit_label", "Button text"),
        ("success_message", "Thank-you message"),
        ("is_active", "Active"),
        ("fields", "Questions"),
        ("notify_emails", "Addresses to tell"),
    ):
        if field in values and values[field] is None:
            raise field_error(field, f"{label} is required.")

    if "name" in values:
        name = _check_name(db, company_id, values["name"], form.id)
        if name != form.name:
            changes.append(("Name", form.name, name))
            form.name = name
    for field, label in (
        ("submit_label", "Button text"),
        ("success_message", "Thank-you message"),
        ("is_active", "Active"),
    ):
        if field in values and values[field] != getattr(form, field):
            changes.append((label, getattr(form, field), values[field]))
            setattr(form, field, values[field])
    if "notify_emails" in values and values["notify_emails"] != list(
        form.notify_emails or []
    ):
        changes.append(
            (
                "Addresses to tell",
                ", ".join(form.notify_emails or []),
                ", ".join(values["notify_emails"]),
            )
        )
        form.notify_emails = values["notify_emails"]
    if "fields" in values:
        new_fields = [field.model_dump() for field in data.fields or []]
        parts = _field_changes(form.fields or [], new_fields)
        if parts:
            notes.append("Questions: " + "; ".join(parts) + ".")
            form.fields = new_fields

    if not changes and not notes:
        return form_out(db, form)
    safe_flush(db)
    body = " ".join(filter(None, [changes_text(changes), *notes]))
    note(
        db, res_model=RES_MODEL, res_id=form.id, company_id=company_id,
        actor_id=actor_id, body=body,
    )  # fmt: skip
    db.refresh(form)
    return form_out(db, form)


def _delete_problem(pages: list[str]) -> str | None:
    if not pages:
        return None
    shown = ", ".join(f"'{title}'" for title in pages[:3])
    more = len(pages) - 3
    if more > 0:
        shown += f" and {more} more"
    return (
        f"This form is on the page {shown}. Take it off the page first, or "
        "switch the form off to stop it taking messages."
    )


def delete_form(db: Session, form_id: UUID, *, company_id: UUID) -> None:
    form = get_form(db, form_id, company_id)
    problem = _delete_problem(used_on(db, company_id, [form.id])[form.id])
    if problem:
        raise conflict(problem)
    db.delete(form)
    safe_commit(db)


def bulk_delete_forms(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    rows = (
        db.query(WebForm)
        .filter(WebForm.company_id == company_id, WebForm.id.in_(ids))
        .all()
    )
    pages = used_on(db, company_id, [row.id for row in rows])
    deleted = 0
    failed: list[BulkDeleteFailure] = []
    for form in rows:
        problem = _delete_problem(pages[form.id])
        if problem:
            failed.append(
                BulkDeleteFailure(id=form.id, label=form.name, reason=problem)
            )
            continue
        db.delete(form)
        deleted += 1
    safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)


# ── The public side ───────────────────────────────────────────────────────────


def public_form(form: WebForm) -> PublicForm:
    return PublicForm(
        id=form.id,
        fields=[FormField(**field) for field in form.fields or []],
        submit_label=form.submit_label,
        token=spam.issue_token(form.id),
    )


def _clean_answer(field: dict, raw) -> tuple[str | bool | None, str | None]:
    """(the answer as stored, or an error message)."""
    kind, label = field["type"], field["label"]
    required = field.get("required", False)
    if kind in {"checkbox", "consent"}:
        ticked = raw is True or (
            isinstance(raw, str) and raw.lower() in {"true", "on", "yes", "1"}
        )
        if required and not ticked:
            if kind == "consent":
                return None, "Please tick this box to continue."
            return None, f"{label} is required."
        return ticked, None

    text = (
        " ".join(raw.split()) if isinstance(raw, str) and kind != "long_text" else raw
    )
    if isinstance(text, str):
        text = text.strip()
    if not isinstance(text, str) or not text:
        return None, (f"{label} is required." if required else None)

    limit = ANSWER_LIMITS.get(kind)
    if limit and len(text) > limit:
        return None, f"{label} must be {limit} characters or fewer."
    if kind == "email" and not _EMAIL.match(text):
        return None, f"{label} must be an email address, like name@example.org."
    if kind == "phone" and not _PHONE.match(text):
        return None, f"{label} must be a phone number."
    if kind == "number" and not _NUMBER.match(text):
        return None, f"{label} must be a number."
    if kind == "date":
        try:
            date.fromisoformat(text)
        except ValueError:
            return None, f"{label} must be a date."
    if kind == "choice" and text not in field.get("options", []):
        return None, f"Choose one of the options for {label}."
    return text, None


def _answer_text(value) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return value or ""


def _submitter(answers: list[dict]) -> tuple[str | None, str | None]:
    email = next(
        (a["value"] for a in answers if a["type"] == "email" and a["value"]), None
    )
    name = next(
        (
            a["value"]
            for a in answers
            if a["type"] == "text" and a["value"] and "name" in a["label"].lower()
        ),
        None,
    ) or next((a["value"] for a in answers if a["type"] == "text" and a["value"]), None)
    return (name[:200] if name else None), (email[:254] if email else None)


def submit(
    db: Session,
    form: WebForm,
    data: PublicSubmit,
    *,
    ip_address: str | None,
    user_agent: str | None,
) -> str:
    """Take a visitor's answers. Returns the form's thank-you message."""
    if not form.is_active:
        raise conflict("This form is not taking messages at the moment.")
    age = spam.token_age(form.id, data.token)
    if age is None:
        raise unprocessable("This form has expired. Reload the page and try again.")

    errors: dict[str, str] = {}
    answers: list[dict] = []
    for field in form.fields or []:
        value, error = _clean_answer(field, data.answers.get(field["key"]))
        if error:
            errors[field["key"]] = error
            continue
        answers.append(
            {
                "key": field["key"],
                "label": field["label"],
                "type": field["type"],
                "value": value,
            }
        )
    if errors:
        from fastapi import HTTPException
        from starlette import status

        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Please check the highlighted answers.",
                "fields": errors,
            },
        )
    if not any(a["value"] not in (None, "", False) for a in answers):
        raise unprocessable("Please fill in the form before sending it.")

    if not spam.turnstile_passes(data.turnstile_token, ip_address):
        raise unprocessable(
            "Please complete the visitor check and send the form again."
        )

    texts = [a["value"] for a in answers if isinstance(a["value"], str)]
    reason = spam.spam_reason(trap=data.website, age_seconds=age, texts=texts)
    name, email = _submitter(answers)
    submission = WebFormSubmission(
        company_id=form.company_id,
        form_id=form.id,
        data=answers,
        submitter_name=name,
        submitter_email=email,
        search_text=" ".join(_answer_text(a["value"]) for a in answers).lower()[:20000],
        status=SubmissionStatus.spam if reason else SubmissionStatus.new,
        spam_reason=reason,
        page_path=(data.page_path or "")[:300] or None,
        ip_address=(ip_address or "")[:45] or None,
        user_agent=(user_agent or "")[:300] or None,
    )
    db.add(submission)
    safe_commit(db)
    if reason is None:
        _notify(db, form, submission)
    # A program is told the same as a person: it learns nothing to adapt to.
    return form.success_message


def submission_email(*, site: str, form: str, answers: list[dict], link: str) -> str:
    """The email to staff. Every value is escaped: a stranger typed them."""
    e = html.escape
    rows = "".join(
        f'<tr><td style="padding:4px 12px 4px 0;vertical-align:top;color:#555;">'
        f'{e(a["label"])}</td><td style="padding:4px 0;white-space:pre-wrap;">'
        f"{e(_answer_text(a['value'])) or '—'}</td></tr>"
        for a in answers
    )
    return f"""
    <div style="font-family: sans-serif; max-width: 560px;">
      <p>Someone sent the form <strong>{e(form)}</strong> on the {e(site)} website.</p>
      <table style="border-collapse: collapse;">{rows}</table>
      <p><a href="{e(link)}">Open it in {e(config.APP_NAME)}</a></p>
    </div>
    """


def _notify(db: Session, form: WebForm, submission: WebFormSubmission) -> None:
    addresses = list(form.notify_emails or [])
    if not addresses:
        return
    site = db.query(WebSite).filter(WebSite.company_id == form.company_id).first()
    site_name = site.name if site else company_of(db, form.company_id).company_name
    link = f"{config.FRONTEND_URL}/website/messages/{submission.id}"
    body = submission_email(
        site=site_name, form=form.name, answers=submission.data, link=link
    )
    who = submission.submitter_name or submission.submitter_email or "a visitor"
    subject = " ".join(f"{form.name}: message from {who}".split())[:200]
    for address in addresses:
        send_email_task.delay(
            address,
            subject,
            body,
            category=WEBSITE_FORM_SUBMISSIONS,
            company_id=str(form.company_id),
        )


# ── The inbox ─────────────────────────────────────────────────────────────────


def submissions_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    form_id: UUID | None = None,
    status: SubmissionStatus | None = None,
    box: str | None = None,
    sort: str | None = None,
):
    """``box`` is the inbox's own view: ``inbox`` (new, read and replied),
    ``spam``, ``archived`` or ``all``; ``status`` narrows it to one status
    (so spam is never listed in the inbox, whatever status is asked for)."""
    query = db.query(WebFormSubmission).filter(
        WebFormSubmission.company_id == company_id
    )
    if form_id is not None:
        query = query.filter(WebFormSubmission.form_id == form_id)
    if status is not None:
        query = query.filter(WebFormSubmission.status == status)
    if box == "spam":
        query = query.filter(WebFormSubmission.status == SubmissionStatus.spam)
    elif box == "archived":
        query = query.filter(WebFormSubmission.status == SubmissionStatus.archived)
    elif box != "all":
        query = query.filter(
            WebFormSubmission.status.in_(
                [SubmissionStatus.new, SubmissionStatus.read, SubmissionStatus.replied]
            )
        )
    search = ilike_any(
        q,
        WebFormSubmission.submitter_name,
        WebFormSubmission.submitter_email,
        WebFormSubmission.search_text,
    )
    if search is not None:
        query = query.filter(search)
    return apply_sort(
        query,
        sort,
        SUBMISSION_SORT_COLUMNS,
        default=WebFormSubmission.created_at.desc(),
        tiebreak=WebFormSubmission.id,
    )


def _preview(row: WebFormSubmission) -> str:
    longest = ""
    for answer in row.data or []:
        if answer.get("type") == "long_text" and isinstance(answer.get("value"), str):
            longest = answer["value"]
            break
    if not longest:
        longest = " · ".join(
            _answer_text(a.get("value"))
            for a in row.data or []
            if a.get("type") not in {"email", "consent"} and a.get("value")
        )
    longest = " ".join(longest.split())
    return longest[:160] + ("…" if len(longest) > 160 else "")


def submission_item(row: WebFormSubmission) -> SubmissionListItem:
    return SubmissionListItem(
        id=row.id,
        form=Ref(id=row.form_id, name=row.form.name),
        submitter_name=row.submitter_name,
        submitter_email=row.submitter_email,
        preview=_preview(row),
        status=row.status,
        spam_reason=row.spam_reason,
        created_at=row.created_at,
    )


def decorate_submissions(rows: list[WebFormSubmission]) -> list[SubmissionListItem]:
    return [submission_item(row) for row in rows]


def get_submission(
    db: Session, submission_id: UUID, company_id: UUID
) -> WebFormSubmission:
    row = (
        db.query(WebFormSubmission)
        .filter(
            WebFormSubmission.id == submission_id,
            WebFormSubmission.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise not_found("Message")
    return row


def submission_out(row: WebFormSubmission) -> SubmissionOut:
    return SubmissionOut(
        **submission_item(row).model_dump(),
        answers=[Answer(**answer) for answer in row.data or []],
        notes=row.notes,
        page_path=row.page_path,
        handled_by=user_ref(row.handled_by),
        updated_at=row.updated_at,
    )


def open_submission(
    db: Session,
    submission_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    can_update: bool,
) -> SubmissionOut:
    """Read one. Opening a new message marks it read, for someone who may
    file messages (a viewer looking does not change it)."""
    row = get_submission(db, submission_id, company_id)
    if can_update and row.status == SubmissionStatus.new:
        row.status = SubmissionStatus.read
        row.handled_by_id = actor_id
        safe_commit(db)
        db.refresh(row)
    return submission_out(row)


def update_submission(
    db: Session,
    submission_id: UUID,
    data: SubmissionUpdate,
    *,
    company_id: UUID,
    actor_id: UUID,
) -> SubmissionOut:
    row = get_submission(db, submission_id, company_id)
    values = data.model_dump(exclude_unset=True)
    if "status" in values:
        if values["status"] is None:
            raise field_error("status", "Status is required.")
        if values["status"] != row.status:
            row.status = values["status"]
            row.handled_by_id = actor_id
            if row.status != SubmissionStatus.spam:
                row.spam_reason = None
    if "notes" in values:
        row.notes = values["notes"]
    safe_commit(db)
    db.refresh(row)
    return submission_out(row)


def bulk_status(
    db: Session,
    ids: list[UUID],
    status: SubmissionStatus,
    *,
    company_id: UUID,
    actor_id: UUID,
) -> BulkStatusResult:
    rows = (
        db.query(WebFormSubmission)
        .filter(
            WebFormSubmission.company_id == company_id, WebFormSubmission.id.in_(ids)
        )
        .all()
    )
    updated = 0
    for row in rows:
        if row.status == status:
            continue
        row.status = status
        row.handled_by_id = actor_id
        if status != SubmissionStatus.spam:
            row.spam_reason = None
        updated += 1
    safe_commit(db)
    return BulkStatusResult(updated=updated)


def _deleted_note(db: Session, company_id: UUID, form_id: UUID, body: str) -> None:
    """Messages have no thread of their own: a deletion is written on the
    form's, without the visitor's details."""
    note(
        db, res_model="web_forms", res_id=form_id, company_id=company_id,
        actor_id=current_actor_id.get(), body=body,
    )  # fmt: skip


def delete_submission(db: Session, submission_id: UUID, *, company_id: UUID) -> None:
    row = get_submission(db, submission_id, company_id)
    form_id = row.form_id
    body = (
        f"A message received on {row.created_at:%d %b %Y} was deleted "
        f"(status: {STATUS_LABELS[row.status]})."
    )
    db.delete(row)
    safe_flush(db)
    _deleted_note(db, company_id, form_id, body)


def bulk_delete_submissions(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    rows = (
        db.query(WebFormSubmission)
        .filter(
            WebFormSubmission.company_id == company_id, WebFormSubmission.id.in_(ids)
        )
        .all()
    )
    per_form: dict[UUID, int] = {}
    for row in rows:
        per_form[row.form_id] = per_form.get(row.form_id, 0) + 1
        db.delete(row)
    safe_flush(db)
    for form_id, count in per_form.items():
        _deleted_note(
            db,
            company_id,
            form_id,
            "1 message was deleted."
            if count == 1
            else f"{count} messages were deleted.",
        )
    safe_commit(db)
    return BulkDeleteResult(deleted=len(rows))


def export_rows(
    db: Session, *, company_id: UUID, form_id: UUID, limit: int = 5000
) -> dict:
    """One form's messages as a table: a column per question ever asked."""
    form = get_form(db, form_id, company_id)
    matching = db.query(WebFormSubmission).filter(
        WebFormSubmission.company_id == company_id,
        WebFormSubmission.form_id == form.id,
        WebFormSubmission.status != SubmissionStatus.spam,
    )
    total = matching.count()
    rows = (
        matching.order_by(WebFormSubmission.created_at.desc(), WebFormSubmission.id)
        .limit(limit)
        .all()
    )
    columns: list[dict] = [
        {"key": f["key"], "label": f["label"]} for f in form.fields or []
    ]
    known = {c["key"] for c in columns}
    for row in rows:
        for answer in row.data or []:
            if answer["key"] not in known:
                known.add(answer["key"])
                columns.append({"key": answer["key"], "label": answer["label"]})
    return {
        "form": form.name,
        # More than fit: the newest ``limit`` are in the file and the screen
        # says so.
        "total": total,
        "truncated": total > len(rows),
        "columns": columns,
        "rows": [
            {
                "received": row.created_at.isoformat(),
                "status": STATUS_LABELS[row.status],
                "answers": {
                    a["key"]: _answer_text(a.get("value")) for a in row.data or []
                },
            }
            for row in rows
        ],
    }


def purge_old(db: Session) -> int:
    """Delete spam past its 30 days, and every message past the site's own
    retention when it has one. Daily, from beat."""
    cutoff = now() - timedelta(days=SPAM_RETENTION_DAYS)
    deleted = (
        db.query(WebFormSubmission)
        .filter(
            WebFormSubmission.status == SubmissionStatus.spam,
            WebFormSubmission.created_at < cutoff,
        )
        .delete(synchronize_session=False)
    )
    sites = (
        db.query(WebSite).filter(WebSite.submission_retention_days.isnot(None)).all()
    )
    for site in sites:
        cutoff = now() - timedelta(days=site.submission_retention_days)
        deleted += (
            db.query(WebFormSubmission)
            .filter(
                WebFormSubmission.company_id == site.company_id,
                WebFormSubmission.created_at < cutoff,
            )
            .delete(synchronize_session=False)
        )
    safe_commit(db)
    return deleted
