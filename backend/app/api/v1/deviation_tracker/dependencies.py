"""Route guards for Deviation Tracker.

Same shape as ``qadm/dependencies.py`` — one app, one set of guards, a
``_guard`` helper that fails at import time on a mistyped verb rather than
producing a 403 no group could ever satisfy, and ``held_verbs`` for the
state-machine layer (Sprint 2+) that needs the caller's *set* of verbs as
data rather than a single yes/no.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.auth.dependencies import require_permission
from api.v1.users.models import User
from core.cache import get_user_groups_cache, set_user_groups_cache

from .permissions import APP_PERMISSIONS

APP_NAME = "deviation_tracker"

DEVIATION_TRACKER_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS[APP_NAME].values() for verb in verbs
)


def _guard(*verbs: str):
    unknown = set(verbs) - DEVIATION_TRACKER_VERBS
    if unknown:
        raise RuntimeError(
            f"deviation_tracker: unknown permission verb(s) {sorted(unknown)}. "
            f"Add them to APP_PERMISSIONS before binding a guard."
        )
    return require_permission(APP_NAME, list(verbs))


require_dvt_any = require_permission(APP_NAME, [])
require_dvt_read = _guard("read")
require_dvt_deviation_report = _guard("deviation_report")
require_dvt_deviation_investigate = _guard("deviation_investigate")
require_dvt_deviation_review = _guard("deviation_review")
require_dvt_deviation_final_sign = _guard("deviation_final_sign")
require_dvt_deviation_edit_severity = _guard("deviation_edit_severity")
require_dvt_capa_manage = _guard("capa_manage")
require_dvt_capa_close = _guard("capa_close")
require_dvt_capa_action_update = _guard("capa_action_update")
require_dvt_configure = _guard("configure")
require_dvt_archive = _guard("archive")


def held_verbs(db: Session, user_id: UUID) -> frozenset[str]:
    """Every ``deviation_tracker`` verb this user holds, unioned across their
    groups. Reads the same Redis cache as the route guards."""
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return frozenset()
    if user.is_admin:
        return DEVIATION_TRACKER_VERBS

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
