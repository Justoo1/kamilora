"""Announcements from the school to its families.

What may happen to one is two maps, enforced here (CB-27):

``EDITABLE``     the fields that can change in each state: everything in a
                 draft, only ``pinned`` once published, nothing withdrawn.
``TRANSITIONS``  from → to → the verb it needs: publish a draft (``publish``),
                 withdraw a published one with a reason (``publish``), put a
                 withdrawn one back to draft (``update``).

Publishing shows it in the portal at once and queues the email
(``app.tasks.portal.email_announcement``), which goes once and only when the
``portal_announcements`` kind is on. Only drafts can be deleted.

Who it is for: the students of the whole school, of some grade levels or of
some classes (their class this year), and their guardians and/or the
students themselves. A family sees it when one of their children is in the
audience.
"""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Query, Session

from api.v1.chatter.models import MessageType
from api.v1.chatter.schemas import MessageCreate
from api.v1.chatter.services import post_message
from api.v1.school.models import (
    EnrollmentStatus,
    SchClass,
    SchEnrollment,
    SchGradeLevel,
    SchStudent,
    StudentStatus,
)
from api.v1.school.services.common import current_year
from api.v1.users.models import PortalKind, User
from api.v1.website.sanitize import clean_html, html_to_text, is_empty_html
from core.db import safe_commit
from core.email_settings import PORTAL_ANNOUNCEMENTS, email_enabled
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import clean_text, field_error

from ..models import (
    AnnouncementStatus,
    Audience,
    PortalAnnouncement,
    announcement_classes,
    announcement_grade_levels,
)
from ..schemas import (
    AnnouncementBrief,
    AnnouncementIn,
    AnnouncementListItem,
    AnnouncementOut,
    AnnouncementUpdate,
    BulkResult,
    FamilyAnnouncement,
    Ref,
)
from .common import now, user_ref
from .notices import recipients

S = AnnouncementStatus
RES_MODEL = "portal_announcements"

STATUS_LABELS = {S.draft: "Draft", S.published: "Published", S.withdrawn: "Withdrawn"}
AUDIENCE_LABELS = {
    Audience.school: "Whole school",
    Audience.grade_levels: "Grade levels",
    Audience.classes: "Classes",
}

EDITABLE: dict[AnnouncementStatus, frozenset[str]] = {
    S.draft: frozenset(
        {
            "title",
            "body",
            "audience",
            "grade_level_ids",
            "class_ids",
            "for_guardians",
            "for_students",
            "pinned",
        }
    ),
    S.published: frozenset({"pinned"}),
    S.withdrawn: frozenset(),
}

TRANSITIONS: dict[AnnouncementStatus, dict[AnnouncementStatus, str]] = {
    S.draft: {S.published: "publish"},
    S.published: {S.withdrawn: "publish"},
    S.withdrawn: {S.draft: "update"},
}


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


def note(db: Session, row: PortalAnnouncement, actor_id, body: str) -> None:
    """A system entry on the announcement's thread (undeletable). Commits."""
    post_message(
        db,
        res_model=RES_MODEL,
        res_id=row.id,
        company_id=row.company_id,
        author_id=actor_id,
        data=MessageCreate(body=body, is_internal=True, message_type=MessageType.note),
        auto_follow=False,
        is_system=True,
    )


def get_row(db: Session, announcement_id: UUID, company_id: UUID) -> PortalAnnouncement:
    row = (
        db.query(PortalAnnouncement)
        .filter(
            PortalAnnouncement.id == announcement_id,
            PortalAnnouncement.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Announcement not found.")
    return row


# ── Audience ──────────────────────────────────────────────────────────────────


def audience_text(row: PortalAnnouncement) -> str:
    if row.audience == Audience.grade_levels:
        where = ", ".join(g.name for g in row.grade_levels) or "no grade level"
    elif row.audience == Audience.classes:
        where = ", ".join(c.name for c in row.classes) or "no class"
    else:
        where = "Whole school"
    who = []
    if row.for_guardians:
        who.append("guardians")
    if row.for_students:
        who.append("students")
    return f"{where} — {' and '.join(who) or 'nobody'}"


def _enrolled(db: Session, company_id: UUID):
    """Active enrollments this year (or any active one, with no current
    year), joined to their class."""
    year = current_year(db, company_id)
    q = (
        db.query(SchEnrollment.student_id, SchClass.id, SchClass.grade_level_id)
        .join(SchClass, SchClass.id == SchEnrollment.class_id)
        .filter(
            SchEnrollment.company_id == company_id,
            SchEnrollment.status == EnrollmentStatus.active,
        )
    )
    if year is not None:
        q = q.filter(SchEnrollment.academic_year_id == year.id)
    return q


def audience_student_ids(db: Session, row: PortalAnnouncement) -> list[UUID]:
    company_id = row.company_id
    students = db.query(SchStudent.id).filter(
        SchStudent.company_id == company_id, SchStudent.status == StudentStatus.active
    )
    if row.audience == Audience.school:
        return [sid for (sid,) in students.all()]
    enrolled = _enrolled(db, company_id)
    if row.audience == Audience.grade_levels:
        ids = [g.id for g in row.grade_levels]
        rows = enrolled.filter(SchClass.grade_level_id.in_(ids)).all() if ids else []
    else:
        ids = [c.id for c in row.classes]
        rows = enrolled.filter(SchClass.id.in_(ids)).all() if ids else []
    wanted = {r[0] for r in rows}
    if not wanted:
        return []
    return [sid for (sid,) in students.filter(SchStudent.id.in_(wanted)).all()]


def student_places(
    db: Session, company_id: UUID, student_ids: list[UUID]
) -> tuple[set[UUID], set[UUID]]:
    """The classes and grade levels these students are in this year."""
    if not student_ids:
        return set(), set()
    rows = (
        _enrolled(db, company_id)
        .filter(SchEnrollment.student_id.in_(student_ids))
        .all()
    )
    return {r[1] for r in rows}, {r[2] for r in rows if r[2] is not None}


# ── Staff: lists and one announcement ─────────────────────────────────────────

SORT_COLUMNS = {
    "title": func.lower(PortalAnnouncement.title),
    "status": PortalAnnouncement.status,
    "audience": PortalAnnouncement.audience,
    "published_at": PortalAnnouncement.published_at,
    "updated_at": PortalAnnouncement.updated_at,
    "pinned": PortalAnnouncement.pinned,
}


def announcements_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None,
    status_: AnnouncementStatus | None,
    sort: str | None,
) -> Query:
    query = db.query(PortalAnnouncement).filter(
        PortalAnnouncement.company_id == company_id
    )
    match = ilike_any(q, PortalAnnouncement.title, PortalAnnouncement.body)
    if match is not None:
        query = query.filter(match)
    if status_ is not None:
        query = query.filter(PortalAnnouncement.status == status_)
    return apply_sort(
        query,
        sort,
        SORT_COLUMNS,
        default=PortalAnnouncement.created_at.desc(),
        tiebreak=PortalAnnouncement.id,
    )


def _item(row: PortalAnnouncement) -> dict:
    return {
        "id": row.id,
        "title": row.title,
        "status": row.status,
        "audience": row.audience,
        "audience_text": audience_text(row),
        "for_guardians": row.for_guardians,
        "for_students": row.for_students,
        "pinned": row.pinned,
        "author": user_ref(row.author),
        "published_at": row.published_at,
        "emailed_at": row.emailed_at,
        "emailed_count": row.emailed_count,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def decorate(rows: list[PortalAnnouncement]) -> list[AnnouncementListItem]:
    return [AnnouncementListItem(**_item(r)) for r in rows]


def to_out(db: Session, row: PortalAnnouncement) -> AnnouncementOut:
    students = audience_student_ids(db, row)
    return AnnouncementOut(
        **_item(row),
        body=row.body,
        grade_levels=[Ref(id=g.id, name=g.name) for g in row.grade_levels],
        classes=[Ref(id=c.id, name=c.name) for c in row.classes],
        published_by=user_ref(row.published_by),
        withdrawn_at=row.withdrawn_at,
        withdrawn_reason=row.withdrawn_reason,
        reach_students=len(students),
        reach_emails=(
            row.emailed_count
            if row.emailed_at is not None and row.emailed_count is not None
            else len(recipients(db, row, students))
        ),
        email_on=email_enabled(PORTAL_ANNOUNCEMENTS, row.company_id, db=db),
    )


def get_announcement(
    db: Session, announcement_id: UUID, *, company_id: UUID
) -> AnnouncementOut:
    return to_out(db, get_row(db, announcement_id, company_id))


# ── Writes ────────────────────────────────────────────────────────────────────


def _grade_levels(
    db: Session, ids: list[UUID], company_id: UUID
) -> list[SchGradeLevel]:
    ids = list(dict.fromkeys(ids))
    if not ids:
        return []
    rows = (
        db.query(SchGradeLevel)
        .filter(SchGradeLevel.id.in_(ids), SchGradeLevel.company_id == company_id)
        .all()
    )
    if len(rows) != len(ids):
        raise field_error("grade_level_ids", "A chosen grade level was not found.")
    return rows


def _classes(db: Session, ids: list[UUID], company_id: UUID) -> list[SchClass]:
    ids = list(dict.fromkeys(ids))
    if not ids:
        return []
    rows = (
        db.query(SchClass)
        .filter(SchClass.id.in_(ids), SchClass.company_id == company_id)
        .all()
    )
    if len(rows) != len(ids):
        raise field_error("class_ids", "A chosen class was not found.")
    return rows


def _check(row: PortalAnnouncement) -> None:
    """The rules a saved announcement always meets."""
    if not row.title:
        raise field_error("title", "Title is required.")
    if not (row.for_guardians or row.for_students):
        raise field_error(
            "for_guardians", "Choose who it is for: guardians, students or both."
        )
    if row.audience == Audience.grade_levels and not row.grade_levels:
        raise field_error("grade_level_ids", "Choose at least one grade level.")
    if row.audience == Audience.classes and not row.classes:
        raise field_error("class_ids", "Choose at least one class.")


def _names(items) -> str:
    return ", ".join(i.name for i in items) or "(none)"


def create_announcement(
    db: Session, data: AnnouncementIn, *, company_id: UUID, actor_id: UUID
) -> AnnouncementOut:
    row = PortalAnnouncement(
        company_id=company_id,
        title=clean_text(data.title) or "",
        body=clean_html(data.body),
        audience=data.audience,
        for_guardians=data.for_guardians,
        for_students=data.for_students,
        pinned=data.pinned,
        status=S.draft,
        author_id=actor_id,
    )
    row.grade_levels = (
        _grade_levels(db, data.grade_level_ids, company_id)
        if data.audience == Audience.grade_levels
        else []
    )
    row.classes = (
        _classes(db, data.class_ids, company_id)
        if data.audience == Audience.classes
        else []
    )
    _check(row)
    db.add(row)
    safe_commit(db)
    note(db, row, actor_id, f"Announcement created: {audience_text(row)}.")
    db.refresh(row)
    return to_out(db, row)


def update_announcement(
    db: Session,
    announcement_id: UUID,
    data: AnnouncementUpdate,
    *,
    company_id: UUID,
    actor_id: UUID,
    can_publish: bool,
) -> AnnouncementOut:
    row = get_row(db, announcement_id, company_id)
    changes = data.model_dump(exclude_unset=True)
    allowed = EDITABLE[row.status]
    refused = [k for k in changes if k not in allowed]
    if refused:
        if row.status == S.draft:
            raise _conflict("That can't be changed.")
        raise _conflict(
            f"A {STATUS_LABELS[row.status].lower()} announcement can't be edited"
            + (" except to pin or unpin it." if allowed else ".")
        )
    if row.status != S.draft and not can_publish:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Pinning a published announcement needs Portal Manager.",
        )
    extra: list[str] = []
    if "title" in changes:
        row.title = clean_text(changes["title"]) or ""
    if "body" in changes:
        body = clean_html(changes["body"])
        if body != row.body:
            extra.append("Message changed.")
        row.body = body
    for key in ("for_guardians", "for_students", "pinned"):
        if key in changes and changes[key] is not None:
            setattr(row, key, changes[key])
    if "audience" in changes and changes["audience"] is not None:
        old_audience = row.audience
        row.audience = changes["audience"]
        if row.audience != old_audience:
            extra.append(
                f"Who it is for: {AUDIENCE_LABELS[old_audience]} → "
                f"{AUDIENCE_LABELS[row.audience]}."
            )
    old_grades, old_classes = _names(row.grade_levels), _names(row.classes)
    if row.audience == Audience.grade_levels:
        if changes.get("grade_level_ids") is not None:
            row.grade_levels = _grade_levels(db, changes["grade_level_ids"], company_id)
    else:
        row.grade_levels = []
    if row.audience == Audience.classes:
        if changes.get("class_ids") is not None:
            row.classes = _classes(db, changes["class_ids"], company_id)
    else:
        row.classes = []
    _check(row)
    if _names(row.grade_levels) != old_grades:
        extra.append(f"Grade levels: {old_grades} → {_names(row.grade_levels)}")
    if _names(row.classes) != old_classes:
        extra.append(f"Classes: {old_classes} → {_names(row.classes)}")
    safe_commit(db)
    if extra:
        note(db, row, actor_id, " ".join(extra))
    db.refresh(row)
    return to_out(db, row)


def _move(row: PortalAnnouncement, to: AnnouncementStatus) -> None:
    if to not in TRANSITIONS[row.status]:
        raise _conflict(
            f"A {STATUS_LABELS[row.status].lower()} announcement can't be "
            f"{STATUS_LABELS[to].lower()}."
        )


def publish(
    db: Session, announcement_id: UUID, *, company_id: UUID, actor_id: UUID
) -> tuple[AnnouncementOut, bool]:
    """Returns the announcement and whether to queue its email."""
    row = get_row(db, announcement_id, company_id)
    _move(row, S.published)
    _check(row)
    if is_empty_html(row.body):
        raise field_error("body", "Write the message before publishing.")
    row.status = S.published
    row.published_at = now()
    row.published_by_id = actor_id
    safe_commit(db)
    note(db, row, actor_id, f"Published to the portal: {audience_text(row)}.")
    db.refresh(row)
    send = row.emailed_at is None
    return to_out(db, row), send


def withdraw(
    db: Session, announcement_id: UUID, reason: str, *, company_id: UUID, actor_id: UUID
) -> AnnouncementOut:
    row = get_row(db, announcement_id, company_id)
    _move(row, S.withdrawn)
    reason = clean_text(reason)
    if not reason:
        raise field_error("reason", "Reason is required.")
    row.status = S.withdrawn
    row.withdrawn_at = now()
    row.withdrawn_reason = reason
    safe_commit(db)
    note(db, row, actor_id, f"Withdrawn from the portal: {reason}")
    db.refresh(row)
    return to_out(db, row)


def to_draft(
    db: Session, announcement_id: UUID, *, company_id: UUID, actor_id: UUID
) -> AnnouncementOut:
    row = get_row(db, announcement_id, company_id)
    _move(row, S.draft)
    row.status = S.draft
    safe_commit(db)
    note(
        db,
        row,
        actor_id,
        "Back to draft."
        + (
            " It was emailed before and will not be emailed again."
            if row.emailed_at
            else ""
        ),
    )
    db.refresh(row)
    return to_out(db, row)


def bulk_delete(db: Session, ids: list[UUID], *, company_id: UUID) -> BulkResult:
    done = 0
    skipped: list[str] = []
    for announcement_id in dict.fromkeys(ids):
        row = (
            db.query(PortalAnnouncement)
            .filter(
                PortalAnnouncement.id == announcement_id,
                PortalAnnouncement.company_id == company_id,
            )
            .first()
        )
        if row is None:
            skipped.append("An announcement was not found.")
            continue
        if row.status != S.draft:
            skipped.append(
                f"“{row.title}” is {STATUS_LABELS[row.status].lower()}: only drafts "
                "can be deleted."
            )
            continue
        db.delete(row)
        done += 1
    safe_commit(db)
    return BulkResult(done=done, skipped=skipped)


# ── Families ──────────────────────────────────────────────────────────────────


def family_query(
    db: Session, user: User, student_ids: list[UUID], company_id: UUID
) -> Query | None:
    """Published announcements for one of these students' families."""
    if not student_ids:
        return None
    class_ids, grade_ids = student_places(db, company_id, student_ids)
    reader = (
        PortalAnnouncement.for_students
        if user.portal_kind == PortalKind.student
        else PortalAnnouncement.for_guardians
    )
    in_audience = [PortalAnnouncement.audience == Audience.school]
    if grade_ids:
        in_audience.append(
            PortalAnnouncement.id.in_(
                db.query(announcement_grade_levels.c.announcement_id).filter(
                    announcement_grade_levels.c.grade_level_id.in_(grade_ids)
                )
            )
        )
    if class_ids:
        in_audience.append(
            PortalAnnouncement.id.in_(
                db.query(announcement_classes.c.announcement_id).filter(
                    announcement_classes.c.class_id.in_(class_ids)
                )
            )
        )
    return (
        db.query(PortalAnnouncement)
        .filter(
            PortalAnnouncement.company_id == company_id,
            PortalAnnouncement.status == S.published,
            reader.is_(True),
            or_(*in_audience),
        )
        .order_by(
            PortalAnnouncement.pinned.desc(),
            PortalAnnouncement.published_at.desc(),
            PortalAnnouncement.id,
        )
    )


def excerpt(body: str, length: int = 160) -> str:
    text = html_to_text(body)
    return text if len(text) <= length else text[: length - 1].rstrip() + "…"


def brief(row: PortalAnnouncement) -> AnnouncementBrief:
    return AnnouncementBrief(
        id=row.id,
        title=row.title,
        excerpt=excerpt(row.body),
        pinned=row.pinned,
        published_at=row.published_at,
    )


def family_out(row: PortalAnnouncement) -> FamilyAnnouncement:
    return FamilyAnnouncement(
        id=row.id,
        title=row.title,
        body=row.body,
        pinned=row.pinned,
        published_at=row.published_at,
        audience_text=audience_text(row).split(" — ")[0],
    )
