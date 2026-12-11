from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi_pagination import Page, paginate
from starlette import status

from core.dependencies import CurrentCompany, DbSession

from .dependencies import (
    require_partners_create,
    require_partners_delete,
    require_partners_read,
    require_partners_update,
    require_tags_create,
    require_tags_delete,
    require_tags_read,
    require_tags_update,
)
from .filters import PartnerFilter
from .schemas import (
    ChildPartner,
    LinkUserRequest,
    PartnerCreate,
    PartnerListItem,
    PartnerResponse,
    PartnerUpdate,
    SetTagsRequest,
    TagCreate,
    TagResponse,
    TagUpdate,
)
from .services import (
    activate_partner,
    create_partner,
    create_tag,
    deactivate_partner,
    delete_tag,
    get_children,
    get_partner,
    link_user,
    list_partners,
    list_tags,
    set_partner_tags,
    unlink_user,
    update_partner,
    update_tag,
)

router = APIRouter()


def _to_list_item(partner) -> PartnerListItem:
    return PartnerListItem(
        id=partner.id,
        partner_type=partner.partner_type,
        name=partner.name,
        ref=partner.ref,
        is_customer=partner.is_customer,
        is_vendor=partner.is_vendor,
        email=partner.email,
        phone=partner.phone,
        country=partner.country,
        is_active=partner.is_active,
        parent=partner.parent if partner.parent else None,
        tags=[tag.name for tag in (partner.tags or [])],
    )


@router.get("/", response_model=Page[PartnerListItem])
def list_partners_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    filter: PartnerFilter = Depends(),
    _=Depends(require_partners_read),
):
    partners = list_partners(db, company_id=company_id, filter=filter)
    return paginate([_to_list_item(p) for p in partners])


# ── Tag catalog (must be declared BEFORE "/{partner_id}" so "/tags" is not
# shadowed by the partner-id route). Governed by partners RBAC. ────────────────


@router.get("/tags", response_model=list[TagResponse])
def list_tags_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, max_length=255),
    _=Depends(require_tags_read),
):
    return list_tags(db, company_id=company_id, q=q)


@router.post("/tags", response_model=TagResponse, status_code=status.HTTP_201_CREATED)
def create_tag_endpoint(
    data: TagCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tags_create),
):
    return create_tag(db, data, company_id=company_id)


@router.put("/tags/{tag_id}", response_model=TagResponse)
def update_tag_endpoint(
    tag_id: UUID,
    data: TagUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tags_update),
):
    return update_tag(db, tag_id, data, company_id=company_id)


@router.delete("/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag_endpoint(
    tag_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tags_delete),
):
    delete_tag(db, tag_id, company_id=company_id)
    return None


@router.get("/{partner_id}", response_model=PartnerResponse)
def get_partner_endpoint(
    partner_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_partners_read),
):
    return get_partner(db, partner_id, company_id=company_id)


@router.get("/{partner_id}/children", response_model=list[ChildPartner])
def list_children_endpoint(
    partner_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    _=Depends(require_partners_read),
):
    return get_children(
        db, partner_id, company_id=company_id, include_inactive=include_inactive
    )


@router.post(
    "/",
    response_model=PartnerResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_partner_endpoint(
    data: PartnerCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_partners_create),
):
    return create_partner(db, data, company_id=company_id)


@router.put("/{partner_id}", response_model=PartnerResponse)
def update_partner_endpoint(
    partner_id: UUID,
    data: PartnerUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_partners_update),
):
    return update_partner(db, partner_id, data, company_id=company_id)


@router.post("/{partner_id}/link-user", response_model=PartnerResponse)
def link_user_endpoint(
    partner_id: UUID,
    body: LinkUserRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_partners_delete),
):
    return link_user(db, partner_id, body.user_id, company_id=company_id)


@router.delete("/{partner_id}/link-user", response_model=PartnerResponse)
def unlink_user_endpoint(
    partner_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_partners_delete),
):
    return unlink_user(db, partner_id, company_id=company_id)


@router.post("/{partner_id}/tags", response_model=PartnerResponse)
def set_partner_tags_endpoint(
    partner_id: UUID,
    body: SetTagsRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_partners_update),
):
    return set_partner_tags(db, partner_id, body.tag_ids, company_id=company_id)


@router.post("/{partner_id}/activate", response_model=PartnerResponse)
def activate_partner_endpoint(
    partner_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_partners_delete),
):
    """Restore a deactivated partner.

    Gated on ``delete`` rather than ``update`` on purpose: this is the inverse of
    the DELETE below, and whoever may archive a partner is exactly who should be
    able to bring it back. Gating it on ``update`` would let a Contact Manager
    reactivate records they were never allowed to deactivate.
    """
    return activate_partner(db, partner_id, company_id=company_id)


@router.delete("/{partner_id}", response_model=PartnerResponse)
def deactivate_partner_endpoint(
    partner_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_partners_delete),
):
    return deactivate_partner(db, partner_id, company_id=company_id)
