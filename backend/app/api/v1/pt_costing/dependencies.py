"""Route guards for Cost Estimate."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.auth.dependencies import require_permission

from .permissions import PT_COSTING_VERBS

APP_NAME = "pt_costing"


def _guard(*verbs: str):
    """Bind a guard, failing at import if a verb is not one this module
    defines. A mistyped verb would otherwise be indistinguishable from a
    legitimately unheld one: every caller would get a 403 that no group
    could ever satisfy."""
    unknown = set(verbs) - PT_COSTING_VERBS
    if unknown:
        raise RuntimeError(
            f"pt_costing: unknown permission verb(s) {sorted(unknown)}. "
            f"Add them to APP_PERMISSIONS before binding a guard."
        )
    return require_permission(APP_NAME, list(verbs))


require_pt_read = _guard("read")
require_pt_create = _guard("create")
require_pt_update = _guard("update")
require_pt_delete = _guard("delete")
require_pt_configure = _guard("configure")
require_pt_adjust = _guard("adjust")


def user_can(db: Session, user_id: UUID | None, perm: str) -> bool:
    """Non-raising probe for response-shaping (`man_hour_rate` visibility,
    `adj_percentage` edit eligibility shown to the frontend) — the route
    itself stays open on `read`/`update`; this only decides what a field
    shows or accepts. Mirrors `products.dependencies.user_has_permission`'s
    is_admin-bypass shape, without the inventory-equivalent borrowing
    `products` needs and this module does not.
    """
    from api.v1.users.models import User

    if user_id is None:
        return False
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return False
    if user.is_admin:
        return True
    for g in user.groups:
        if g.app_name == APP_NAME and perm in set(g.permissions.split(",")):
            return True
    return False
