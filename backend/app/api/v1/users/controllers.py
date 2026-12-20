from uuid import UUID

from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi_pagination import Page, paginate
from starlette import status

from api.v1.tenants.services import school_status
from core.dependencies import CurrentCompany, DbSession
from core.middlewares import limiter
from core.utils import get_client_ip

from ..auth.dependencies import (
    CurrentUser,
    require_admin,
    require_any_permission,
    require_operator,
    require_permission,
    same_company_user,
)
from ..auth.remote_access import REMOTE_APPS, is_off_network
from ..auth.session_limits import policy_for_company
from ..company.services import installed_apps_for
from .models import User
from .schemas import (
    MeResponse,
    PasswordResetRequest,
    PasswordUpdate,
    RemoteAppOption,
    SetPinRequest,
    UserCompanyAssign,
    UserCreate,
    UserDirectoryEntry,
    UserGroupUpdate,
    UserResponse,
    UserUpdate,
)
from .services import (
    assign_user_company,
    change_password,
    clear_user_pin,
    create_new_user,
    delete_user,
    get_all_users,
    get_user_by_email,
    get_user_by_id,
    get_user_directory,
    remove_user_from_groups,
    resend_activation,
    reset_password,
    send_password_reset_email,
    set_user_groups,
    set_user_pin,
    unlock_user,
    update_user,
    update_user_groups,
)

router = APIRouter()


@router.get("/me", response_model=MeResponse)
def me(request: Request, db: DbSession, currentuser: CurrentUser):
    user = get_user_by_email(currentuser.email, db)
    policy = policy_for_company(db, user.company_id)
    return MeResponse.model_validate(user).model_copy(
        update={
            "session_idle_timeout_minutes": policy.idle_timeout_minutes,
            "session_idle_warning_seconds": policy.idle_warning_seconds,
            "session_max_hours": policy.max_hours,
            "off_network": is_off_network(user.allowed_ips, get_client_ip(request)),
            "company_installed_apps": installed_apps_for(db, user.company_id),
            "school": school_status(db, user),
        }
    )


@router.put("/me/pin", status_code=204)
def set_my_pin_endpoint(
    payload: SetPinRequest,
    db: DbSession,
    current_user: CurrentUser,
):
    user = db.query(User).filter(User.id == current_user.user_id).one()
    set_user_pin(db, user, payload.current_password, payload.new_pin)


@router.delete("/me/pin", status_code=204)
def clear_my_pin_endpoint(
    db: DbSession,
    current_user: CurrentUser,
):
    user = db.query(User).filter(User.id == current_user.user_id).one()
    clear_user_pin(db, user)


@router.get("/all", response_model=Page[UserResponse])
def list_users(
    db: DbSession,
    company_id: CurrentCompany,
    active_only: bool = False,
    currentuser=Depends(
        require_any_permission(
            ("users", ["read"]),
            ("settings", ["assign_groups"]),
            ("settings", ["reset_passwords"]),
            ("settings", ["resend_invitations"]),
        )
    ),
):
    users = get_all_users(db, company_id=company_id, active_only=active_only)
    return paginate(users)


@router.get("/directory", response_model=list[UserDirectoryEntry])
def list_user_directory(
    db: DbSession,
    company_id: CurrentCompany,
    active_only: bool = False,
):
    """The tenant's users as name + email, for pickers.

    Declared before "/{user_id}" so the literal path is not swallowed by the
    id route. ``CurrentCompany`` resolves through ``CurrentUser``, so this is
    authenticated and tenant-scoped; there is deliberately no app-right check —
    see ``get_user_directory`` for why that is the gate (NAP-201).
    """
    users = get_user_directory(db, company_id=company_id, active_only=active_only)
    return [
        UserDirectoryEntry(
            id=u.id,
            email=u.email,
            full_name=u.profile.full_name if u.profile else None,
            active=u.active,
        )
        for u in users
    ]


@router.get("/remote-apps", response_model=list[RemoteAppOption])
def list_remote_apps(_=Depends(require_admin)):
    """The apps that can be made available from home on a user's form.
    Declared before "/{user_id}" so the literal path is not swallowed by it."""
    return [RemoteAppOption(key=k, label=a.label) for k, a in REMOTE_APPS.items()]


@router.get(
    "/{user_id}",
    response_model=UserResponse,
)
def get_user(
    user_id: UUID,
    db: DbSession,
    currentuser: CurrentUser,
    _target=Depends(same_company_user),
):
    user = get_user_by_id(user_id, db)
    return user


@router.post("/", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    user: UserCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_admin),
):
    new_user = create_new_user(user, db, company_id=company_id)
    return new_user


@router.patch(
    "/add-to-groups/{user_id}",
    response_model=dict,
)
def update_user_group(
    request: Request,
    user_id: UUID,
    group_ids: UserGroupUpdate,
    db: DbSession,
    current_user: CurrentUser,
    _=Depends(require_admin),
    _target=Depends(same_company_user),
):
    ip = get_client_ip(request)
    ua = request.headers.get("user-agent")
    update_user_groups(
        user_id,
        group_ids.group_ids,
        db,
        actor_id=current_user.user_id,
        ip_address=ip,
        user_agent=ua,
    )
    return {"message": "Groups updated successfully"}


@router.patch(
    "/remove-from-group/{user_id}",
    response_model=dict,
)
def remove_user_from_group(
    request: Request,
    user_id: UUID,
    group_ids: UserGroupUpdate,
    db: DbSession,
    current_user: CurrentUser,
    _=Depends(require_admin),
    _target=Depends(same_company_user),
):
    ip = get_client_ip(request)
    ua = request.headers.get("user-agent")
    remove_user_from_groups(
        user_id,
        group_ids.group_ids,
        db,
        actor_id=current_user.user_id,
        ip_address=ip,
        user_agent=ua,
    )
    return {"message": "Groups removed successfully"}


@router.patch(
    "/set-groups/{user_id}",
    response_model=UserResponse,
)
def set_groups(
    request: Request,
    user_id: UUID,
    group_ids: UserGroupUpdate,
    db: DbSession,
    current_user: CurrentUser,
    _=Depends(require_permission("settings", ["assign_groups"])),
    _target=Depends(same_company_user),
):
    """Replace a user's groups entirely (used by the assignment UI).

    Open to admins and to User Access Managers; the latter are limited to
    other users in their company and can't touch protected groups — see
    `assert_can_assign_groups`.
    """
    ip = get_client_ip(request)
    ua = request.headers.get("user-agent")
    user = set_user_groups(
        user_id,
        group_ids.group_ids,
        db,
        actor_id=current_user.user_id,
        ip_address=ip,
        user_agent=ua,
    )
    return user


# change password from user settings when already logged in
@router.post("/change-password", response_model=dict)
def update_password(
    request: Request,
    password_update: PasswordUpdate,
    db: DbSession,
    currentuser: CurrentUser,
):
    ip = get_client_ip(request)
    ua = request.headers.get("user-agent")
    change_password(
        password_update, currentuser.user_id, db, ip_address=ip, user_agent=ua
    )
    return {"message": "Password changed successfully"}


@router.post("/send-password-reset", response_model=dict)
@limiter.limit("3/minute")
def send_password_reset(
    request: Request, response: Response, body: PasswordResetRequest, db: DbSession
):
    send_password_reset_email(body.email, db)
    return {"message": "Password reset email sent successfully"}


@router.post("/reset-password", response_model=dict)
def handle_reset_password(
    request: Request,
    db: DbSession,
    token: str = Body(...),
    new_password: str = Body(...),
):
    ip = get_client_ip(request)
    ua = request.headers.get("user-agent")
    reset_password(token, new_password, db, ip_address=ip, user_agent=ua)
    return {"message": "Password has been reset successfully"}


@router.patch("/assign-company/{user_id}", response_model=UserResponse)
def assign_company(
    user_id: UUID,
    data: UserCompanyAssign,
    db: DbSession,
    _=Depends(require_operator),
):
    """Assign or clear the company linked to a user. Operators only: a
    school's administrator can't move people between schools (Phase 15).
    Pass null for company_id to unlink the user from their current company.
    """
    return assign_user_company(user_id, data.company_id, db)


@router.patch(
    "/{user_id}",
    response_model=UserResponse,
)
def update(
    request: Request,
    user_id: UUID,
    data: UserUpdate,
    db: DbSession,
    current_user: CurrentUser,
    _=Depends(require_admin),
    _target=Depends(same_company_user),
):
    """Update a user's active status, full name, allowed sign-in IP addresses
    or apps available from home (admin only)."""
    ip = get_client_ip(request)
    ua = request.headers.get("user-agent")
    user = update_user(
        user_id, data, db, actor_id=current_user.user_id, ip_address=ip, user_agent=ua
    )
    return user


@router.post(
    "/unlock/{user_id}",
    response_model=UserResponse,
)
def unlock(
    user_id: UUID,
    db: DbSession,
    _=Depends(require_admin),
    _target=Depends(same_company_user),
):
    """Unlock a locked account and reset failed login attempts (admin only)."""
    user = unlock_user(user_id, db)
    return user


@router.post(
    "/resend-activation/{user_id}",
    response_model=dict,
)
def resend_activation_email(
    user_id: UUID,
    db: DbSession,
    current_user: CurrentUser,
    _=Depends(require_permission("settings", ["resend_invitations"])),
    _target=Depends(same_company_user),
):
    """Generate a new temp password and resend the activation email.

    Open to admins and to User Support; the latter only for users in their
    own company.
    """
    resend_activation(user_id, db, actor_id=current_user.user_id)
    return {"message": "Activation email resent successfully"}


@router.delete(
    "/delete/{user_id}",
    response_model=dict,
)
def delete(
    user_id: UUID,
    db: DbSession,
    current_user: CurrentUser,
    _target=Depends(same_company_user),
):
    from fastapi import HTTPException as _HTTPException

    from .models import User as UserModel

    # Check target user exists first — return 404 before any auth check
    target = db.query(UserModel).filter(UserModel.id == user_id).first()
    if not target:
        raise _HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    requesting = (
        db.query(UserModel).filter(UserModel.id == current_user.user_id).first()
    )
    is_admin = requesting and requesting.is_admin
    is_self = current_user.user_id == user_id
    if not is_admin and not is_self:
        raise _HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied"
        )
    delete_user(user_id, db)
    return {"message": "User deleted successfully"}
