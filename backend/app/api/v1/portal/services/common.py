"""Small helpers the portal services share."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.users.models import PortalKind, User

from ..schemas import Ref

#: How long an invitation link works. Staff activation links last an hour;
#: a parent may open the email days later.
INVITE_DAYS = 7
#: The least time between two invitations to one account.
RESEND_AFTER = timedelta(hours=1)

KIND_LABELS = {
    PortalKind.guardian.value: "Guardian",
    PortalKind.student.value: "Student",
}

STATE_LABELS = {
    "none": "No account",
    "invited": "Invited",
    "expired": "Invitation expired",
    "active": "Active",
    "off": "Switched off",
    "staff": "Staff sign-in",
}


def now() -> datetime:
    return datetime.now(UTC)


def aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def school_name(db: Session, company_id: UUID | None) -> str:
    company = db.get(Company, company_id) if company_id else None
    return (company.company_name if company else None) or "the school"


def user_name(user: User | None) -> str | None:
    if user is None:
        return None
    if user.profile is not None and user.profile.full_name:
        return user.profile.full_name
    return user.email


def user_ref(user: User | None) -> Ref | None:
    name = user_name(user)
    return Ref(id=user.id, name=name) if user is not None and name else None


def account_state(user: User | None) -> str:
    """none / invited / expired / active / off / staff (see STATE_LABELS)."""
    if user is None:
        return "none"
    if user.portal_kind is None:
        return "staff"
    if user.portal_disabled_at is not None:
        return "off"
    if user.active:
        return "active"
    sent = aware(user.activation_token_sent_at)
    if sent is not None and now() - sent > timedelta(days=INVITE_DAYS):
        return "expired"
    return "invited"
