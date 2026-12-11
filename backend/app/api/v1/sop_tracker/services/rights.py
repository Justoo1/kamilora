"""Verb lookups against the single ``sop_tracker`` security app.

Everything here used to be a hard-coded group-NAME query scattered across five
services ("does this user hold 'Reading Admin'?"). Names don't compose: the
moment a duty can arrive from more than one group — Document Admin carries
``manage_readings`` directly, and the Reading Admin add-on grants it to a plain
Document User — a name check answers the wrong question. Verbs union across a
caller's groups, so ask for the verb.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.users.models import User

# The verb only the admin tier holds, so "has delete" is how we spell "is a SOP
# administrator" without going back to matching on a group name.
_ADMIN_RIGHT = "delete"


def caller_sop_rights(db: Session, user_id: UUID) -> set[str]:
    """Union of the verbs this user holds across their sop_tracker groups.

    Does NOT account for ``user.is_admin`` — callers that need the platform
    bypass check it themselves (see ``has_sop_right``), because the row-scoping
    code needs the raw group verbs separately from the bypass.
    """
    rows = (
        db.query(SecurityGroup.permissions)
        .join(UserGroup, UserGroup.group_id == SecurityGroup.id)
        .filter(
            UserGroup.user_id == user_id,
            SecurityGroup.app_name == "sop_tracker",
        )
        .all()
    )
    rights: set[str] = set()
    for (permissions,) in rows:
        rights.update(p.strip() for p in (permissions or "").split(",") if p.strip())
    return rights


def has_sop_right(db: Session, user_id: UUID, right: str) -> bool:
    """True if the user holds ``right``, or is a platform admin (is_admin)."""
    user = db.query(User).filter(User.id == user_id).first()
    if user and user.is_admin:
        return True
    return right in caller_sop_rights(db, user_id)


def is_sop_administrator(db: Session, user_id: UUID) -> bool:
    """True for the Document Admin tier and for platform admins."""
    return has_sop_right(db, user_id, _ADMIN_RIGHT)


def users_with_sop_right(db: Session, *, company_id: UUID, right: str) -> list[UUID]:
    """Every user in the tenant holding ``right`` via any sop_tracker group.

    Used for notification fan-out. Platform admins are NOT swept in: is_admin is
    an access bypass, not a subscription to every tenant's SOP mail.
    """
    rows = (
        db.query(User.id, SecurityGroup.permissions)
        .join(UserGroup, UserGroup.user_id == User.id)
        .join(SecurityGroup, SecurityGroup.id == UserGroup.group_id)
        .filter(
            SecurityGroup.app_name == "sop_tracker",
            User.company_id == company_id,
        )
        .all()
    )
    matched: list[UUID] = []
    for user_id, permissions in rows:
        granted = {p.strip() for p in (permissions or "").split(",") if p.strip()}
        if right in granted and user_id not in matched:
            matched.append(user_id)
    return matched
