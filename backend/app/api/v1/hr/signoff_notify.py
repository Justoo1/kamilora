"""Approver notifications for employee document sign-off.

Every per-employee document (hands-on, training sessions, curriculum, CV, job
description, SOP reading record) is signed by the employee, then by an
approver. Once the employee signs, the approvers who can apply the next
signature are told two ways:

* a Chatter note on the employee that @-mentions them — it lands in their
  in-app inbox and stays on the employee's timeline;
* an email, rendered by an autoescaping Jinja environment, linking to the tab
  that holds the document.

It goes out automatically on every employee signature, and again whenever the
employee presses "Notify approver".

Only the employee's direct manager (`Employee.manager_id`) may apply an
approver signature, and only while they also hold the approver role for it
(the track-specific Perform/Train role on a dual-track document) —
`approval_route` decides this once, and the approve endpoint, the notice and
the sign-off panel all read it. The notice goes to the manager alone. When a
signature has nobody who can apply it — no manager set, no linked or active
login, the manager lacks the role, or is the employee themselves — the
company admins are told instead, with the reason and what to change, so a
missing manager or role never leaves a signed document unannounced.

When a change voids a signed document's signatures, `log_signatures_voided`
records which signatures were voided — who had signed, and when — as an
undeletable tracking entry on the employee's timeline, credited to whoever
made the change. HrDocumentHistory only captures *approved* versions, so an
employee signature voided before any approver signed would otherwise vanish
without trace.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from uuid import UUID

from jinja2 import Environment, select_autoescape
from sqlalchemy.orm import Session, joinedload

from api.v1.users.models import User
from core.config import config

from .models import DocumentType, Employee, HrSignableDocument

_log = logging.getLogger(__name__)

DOCUMENT_LABELS: dict[DocumentType, str] = {
    DocumentType.handson: "Hands-On Training",
    DocumentType.session: "Training Sessions Attended",
    DocumentType.curriculum: "Curriculum",
    DocumentType.cv: "Curriculum Vitae",
    DocumentType.job_description: "Job Description",
    DocumentType.sop: "SOP Reading Record",
}

# The employee-page tab each document is signed on (the email links there).
_EMPLOYEE_TABS: dict[DocumentType, str] = {
    DocumentType.handson: "training",
    DocumentType.session: "training",
    DocumentType.curriculum: "curriculum",
    DocumentType.cv: "cv",
    DocumentType.job_description: "job",
    DocumentType.sop: "sop",
}

_TRACK_LABELS = {"perform": "Perform", "train": "Train"}

_env = Environment(autoescape=select_autoescape(default=True, default_for_string=True))

_EMAIL = _env.from_string(
    """
<div style="font-family: -apple-system, Segoe UI, sans-serif; max-width: 560px; color: #1f2937;">
  <p style="font-size: 12px; color: #6b7280; margin: 0 0 4px;">HR · Document sign-off</p>
  <h2 style="font-size: 18px; margin: 0 0 12px;">{{ heading }}</h2>
  {% if greeting %}<p>Dear {{ greeting }},</p>{% endif %}
  <p>{{ intro }}</p>
  <table cellpadding="6" cellspacing="0" style="border-collapse: collapse; width: 100%; font-size: 14px;">
    {% for label, value in rows %}
    <tr style="border-bottom: 1px solid #e5e7eb;">
      <td style="color: #6b7280; width: 38%;">{{ label }}</td>
      <td><strong>{{ value }}</strong></td>
    </tr>
    {% endfor %}
  </table>
  <p style="margin-top: 20px;">
    <a href="{{ link }}" style="background: #111827; color: #fff; padding: 8px 14px; border-radius: 6px; text-decoration: none;">Open record</a>
  </p>
</div>
"""
)


def approver_app(document_type: DocumentType) -> str:
    """Curriculum approvals are their own duty (`hr_curriculum`); every other
    document type is approved under `hr_training`."""
    return (
        "hr_curriculum" if document_type == DocumentType.curriculum else "hr_training"
    )


def _user_label(user: User) -> str:
    profile = getattr(user, "profile", None)
    return (profile.full_name if profile and profile.full_name else None) or user.email


def _signed_by(db: Session, user: User | None, signed_at, company_id: UUID) -> str:
    """ "Signed by <name> on <date>", the date in the company's format and
    time zone (CB-04/05)."""
    from api.v1.company.models import Company
    from core.report_engine import _filter_format_date

    fmt, tz = (
        db.query(Company.date_format, Company.timezone)
        .filter(Company.id == company_id)
        .one()
    )
    who = _user_label(user) if user is not None else "a former user"
    when = _filter_format_date(signed_at, fmt or "MM/DD/YYYY", tz)
    return f"Signed by {who} on {when}"


def log_signatures_voided(
    db: Session,
    doc: HrSignableDocument,
    *,
    document_type: DocumentType,
    company_id: UUID,
    reason: str = "content changed",
    include_employee: bool = True,
    system: bool = False,
) -> None:
    """Record, on the employee's timeline, each signature on `doc` that is
    about to be voided, and why. Call before clearing them. Never commits —
    the entry is saved with the change that caused it, or not at all.

    `include_employee=False` when only the approver signatures are being
    voided (the employee has just signed again). `system=True` when the
    change was detected rather than made by the current user (content written
    outside HR, found when the document was next opened): the entry is then
    system-authored, not credited to whoever happened to open it."""
    from api.v1.chatter.services import record_field_tracking
    from core.context import current_actor_id

    label = DOCUMENT_LABELS[document_type]
    dual_track = document_type in (DocumentType.handson, DocumentType.curriculum)
    voided = f"Voided ({reason})"
    signatures = [
        (
            "Approver signature (Perform)" if dual_track else "Approver signature",
            doc.approver,
            doc.approver_signed_date,
            voided,
        ),
        (
            "Approver signature (Train)",
            doc.approver_train,
            doc.approver_train_signed_date,
            voided,
        ),
    ]
    if include_employee:
        signatures.insert(
            0,
            (
                "Employee signature",
                doc.employee_signed_by,
                doc.employee_signed_date,
                f"{voided} — the employee must sign again",
            ),
        )
    changes = [
        {
            "field_name": f"{document_type.value}_signature",
            "field_label": f"{label} — {name}",
            "old_value": _signed_by(db, user, signed_at, company_id),
            "new_value": new_value,
            "field_type": "selection",
        }
        for name, user, signed_at, new_value in signatures
        if signed_at is not None
    ]
    if not changes:
        return
    record_field_tracking(
        db,
        res_model="employees",
        res_id=doc.employee_id,
        company_id=company_id,
        changes=changes,
        actor_id=None if system else current_actor_id.get(),
    )


def _tracks_label(tracks: list[str | None]) -> str:
    named = [_TRACK_LABELS[t] for t in tracks if t]
    return " and ".join(named)


def approver_group_user_ids(
    db: Session, company_id: UUID, *, app_name: str, track: str | None
) -> set[UUID]:
    """Users in `company_id` whose `app_name` security group can apply the
    approver signature — the track-specific `approve_perform`/`approve_train`
    for a dual-track document, else `sign_approver`."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    required = "sign_approver" if track is None else f"approve_{track}"
    group_ids = [
        g.id
        for g in db.query(SecurityGroup).filter(SecurityGroup.app_name == app_name)
        if required in (g.permissions or "").split(",")
    ]
    if not group_ids:
        return set()
    rows = (
        db.query(UserGroup.user_id)
        .join(User, User.id == UserGroup.user_id)
        .filter(UserGroup.group_id.in_(group_ids), User.company_id == company_id)
        .all()
    )
    return {r[0] for r in rows}


def _admin_user_ids(db: Session, company_id: UUID) -> set[UUID]:
    rows = (
        db.query(User.id)
        .filter(User.company_id == company_id, User.is_admin.is_(True))
        .all()
    )
    return {r[0] for r in rows}


@dataclass(frozen=True)
class TrackRoute:
    """Who applies one approver signature (`track`) on an employee's document."""

    track: str | None
    # The direct manager's login, when they can apply this signature.
    approver_id: UUID | None
    # When nobody can: why, and what an administrator should change — plain
    # sentences, set together.
    blocker: str | None = None
    fix: str | None = None


@dataclass(frozen=True)
class ApprovalRoute:
    manager_user_id: UUID | None
    manager_name: str | None
    tracks: list[TrackRoute]


def _approver_role_label(db: Session, app_name: str, track: str | None) -> str:
    """The approver role(s) that can apply `track`'s signature, by name."""
    from api.v1.security_groups.models import SecurityGroup

    required = "sign_approver" if track is None else f"approve_{track}"
    names = sorted(
        g.name
        for g in db.query(SecurityGroup).filter(SecurityGroup.app_name == app_name)
        if required in (g.permissions or "").split(",")
    )
    if not names:
        return "the approver role"
    quoted = " or ".join(f'"{n}"' for n in names)
    return f"the {quoted} role"


def _employee_name(employee: Employee) -> str:
    return f"{employee.first_name} {employee.last_name}".strip()


def approval_route(
    db: Session,
    employee: Employee,
    document_type: DocumentType,
    *,
    company_id: UUID,
    tracks: list[str | None] | None = None,
) -> ApprovalRoute:
    """Who may apply each approver signature on `employee`'s document: their
    direct manager, provided the manager has an active login and holds the
    approver role for that signature. `tracks` defaults to every signature
    the document has (Perform and Train on a dual-track one)."""
    if tracks is None:
        tracks = (
            ["perform", "train"]
            if document_type in (DocumentType.handson, DocumentType.curriculum)
            else [None]
        )
    app_name = approver_app(document_type)
    name = _employee_name(employee)

    manager = (
        db.query(Employee)
        .filter(Employee.id == employee.manager_id, Employee.company_id == company_id)
        .first()
        if employee.manager_id is not None
        else None
    )
    manager_name = _employee_name(manager) if manager is not None else None
    user = (
        db.query(User)
        .filter(User.id == manager.user_id, User.company_id == company_id)
        .first()
        if manager is not None and manager.user_id is not None
        else None
    )

    # A problem with the manager themselves blocks every signature alike.
    blocker: str | None = None
    fix: str | None = None
    if manager is None:
        blocker = f"{name} has no direct manager set on their employee record."
        fix = f"Set a direct manager for {name} who holds {{role}}."
    elif user is None:
        blocker = (
            f"{name}'s direct manager, {manager_name}, has no {config.APP_NAME} user account "
            "linked to their employee record."
        )
        fix = (
            f"Link {manager_name}'s employee record to their user account, or "
            f"set a different direct manager for {name}."
        )
    elif not user.active:
        blocker = (
            f"{name}'s direct manager, {manager_name}, has an inactive {config.APP_NAME} user "
            "account."
        )
        fix = (
            f"Reactivate {manager_name}'s account, or set a different direct "
            f"manager for {name}."
        )
    elif user.id == employee.user_id:
        blocker = (
            f"{name} is set as their own direct manager, and nobody approves "
            "their own document."
        )
        fix = f"Set a different direct manager for {name}."

    routes: list[TrackRoute] = []
    for track in tracks:
        role = _approver_role_label(db, app_name, track)
        if blocker is not None:
            routes.append(
                TrackRoute(track, None, blocker, (fix or "").replace("{role}", role))
            )
            continue
        assert user is not None
        if user.id in approver_group_user_ids(
            db, company_id, app_name=app_name, track=track
        ):
            routes.append(TrackRoute(track, user.id))
            continue
        signature = f"{_TRACK_LABELS[track]} approver" if track else "approver"
        routes.append(
            TrackRoute(
                track,
                None,
                f"{name}'s direct manager, {manager_name}, doesn't hold {role}, "
                f"so they can't apply the {signature} signature.",
                f"Grant {manager_name} {role} in Settings → Users, or set a "
                f"different direct manager for {name}.",
            )
        )
    return ApprovalRoute(
        manager_user_id=user.id if user is not None else None,
        manager_name=manager_name,
        tracks=routes,
    )


def employee_document_url(employee_id: UUID, document_type: DocumentType) -> str:
    base = config.FRONTEND_URL.rstrip("/")
    return f"{base}/hr/employees/{employee_id}?tab={_EMPLOYEE_TABS[document_type]}"


def notify_approvers(
    db: Session,
    *,
    employee: Employee,
    document_type: DocumentType,
    tracks: list[str | None],
    actor_id: UUID,
    company_id: UUID,
) -> int:
    """Tell whoever must act on `employee`'s signed document: one Chatter note
    (commits) plus emails.

    The direct manager is asked for every signature in `tracks` they can
    apply. Any signature nobody can apply goes to the company admins instead,
    with the reason and the fix (see `approval_route`). `tracks` is `[None]`
    for a single-signature document, or the Perform/Train tracks still to sign
    on a dual-track one. The person acting and the employee themselves are
    never notified. Returns how many emails were queued.
    """
    from tasks.email import send_email_task

    from api.v1.chatter.schemas import MessageCreate
    from api.v1.chatter.services import post_message
    from core.email_settings import HR_SIGNOFF

    route = approval_route(
        db, employee, document_type, company_id=company_id, tracks=tracks
    )
    excluded = {actor_id, employee.user_id}
    manager_tracks = [t.track for t in route.tracks if t.approver_id is not None]
    blocked = [t for t in route.tracks if t.approver_id is None]
    # A manager pressing "Notify approver" for their own report needn't be told.
    manager_id = route.manager_user_id if manager_tracks else None
    if manager_id in excluded:
        manager_id = None
    admins = (_admin_user_ids(db, company_id) - excluded) if blocked else set()
    if blocked and not admins:
        _log.warning(
            "hr sign-off: %s for employee %s can't be approved and there is no "
            "admin to tell: %s",
            document_type.value,
            employee.id,
            blocked[0].blocker,
        )

    label = DOCUMENT_LABELS[document_type]
    employee_name = _employee_name(employee)
    all_tracks = _tracks_label(tracks)
    body = (
        f"{employee_name} has signed their {label} document, which is now "
        "awaiting approver review and signature"
        f"{f' ({all_tracks})' if all_tracks else ''}."
    )
    if manager_tracks:
        mine = _tracks_label(manager_tracks)
        body += (
            f" Their direct manager, {route.manager_name}, has been asked to "
            f"approve it{f' ({mine})' if mine and blocked else ''}."
        )
    for reason, fix, signature in _blockers(blocked, len(tracks) > 1):
        what = f"The {signature} signature" if signature else "It"
        body += f" {what} can't be approved yet: {reason} Administrators: {fix}"
    recipient_ids: set[UUID] = set(admins)
    if manager_id is not None:
        recipient_ids.add(manager_id)
    post_message(
        db,
        res_model="employees",
        res_id=employee.id,
        company_id=company_id,
        author_id=actor_id,
        data=MessageCreate(
            body=body,
            is_internal=True,
            mentioned_user_ids=list(recipient_ids),
        ),
    )

    if not recipient_ids:
        return 0
    recipients = (
        db.query(User)
        .options(joinedload(User.profile))
        .filter(
            User.id.in_(recipient_ids),
            User.company_id == company_id,
            User.active.is_(True),
        )
        .all()
    )
    link = employee_document_url(employee.id, document_type)
    sent = 0
    for user in recipients:
        if not user.email:
            continue
        if user.id == manager_id:
            subject = f"Approval needed: {employee_name}'s {label}"
            rows = [("Employee", employee_name), ("Document", label)]
            mine = _tracks_label(manager_tracks)
            if mine:
                rows.append(("Signature needed", mine))
            html = _EMAIL.render(
                heading="A signed document is waiting for your approval",
                greeting=_user_label(user),
                intro=(
                    f"{employee_name} has signed their {label} document. As their "
                    "direct manager, please review it and apply your approver "
                    "signature."
                ),
                rows=rows,
                link=link,
            )
        else:
            subject = f"Action needed: {employee_name}'s {label} can't be approved"
            rows = [("Employee", employee_name), ("Document", label)]
            for reason, fix, signature in _blockers(blocked, len(tracks) > 1):
                suffix = f" ({signature})" if signature else ""
                rows.append((f"Why{suffix}", reason))
                rows.append((f"What to do{suffix}", fix))
            html = _EMAIL.render(
                heading="A signed document can't be approved yet",
                greeting=_user_label(user),
                intro=(
                    f"You're receiving this because you're a company "
                    f"administrator. {employee_name} has signed their {label} "
                    "document. Only an employee's direct manager can approve "
                    "their documents, and this one can't be fully approved "
                    "until the problem below is fixed."
                ),
                rows=rows,
                link=link,
            )
        try:
            send_email_task.delay(
                user.email,
                subject,
                html,
                category=HR_SIGNOFF,
                company_id=str(company_id),
            )
            sent += 1
        except Exception:  # pragma: no cover - broker outage
            _log.exception("hr sign-off: email enqueue failed for %s", user.email)
    return sent


def _blockers(
    blocked: list[TrackRoute], dual_track: bool
) -> list[tuple[str, str, str]]:
    """(reason, fix, signature) per distinct reason among `blocked`.
    `signature` names the track(s) it affects ("Train") on a dual-track
    document when the other track isn't blocked the same way, else ""."""
    grouped: dict[tuple[str, str], list[str | None]] = {}
    for t in blocked:
        grouped.setdefault((t.blocker or "", t.fix or ""), []).append(t.track)
    return [
        (reason, fix, _tracks_label(group) if dual_track and len(group) < 2 else "")
        for (reason, fix), group in grouped.items()
    ]
