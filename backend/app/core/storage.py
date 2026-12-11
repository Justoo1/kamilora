"""Shared storage primitives for R2 (Cloudflare) with local-disk fallback.

This module owns the low-level "where do the bytes live?" plumbing so that
callers (company logos, attachments, etc.) can persist uploads without
duplicating boto3 / filesystem code.

All public helpers return / accept a `(backend, key)` pair:

* ``backend`` is one of :data:`BACKEND_R2` or :data:`BACKEND_LOCAL`.
* ``key`` is the object key in R2 (no bucket prefix) or the path relative to
  :data:`core.config.UPLOAD_DIR` for local storage.

Higher layers can either persist ``(backend, key)`` directly (Attachment) or
convert to a public URL via :func:`public_url_for` (company).
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import uuid
from typing import BinaryIO

import boto3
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

BACKEND_R2 = "r2"
BACKEND_LOCAL = "local"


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


def store_bytes(
    data: bytes, *, subdir: str, filename: str, mime_type: str
) -> tuple[str, str]:
    """Persist ``data`` and return ``(backend, storage_key)``.

    For R2 the key is the object key (no bucket). For local it's the path
    relative to :data:`UPLOAD_DIR`.
    """
    key = f"{subdir}/{filename}"

    if _r2_configured():
        _r2_client().upload_fileobj(
            io.BytesIO(data),
            R2_BUCKET_NAME,
            key,
            ExtraArgs={
                "ContentType": mime_type,
                # SEC-004: prevent inline rendering on direct hits.
                "ContentDisposition": "attachment",
            },
        )
        return BACKEND_R2, key

    local_dir = os.path.join(UPLOAD_DIR, subdir)
    os.makedirs(local_dir, exist_ok=True)
    dest = os.path.join(local_dir, filename)
    with open(dest, "wb") as buf:
        buf.write(data)
    return BACKEND_LOCAL, key


def store_upload(file: UploadFile, *, subdir: str, ext: str) -> tuple[str, str, int]:
    """Drain ``file`` and persist under ``{uuid4()}.{ext}``.

    Returns ``(backend, key, size_bytes)``.
    """
    filename = f"{uuid.uuid4()}.{ext}"
    key = f"{subdir}/{filename}"
    mime_type = file.content_type or "application/octet-stream"

    if _r2_configured():
        # Tee through a buffer so we can count bytes without an extra read.
        data = file.file.read()
        size = len(data)
        _r2_client().upload_fileobj(
            io.BytesIO(data),
            R2_BUCKET_NAME,
            key,
            ExtraArgs={
                "ContentType": mime_type,
                "ContentDisposition": "attachment",
            },
        )
        return BACKEND_R2, key, size

    local_dir = os.path.join(UPLOAD_DIR, subdir)
    os.makedirs(local_dir, exist_ok=True)
    dest = os.path.join(local_dir, filename)
    size = 0
    with open(dest, "wb") as buf:
        shutil.copyfileobj(file.file, buf)
        size = buf.tell()
    return BACKEND_LOCAL, key, size


def public_url_for(backend: str, key: str) -> str:
    """Return a URL the browser can fetch for ``(backend, key)``."""
    if backend == BACKEND_R2:
        return f"{R2_PUBLIC_URL}/{key}"
    return f"/uploads/{key}"


def open_stored(backend: str, key: str) -> BinaryIO:
    """Return a streamable binary handle for ``(backend, key)``."""
    if backend == BACKEND_R2:
        obj = _r2_client().get_object(Bucket=R2_BUCKET_NAME, Key=key)
        return obj["Body"]
    return open(os.path.join(UPLOAD_DIR, key), "rb")


def delete_stored(backend: str, key: str) -> None:
    """Best-effort delete; never raise."""
    if backend == BACKEND_R2:
        with contextlib.suppress(Exception):
            _r2_client().delete_object(Bucket=R2_BUCKET_NAME, Key=key)
        return
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(UPLOAD_DIR, key))


def delete_by_public_url(url: str | None) -> None:
    """Legacy entry-point: delete a file referenced by its public URL.

    Used by callers (e.g. company) that still track files by URL rather than
    ``(backend, key)``. No-op on empty input.
    """
    if not url:
        return

    if _r2_configured() and R2_PUBLIC_URL and url.startswith(R2_PUBLIC_URL):
        key = url.removeprefix(f"{R2_PUBLIC_URL}/")
        delete_stored(BACKEND_R2, key)
        return

    if url.startswith("/uploads/"):
        key = url.removeprefix("/uploads/")
        delete_stored(BACKEND_LOCAL, key)
