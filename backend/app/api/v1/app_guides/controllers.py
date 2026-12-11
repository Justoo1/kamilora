from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from api.v1.auth.dependencies import CurrentUser, require_permission_for_path_app
from api.v1.auth.schemas import TokenData
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response

from . import services
from .schemas import AppUserGuideResponse

router = APIRouter()

# The verb every app must expose (in its own `permissions.py` APP_PERMISSIONS)
# to let that app's own admin tier manage its guide — deliberately not a new
# permission per app, so any module can opt in by granting `configure` to
# whichever group is "that app's admin", the same verb sop_tracker's own
# Document Types / Word Exceptions config screens already use.
_MANAGE_GUIDE_RIGHTS = ["configure"]


@router.get("/{app_name}", response_model=AppUserGuideResponse)
def get_guide(app_name: str, db: DbSession, company_id: CurrentCompany, _: CurrentUser):
    """Guide metadata for `app_name`. Any authenticated user — `file_name` is
    null when nothing has been uploaded yet, so the frontend never has to
    branch on a 404 just to render an empty state.
    """
    guide = services.get_guide(db, company_id=company_id, app_name=app_name)
    if guide is None:
        return AppUserGuideResponse(app_name=app_name)
    return guide


@router.get("/{app_name}/pdf")
def get_guide_pdf(
    app_name: str,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    inline: bool = True,
):
    result = services.get_guide_file(db, company_id=company_id, app_name=app_name)
    if result is None:
        raise HTTPException(
            status_code=404, detail="No user guide has been uploaded yet."
        )
    pdf_bytes, filename = result
    return pdf_response(pdf_bytes, filename, inline=inline)


@router.patch("/{app_name}", response_model=AppUserGuideResponse)
def upload_guide(
    app_name: str,
    db: DbSession,
    company_id: CurrentCompany,
    file: UploadFile = File(...),
    manager: TokenData = Depends(require_permission_for_path_app(_MANAGE_GUIDE_RIGHTS)),
):
    return services.upsert_guide(
        db,
        company_id=company_id,
        app_name=app_name,
        file=file,
        uploaded_by_id=manager.user_id,
    )


@router.delete("/{app_name}", status_code=204)
def delete_guide(
    app_name: str,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission_for_path_app(_MANAGE_GUIDE_RIGHTS)),
):
    services.remove_guide(db, company_id=company_id, app_name=app_name)
