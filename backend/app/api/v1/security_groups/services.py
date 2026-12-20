import logging
import uuid
from collections.abc import Iterable
from functools import lru_cache

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from core.cache import invalidate_user_groups_cache
from core.db import safe_commit

from .models import CompanionGroupOptOut, SecurityGroup, UserGroup

logger = logging.getLogger(__name__)

# user_groups.granted_via values the system writes. NULL is an administrator.
GRANTED_DEFAULT = "default"
COMPANION_PREFIX = "companion:"
# A group that came with another group (a module's GROUP_LINKS).
LINKED_PREFIX = "linked:"


def get_all_security_groups(db: Session, company_id: uuid.UUID | None = None):
    """The built-in groups plus `company_id`'s own (Phase 15). Order by name
    so the (paginated) listing is deterministic."""
    query = db.query(SecurityGroup)
    if company_id is None:
        query = query.filter(SecurityGroup.company_id.is_(None))
    else:
        query = query.filter(
            or_(
                SecurityGroup.company_id.is_(None),
                SecurityGroup.company_id == company_id,
            )
        )
    groups = query.order_by(SecurityGroup.name, SecurityGroup.id).all()
    for g in groups:
        g.built_in = g.company_id is None
    return groups


def get_permission_catalog() -> dict[str, list[str]]:
    """Map every registered ``app_name`` to its full set of valid actions.

    Built from the same ``APP_PERMISSIONS`` declarations that seed the security
    groups (collected via ``collect_app_permissions``), so the group-creation UI
    can offer exactly the apps/sub-apps and actions the backend enforces — e.g.
    ``hr_employees`` exposes ``seepersonaldata`` while ``hr_departments`` does not.
    """
    # Imported lazily to avoid a circular import at module load time.
    from core.permissions import collect_app_permissions

    merged = collect_app_permissions()
    catalog: dict[str, list[str]] = {}
    for app_name, roles in merged.items():
        actions: set[str] = set()
        for perms in roles.values():
            actions.update(perms)
        catalog[app_name] = sorted(actions)
    return catalog


def get_security_group(db: Session, group_id: uuid.UUID):
    return db.query(SecurityGroup).filter(SecurityGroup.id == group_id).first()


def _own_group(db: Session, group_id: uuid.UUID, company_id: uuid.UUID):
    """A group the company may change: its own. A built-in group is 403, a
    group of another company 404 (Phase 15)."""
    group = get_security_group(db, group_id)
    if group is None or (
        group.company_id is not None and group.company_id != company_id
    ):
        raise HTTPException(status_code=404, detail="Group not found")
    if group.company_id is None:
        raise HTTPException(
            status_code=403,
            detail=(
                "Built-in groups can't be changed. Make a group of your own "
                "with the permissions you need."
            ),
        )
    return group


def _check_name_free(
    db: Session,
    company_id: uuid.UUID,
    name: str,
    app_name: str,
    exclude_id: uuid.UUID | None = None,
) -> None:
    query = db.query(SecurityGroup).filter(
        func.lower(SecurityGroup.name) == name.strip().lower(),
        SecurityGroup.app_name == app_name,
        or_(
            SecurityGroup.company_id.is_(None),
            SecurityGroup.company_id == company_id,
        ),
    )
    if exclude_id is not None:
        query = query.filter(SecurityGroup.id != exclude_id)
    if query.first() is not None:
        raise HTTPException(
            status_code=400, detail="A group with this name already exists for this app"
        )


def create_security_group(
    db: Session,
    name: str,
    app_name: str,
    permissions: list[str],
    *,
    company_id: uuid.UUID,
):
    name = name.strip()
    _check_name_free(db, company_id, name, app_name)
    group = SecurityGroup(
        id=uuid.uuid4(),
        company_id=company_id,
        name=name,
        app_name=app_name,
        permissions=",".join(permissions),
    )
    db.add(group)
    safe_commit(db)
    db.refresh(group)
    group.built_in = False
    return group


def update_security_group(
    db: Session, group_id: uuid.UUID, group_data: dict, *, company_id: uuid.UUID
):
    group = _own_group(db, group_id, company_id)
    if "permissions" in group_data and isinstance(group_data["permissions"], list):
        group_data["permissions"] = ",".join(group_data["permissions"])
    if group_data.get("name") is not None or group_data.get("app_name") is not None:
        _check_name_free(
            db,
            company_id,
            group_data.get("name") or group.name,
            group_data.get("app_name") or group.app_name,
            exclude_id=group.id,
        )
    for key, value in group_data.items():
        if value is not None:
            setattr(group, key, value)
    safe_commit(db)
    db.refresh(group)
    group.built_in = False
    return group


def delete_security_group(db: Session, group_id: uuid.UUID, *, company_id: uuid.UUID):
    group = _own_group(db, group_id, company_id)
    member_count = db.query(UserGroup).filter(UserGroup.group_id == group.id).count()
    if member_count:
        raise HTTPException(
            status_code=409,
            detail=(
                f"This group has {member_count} member(s) and can't be "
                "deleted. Remove them first."
            ),
        )
    db.delete(group)
    safe_commit(db)
    return True


def assign_default_groups_to_user(db: Session, user) -> None:
    """Enroll a newly created user into every group flagged ``is_default``
    (see a module's ``DEFAULT_GROUPS`` and ``core/permissions.py``'s sync).
    Called right after user creation so access is immediate — the startup
    backfill below only catches up users created before a group became
    default. A family's portal account (``portal_kind``) gets none: it holds
    no security groups at all.
    """
    if getattr(user, "portal_kind", None) is not None:
        return
    default_groups = (
        db.query(SecurityGroup).filter(SecurityGroup.is_default.is_(True)).all()
    )
    if not default_groups:
        return
    existing_ids = {g.id for g in user.groups}
    for group in default_groups:
        if group.id not in existing_ids:
            db.add(
                UserGroup(
                    user_id=user.id, group_id=group.id, granted_via=GRANTED_DEFAULT
                )
            )
    safe_commit(db)
    db.expire(user, ["groups"])


def backfill_default_group_memberships(db: Session) -> None:
    """Idempotent startup step: ensures every existing user is a member of
    every group flagged ``is_default`` — catches up users who existed before
    a group was marked default. Runs after ``sync_security_groups`` on every
    boot; cheap no-op once everyone's already enrolled.
    """
    # Imported lazily to avoid a circular import at module load time.
    from api.v1.users.models import User

    default_group_ids = [
        gid
        for (gid,) in db.query(SecurityGroup.id).filter(
            SecurityGroup.is_default.is_(True)
        )
    ]
    if not default_group_ids:
        return

    # Staff only: a family's portal account holds no groups.
    all_user_ids = [
        uid
        for (uid,) in db.query(User.id).filter(
            User.portal_kind.is_(None), User.is_support.is_(False)
        )
    ]
    if not all_user_ids:
        return

    existing_pairs = set(
        db.query(UserGroup.user_id, UserGroup.group_id).filter(
            UserGroup.group_id.in_(default_group_ids)
        )
    )

    to_insert = [
        UserGroup(user_id=user_id, group_id=group_id, granted_via=GRANTED_DEFAULT)
        for user_id in all_user_ids
        for group_id in default_group_ids
        if (user_id, group_id) not in existing_pairs
    ]
    if to_insert:
        db.bulk_save_objects(to_insert)
        safe_commit(db)


# ── Companion groups ─────────────────────────────────────────────────────────
#
# A module's COMPANION_GROUPS (permissions.py) are the read-only groups every
# user gets along with any grant that opens the module, so one grant opens the
# whole module: the employee list can load departments, the RFQ form can pick
# vendors and products. Module-wise, not system-wide: no HR grant, no HR
# companions. See core/permissions.py for the declaration and its validation.
#
# Rules the functions below implement:
#   - only an administrator's own grants (granted_via NULL) imply companions;
#     defaults and other companions never do, so nothing chains;
#   - the sync adds and removes only rows marked companion:<module>;
#   - a companion an administrator took off in Settings → Users stays off
#     (CompanionGroupOptOut) until they grant it again by hand;
#   - administrators (is_admin) bypass every check and get none.
#
# Linked groups (a module's GROUP_LINKS) ride on the same sync: a named group
# an administrator granted brings a named group of another module, marked
# linked:<module>, and takes it away again when it goes. A linked group is a
# working grant, so it brings its own module's companions; links themselves
# never chain. The opt-out rule is the same.


def _companion_catalog(db: Session) -> tuple[dict[str, dict], dict]:
    """The code declarations resolved against the groups table: ``(modules,
    groups_by_key)`` with ``groups_by_key[(app_name, name)] -> SecurityGroup``.
    Loaded once per sync or backfill, not once per user."""
    # Imported lazily to avoid a circular import at module load time.
    from core.permissions import collect_companion_groups

    modules = collect_companion_groups()
    if not modules:
        return {}, {}
    groups_by_key = {(g.app_name, g.name): g for g in db.query(SecurityGroup).all()}
    return modules, groups_by_key


def companion_group_keys(modules: dict[str, dict]) -> set[tuple[str, str]]:
    """Every (app_name, group_name) the sync may hand out: what some module
    declares as a companion, or as the target of a link."""
    keys = {key for spec in modules.values() for key in spec["grants"]}
    keys |= {target for pairs in _group_links().values() for _, target in pairs}
    return keys


@lru_cache(maxsize=1)
def _group_links() -> dict[str, list]:
    """The modules' GROUP_LINKS. Code, not data: read once per process."""
    from core.permissions import collect_group_links

    return collect_group_links()


def linked_groups_for(
    explicit_groups: Iterable[SecurityGroup], groups_by_key
) -> dict[uuid.UUID, str]:
    """``{group_id: "linked:<module>"}`` that come with the groups an
    administrator granted. One level only: a linked group links nothing."""
    held = {(g.app_name, g.name) for g in explicit_groups}
    implied: dict[uuid.UUID, str] = {}
    for module, pairs in sorted(_group_links().items()):
        for source, target in pairs:
            if source not in held:
                continue
            group = groups_by_key.get(target)
            if group is not None:
                implied.setdefault(group.id, f"{LINKED_PREFIX}{module}")
    return implied


def companion_groups_for(
    explicit_groups: Iterable[SecurityGroup], modules: dict[str, dict], groups_by_key
) -> dict[uuid.UUID, str]:
    """``{group_id: "companion:<module>"}`` implied by the apps of the groups an
    administrator granted. One level only: the result is never fed back in."""
    apps = {g.app_name for g in explicit_groups}
    implied: dict[uuid.UUID, str] = {}
    for module, spec in sorted(modules.items()):
        if not (spec["opens_with"] & apps):
            continue
        for key in spec["grants"]:
            group = groups_by_key.get(key)
            # Validated at startup; a missing row only means the group sync
            # has not run against this database yet.
            if group is not None:
                implied.setdefault(group.id, f"{COMPANION_PREFIX}{module}")
    return implied


def sync_companion_groups(
    db: Session, user, *, catalog=None
) -> tuple[list[SecurityGroup], list[SecurityGroup]]:
    """Make the user's companion rows match what their own grants imply.

    Returns ``(added, removed)`` groups. Flushes, does not commit: the caller
    owns the transaction (and the audit event, and the cache invalidation).
    """
    if user.is_admin:
        return [], []
    modules, groups_by_key = catalog if catalog is not None else _companion_catalog(db)
    if not modules:
        return [], []

    rows = (
        db.query(UserGroup, SecurityGroup)
        .join(SecurityGroup, SecurityGroup.id == UserGroup.group_id)
        .filter(UserGroup.user_id == user.id)
        .all()
    )
    held = {group.id for _, group in rows}
    explicit = [group for membership, group in rows if membership.granted_via is None]
    groups_by_id = {g.id: g for g in groups_by_key.values()}
    linked = linked_groups_for(explicit, groups_by_key)
    # A linked group is a working grant: its module's companions come too.
    working = explicit + [groups_by_id[gid] for gid in linked]
    implied = {**companion_groups_for(working, modules, groups_by_key), **linked}
    opted_out = {
        gid
        for (gid,) in db.query(CompanionGroupOptOut.group_id).filter(
            CompanionGroupOptOut.user_id == user.id
        )
    }

    added: list[SecurityGroup] = []
    removed: list[SecurityGroup] = []
    for group_id, via in implied.items():
        if group_id in held or group_id in opted_out:
            continue
        db.add(UserGroup(user_id=user.id, group_id=group_id, granted_via=via))
        added.append(groups_by_id[group_id])
    for membership, group in rows:
        via = membership.granted_via or ""
        if (
            via.startswith((COMPANION_PREFIX, LINKED_PREFIX))
            and group.id not in implied
        ):
            db.delete(membership)
            removed.append(group)

    if added or removed:
        db.flush()
        db.expire(user, ["groups"])
    return added, removed


def record_companion_opt_outs(
    db: Session, user, groups: Iterable[SecurityGroup], *, actor_id=None
) -> list[SecurityGroup]:
    """An administrator took these groups off the user. Those that some module
    hands out as a companion are recorded so the sync leaves them off; the
    rest could never come back by themselves and are not recorded."""
    modules = _companion_catalog(db)[0]
    keys = companion_group_keys(modules)
    existing = {
        gid
        for (gid,) in db.query(CompanionGroupOptOut.group_id).filter(
            CompanionGroupOptOut.user_id == user.id
        )
    }
    recorded: list[SecurityGroup] = []
    for group in groups:
        if (group.app_name, group.name) not in keys or group.id in existing:
            continue
        db.add(
            CompanionGroupOptOut(
                user_id=user.id, group_id=group.id, removed_by_id=actor_id
            )
        )
        recorded.append(group)
    if recorded:
        db.flush()
    return recorded


def clear_companion_opt_outs(
    db: Session, user, groups: Iterable[SecurityGroup]
) -> None:
    """An administrator granted these groups by hand: forget any earlier
    removal, so a later sync treats them like any other grant."""
    group_ids = [g.id for g in groups]
    if not group_ids:
        return
    db.query(CompanionGroupOptOut).filter(
        CompanionGroupOptOut.user_id == user.id,
        CompanionGroupOptOut.group_id.in_(group_ids),
    ).delete(synchronize_session=False)


def backfill_companion_group_memberships(db: Session) -> tuple[int, int, int]:
    """Idempotent startup step: every user's companion rows match their own
    grants. Catches up users granted before a module declared its companions,
    and drops companions a module no longer declares. Returns ``(users changed,
    rows added, rows removed)``; a no-op once everyone is in step."""
    # Imported lazily to avoid a circular import at module load time.
    from api.v1.users.models import User

    catalog = _companion_catalog(db)
    if not catalog[0]:
        return 0, 0, 0

    users_changed = rows_added = rows_removed = users_checked = 0
    changed_ids: list[uuid.UUID] = []
    # `isnot(True)`, not `is_(False)`: until migration f3b5d7e9a1c2 made it NOT
    # NULL, users.is_admin could hold NULL for accounts inserted outside the
    # app, and `is_admin = false` never matches NULL. The first staging boot
    # skipped exactly those users (2026-11-03).
    for user in db.query(User).filter(User.is_admin.isnot(True)).order_by(User.email):
        users_checked += 1
        added, removed = sync_companion_groups(db, user, catalog=catalog)
        if added or removed:
            users_changed += 1
            rows_added += len(added)
            rows_removed += len(removed)
            changed_ids.append(user.id)
    if users_changed:
        safe_commit(db)
        for user_id in changed_ids:
            invalidate_user_groups_cache(user_id)
    # Every boot, changes or not, so a server's log shows the step ran and
    # over how many users.
    logger.info(
        "Companion groups: %d user(s) checked, %d updated, %d membership(s) "
        "added, %d removed.",
        users_checked,
        users_changed,
        rows_added,
        rows_removed,
    )
    return users_changed, rows_added, rows_removed
