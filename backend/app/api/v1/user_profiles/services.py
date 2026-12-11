import uuid

from fastapi import Depends, HTTPException, UploadFile
from sqlalchemy.orm import Session

from core.db import get_db, safe_commit

from .models import UserProfile
from .schemas import UserProfileUpdate
from .utils import delete_old_file, save_profile_picture


def get_user_profile(user_id: str, db: Session = Depends(get_db)):
    profile = db.query(UserProfile).filter(UserProfile.user_id == user_id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="User profile not found")
    return profile


def update(db: Session, user_id: uuid.UUID, data: dict, picture: UploadFile = None):
    profile = db.query(UserProfile).filter(UserProfile.user_id == user_id).first()
    if not profile:
        raise HTTPException(404, "Profile not found")

    data_model = UserProfileUpdate(**data)
    # Update fields
    for key, value in data_model.model_dump(exclude_unset=True).items():
        setattr(profile, key, value)

    # Replace picture
    if picture:
        delete_old_file(profile.picture)
        profile.picture = save_profile_picture(picture)

    safe_commit(db)
    db.refresh(profile)
    return profile
