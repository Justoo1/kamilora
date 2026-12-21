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


# ── Whose file is it (Phase 15) ───────────────────────────────────────────────
#
# Many schools share one server, and each one's plan may cap its stored files.
# Every store is checked against the owning school's room first, then recorded
# in ``tnt_storage_objects`` (storage use, and the school's export); every
# delete drops the record. The school is the ``company_id`` the caller passes,
# else the signed-in user's company (``core.context.current_actor_id``). A
# file with neither (a startup task) is stored but counted against no one.


def _owner(company_id):
    if company_id is not None:
        return company_id
    from core.context import current_actor_id

    actor = current_actor_id.get()
    if actor is None:
        return None
    from core.db import SessionLocal

    session = SessionLocal()
    try:
        from api.v1.users.models import User

        return session.query(User.company_id).filter(User.id == actor).scalar()
    finally:
        session.close()


def _check_room(company_id, size: int) -> None:
    """Raise the plan's refusal when ``size`` bytes don't fit."""
    if company_id is None:
        return
    from core.db import SessionLocal

    session = SessionLocal()
    try:
        from api.v1.tenants.limits import check_storage

        check_storage(session, company_id, size)
    finally:
        session.close()


def _record(company_id, backend: str, key: str, size: int) -> None:
    if company_id is None:
        return
    import logging

    from core.db import SessionLocal

    session = SessionLocal()
    try:
        from sqlalchemy.dialects.postgresql import insert

        from api.v1.tenants.models import TntStorageObject

        session.execute(
            insert(TntStorageObject)
            .values(school_id=company_id, backend=backend, key=key, size=size)
            .on_conflict_do_update(
                index_elements=["backend", "key"],
                set_={"size": size, "school_id": company_id},
            )
        )
        session.commit()
    except Exception:  # noqa: BLE001 — counting never costs a file its save
        session.rollback()
        logging.getLogger(__name__).warning(
            "storage: could not record %s/%s", backend, key, exc_info=True
        )
    finally:
        session.close()


def _unrecord(backend: str, key: str) -> None:
    from core.db import SessionLocal

    session = SessionLocal()
    try:
        from api.v1.tenants.models import TntStorageObject

        session.query(TntStorageObject).filter(
            TntStorageObject.backend == backend, TntStorageObject.key == key
        ).delete(synchronize_session=False)
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
    finally:
        session.close()


def store_bytes(
    data: bytes,
    *,
    subdir: str,
    filename: str,
    mime_type: str,
    company_id=None,
) -> tuple[str, str]:
    """Persist ``data`` and return ``(backend, storage_key)``.

    For R2 the key is the object key (no bucket). For local it's the path
    relative to :data:`UPLOAD_DIR`. ``company_id``: the school the file
    belongs to, when not the signed-in user's (a public form, a task).
    Refused (422 ``plan_limit``) when it doesn't fit the school's plan.
    """
    owner = _owner(company_id)
    _check_room(owner, len(data))
    backend, key = _store_bytes(
        data, subdir=subdir, filename=filename, mime_type=mime_type
    )
    _record(owner, backend, key, len(data))
    return backend, key


def _store_bytes(
    data: bytes, *, subdir: str, filename: str, mime_type: str
) -> tuple[str, str]:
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


def store_upload(
    file: UploadFile, *, subdir: str, ext: str, company_id=None
) -> tuple[str, str, int]:
    """Drain ``file`` and persist under ``{uuid4()}.{ext}``.

    Returns ``(backend, key, size_bytes)``. Checked against and recorded for
    the owning school like ``store_bytes``.
    """
    owner = _owner(company_id)
    backend, key, size = _store_upload(file, subdir=subdir, ext=ext)
    try:
        _check_room(owner, size)
    except Exception:
        delete_stored(backend, key, _record_gone=False)
        raise
    _record(owner, backend, key, size)
    return backend, key, size


def _store_upload(file: UploadFile, *, subdir: str, ext: str) -> tuple[str, str, int]:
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


def store_file(
    path: str, *, subdir: str, filename: str, mime_type: str
) -> tuple[str, str]:
    """Persist a file from disk without reading it into memory; return
    ``(backend, key)``. The platform's own file (a school's export): counted
    against no school's plan and left out of ``tnt_storage_objects``."""
    key = f"{subdir}/{filename}"
    if _r2_configured():
        with open(path, "rb") as handle:
            _r2_client().upload_fileobj(
                handle,
                R2_BUCKET_NAME,
                key,
                ExtraArgs={
                    "ContentType": mime_type,
                    "ContentDisposition": "attachment",
                },
            )
        return BACKEND_R2, key
    local_dir = os.path.join(UPLOAD_DIR, subdir)
    os.makedirs(local_dir, exist_ok=True)
    shutil.copyfile(path, os.path.join(local_dir, filename))
    return BACKEND_LOCAL, key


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


def delete_stored(backend: str, key: str, *, _record_gone: bool = True) -> None:
    """Best-effort delete; never raise."""
    if _record_gone:
        _unrecord(backend, key)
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
