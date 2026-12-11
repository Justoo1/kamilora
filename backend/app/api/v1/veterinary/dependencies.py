"""Route-level permission dependencies for the veterinary module."""

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.auth.dependencies import require_permission

APP = "veterinary"

require_vet_read = require_permission(APP, ["read"])
require_vet_create = require_permission(APP, ["create"])
require_vet_update = require_permission(APP, ["update"])
require_vet_record = require_permission(APP, ["record"])
require_vet_treat = require_permission(APP, ["treat"])
require_vet_delete = require_permission(APP, ["delete"])
require_vet_configure = require_permission(APP, ["configure"])
require_vet_reports = require_permission(APP, ["run_reports"])


def user_permissions(db: Session, user_id: UUID) -> set[str]:
    """Every veterinary verb the user holds; admins hold them all."""
    from api.v1.users.models import User

    from .permissions import VETERINARY_VERBS

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return set()
    if user.is_admin:
        return set(VETERINARY_VERBS)
    perms: set[str] = set()
    for group in user.groups:
        if group.app_name == APP:
            perms |= {p for p in group.permissions.split(",") if p}
    return perms


def user_has_permission(db: Session, user_id: UUID, perm: str) -> bool:
    return perm in user_permissions(db, user_id)


def users_with_permission(db: Session, company_id: UUID, perm: str) -> list[UUID]:
    """Active users of this company holding `perm` — admins excluded, so an
    alert goes to the people who do the work, not every superuser."""
    from api.v1.users.models import User

    users = (
        db.query(User)
        .filter(User.company_id == company_id, User.active.is_(True))
        .all()
    )
    out: list[UUID] = []
    for user in users:
        for group in user.groups:
            if group.app_name == APP and perm in group.permissions.split(","):
                out.append(user.id)
                break
    return out
