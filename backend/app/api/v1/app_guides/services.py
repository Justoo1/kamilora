from datetime import UTC, datetime
from uuid import UUID

from fastapi import UploadFile
from sqlalchemy.orm import Session

from core.file_validation import validate_file_size, validate_upload
from core.storage import delete_stored, open_stored, store_upload

from .models import AppUserGuide

_GUIDE_MIMES = {"application/pdf"}
_GUIDE_MAX_BYTES = 20 * 1024 * 1024  # 20 MB


def get_guide(db: Session, *, company_id: UUID, app_name: str) -> AppUserGuide | None:
    return (
        db.query(AppUserGuide)
        .filter(
            AppUserGuide.company_id == company_id, AppUserGuide.app_name == app_name
        )
        .first()
    )


def upsert_guide(
    db: Session,
    *,
    company_id: UUID,
    app_name: str,
    file: UploadFile,
    uploaded_by_id: UUID | None,
) -> AppUserGuide:
    validate_file_size(file, _GUIDE_MAX_BYTES)
    _, ext = validate_upload(file, _GUIDE_MIMES)
    backend, key, _size = store_upload(file, subdir=f"app_guides/{app_name}", ext=ext)

    guide = get_guide(db, company_id=company_id, app_name=app_name)
    prev_backend, prev_key = (
        (guide.storage_backend, guide.storage_key) if guide else (None, None)
    )
    if not guide:
        guide = AppUserGuide(company_id=company_id, app_name=app_name)
        db.add(guide)

    guide.storage_backend = backend
    guide.storage_key = key
    guide.file_name = (file.filename or f"user-guide.{ext}")[:255]
    guide.uploaded_at = datetime.now(UTC)
    guide.uploaded_by_id = uploaded_by_id

    db.commit()
    db.refresh(guide)

    if prev_key:
        delete_stored(prev_backend, prev_key)

    return guide


def remove_guide(db: Session, *, company_id: UUID, app_name: str) -> None:
    guide = get_guide(db, company_id=company_id, app_name=app_name)
    if not guide:
        return
    prev_backend, prev_key = guide.storage_backend, guide.storage_key
    db.delete(guide)
    db.commit()
    if prev_key:
        delete_stored(prev_backend, prev_key)


def get_guide_file(
    db: Session, *, company_id: UUID, app_name: str
) -> tuple[bytes, str] | None:
    """Return (pdf_bytes, filename), or None if no guide has been uploaded."""
    guide = get_guide(db, company_id=company_id, app_name=app_name)
    if not guide or not guide.storage_key:
        return None
    fh = open_stored(guide.storage_backend, guide.storage_key)
    return fh.read(), guide.file_name or "user-guide.pdf"
