"""Route guards for Substance Tracker.

``held_verbs`` at the bottom is not a route guard. The controlled register needs
``manage_controlled`` *in addition* to the ordinary verb, and the same endpoint
serves all four registers — it only learns which one it is dealing with from the
payload or the row. A guard answers "may this request proceed"; that question
needs the caller's whole verb set as data.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.auth.dependencies import require_permission
from api.v1.users.models import User
from core.cache import get_user_groups_cache, set_user_groups_cache

from .permissions import SUBSTANCE_TRACKER_VERBS

APP_NAME = "substance_tracker"


def _guard(*verbs: str):
    """Bind a guard, failing at import if a verb is not one this module defines.

    A mistyped verb would otherwise be indistinguishable from a legitimately
    unheld one: every caller would get a 403 that no group could ever satisfy.
    """
    unknown = set(verbs) - SUBSTANCE_TRACKER_VERBS
    if unknown:
        raise RuntimeError(
            f"substance_tracker: unknown permission verb(s) {sorted(unknown)}. "
            f"Add them to APP_PERMISSIONS before binding a guard."
        )
    return require_permission(APP_NAME, list(verbs))


#: "Holds any Pharmacy group." An empty verb list means exactly that.
require_st_any = require_permission(APP_NAME, [])

require_st_read = _guard("read")
require_st_create = _guard("create")
require_st_update = _guard("update")
require_st_delete = _guard("delete")
require_st_record_custody = _guard("record_custody")
require_st_configure = _guard("configure")
require_st_archive = _guard("archive")


def held_verbs(db: Session, user_id: UUID) -> frozenset[str]:
    """Every ``substance_tracker`` verb this user holds, unioned across groups.

    A platform admin holds all of them, matching ``_check_app_access``'s admin
    bypass: an admin who could open every endpoint but not handle a controlled
    substance would be a confusing kind of superuser.
    """
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return frozenset()
    if user.is_admin:
        return SUBSTANCE_TRACKER_VERBS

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
