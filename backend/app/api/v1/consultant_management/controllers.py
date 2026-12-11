from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi_pagination import Page, paginate
from starlette import status

from api.v1.auth.dependencies import CurrentUser
from core.dependencies import CurrentCompany, DbSession
from core.org_chart_layout import OrgChartSettings

from .dependencies import (
    require_consultants_create,
    require_consultants_delete,
    require_consultants_read,
    require_consultants_sign_org_chart,
    require_consultants_update,
    require_tags_create,
    require_tags_delete,
    require_tags_read,
    require_tags_update,
)
from .filters import ConsultantFilter
from .models import (
    ConsultantCvCourse,
    ConsultantCvEducation,
    ConsultantCvExperience,
    ConsultantCvProfessionalOrg,
    ConsultantCvPublication,
)
from .schemas import (
    BulkDeleteResult,
    ConsultantBulkDeleteRequest,
    ConsultantCreate,
    ConsultantListItem,
    ConsultantOrgChartDataResponse,
    ConsultantOrgChartNode,
    ConsultantOrgChartSaveRequest,
    ConsultantOrgChartSignatureResponse,
    ConsultantOrgChartSignRequest,
    ConsultantOrgChartVariant,
    ConsultantResponse,
    ConsultantUpdate,
    CvEducationCreate,
    CvEducationResponse,
    CvEducationUpdate,
    CvExperienceCreate,
    CvExperienceResponse,
    CvExperienceUpdate,
    CvSimpleItemCreate,
    CvSimpleItemResponse,
    CvSimpleItemUpdate,
    LinkableUser,
    LinkPartnerRequest,
    SetTagsRequest,
    TagCreate,
    TagResponse,
    TagUpdate,
)
from .services import (
    add_cv_item,
    bulk_delete_consultants,
    create_consultant,
    create_tag,
    delete_consultant,
    delete_cv_item,
    delete_tag,
    get_consultant,
    get_consultant_org_chart_nodes,
    get_consultant_org_chart_signature,
    get_org_chart_data,
    get_org_chart_settings,
    link_partner,
    list_consultants,
    list_linkable_users,
    list_tags,
    remove_consultant_photo,
    save_org_chart_data,
    save_org_chart_settings,
    set_consultant_tags,
    sign_consultant_org_chart,
    unlink_partner,
    update_consultant,
    update_cv_item,
    update_tag,
    upload_consultant_photo,
)

router = APIRouter()


def _to_list_item(consultant) -> ConsultantListItem:
    return ConsultantListItem(
        id=consultant.id,
        name=consultant.name,
        job_title=consultant.job_title,
        work_email=consultant.work_email,
        work_phone=consultant.work_phone,
        status=consultant.status,
        manager=consultant.manager if consultant.manager else None,
        consultant_manager=consultant.consultant_manager
        if consultant.consultant_manager
        else None,
        partner=consultant.partner if consultant.partner else None,
        photo=consultant.photo,
        tags=[tag.name for tag in (consultant.tags or [])],
    )


@router.get("/", response_model=Page[ConsultantListItem])
def list_consultants_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    filter: ConsultantFilter = Depends(),
    _=Depends(require_consultants_read),
):
    consultants = list_consultants(db, company_id=company_id, filter=filter)
    return paginate([_to_list_item(c) for c in consultants])


@router.post("/bulk-delete", response_model=BulkDeleteResult)
def bulk_delete_consultants_endpoint(
    data: ConsultantBulkDeleteRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_delete),
):
    return bulk_delete_consultants(db, data.consultant_ids, company_id=company_id)


# ── Tag catalog (declared before "/{consultant_id}" so "/tags" isn't shadowed) ──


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


# ── Org Chart (declared before "/{consultant_id}" for the same reason) ─────────


@router.get("/org-chart/nodes", response_model=list[ConsultantOrgChartNode])
def get_org_chart_nodes_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_read),
):
    return get_consultant_org_chart_nodes(db, company_id=company_id)


@router.get("/org-chart", response_model=ConsultantOrgChartDataResponse)
def get_org_chart_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    variant: ConsultantOrgChartVariant = ConsultantOrgChartVariant.standard,
    _=Depends(require_consultants_read),
):
    return get_org_chart_data(db, company_id=company_id, variant=variant)


@router.put("/org-chart", status_code=status.HTTP_200_OK)
def save_org_chart_endpoint(
    body: ConsultantOrgChartSaveRequest,
    db: DbSession,
    company_id: CurrentCompany,
    variant: ConsultantOrgChartVariant = ConsultantOrgChartVariant.standard,
    _=Depends(require_consultants_update),
):
    save_org_chart_data(
        db, company_id=company_id, variant=variant, records=body.records
    )
    return {"status": "ok"}


@router.get("/org-chart/settings", response_model=OrgChartSettings)
def get_org_chart_settings_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_read),
):
    return get_org_chart_settings(db, company_id=company_id)


@router.put("/org-chart/settings", response_model=OrgChartSettings)
def save_org_chart_settings_endpoint(
    body: OrgChartSettings,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    # Same permission as saving a hand-arranged layout.
    return save_org_chart_settings(db, company_id=company_id, settings=body)


@router.get("/org-chart/signature", response_model=ConsultantOrgChartSignatureResponse)
def get_org_chart_signature_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_read),
):
    return get_consultant_org_chart_signature(db, company_id=company_id)


@router.post("/org-chart/signature", response_model=ConsultantOrgChartSignatureResponse)
def sign_org_chart_endpoint(
    body: ConsultantOrgChartSignRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_consultants_sign_org_chart),
):
    return sign_consultant_org_chart(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        signature=body.signature,
        pin=body.pin,
    )


# ── Consultant CRUD ──────────────────────────────────────────────────────────


# Declared before /{consultant_id} so "linkable-users" isn't read as an id.
@router.get("/linkable-users", response_model=list[LinkableUser])
def list_linkable_users_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    return list_linkable_users(db, company_id=company_id)


@router.get("/{consultant_id}", response_model=ConsultantResponse)
def get_consultant_endpoint(
    consultant_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_read),
):
    return get_consultant(db, consultant_id, company_id=company_id)


@router.post(
    "/", response_model=ConsultantResponse, status_code=status.HTTP_201_CREATED
)
def create_consultant_endpoint(
    data: ConsultantCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_create),
):
    return create_consultant(db, data, company_id=company_id)


@router.put("/{consultant_id}", response_model=ConsultantResponse)
def update_consultant_endpoint(
    consultant_id: UUID,
    data: ConsultantUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    return update_consultant(db, consultant_id, data, company_id=company_id)


@router.delete("/{consultant_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_consultant_endpoint(
    consultant_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_delete),
):
    delete_consultant(db, consultant_id, company_id=company_id)
    return None


@router.post("/{consultant_id}/photo", response_model=ConsultantResponse)
def upload_consultant_photo_endpoint(
    consultant_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    picture: UploadFile = File(...),
    _=Depends(require_consultants_update),
):
    """Upload a photo (JPEG/PNG, ≤ 5 MB) — refused while a linked user or
    employee supplies one."""
    return upload_consultant_photo(db, consultant_id, picture, company_id=company_id)


@router.delete("/{consultant_id}/photo", response_model=ConsultantResponse)
def remove_consultant_photo_endpoint(
    consultant_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    return remove_consultant_photo(db, consultant_id, company_id=company_id)


@router.post("/{consultant_id}/link-partner", response_model=ConsultantResponse)
def link_partner_endpoint(
    consultant_id: UUID,
    body: LinkPartnerRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    return link_partner(db, consultant_id, body.partner_id, company_id=company_id)


@router.delete("/{consultant_id}/link-partner", response_model=ConsultantResponse)
def unlink_partner_endpoint(
    consultant_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    return unlink_partner(db, consultant_id, company_id=company_id)


@router.post("/{consultant_id}/tags", response_model=ConsultantResponse)
def set_consultant_tags_endpoint(
    consultant_id: UUID,
    body: SetTagsRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    return set_consultant_tags(db, consultant_id, body.tag_ids, company_id=company_id)


# ── CV sections ────────────────────────────────────────────────────────────────
# Experience/education get their own bodies; professional orgs, publications,
# and courses share the same (name, sequence) request/response shape.


@router.post(
    "/{consultant_id}/cv/experience",
    response_model=CvExperienceResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_experience_endpoint(
    consultant_id: UUID,
    data: CvExperienceCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    return add_cv_item(
        db, consultant_id, ConsultantCvExperience, data, company_id=company_id
    )


@router.put(
    "/{consultant_id}/cv/experience/{item_id}", response_model=CvExperienceResponse
)
def update_experience_endpoint(
    consultant_id: UUID,
    item_id: UUID,
    data: CvExperienceUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    return update_cv_item(
        db, consultant_id, item_id, ConsultantCvExperience, data, company_id=company_id
    )


@router.delete(
    "/{consultant_id}/cv/experience/{item_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_experience_endpoint(
    consultant_id: UUID,
    item_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    delete_cv_item(
        db, consultant_id, item_id, ConsultantCvExperience, company_id=company_id
    )
    return None


@router.post(
    "/{consultant_id}/cv/education",
    response_model=CvEducationResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_education_endpoint(
    consultant_id: UUID,
    data: CvEducationCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    return add_cv_item(
        db, consultant_id, ConsultantCvEducation, data, company_id=company_id
    )


@router.put(
    "/{consultant_id}/cv/education/{item_id}", response_model=CvEducationResponse
)
def update_education_endpoint(
    consultant_id: UUID,
    item_id: UUID,
    data: CvEducationUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    return update_cv_item(
        db, consultant_id, item_id, ConsultantCvEducation, data, company_id=company_id
    )


@router.delete(
    "/{consultant_id}/cv/education/{item_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_education_endpoint(
    consultant_id: UUID,
    item_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    delete_cv_item(
        db, consultant_id, item_id, ConsultantCvEducation, company_id=company_id
    )
    return None


_SIMPLE_CV_SECTIONS = {
    "professional-orgs": ConsultantCvProfessionalOrg,
    "publications": ConsultantCvPublication,
    "courses": ConsultantCvCourse,
}


def _simple_section_model(section: str):
    model_cls = _SIMPLE_CV_SECTIONS.get(section)
    if model_cls is None:
        raise HTTPException(status_code=404, detail="Unknown CV section")
    return model_cls


@router.post(
    "/{consultant_id}/cv/{section}",
    response_model=CvSimpleItemResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_simple_cv_item_endpoint(
    consultant_id: UUID,
    section: str,
    data: CvSimpleItemCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    model_cls = _simple_section_model(section)
    return add_cv_item(db, consultant_id, model_cls, data, company_id=company_id)


@router.put(
    "/{consultant_id}/cv/{section}/{item_id}", response_model=CvSimpleItemResponse
)
def update_simple_cv_item_endpoint(
    consultant_id: UUID,
    section: str,
    item_id: UUID,
    data: CvSimpleItemUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    model_cls = _simple_section_model(section)
    return update_cv_item(
        db, consultant_id, item_id, model_cls, data, company_id=company_id
    )


@router.delete(
    "/{consultant_id}/cv/{section}/{item_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_simple_cv_item_endpoint(
    consultant_id: UUID,
    section: str,
    item_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_consultants_update),
):
    model_cls = _simple_section_model(section)
    delete_cv_item(db, consultant_id, item_id, model_cls, company_id=company_id)
    return None
