"""Family accounts: invitations, their state, switching them off and on, and
accepting an invitation.

A portal account is a ``users`` row with ``portal_kind`` and no security
groups. It is created inactive when staff invite someone and becomes
active when the family opens the emailed link and chooses a password (no
temporary password, unlike staff activation). The link is signed, works
for seven days, and only the latest one works: it carries the time the
invitation was sent, which a resend changes.

A guardian whose address already signs in as staff here is linked to that
sign-in instead (staff who are parents keep one sign-in and open their
children from "My children"). An address used by any other account, here
or at another school, is refused: one address is one sign-in.

Each step is noted on the student's or guardian's thread.
"""

import secrets
from datetime import datetime
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import func
from sqlalchemy.orm import Query, Session, joinedload

from api.v1.auth.audit import EventType, log_auth_event
from api.v1.partners.models import Partner
from api.v1.school.models import (
    EnrollmentStatus,
    SchClass,
    SchEnrollment,
    SchGuardianLink,
    SchStudent,
    StudentStatus,
)
from api.v1.school.services.common import RELATIONSHIP_LABELS, current_year, post_note
from api.v1.user_profiles.models import UserProfile
from api.v1.users.models import PortalKind, User
from core.db import safe_commit
from core.search import ilike_any
from core.security import (
    create_new_user_secret,
    encrypt_secret,
    hash_password,
    secret_key,
)
from core.sorting import apply_sort
from core.utils import find_user_by_email

from ..models import Audience
from ..schemas import (
    AccessEntry,
    AccountListItem,
    BulkInviteIn,
    BulkInviteResult,
    BulkResult,
    InviteResult,
    Ref,
    StudentAccess,
    WelcomeInfo,
)
from .common import (
    INVITE_DAYS,
    KIND_LABELS,
    RESEND_AFTER,
    account_state,
    aware,
    now,
    school_name,
)
from .notices import send_invitation

_SALT = "portal-invitation"


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


def _not_found(label: str = "Account") -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{label} not found.")


# ── Threads ───────────────────────────────────────────────────────────────────


def _note_student(db: Session, student: SchStudent, actor_id, body: str) -> None:
    post_note(
        db,
        res_model="sch_students",
        res_id=student.id,
        company_id=student.company_id,
        actor_id=actor_id,
        body=body,
    )


def _note_partner(db: Session, partner: Partner, actor_id, body: str) -> None:
    post_note(
        db,
        res_model="partners",
        res_id=partner.id,
        company_id=partner.company_id,
        actor_id=actor_id,
        body=body,
    )


def _note_account(db: Session, user: User, actor_id, body: str) -> None:
    """Note on whatever the account belongs to (a student, or a guardian's
    contact)."""
    if user.portal_kind == PortalKind.student:
        student = (
            db.query(SchStudent)
            .filter(
                SchStudent.user_id == user.id, SchStudent.company_id == user.company_id
            )
            .first()
        )
        if student is not None:
            _note_student(db, student, actor_id, body)
            return
    partner = (
        db.query(Partner)
        .filter(Partner.user_id == user.id, Partner.company_id == user.company_id)
        .first()
    )
    if partner is not None:
        _note_partner(db, partner, actor_id, body)
    else:
        safe_commit(db)


# ── Tokens ────────────────────────────────────────────────────────────────────


def _stamp(value: datetime) -> str:
    return aware(value).isoformat()


def make_token(user: User) -> str:
    serializer = URLSafeTimedSerializer(secret_key)
    return serializer.dumps(
        {"u": str(user.id), "t": _stamp(user.activation_token_sent_at)}, salt=_SALT
    )


def _token_user(db: Session, token: str) -> User:
    serializer = URLSafeTimedSerializer(secret_key)
    try:
        data = serializer.loads(token, salt=_SALT, max_age=INVITE_DAYS * 24 * 3600)
    except SignatureExpired:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This invitation has expired. Ask the school to send a new one.",
        ) from None
    except (BadSignature, Exception):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "This invitation link isn't valid."
        ) from None
    try:
        user_id = UUID(str(data.get("u")))
    except (ValueError, AttributeError):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "This invitation link isn't valid."
        ) from None
    user = db.get(User, user_id)
    if user is None or user.portal_kind is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "This invitation link isn't valid."
        )
    if user.portal_disabled_at is not None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This account has been switched off by the school.",
        )
    if user.active:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Your account is already set up. Sign in with your email and password.",
        )
    if user.activation_token_sent_at is None or data.get("t") != _stamp(
        user.activation_token_sent_at
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "A newer invitation has been sent. Use the link in the latest email.",
        )
    return user


# ── Who belongs to an account ─────────────────────────────────────────────────


def _guardian_children(
    db: Session, partner_ids: list[UUID]
) -> dict[UUID, list[SchStudent]]:
    if not partner_ids:
        return {}
    out: dict[UUID, list[SchStudent]] = {}
    rows = (
        db.query(SchGuardianLink.partner_id, SchStudent)
        .join(SchStudent, SchStudent.id == SchGuardianLink.student_id)
        .filter(
            SchGuardianLink.partner_id.in_(partner_ids),
            SchStudent.status == StudentStatus.active,
        )
        .order_by(func.lower(SchStudent.last_name), func.lower(SchStudent.first_name))
        .all()
    )
    for partner_id, student in rows:
        out.setdefault(partner_id, []).append(student)
    return out


def _email_problem(
    db: Session, email: str, company_id: UUID
) -> tuple[User | None, str | None]:
    """The account that already uses ``email`` (if any), and why it can't be
    used for a new portal account."""
    user = find_user_by_email(db, email)
    if user is None:
        return None, None
    if user.company_id != company_id:
        return user, (
            f"{email} already signs in to another organisation. Use another address."
        )
    if user.portal_kind == PortalKind.student:
        student = db.query(SchStudent).filter(SchStudent.user_id == user.id).first()
        who = f"student {student.full_name}" if student else "a student"
        return user, f"{email} is already the portal sign-in of {who}."
    if user.portal_kind == PortalKind.guardian:
        partner = db.query(Partner).filter(Partner.user_id == user.id).first()
        who = partner.name if partner else "another guardian"
        return user, f"{email} is already the portal sign-in of {who}."
    return user, None


def _new_account(
    db: Session, *, email: str, name: str, kind: PortalKind, company_id: UUID
) -> User:
    user = User(
        id=uuid4(),
        email=email.strip(),
        password=hash_password(secrets.token_urlsafe(32)),
        active=False,
        email_verified=False,
        secret=encrypt_secret(create_new_user_secret()),
        company_id=company_id,
        portal_kind=kind,
        activation_token_sent_at=now(),
    )
    db.add(user)
    db.flush()
    db.add(UserProfile(user_id=user.id, full_name=name, picture=None))
    db.flush()
    return user


def _send(db: Session, user: User, *, name: str, children: list[str]) -> None:
    send_invitation(
        db,
        email=user.email,
        name=name,
        token=make_token(user),
        children=children,
        kind=user.portal_kind.value,
        company_id=user.company_id,
    )


# ── Inviting ──────────────────────────────────────────────────────────────────


def _guardian_cannot(
    db: Session, partner: Partner, children: list[SchStudent]
) -> str | None:
    if not partner.is_active:
        return f"{partner.name}'s contact is archived."
    if not children:
        return f"{partner.name} has no child at the school."
    if not (partner.email or "").strip():
        return f"Add an email address to {partner.name}'s contact first."
    return None


def invite_guardian(
    db: Session,
    partner_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    send: bool = True,
) -> InviteResult:
    partner = (
        db.query(Partner)
        .filter(Partner.id == partner_id, Partner.company_id == company_id)
        .first()
    )
    if partner is None:
        raise _not_found("Guardian")
    children = _guardian_children(db, [partner.id]).get(partner.id, [])
    problem = _guardian_cannot(db, partner, children)
    if problem:
        raise _conflict(problem)
    if partner.user_id is not None:
        linked = db.get(User, partner.user_id)
        if linked is not None and linked.portal_kind is None:
            raise _conflict(
                f"{partner.name} already signs in as staff and sees their "
                'children from "My children".'
            )
        raise _conflict(
            f"{partner.name} already has a portal account. Resend the "
            "invitation instead."
        )
    email = partner.email.strip()
    existing, problem = _email_problem(db, email, company_id)
    names = [s.first_name for s in children]
    if existing is not None and problem is None:
        # A staff sign-in here: link it, no second account.
        taken = (
            db.query(Partner)
            .filter(
                Partner.user_id == existing.id,
                Partner.company_id == company_id,
                Partner.id != partner.id,
            )
            .first()
        )
        if taken is not None:
            raise _conflict(
                f"{email} signs in as a member of staff whose sign-in is linked "
                f"to the contact {taken.name}. Make {taken.name} the guardian, "
                "or unlink that contact first."
            )
        partner.user_id = existing.id
        db.flush()
        _note_partner(
            db,
            partner,
            actor_id,
            "Portal: linked to their staff sign-in; they see their children "
            'from "My children".',
        )
        return InviteResult(
            state="staff",
            message=f"{partner.name} already signs in as staff: their children "
            'now appear under "My children".',
            user_id=existing.id,
        )
    if problem:
        raise _conflict(problem)
    user = _new_account(
        db,
        email=email,
        name=partner.name,
        kind=PortalKind.guardian,
        company_id=company_id,
    )
    partner.user_id = user.id
    db.flush()
    _note_partner(db, partner, actor_id, f"Portal: invited ({email}).")
    if send:
        _send(db, user, name=partner.name, children=names)
    return InviteResult(
        state="invited", message=f"Invitation sent to {email}.", user_id=user.id
    )


def _student_cannot(student: SchStudent) -> str | None:
    if student.status != StudentStatus.active:
        return f"{student.full_name} is no longer at the school."
    if not (student.email or "").strip():
        return f"Add an email address to {student.full_name}'s record first."
    return None


def invite_student(
    db: Session, student_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> InviteResult:
    student = (
        db.query(SchStudent)
        .filter(SchStudent.id == student_id, SchStudent.company_id == company_id)
        .first()
    )
    if student is None:
        raise _not_found("Student")
    problem = _student_cannot(student)
    if problem:
        raise _conflict(problem)
    if student.user_id is not None:
        raise _conflict(
            f"{student.full_name} already has a portal account. Resend the "
            "invitation instead."
        )
    email = student.email.strip()
    existing, problem = _email_problem(db, email, company_id)
    if existing is not None:
        raise _conflict(
            problem
            or f"{email} already signs in as a member of staff. Use the "
            "student's own address."
        )
    user = _new_account(
        db,
        email=email,
        name=student.full_name,
        kind=PortalKind.student,
        company_id=company_id,
    )
    student.user_id = user.id
    db.flush()
    _note_student(db, student, actor_id, f"Portal: invited ({email}).")
    _send(db, user, name=student.full_name, children=[])
    return InviteResult(
        state="invited", message=f"Invitation sent to {email}.", user_id=user.id
    )


def portal_account(db: Session, user_id: UUID, company_id: UUID) -> User:
    user = (
        db.query(User)
        .filter(
            User.id == user_id,
            User.company_id == company_id,
            User.portal_kind.isnot(None),
        )
        .first()
    )
    if user is None:
        raise _not_found()
    return user


def _account_children(db: Session, user: User) -> list[SchStudent]:
    if user.portal_kind == PortalKind.student:
        return (
            db.query(SchStudent)
            .filter(
                SchStudent.user_id == user.id, SchStudent.status == StudentStatus.active
            )
            .all()
        )
    partner = (
        db.query(Partner)
        .filter(Partner.user_id == user.id, Partner.company_id == user.company_id)
        .first()
    )
    if partner is None:
        return []
    return _guardian_children(db, [partner.id]).get(partner.id, [])


def resend(db: Session, user_id: UUID, *, company_id: UUID, actor_id) -> InviteResult:
    user = portal_account(db, user_id, company_id)
    state = account_state(user)
    if state == "active":
        raise _conflict("This account is already set up.")
    if state == "off":
        raise _conflict("This account is switched off. Switch it back on first.")
    sent = aware(user.activation_token_sent_at)
    if sent is not None and now() - sent < RESEND_AFTER and state != "expired":
        raise _conflict(
            "An invitation was sent less than an hour ago. Wait before sending another."
        )
    user.activation_token_sent_at = now()
    db.flush()
    name = user.profile.full_name if user.profile else ""
    children = [s.first_name for s in _account_children(db, user)]
    _note_account(db, user, actor_id, f"Portal: invitation sent again ({user.email}).")
    _send(db, user, name=name or "", children=children)
    return InviteResult(
        state="invited",
        message=f"Invitation sent again to {user.email}.",
        user_id=user.id,
    )


def switch_off(
    db: Session, user_id: UUID, *, company_id: UUID, actor_id
) -> InviteResult:
    from api.v1.auth.service import _revoke_other_device_sessions

    user = portal_account(db, user_id, company_id)
    if user.portal_disabled_at is not None:
        raise _conflict("This account is already switched off.")
    user.portal_disabled_at = now()
    user.active = False
    # Every session ends now (no device is spared), not at the next renewal.
    _revoke_other_device_sessions(db, user.id, None, reason="portal_switched_off")
    db.flush()
    _note_account(db, user, actor_id, f"Portal: account switched off ({user.email}).")
    return InviteResult(state="off", message="Account switched off.", user_id=user.id)


def switch_on(
    db: Session, user_id: UUID, *, company_id: UUID, actor_id
) -> InviteResult:
    user = portal_account(db, user_id, company_id)
    if user.portal_disabled_at is None:
        raise _conflict("This account is not switched off.")
    user.portal_disabled_at = None
    # Someone who had chosen a password signs in again at once; someone who
    # never did is back to "invited" and needs a fresh invitation.
    user.active = bool(user.email_verified)
    db.flush()
    _note_account(
        db, user, actor_id, f"Portal: account switched back on ({user.email})."
    )
    state = account_state(user)
    message = (
        "Account switched back on."
        if state == "active"
        else "Account switched back on. They never set a password: resend the invitation."
    )
    return InviteResult(state=state, message=message, user_id=user.id)


def bulk_delete(
    db: Session, ids: list[UUID], *, company_id: UUID, actor_id
) -> BulkResult:
    """Delete portal accounts. The family loses their sign-in; the student
    and the guardian's contact stay, and they can be invited again."""
    done = 0
    skipped: list[str] = []
    for user_id in dict.fromkeys(ids):
        user = (
            db.query(User)
            .filter(User.id == user_id, User.company_id == company_id)
            .first()
        )
        if user is None:
            skipped.append("An account was not found.")
            continue
        if user.portal_kind is None:
            skipped.append(f"{user.email} is a staff sign-in and was left alone.")
            continue
        _note_account(db, user, actor_id, f"Portal: account deleted ({user.email}).")
        db.query(SchStudent).filter(SchStudent.user_id == user.id).update(
            {"user_id": None}, synchronize_session=False
        )
        db.query(Partner).filter(Partner.user_id == user.id).update(
            {"user_id": None}, synchronize_session=False
        )
        db.delete(user)
        safe_commit(db)
        done += 1
    return BulkResult(done=done, skipped=skipped)


# ── Lists ─────────────────────────────────────────────────────────────────────

SORT_COLUMNS = {
    "name": func.lower(UserProfile.full_name),
    "email": func.lower(User.email),
    "kind": User.portal_kind,
    "last_login": User.last_login,
    "invited_at": User.activation_token_sent_at,
}


def accounts_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None,
    kind: PortalKind | None,
    state: str | None,
    sort: str | None,
) -> Query:
    query = (
        db.query(User)
        .outerjoin(UserProfile, UserProfile.user_id == User.id)
        .options(joinedload(User.profile))
        .filter(User.company_id == company_id, User.portal_kind.isnot(None))
    )
    match = ilike_any(q, User.email, UserProfile.full_name)
    if match is not None:
        query = query.filter(match)
    if kind is not None:
        query = query.filter(User.portal_kind == kind)
    if state == "off":
        query = query.filter(User.portal_disabled_at.isnot(None))
    elif state == "active":
        query = query.filter(User.portal_disabled_at.is_(None), User.active.is_(True))
    elif state == "invited":
        query = query.filter(User.portal_disabled_at.is_(None), User.active.is_(False))
    return apply_sort(
        query,
        sort,
        SORT_COLUMNS,
        default=func.lower(UserProfile.full_name),
        tiebreak=User.id,
    )


def decorate(db: Session, users: list[User]) -> list[AccountListItem]:
    ids = [u.id for u in users]
    partners = (
        {p.user_id: p for p in db.query(Partner).filter(Partner.user_id.in_(ids)).all()}
        if ids
        else {}
    )
    students = (
        {
            s.user_id: s
            for s in db.query(SchStudent).filter(SchStudent.user_id.in_(ids)).all()
        }
        if ids
        else {}
    )
    children = _guardian_children(db, [p.id for p in partners.values()])
    out = []
    for u in users:
        partner = partners.get(u.id)
        student = students.get(u.id)
        if u.portal_kind == PortalKind.student:
            kids = (
                [student]
                if student is not None and student.status == StudentStatus.active
                else []
            )
        else:
            kids = children.get(partner.id, []) if partner is not None else []
        out.append(
            AccountListItem(
                id=u.id,
                name=(
                    u.profile.full_name
                    if u.profile and u.profile.full_name
                    else u.email
                )
                or "",
                email=u.email,
                kind=u.portal_kind.value,
                state=account_state(u),
                invited_at=u.activation_token_sent_at,
                last_login=u.last_login,
                students=[Ref(id=s.id, name=s.full_name) for s in kids],
                partner_id=partner.id if partner is not None else None,
                student_id=student.id if student is not None else None,
            )
        )
    return out


def student_access(db: Session, student_id: UUID, *, company_id: UUID) -> StudentAccess:
    """The student's own account and each guardian's, for the student page."""
    student = (
        db.query(SchStudent)
        .filter(SchStudent.id == student_id, SchStudent.company_id == company_id)
        .first()
    )
    if student is None:
        raise _not_found("Student")
    own = db.get(User, student.user_id) if student.user_id else None
    student_entry = AccessEntry(
        kind="student",
        name=student.full_name,
        email=student.email,
        student_id=student.id,
        state=account_state(own),
        user_id=own.id if own else None,
        invited_at=own.activation_token_sent_at if own else None,
        last_login=own.last_login if own else None,
        cannot_invite=None if own else _student_cannot(student),
    )
    links = (
        db.query(SchGuardianLink)
        .filter(SchGuardianLink.student_id == student.id)
        .order_by(SchGuardianLink.is_primary.desc())
        .all()
    )
    partner_ids = [link.partner_id for link in links]
    kids = _guardian_children(db, partner_ids)
    guardians = []
    for link in links:
        partner = link.partner
        if partner is None:
            continue
        user = db.get(User, partner.user_id) if partner.user_id else None
        cannot = None
        if user is None:
            cannot = _guardian_cannot(db, partner, kids.get(partner.id, []))
        guardians.append(
            AccessEntry(
                kind="guardian",
                name=partner.name,
                email=partner.email,
                partner_id=partner.id,
                relationship=RELATIONSHIP_LABELS.get(link.relationship_type),
                is_primary=link.is_primary,
                state=account_state(user),
                user_id=user.id if user else None,
                invited_at=user.activation_token_sent_at
                if user and user.portal_kind
                else None,
                last_login=user.last_login if user else None,
                cannot_invite=cannot,
            )
        )
    return StudentAccess(student=student_entry, guardians=guardians)


def guardian_access(db: Session, partner_id: UUID, *, company_id: UUID) -> AccessEntry:
    partner = (
        db.query(Partner)
        .filter(Partner.id == partner_id, Partner.company_id == company_id)
        .first()
    )
    if partner is None:
        raise _not_found("Guardian")
    user = db.get(User, partner.user_id) if partner.user_id else None
    kids = _guardian_children(db, [partner.id]).get(partner.id, [])
    return AccessEntry(
        kind="guardian",
        name=partner.name,
        email=partner.email,
        partner_id=partner.id,
        state=account_state(user),
        user_id=user.id if user else None,
        invited_at=user.activation_token_sent_at if user and user.portal_kind else None,
        last_login=user.last_login if user else None,
        cannot_invite=None if user else _guardian_cannot(db, partner, kids),
    )


# ── Inviting many at once ─────────────────────────────────────────────────────


def _audience_students(db: Session, company_id: UUID, data: BulkInviteIn) -> list[UUID]:
    query = db.query(SchStudent.id).filter(
        SchStudent.company_id == company_id, SchStudent.status == StudentStatus.active
    )
    if data.audience == Audience.school:
        return [sid for (sid,) in query.all()]
    year = current_year(db, company_id)
    enrolled = (
        db.query(SchEnrollment.student_id)
        .join(SchClass, SchClass.id == SchEnrollment.class_id)
        .filter(
            SchEnrollment.company_id == company_id,
            SchEnrollment.status == EnrollmentStatus.active,
        )
    )
    if year is not None:
        enrolled = enrolled.filter(SchEnrollment.academic_year_id == year.id)
    if data.audience == Audience.grade_levels:
        enrolled = enrolled.filter(SchClass.grade_level_id.in_(data.grade_level_ids))
    else:
        enrolled = enrolled.filter(SchClass.id.in_(data.class_ids))
    return [
        sid for (sid,) in query.filter(SchStudent.id.in_(enrolled.subquery())).all()
    ]


def bulk_invite(
    db: Session, data: BulkInviteIn, *, company_id: UUID, actor_id
) -> BulkInviteResult:
    student_ids = _audience_students(db, company_id, data)
    result = BulkInviteResult(invited=0, already=0, no_email=0)
    if not student_ids:
        return result
    query = (
        db.query(Partner)
        .join(SchGuardianLink, SchGuardianLink.partner_id == Partner.id)
        .filter(
            SchGuardianLink.student_id.in_(student_ids),
            Partner.company_id == company_id,
            Partner.is_active.is_(True),
        )
    )
    if data.primary_only:
        query = query.filter(SchGuardianLink.is_primary.is_(True))
    partners = query.distinct().order_by(Partner.id).all()
    seen_emails: set[str] = set()
    for partner in sorted(partners, key=lambda p: (p.name or "").lower()):
        if partner.user_id is not None:
            result.already += 1
            continue
        email = (partner.email or "").strip()
        if not email:
            result.no_email += 1
            continue
        if email.lower() in seen_emails:
            result.problems.append(
                f"{partner.name}: {email} is also another guardian's address."
            )
            continue
        seen_emails.add(email.lower())
        existing, problem = _email_problem(db, email, company_id)
        if problem:
            result.problems.append(f"{partner.name}: {problem}")
            continue
        if existing is not None and data.dry_run:
            # A staff sign-in: linked when sent for real, nothing emailed.
            result.already += 1
            continue
        if data.dry_run:
            result.invited += 1
            continue
        try:
            outcome = invite_guardian(
                db, partner.id, company_id=company_id, actor_id=actor_id
            )
        except HTTPException as exc:
            db.rollback()
            result.problems.append(f"{partner.name}: {exc.detail}")
            continue
        if outcome.state == "staff":
            result.already += 1
        else:
            result.invited += 1
    return result


# ── Accepting (public, by the emailed link) ───────────────────────────────────


def welcome_info(db: Session, token: str) -> WelcomeInfo:
    user = _token_user(db, token)
    return WelcomeInfo(
        name=(user.profile.full_name if user.profile else None) or "",
        email=user.email,
        school=school_name(db, user.company_id),
        kind=user.portal_kind.value,
    )


def accept(
    db: Session,
    token: str,
    password: str,
    *,
    ip_address: str | None,
    user_agent: str | None,
) -> User:
    user = _token_user(db, token)
    user.password = hash_password(password)
    user.active = True
    user.email_verified = True
    user.failed_login_attempts = 0
    user.is_locked = False
    log_auth_event(
        db,
        EventType.account_activated,
        user.id,
        ip_address,
        user_agent,
        detail={"portal": user.portal_kind.value},
    )
    safe_commit(db)
    _note_account(db, user, user.id, "Portal: account set up by the family.")
    return user


def kind_label(kind: str) -> str:
    return KIND_LABELS.get(kind, kind)


__all__ = [
    "accept",
    "accounts_query",
    "bulk_delete",
    "bulk_invite",
    "decorate",
    "guardian_access",
    "invite_guardian",
    "invite_student",
    "kind_label",
    "portal_account",
    "resend",
    "student_access",
    "switch_off",
    "switch_on",
    "welcome_info",
]
