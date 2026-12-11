"""Route guards for Study Radar.

One app, one set of guards — see ``permissions.py`` for why the seventeen
legacy groups map onto verbs rather than onto sub-apps.

``held_verbs`` at the bottom is not a route guard. The state machine needs the
caller's *set* of verbs as data, because each transition names the verb it
requires (spec 5.1); a boolean "may this request proceed" cannot answer that.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.auth.dependencies import require_permission
from api.v1.users.models import User
from core.cache import get_user_groups_cache, set_user_groups_cache

from .permissions import STUDY_RADAR_VERBS

APP_NAME = "study_radar"


def _guard(*verbs: str):
    """Bind a guard, failing at import if a verb is not one the module defines.

    A mistyped verb would otherwise be indistinguishable from a legitimately
    unheld one: every caller would get a 403 that no group could ever satisfy.
    """
    unknown = set(verbs) - STUDY_RADAR_VERBS
    if unknown:
        raise RuntimeError(
            f"study_radar: unknown permission verb(s) {sorted(unknown)}. "
            f"Add them to APP_PERMISSIONS before binding a guard."
        )
    return require_permission(APP_NAME, list(verbs))


# "Holds any Study Radar group." The floor for endpoints the service layer
# scopes itself. An empty verb list means "any group on this app".
require_sr_any = require_permission(APP_NAME, [])

require_sr_read = _guard("read")
require_sr_create = _guard("create")
require_sr_update = _guard("update")
require_sr_delete = _guard("delete")

# Reference data, the status ladder, activities and milestone templates.
require_sr_configure = _guard("configure")

# In-life operations. The state machine checks this verb itself, from the
# transition table -- this guard is for the endpoints that shape in-life work
# without being transitions, like the PPS programme.
require_sr_manage_operations = _guard("manage_operations")

# Milestones.
require_sr_manage_milestones = _guard("manage_milestones")
require_sr_record_actuals = _guard("record_milestone_actuals")
require_sr_request_date_change = _guard("request_date_change")
require_sr_approve_date_change = _guard("approve_date_change")
require_sr_delete_milestone = _guard("delete_milestone")

# Money. `view_financials` also gates serialisation of the financials block on
# the study aggregate — see services/studies.py.
require_sr_view_financials = _guard("view_financials")
require_sr_manage_costing = _guard("manage_costing")
require_sr_manage_invoice_schedule = _guard("manage_invoice_schedule")

# Linking an existing Substance Tracker register row to this study (and
# unlinking it) — not creating one, which stays Substance Tracker's own
# `create` verb regardless of who holds this. See services/substance_bridge.py.
require_sr_manage_substances = _guard("manage_substances")

require_sr_manage_attachments = _guard("manage_attachments")

# Animal groups. The substance registers are a separate app entirely; see
# api/v1/substance_tracker/dependencies.py.
require_sr_manage_animal_groups = _guard("manage_animal_groups")
require_sr_bulk_operations = _guard("bulk_operations")
require_sr_run_reports = _guard("run_reports")
require_sr_manage_report_runs = _guard("manage_report_runs")

# Regulated acts (spec 9.1).
require_sr_sign = _guard("sign")


def held_verbs(db: Session, user_id: UUID) -> frozenset[str]:
    """Every ``study_radar`` verb this user holds, unioned across their groups.

    A platform admin holds all of them, matching ``_check_app_access``'s admin
    bypass: an admin who could open every endpoint but not make a transition
    would be a confusing kind of superuser.

    Reads the same Redis cache as the route guards, so a request that has
    already passed a guard does not hit the database again.
    """
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return frozenset()
    if user.is_admin:
        return STUDY_RADAR_VERBS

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
        # Stored comma-joined by the security_groups sync.
        verbs.update(v for v in (group["permissions"] or "").split(",") if v)
    return frozenset(verbs)
