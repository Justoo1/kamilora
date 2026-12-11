import os

from fastapi import UploadFile

from core.file_validation import validate_file_size, validate_upload
from core.storage import delete_by_public_url, public_url_for, store_upload

_ALLOWED_MIMES = {"image/jpeg", "image/png"}

# SEC-007: 5 MB limit for profile pictures.
_MAX_PROFILE_PIC_BYTES = 5 * 1024 * 1024


def save_profile_picture(file: UploadFile) -> str:
    """Validate via magic bytes, enforce size limit, and persist via R2 (or
    local disk when R2 isn't configured) — matches save_company_file, so
    avatars survive redeploys/multi-region the same way company assets do.
    """
    validate_file_size(file, _MAX_PROFILE_PIC_BYTES)
    _, ext = validate_upload(file, _ALLOWED_MIMES)
    backend, key, _size = store_upload(file, subdir="profile_pics", ext=ext)
    return public_url_for(backend, key)


def delete_old_file(url: str):
    if not url:
        return
    # Pre-fix rows may still hold an absolute on-disk path from before the
    # /uploads-URL convention existed.
    if url.startswith("/uploads/") or url.startswith(("http://", "https://")):
        delete_by_public_url(url)
    elif os.path.exists(url):
        os.remove(url)
