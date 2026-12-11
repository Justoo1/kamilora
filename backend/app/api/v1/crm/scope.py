"""Who may see which opportunity.

Odoo's CRM shipped two record rules — "Personal Leads" (your own, plus the
unassigned ones anybody may pick up) and "All Leads" — and a Sales Manager
group that held the second. Here that is one verb, ``read_all``: without it
a user's queries are narrowed to their own and the unassigned; with it they
see the whole pipeline. The narrowing is applied in the services, and the
chatter registry reuses the same rule for the opportunity's thread so a
history cannot be read through the back door.

Kept apart from ``services.py`` because ``models.py`` needs the visibility
check at import time (for ``register_chatter_model``) and must not import the
services, which import the models.
"""

from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.orm import Query, Session

from api.v1.users.models import User

APP_NAME = "crm"


def holds_permission(
    db: Session, user_id: UUID | None, perm: str, *, app: str = APP_NAME
) -> bool:
    """Non-raising probe: ``is_admin`` bypasses, otherwise the union of the
    user's CRM groups must contain the verb. Same shape as
    ``test_management.services.holds_permission``."""
    if user_id is None:
        return False
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return False
    if user.is_admin:
        return True
    return any(
        g.app_name == app and perm in set(g.permissions.split(",")) for g in user.groups
    )


def can_read_all(db: Session, user_id: UUID | None) -> bool:
    return holds_permission(db, user_id, "read_all")


def scope_to_user(query: Query, user_id: UUID | None, read_all: bool) -> Query:
    """Narrow an opportunity query to what this user may see."""
    from .models import CrmOpportunity

    if read_all:
        return query
    return query.filter(
        or_(
            CrmOpportunity.salesperson_id == user_id,
            CrmOpportunity.salesperson_id.is_(None),
        )
    )


def opportunity_visible_to(db: Session, res_id: UUID, user_id: UUID | None) -> bool:
    """Per-row check handed to the chatter registry."""
    from .models import CrmOpportunity

    q = db.query(CrmOpportunity.id).filter(CrmOpportunity.id == res_id)
    q = scope_to_user(q, user_id, can_read_all(db, user_id))
    return q.first() is not None
