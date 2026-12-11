"""Route guards for QADM.

One app, one set of guards — see ``permissions.py`` for why Audit/Findings/
Document Format/CAPA/Deviation live together rather than as separate apps.

``held_verbs`` at the bottom is not a route guard. The state machine needs
the caller's *set* of verbs as data, because each transition names the verb
it requires — a boolean "may this request proceed" cannot answer that.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.auth.dependencies import require_permission
from api.v1.users.models import User
from core.cache import get_user_groups_cache, set_user_groups_cache

from .permissions import APP_PERMISSIONS

APP_NAME = "qadm"

QADM_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS[APP_NAME].values() for verb in verbs
)


def _guard(*verbs: str):
    """Bind a guard, failing at import if a verb is not one the module defines.

    A mistyped verb would otherwise be indistinguishable from a legitimately
    unheld one: every caller would get a 403 that no group could ever satisfy.
    """
    unknown = set(verbs) - QADM_VERBS
    if unknown:
        raise RuntimeError(
            f"qadm: unknown permission verb(s) {sorted(unknown)}. "
            f"Add them to APP_PERMISSIONS before binding a guard."
        )
    return require_permission(APP_NAME, list(verbs))


# "Holds any QADM group." The floor for endpoints the service layer scopes
# itself. An empty verb list means "any group on this app".
require_qadm_any = require_permission(APP_NAME, [])

require_qadm_read = _guard("read")
require_qadm_create_audit = _guard("create_audit")
require_qadm_update_audit = _guard("update_audit")
require_qadm_delete_audit = _guard("delete_audit")
require_qadm_manage_findings = _guard("manage_findings")
require_qadm_dispose_finding = _guard("dispose_finding")
require_qadm_qa_review = _guard("qa_review")
require_qadm_sd_review = _guard("sd_review")
require_qadm_configure = _guard("configure")
require_qadm_archive = _guard("archive")

require_qadm_report_dm_action = _guard("report_dm_action")
require_qadm_report_qa_action = _guard("report_qa_action")
require_qadm_report_sd_action = _guard("report_sd_action")

require_qadm_capa_manage = _guard("capa_manage")
require_qadm_capa_close = _guard("capa_close")

require_qadm_deviation_report = _guard("deviation_report")
require_qadm_deviation_investigate = _guard("deviation_investigate")
require_qadm_deviation_disposition = _guard("deviation_disposition")


def held_verbs(db: Session, user_id: UUID) -> frozenset[str]:
    """Every ``qadm`` verb this user holds, unioned across their groups.

    A platform admin holds all of them, matching ``_check_app_access``'s admin
    bypass. Reads the same Redis cache as the route guards, so a request that
    has already passed a guard does not hit the database again.
    """
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return frozenset()
    if user.is_admin:
        return QADM_VERBS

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
