"""Route-level permission dependencies for the maintenance module."""

from api.v1.auth.dependencies import require_permission

require_mt_read = require_permission("maintenance", ["read"])
require_mt_create = require_permission("maintenance", ["create"])
require_mt_update = require_permission("maintenance", ["update"])
require_mt_delete = require_permission("maintenance", ["delete"])
require_mt_configure = require_permission("maintenance", ["configure"])


def user_has_permission(db, user_id, perm: str) -> bool:
    """Non-raising probe for service-layer gates (cost visibility, and a
    User's "my own request only" ownership check needing to know whether the
    caller is actually a Manager). Mirrors `require_permission`'s logic:
    `is_admin` bypasses; otherwise the union of the caller's `maintenance`
    groups must contain `perm`.
    """
    from api.v1.users.models import User

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return False
    if user.is_admin:
        return True

    for group in user.groups:
        if group.app_name != "maintenance":
            continue
        if perm in set(group.permissions.split(",")):
            return True
    return False
