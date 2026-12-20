from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi_pagination import Page, paginate
from starlette import status

from core.dependencies import CurrentCompany, DbSession

from ..auth.dependencies import CurrentUser, require_admin
from .schemas import (
    CreateSecurityGroupRequest,
    SecurityGroupResponse,
    UpdateSecurityGroupRequest,
)
from .services import (
    create_security_group,
    delete_security_group,
    get_all_security_groups,
    get_permission_catalog,
    update_security_group,
)

router = APIRouter()


@router.get("/groups", response_model=Page[SecurityGroupResponse])
def read_security_groups(db: DbSession, current_user: CurrentUser):
    """The built-in groups and the company's own (only the built-in ones for
    an account that belongs to no company)."""
    from api.v1.users.models import User

    company_id = (
        db.query(User.company_id).filter(User.id == current_user.user_id).scalar()
    )
    return paginate(get_all_security_groups(db, company_id))


@router.get("/catalog", response_model=dict[str, list[str]])
def read_permission_catalog(_=Depends(require_admin)):
    """Registered app_names → valid actions, to drive the group-creation UI."""
    return get_permission_catalog()


@router.post(
    "/groups", response_model=SecurityGroupResponse, status_code=status.HTTP_201_CREATED
)
def create_group(
    body: CreateSecurityGroupRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_admin),
):
    return create_security_group(
        db, body.name, body.app_name, body.permissions, company_id=company_id
    )


@router.patch("/groups/{group_id}", response_model=SecurityGroupResponse)
def update_group(
    group_id: UUID,
    body: UpdateSecurityGroupRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_admin),
):
    return update_security_group(
        db, group_id, body.model_dump(exclude_none=True), company_id=company_id
    )


@router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_group(
    group_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_admin),
):
    delete_security_group(db, group_id, company_id=company_id)
