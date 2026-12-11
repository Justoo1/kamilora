from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, UploadFile

from core.dependencies import DbSession

from ..auth.dependencies import CurrentUser, require_admin
from . import services
from .schemas import UserProfileResponse

router = APIRouter()


def _update_data(full_name: str | None, phone_number: str | None) -> dict:
    """Only include fields that were actually submitted, so an omitted field
    (e.g. saving an avatar without touching the name) doesn't clear it."""
    data = {}
    if full_name is not None:
        data["full_name"] = full_name
    if phone_number is not None:
        data["phone_number"] = phone_number
    return data


@router.get("/me", response_model=UserProfileResponse)
def get_user_profile(db: DbSession, currentuser: CurrentUser):
    profile = services.get_user_profile(str(currentuser.user_id), db)
    return profile


@router.patch("/update", response_model=UserProfileResponse)
def update_profile(
    db: DbSession,
    currentuser: CurrentUser,
    full_name: str = Form(None),
    phone_number: str = Form(None),
    picture: UploadFile | None = File(None),
):
    data = _update_data(full_name, phone_number)
    return services.update(db, currentuser.user_id, data, picture)


@router.patch("/{user_id}/update", response_model=UserProfileResponse)
def admin_update_profile(
    user_id: UUID,
    db: DbSession,
    full_name: str = Form(None),
    phone_number: str = Form(None),
    picture: UploadFile | None = File(None),
    _admin=Depends(require_admin),
):
    """Admin-only: edit another user's display name / profile picture."""
    data = _update_data(full_name, phone_number)
    return services.update(db, user_id, data, picture)


# @router.post("/", response_model=UserProfileResponse)
# def create_profile(
#     db: DbSession,
#     currentuser: CurrentUser,
#     full_name: str = Form(...),
#     phone_number: str = Form(...),
#     bio: str = Form(None),
#     picture: UploadFile = File(None),
# ):
#     data = {
#         "user_id": currentuser.user_id,
#         "full_name": full_name,
#         "phone_number": phone_number,
#         "bio": bio
#     }
#     return service.create(db, data, picture)
