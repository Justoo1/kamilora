import secrets
import string
import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from api.v1.auth.remote_access import remote_app_labels
from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.security_groups.services import (
    COMPANION_PREFIX,
    LINKED_PREFIX,
    assign_default_groups_to_user,
    clear_companion_opt_outs,
    record_companion_opt_outs,
    sync_companion_groups,
)
from core.cache import invalidate_user_groups_cache
from core.config import config
from core.db import get_db, safe_commit
from core.email_templates import activation_email, password_reset_email
from core.security import (
    confirm_token,
    create_new_user_secret,
    encrypt_secret,
    generate_activation_token,
    generate_confirmation_token,
    hash_password,
    validate_password_complexity,
    verify_password,
)
from core.utils import find_user_by_email
from core.validators import field_error

from ..auth.audit import EventType, log_auth_event
from ..auth.trusted_devices import revoke_trusted_devices
from ..company.models import Company
from ..user_profiles.models import UserProfile
from ..user_profiles.schemas import UserProfileCreate
from .models import User
from .schemas import PasswordUpdate, UserCreate, UserUpdate

# The "Administrator" security group (users/permissions.py) is presented in the
# UI as the assignable equivalent of flipping a user's `is_admin` column via SQL.
# Its own APP_PERMISSIONS grant is scoped to the "users" app only, so membership
# must also toggle `is_admin` directly here — otherwise it silently grants far
# less than the system-admin bypass in `require_permission()` gives SQL-made admins.
ADMINISTRATOR_GROUP_NAME = "Administrator"
ADMINISTRATOR_GROUP_APP = "users"

# Delegated group assignment (settings/permissions in users/permissions.py).
# Holders may change other users' groups, but never these two: granting
# Administrator would hand out full admin, and granting User Access Manager
# would let the role spread itself. Only real admins touch either.
USER_ACCESS_MANAGER_GROUP_NAME = "User Access Manager"
USER_ACCESS_MANAGER_GROUP_APP = "settings"
PROTECTED_GROUPS = {
    (ADMINISTRATOR_GROUP_NAME, ADMINISTRATOR_GROUP_APP),
    (USER_ACCESS_MANAGER_GROUP_NAME, USER_ACCESS_MANAGER_GROUP_APP),
}


def is_administrator_group(group: SecurityGroup) -> bool:
    """The one group whose membership mirrors `is_admin`.

    Matched on (name, app_name), not name alone: an admin-created group in some
    other app that happens to be called "Administrator" must not promote anyone.
    """
    return bool(
        group.name == ADMINISTRATOR_GROUP_NAME
        and group.app_name == ADMINISTRATOR_GROUP_APP
    )


def assert_can_assign_groups(
    actor: User,
    target: User,
    requested_groups: list[SecurityGroup],
) -> None:
    """Gate a group replacement made by a non-admin User Access Manager.

    Admins are not limited here. Everyone else may only change another user in
    their own company, and the change itself (not the full list) must not add or
    remove a protected group — so a target who already holds Administrator keeps
    it when the manager edits their other groups.
    """
    if bool(actor.is_admin):
        return
    if bool(actor.id == target.id):
        raise HTTPException(status_code=403, detail="You cannot change your own groups")
    if actor.company_id is None or bool(actor.company_id != target.company_id):
        raise HTTPException(status_code=404, detail="User not found")
    current_ids = {g.id for g in target.groups}
    requested_ids = {g.id for g in requested_groups}
    changed = [g for g in target.groups if g.id not in requested_ids] + [
        g for g in requested_groups if g.id not in current_ids
    ]
    if any((g.name, g.app_name) in PROTECTED_GROUPS for g in changed):
        raise HTTPException(
            status_code=403,
            detail="Only an administrator can change Administrator or "
            "User Access Manager membership",
        )


def get_all_users(
    db: Session, *, company_id: UUID, active_only: bool = False
) -> list[User]:
    """Users belonging to one company.

    Tenant scoping is not optional: this endpoint backs every user picker in the
    app, and an unscoped list lets one tenant enumerate another's accounts and
    email addresses (NAP-150).

    `active_only` is opt-in because the two kinds of caller want opposite things.
    Pickers that assign accountability — SOP owner, reader, approver — want
    active accounts only, since a deactivated user cannot log in or act. The
    admin user-management screen needs the deactivated ones precisely so they
    can be reactivated, so it asks for the unfiltered list.
    """
    # Families' portal sign-ins are managed in School → Portal, not here.
    query = db.query(User).filter(
        User.company_id == company_id,
        User.portal_kind.is_(None),
        User.is_support.is_(False),
    )
    if active_only:
        query = query.filter(User.active.is_(True))
    return query.order_by(User.email).all()


def get_user_directory(
    db: Session, *, company_id: UUID, active_only: bool = False
) -> list[User]:
    """The tenant's user directory, for name-and-email pickers.

    Separate from ``get_all_users`` because of who may call it, not because of
    what it returns: ``/users/all`` is gated on the ``users`` app right, which a
    module role such as ``Contact Admin`` does not hold — so every picker built
    on it came back empty (NAP-201). HR had already worked around this with its
    own ``linkable-users`` route; this is that idea generalised so each module
    does not need one.

    Tenant scoping is not optional here either. The narrow response shape is
    what makes the open gate safe, but it says nothing about *whose* users are
    listed, and an unscoped query would let one tenant enumerate another's
    accounts (NAP-150).
    """
    query = (
        db.query(User)
        .options(joinedload(User.profile))
        .filter(
            User.company_id == company_id,
            User.portal_kind.is_(None),
            User.is_support.is_(False),
        )
    )
    if active_only:
        query = query.filter(User.active.is_(True))
    return query.order_by(User.email).all()


def get_user_by_id(user_id: uuid.UUID, db: Session):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def get_user_by_email(email: str, db: Session):
    user = find_user_by_email(db, email)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def create_new_user(user: UserCreate, db: Session, *, company_id: UUID | None = None):
    existing = find_user_by_email(db, user.email)
    if existing is not None:
        # One school per email address (Phase 15): an account elsewhere on
        # this server is refused without naming the school it belongs to.
        other = existing.company_id not in (None, company_id)
        raise HTTPException(
            status_code=400,
            detail=(
                "This email address already has an account with another "
                "organisation. Use another address."
                if other
                else "User with this email already exists"
            ),
        )

    if company_id is not None:
        from api.v1.tenants.limits import check_staff

        check_staff(db, company_id, adding=1)

    # Generate a cryptographically random 16-char temporary password
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    temp_password = "".join(secrets.choice(alphabet) for _ in range(16))

    user_secret = create_new_user_secret()
    new_user = User(
        id=uuid.uuid4(),
        email=user.email,
        password=hash_password(temp_password),
        active=False,
        email_verified=False,
        secret=encrypt_secret(user_secret),
        company_id=company_id,
    )
    db.add(new_user)
    safe_commit(db)
    db.refresh(new_user)

    assign_default_groups_to_user(db, new_user)

    create_user_profile(
        db, {"user_id": new_user.id, "full_name": user.full_name, "picture": None}
    )

    token = generate_activation_token(new_user.email)
    link = f"{config.FRONTEND_URL}/activate?token={token}"

    new_user.activation_token_sent_at = datetime.now(UTC)
    safe_commit(db)

    from tasks.email import send_email_task  # noqa: PLC0415

    from core.email_settings import AUTH  # noqa: PLC0415

    send_email_task.delay(
        new_user.email,
        "Activate your account",
        activation_email(user.full_name, temp_password, link),
        category=AUTH,
    )

    return new_user


def create_user_profile(db: Session, data: dict | UserProfileCreate):
    if isinstance(data, UserProfileCreate):
        data = data.model_dump()
    profile = UserProfile(**data)
    db.add(profile)
    safe_commit(db)
    db.refresh(profile)
    return profile


def delete_user(user_id: uuid.UUID, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    # `users.id` has ~10 RESTRICT FKs into it (e.g. substance_tracker's
    # chain-of-custody actor, sop_tracker's sign-offs) -- those are already
    # safe with no code here at all: `safe_commit` below translates the DB's
    # own FK violation into the same "used by other records... archive
    # instead" 409 this module uses everywhere else. A blanket
    # `assert_not_referenced` on top of that would ALSO have to count every
    # SET NULL reference (the vast majority of the ~150 FKs into this table),
    # and SET NULL here is a deliberate, established pattern across the
    # app -- an audit/history row (e.g. `auth_events`, written on every
    # login) is meant to outlive the actor who's gone, not block their
    # deletion; blocking on it broke even a brand-new account's own
    # self-delete (`test_delete_own_account`). The ~26 CASCADE edges (chatter
    # messages, approvals, milestones requested...) are real residual risk --
    # deleting a user with genuine authored history still silently cascades
    # it away with no error -- but curating which of those are "real content"
    # vs. plain account bootstrap (profile, group membership, session tokens)
    # needs its own pass, not a guess bolted on here.
    db.delete(user)
    safe_commit(db)
    return True


def change_password(
    password_update: PasswordUpdate,
    user_id: uuid.UUID,
    db: Session = Depends(get_db),
    ip_address: str | None = None,
    user_agent: str | None = None,
):
    user = get_user_by_id(user_id, db)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    # Field errors (still 400), so a form shows each under its own input.
    if password_update.new_password != password_update.new_password_confirm:
        raise field_error(
            "new_password_confirm", "The two passwords don't match.", status_code=400
        )
    if not verify_password(password_update.current_password, user.password):
        raise field_error(
            "current_password", "Current password is incorrect.", status_code=400
        )
    user.password = hash_password(password_update.new_password)
    log_auth_event(db, EventType.password_changed, user.id, ip_address, user_agent)
    # A new password means every browser proves itself again with a code.
    revoke_trusted_devices(db, user.id, actor_id=user.id, reason="password_changed")
    safe_commit(db)
    db.refresh(user)
    return user


def send_password_reset_email(email: str, db: Session = Depends(get_db)):
    user = get_user_by_email(email, db)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    token = generate_confirmation_token(email)
    link = f"{config.FRONTEND_URL}/reset-password?token={token}"
    name = user.profile.full_name if user.profile else ""

    from tasks.email import send_email_task  # noqa: PLC0415

    from core.email_settings import AUTH  # noqa: PLC0415

    send_email_task.delay(
        user.email,
        "Reset your password",
        password_reset_email(name, link),
        category=AUTH,
    )
    return True


def reset_password(
    token: str,
    new_password: str,
    db: Session = Depends(get_db),
    ip_address: str | None = None,
    user_agent: str | None = None,
):
    email = confirm_token(token)
    if not email:
        raise HTTPException(status_code=400, detail="Invalid or expired token")
    try:
        validate_password_complexity(new_password)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    user = get_user_by_email(email, db)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.password = hash_password(new_password)
    log_auth_event(db, EventType.password_reset, user.id, ip_address, user_agent)
    revoke_trusted_devices(db, user.id, reason="password_reset")
    safe_commit(db)
    db.refresh(user)
    return user


def _companion_detail(added, removed, opted_out=()) -> dict:
    """The audit-event fields for what the companion sync did alongside a
    change to a user's groups (see security_groups/services.py)."""
    detail: dict[str, list[str]] = {}
    if added:
        detail["companions_added"] = [f"{g.app_name}:{g.name}" for g in added]
    if removed:
        detail["companions_removed"] = [f"{g.app_name}:{g.name}" for g in removed]
    if opted_out:
        detail["companions_opted_out"] = [f"{g.app_name}:{g.name}" for g in opted_out]
    return detail


def refuse_portal_account(user: User) -> None:
    """A family's portal sign-in holds no security groups and is managed in
    School → Portal, not Settings → Users."""
    if user.portal_kind is not None:
        raise HTTPException(
            status_code=409,
            detail="This is a family's portal sign-in. Manage it in School → "
            "Portal; it can't be given access groups.",
        )


def _groups_for(db: Session, user: User, group_ids) -> list[SecurityGroup]:
    """The groups named, among those `user` may hold: the built-in ones and
    their own company's (Phase 15). Another school's group reads as unknown."""
    return (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.id.in_(group_ids),
            or_(
                SecurityGroup.company_id.is_(None),
                SecurityGroup.company_id == user.company_id,
            ),
        )
        .all()
    )


def update_user_groups(
    user_id: uuid.UUID,
    group_ids: list[uuid.UUID],
    db: Session = Depends(get_db),
    actor_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
):
    """Add groups to a user (appends, does not replace existing groups)."""
    user = get_user_by_id(user_id, db)
    refuse_portal_account(user)
    groups = _groups_for(db, user, group_ids)
    if len(groups) != len(group_ids):
        raise HTTPException(status_code=404, detail="One or more groups not found")
    memberships = {
        m.group_id: m for m in db.query(UserGroup).filter(UserGroup.user_id == user.id)
    }
    newly_added = [g for g in groups if g.id not in memberships]
    for g in newly_added:
        user.groups.append(g)
    # A group granted by hand is the administrator's own grant from now on,
    # even if the user already held it as a companion: the sync must never
    # take it away again.
    for g in groups:
        membership = memberships.get(g.id)
        if membership is not None and (membership.granted_via or "").startswith(
            (COMPANION_PREFIX, LINKED_PREFIX)
        ):
            membership.granted_via = None
    db.flush()
    if any(is_administrator_group(g) for g in newly_added):
        user.is_admin = True
    clear_companion_opt_outs(db, user, groups)
    companions_added, companions_removed = sync_companion_groups(db, user)
    log_auth_event(
        db,
        EventType.group_changed,
        user.id,
        ip_address,
        user_agent,
        detail={
            "action": "add",
            "group_ids": [str(g) for g in group_ids],
            "actor_id": str(actor_id) if actor_id else None,
            **_companion_detail(companions_added, companions_removed),
        },
    )
    safe_commit(db)
    db.refresh(user)
    invalidate_user_groups_cache(user_id)
    # A SOP reading is an obligation scoped to the role its owner held when it
    # was created. Changing their groups can move a document out of reach, and
    # the reading has to be withdrawn rather than outlive the role. Imported
    # locally so this module does not depend on sop_tracker at import time.
    from api.v1.sop_tracker.services.reading_scope import (
        reconcile_user_readings_safely,
    )

    reconcile_user_readings_safely(db, user_id)

    # Each QADM Report Production review role (DM/QA/SD) has a private
    # Synapse channel whose membership mirrors who holds that role's
    # permission. Imported locally for the same reason as the SOP
    # reconciliation above — neither `users` nor `synapse` should depend on
    # `qadm` at import time.
    from api.v1.qadm.services.channel_sync import reconcile_user_qadm_channels_safely

    reconcile_user_qadm_channels_safely(db, user_id)
    return user


def set_user_groups(
    user_id: uuid.UUID,
    group_ids: list[uuid.UUID],
    db: Session = Depends(get_db),
    actor_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
):
    """Replace a user's groups entirely with the provided list.

    When `actor_id` is given, the actor's authority is checked against the
    change first (a non-admin User Access Manager is fenced by
    `assert_can_assign_groups`).
    """
    user = get_user_by_id(user_id, db)
    refuse_portal_account(user)
    groups = _groups_for(db, user, group_ids)
    if len(groups) != len(group_ids):
        raise HTTPException(status_code=404, detail="One or more groups not found")
    if actor_id is not None:
        assert_can_assign_groups(get_user_by_id(actor_id, db), user, groups)
    had_admin_group = any(is_administrator_group(g) for g in user.groups)
    has_admin_group = any(is_administrator_group(g) for g in groups)
    # Row by row rather than `user.groups = groups`, because a membership
    # carries who granted it. The dialog sends back everything the user
    # holds, so a companion still in the list is not a new grant: it keeps
    # its provenance and still goes when its trigger does. A group new in
    # the list is the administrator's own; one missing from it is taken off,
    # and if it was a companion it stays off (record_companion_opt_outs).
    rows = (
        db.query(UserGroup, SecurityGroup)
        .join(SecurityGroup, SecurityGroup.id == UserGroup.group_id)
        .filter(UserGroup.user_id == user.id)
        .all()
    )
    requested_ids = {g.id for g in groups}
    current_ids = {group.id for _, group in rows}
    taken_off = [group for membership, group in rows if group.id not in requested_ids]
    for membership, group in rows:
        if group.id not in requested_ids:
            db.delete(membership)
    granted = [g for g in groups if g.id not in current_ids]
    for g in granted:
        db.add(UserGroup(user_id=user.id, group_id=g.id))
    db.flush()
    db.expire(user, ["groups"])
    if has_admin_group and not had_admin_group:
        user.is_admin = True
    elif had_admin_group and not has_admin_group:
        user.is_admin = False
    opted_out = record_companion_opt_outs(db, user, taken_off, actor_id=actor_id)
    clear_companion_opt_outs(db, user, granted)
    companions_added, companions_removed = sync_companion_groups(db, user)
    log_auth_event(
        db,
        EventType.group_changed,
        user.id,
        ip_address,
        user_agent,
        detail={
            "action": "set",
            "group_ids": [str(g) for g in group_ids],
            "actor_id": str(actor_id) if actor_id else None,
            **_companion_detail(companions_added, companions_removed, opted_out),
        },
    )
    safe_commit(db)
    db.refresh(user)
    invalidate_user_groups_cache(user_id)
    # A SOP reading is an obligation scoped to the role its owner held when it
    # was created. Changing their groups can move a document out of reach, and
    # the reading has to be withdrawn rather than outlive the role. Imported
    # locally so this module does not depend on sop_tracker at import time.
    from api.v1.sop_tracker.services.reading_scope import (
        reconcile_user_readings_safely,
    )

    reconcile_user_readings_safely(db, user_id)

    from api.v1.qadm.services.channel_sync import reconcile_user_qadm_channels_safely

    reconcile_user_qadm_channels_safely(db, user_id)
    return user


def remove_user_from_group(
    user_id: uuid.UUID, group_id: uuid.UUID, db: Session = Depends(get_db)
):
    """Remove a single group from a user (backward-compat alias)."""
    return remove_user_from_groups(user_id, [group_id], db)


def update_user(
    user_id: uuid.UUID,
    data: UserUpdate,
    db: Session = Depends(get_db),
    *,
    actor_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
):
    """Update user fields that an admin can change (active status, full name,
    allowed sign-in IP addresses, apps available from home)."""
    user = get_user_by_id(user_id, db)
    # Apps available from home only mean something against an IP list (the
    # merged one: payload over stored).
    merged_ips = user.allowed_ips if data.allowed_ips is None else data.allowed_ips
    if data.remote_apps and not merged_ips:
        raise field_error(
            "remote_apps",
            "Apps available from home need an allowed IP list first.",
        )
    if data.active is not None:
        if data.active and not user.active and user.email_verified and user.company_id:
            # Switching a staff account back on counts against the plan.
            from api.v1.tenants.limits import check_staff

            check_staff(db, user.company_id, adding=1)
        if user.active and not data.active:
            revoke_trusted_devices(db, user.id, reason="deactivated")
        user.active = data.active
    if data.full_name is not None and user.profile:
        user.profile.full_name = data.full_name
    if data.allowed_ips is not None:
        user.allowed_ips = data.allowed_ips or None
        log_auth_event(
            db,
            EventType.ip_allowlist_changed,
            user.id,
            ip_address,
            user_agent,
            detail={
                "actor_id": str(actor_id) if actor_id else None,
                "allowed_ips": user.allowed_ips or [],
            },
        )
    if data.remote_apps is not None:
        new_remote_apps = data.remote_apps or None
        if new_remote_apps != (user.remote_apps or None):
            user.remote_apps = new_remote_apps
            log_auth_event(
                db,
                EventType.remote_apps_changed,
                user.id,
                ip_address,
                user_agent,
                detail={
                    "actor_id": str(actor_id) if actor_id else None,
                    "remote_apps": user.remote_apps or [],
                    "labels": remote_app_labels(user.remote_apps),
                },
            )
    # Clearing the IP list drops them too, or they would come back silently
    # the next time a list is set.
    if not user.allowed_ips and user.remote_apps:
        user.remote_apps = None
        log_auth_event(
            db,
            EventType.remote_apps_changed,
            user.id,
            ip_address,
            user_agent,
            detail={
                "actor_id": str(actor_id) if actor_id else None,
                "remote_apps": [],
                "labels": [],
                "reason": "allowed IP list cleared",
            },
        )
    safe_commit(db)
    db.refresh(user)
    return user


def assign_user_company(
    user_id: uuid.UUID, company_id: uuid.UUID | None, db: Session = Depends(get_db)
):
    """Assign or clear the company linked to a user (admin only)."""
    user = get_user_by_id(user_id, db)
    if company_id is not None:
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
    user.company_id = company_id
    safe_commit(db)
    db.refresh(user)
    return user


def resend_activation(
    user_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor_id: uuid.UUID | None = None,
):
    """Generate a new temp password and resend the activation email.

    An admin may resend to anyone; anyone else (User Support) only to users in
    their own company, and another company's user 404s rather than 403s, the
    same as `assert_can_assign_groups`.
    """
    user = get_user_by_id(user_id, db)
    actor = get_user_by_id(actor_id, db) if actor_id is not None else None
    if (
        actor is not None
        and not actor.is_admin
        and (actor.company_id is None or bool(actor.company_id != user.company_id))
    ):
        raise HTTPException(status_code=404, detail="User not found")
    if user.active:
        raise HTTPException(status_code=400, detail="User is already activated")

    if user.activation_token_sent_at and (
        datetime.now(UTC) - user.activation_token_sent_at < timedelta(hours=1)
    ):
        raise HTTPException(
            status_code=409,
            detail="A valid activation link was sent recently — please wait before resending.",
        )

    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    temp_password = "".join(secrets.choice(alphabet) for _ in range(16))

    user.password = hash_password(temp_password)
    user.activation_token_sent_at = datetime.now(UTC)
    safe_commit(db)

    token = generate_activation_token(user.email)
    link = f"{config.FRONTEND_URL}/activate?token={token}"
    full_name = user.profile.full_name if user.profile else ""

    from tasks.email import send_email_task  # noqa: PLC0415

    from core.email_settings import AUTH  # noqa: PLC0415

    send_email_task.delay(
        user.email,
        "Activate your account",
        activation_email(full_name, temp_password, link),
        category=AUTH,
    )
    return user


def unlock_user(user_id: uuid.UUID, db: Session = Depends(get_db)):
    """Clear the account lock and reset failed login attempts (admin only)."""
    user = get_user_by_id(user_id, db)
    user.is_locked = False
    user.failed_login_attempts = 0
    safe_commit(db)
    db.refresh(user)
    return user


def remove_user_from_groups(
    user_id: uuid.UUID,
    group_ids: list[uuid.UUID],
    db: Session = Depends(get_db),
    actor_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
):
    """Remove a list of groups from a user."""
    user = get_user_by_id(user_id, db)
    groups_to_remove = _groups_for(db, user, group_ids)
    if len(groups_to_remove) != len(group_ids):
        raise HTTPException(status_code=404, detail="One or more groups not found")
    held_ids = {g.id for g in user.groups}
    actually_removed = [g for g in groups_to_remove if g.id in held_ids]
    if actually_removed:
        db.query(UserGroup).filter(
            UserGroup.user_id == user.id,
            UserGroup.group_id.in_([g.id for g in actually_removed]),
        ).delete(synchronize_session=False)
        db.expire(user, ["groups"])
    if any(is_administrator_group(g) for g in actually_removed):
        user.is_admin = False
    # A companion taken off by hand stays off; a trigger taken off takes its
    # companions with it (the sync prunes what nothing implies any more).
    opted_out = record_companion_opt_outs(db, user, actually_removed, actor_id=actor_id)
    companions_added, companions_removed = sync_companion_groups(db, user)
    log_auth_event(
        db,
        EventType.group_changed,
        user.id,
        ip_address,
        user_agent,
        detail={
            "action": "remove",
            "group_ids": [str(g) for g in group_ids],
            "actor_id": str(actor_id) if actor_id else None,
            **_companion_detail(companions_added, companions_removed, opted_out),
        },
    )
    safe_commit(db)
    db.refresh(user)
    invalidate_user_groups_cache(user_id)
    # A SOP reading is an obligation scoped to the role its owner held when it
    # was created. Changing their groups can move a document out of reach, and
    # the reading has to be withdrawn rather than outlive the role. Imported
    # locally so this module does not depend on sop_tracker at import time.
    from api.v1.sop_tracker.services.reading_scope import (
        reconcile_user_readings_safely,
    )

    reconcile_user_readings_safely(db, user_id)

    from api.v1.qadm.services.channel_sync import reconcile_user_qadm_channels_safely

    reconcile_user_qadm_channels_safely(db, user_id)
    return user


def set_user_pin(db: Session, user: User, current_password: str, new_pin: str) -> None:
    if not user.password or not verify_password(current_password, user.password):
        raise HTTPException(status_code=403, detail="Current password is incorrect")
    user.validation_pin = hash_password(new_pin)
    safe_commit(db)


def clear_user_pin(db: Session, user: User) -> None:
    user.validation_pin = None
    safe_commit(db)
