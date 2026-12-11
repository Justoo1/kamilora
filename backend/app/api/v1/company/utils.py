import contextlib
import io
import os
import shutil
import uuid

import boto3
import cairosvg
from botocore.config import Config as BotocoreConfig
from fastapi import UploadFile

from core.config import (
    R2_ACCESS_KEY_ID,
    R2_ACCOUNT_ID,
    R2_BUCKET_NAME,
    R2_PUBLIC_URL,
    R2_SECRET_ACCESS_KEY,
    UPLOAD_DIR,
)
from core.file_validation import safe_filename, validate_file_size, validate_upload

# SEC-004: SVG is accepted but immediately rasterised to PNG server-side before
# storage, so script-bearing SVG bytes never reach R2 or the local filesystem.
_ALLOWED_MIMES = {"image/jpeg", "image/png", "image/svg+xml"}

# SEC-007: 2 MB limit for company logos and favicons.
_MAX_COMPANY_FILE_BYTES = 2 * 1024 * 1024

# Local directory for company assets when R2 is not configured
_COMPANY_UPLOAD_DIR = os.path.join(UPLOAD_DIR, "company")


def _r2_configured() -> bool:
    """Return True only when all required R2 credentials are present."""
    return bool(
        R2_ACCOUNT_ID and R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY and R2_PUBLIC_URL
    )


def _r2_client():
    return boto3.client(
        "s3",
        endpoint_url=f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=R2_ACCESS_KEY_ID,
        aws_secret_access_key=R2_SECRET_ACCESS_KEY,
        config=BotocoreConfig(signature_version="s3v4"),
        region_name="auto",
    )


def save_company_file(file: UploadFile, subdir: str) -> str:
    """
    Validate the upload via magic bytes, then persist it.

    When Cloudflare R2 credentials are configured the file is uploaded there
    and the public URL is returned.  Otherwise the file is saved locally under
    UPLOAD_DIR/company/{subdir}/ and a server-relative URL is returned
    (e.g. /uploads/company/logos/<uuid>.png).
    """
    validate_file_size(file, _MAX_COMPANY_FILE_BYTES)
    detected_mime, ext = validate_upload(file, _ALLOWED_MIMES)

    # SEC-004: Rasterise SVG to PNG before storage so that script-bearing SVG
    # bytes never reach R2 or the local filesystem.  cairosvg renders the vector
    # graphic into a lossless PNG — the stored/served file is always a raster.
    if detected_mime == "image/svg+xml":
        svg_bytes = file.file.read()
        png_bytes = cairosvg.svg2png(bytestring=svg_bytes)
        file_data: io.IOBase = io.BytesIO(png_bytes)
        detected_mime = "image/png"
        ext = "png"
    else:
        file_data = file.file

    if _r2_configured():
        object_key = f"company/{subdir}/{uuid.uuid4()}.{ext}"
        _r2_client().upload_fileobj(
            file_data,
            R2_BUCKET_NAME,
            object_key,
            ExtraArgs={
                "ContentType": detected_mime,
                # SEC-004: Prevent inline rendering when the URL is opened
                # directly — the browser will prompt a download instead.
                "ContentDisposition": "attachment",
            },
        )
        return f"{R2_PUBLIC_URL}/{object_key}"

    # ── Local fallback ────────────────────────────────────────────────────────
    local_dir = os.path.join(_COMPANY_UPLOAD_DIR, subdir)
    os.makedirs(local_dir, exist_ok=True)

    filename = safe_filename(ext)
    dest = os.path.join(local_dir, filename)
    with open(dest, "wb") as buf:
        shutil.copyfileobj(file_data, buf)

    # Return a server-relative URL served by the /uploads static mount
    return f"/uploads/company/{subdir}/{filename}"


def delete_company_file(url: str | None) -> None:
    """Best-effort deletion of a company file given its URL or local path."""
    if not url:
        return

    if _r2_configured() and R2_PUBLIC_URL and url.startswith(R2_PUBLIC_URL):
        object_key = url.removeprefix(f"{R2_PUBLIC_URL}/")
        with contextlib.suppress(Exception):
            _r2_client().delete_object(Bucket=R2_BUCKET_NAME, Key=object_key)
        return

    # Local file: url is a server-relative path like /uploads/company/logos/x.png
    if url.startswith("/uploads/"):
        local_path = os.path.join(UPLOAD_DIR, url.removeprefix("/uploads/"))
        with contextlib.suppress(FileNotFoundError):
            os.remove(local_path)
