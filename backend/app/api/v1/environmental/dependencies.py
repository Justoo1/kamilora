"""Route guards for Environmental monitoring.

Same shape as ``deviation_tracker/dependencies.py``: a ``_guard`` helper that
fails at *import* time on a mistyped verb, rather than producing a 403 that no
group could ever satisfy and that looks like a permissions-data problem.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.auth.dependencies import require_permission
from api.v1.users.models import User
from core.cache import get_user_groups_cache, set_user_groups_cache

from .permissions import APP_PERMISSIONS

APP_NAME = "environmental"

ENVIRONMENTAL_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS[APP_NAME].values() for verb in verbs
)


def _guard(*verbs: str):
    unknown = set(verbs) - ENVIRONMENTAL_VERBS
    if unknown:
        raise RuntimeError(
            f"environmental: unknown permission verb(s) {sorted(unknown)}. "
            f"Add them to APP_PERMISSIONS before binding a guard."
        )
    return require_permission(APP_NAME, list(verbs))


#: "Holds any group for this app" — an empty verb list.
require_env_any = require_permission(APP_NAME, [])
require_env_read = _guard("read")
require_env_export = _guard("export")
require_env_configure = _guard("configure")
require_env_manage_thresholds = _guard("manage_thresholds")
require_env_alarm_acknowledge = _guard("alarm_acknowledge")
require_env_delete = _guard("delete")

# `alarm_receive` is deliberately bound to no guard. It marks who should be
# *told* about an excursion, which is a question the notification service asks
# of the user table — not a question a request is ever answering. `_guard`
# would accept it; nothing calls it.


def held_verbs(db: Session, user_id: UUID) -> frozenset[str]:
    """Every ``environmental`` verb this user holds, unioned across their
    groups. Reads the same Redis cache as the route guards."""
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return frozenset()
    if user.is_admin:
        return ENVIRONMENTAL_VERBS

    groups = get_user_groups_cache(user_id)
    if groups is None:
        groups = [
            {"app_name": g.app_name, "permissions": g.permissions} for g in user.groups
        ]
        set_user_groups_cache(user_id, groups)

    verbs: set[str] = set()
    for group in groups:
        if group["app_name"] != APP_NAME:
            continue
        verbs.update(v for v in (group["permissions"] or "").split(",") if v)
    return frozenset(verbs)
