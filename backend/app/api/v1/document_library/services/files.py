"""Reading, checking and storing an uploaded file.

The library takes Word, Excel and PDF files only — the three kinds the QA
team works with (team decision 2026-11-19). Files of other types already in
the library (attachments moved in from QADM records) stay as they were.

The type is decided from the file's own bytes (libmagic), never from the name
the browser sent — the same rule ``core/file_validation`` applies — with two
narrow exceptions where the bytes alone cannot tell formats apart and the
client's extension only picks *which* allowed format it is:

* an OLE compound file (pre-2007 Word and Excel share one container with
  PowerPoint and Outlook ``.msg``) is accepted only when named ``.doc`` or
  ``.xls``;
* a ZIP named ``.docx``/``.xlsx`` is that Office format (some tools write
  Office files libmagic only sees as a ZIP).

Anything else — images, text, executables, scripts, HTML — is refused.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from uuid import UUID

import magic
from fastapi import HTTPException, UploadFile, status

from core.storage import open_stored, store_bytes
from core.validators import field_error, normalize_name

STORAGE_SUBDIR = "document_library"

#: 10 MB per file (team decision, 2026-11-16: "we don't want huge files").
#: Under the 25 MB nginx request cap, so an oversize file gets this API's own
#: message, not nginx's bare 413.
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILE_LABEL = "10 MB"

#: Detected MIME type → stored extension.
ALLOWED_TYPES: dict[str, str] = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
}

#: What libmagic may call an OLE compound file, from its first bytes.
_OLE_DETECTED = {
    "application/x-ole-storage",
    "application/CDFV2",
    "application/msword",
    "application/vnd.ms-excel",
    "application/vnd.ms-powerpoint",
    "application/vnd.ms-outlook",
}
_OLE_BY_EXT = {
    "doc": "application/msword",
    "xls": "application/vnd.ms-excel",
}
_OFFICE_ZIP_BY_EXT = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

#: Shown in the browser as they are (``/preview``). PNG and JPEG are no
#: longer uploadable, but attachments moved in from QADM may be images.
PREVIEW_AS_IS = {"application/pdf", "image/png", "image/jpeg"}

#: Word and Excel: previewed as a PDF the server makes from the file
#: (``services/preview.py``); the file itself is never changed.
PREVIEW_AS_PDF: dict[str, str] = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/msword": "doc",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.ms-excel": "xls",
}

PREVIEWABLE = PREVIEW_AS_IS | set(PREVIEW_AS_PDF)

ALLOWED_LABEL = "PDF, Word (.docx, .doc) and Excel (.xlsx, .xls)"

_HEADER_BYTES = 2048


class StoredFile:
    def __init__(self, *, file_name, mime_type, ext, data):
        self.file_name: str = file_name
        self.mime_type: str = mime_type
        self.ext: str = ext
        self.data: bytes = data
        self.size: int = len(data)
        self.checksum: str = hashlib.sha256(data).hexdigest()


def clean_file_name(raw: str | None) -> str:
    """The client's base name, trimmed, printable, at most 255 characters with
    the extension kept."""
    base = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ch.isprintable())
    name = normalize_name(base)
    if not name:
        raise field_error("file", "File is required.")
    if len(name) > 255:
        stem, ext = os.path.splitext(name)
        name = stem[: 255 - len(ext)] + ext
    return name


def _client_ext(name: str) -> str:
    return os.path.splitext(name)[1].lstrip(".").lower()


def detect_type(header: bytes, file_name: str) -> tuple[str, str]:
    detected = magic.from_buffer(header, mime=True)
    ext = _client_ext(file_name)

    if detected in _OLE_DETECTED:
        if ext in _OLE_BY_EXT:
            return _OLE_BY_EXT[ext], ext
    elif detected in ("application/zip", "application/octet-stream") and (
        ext in _OFFICE_ZIP_BY_EXT and header.startswith(b"PK")
    ):
        return _OFFICE_ZIP_BY_EXT[ext], ext
    elif detected in ALLOWED_TYPES:
        return detected, ALLOWED_TYPES[detected]

    raise field_error(
        "file", f"This type of file can't be stored. Allowed: {ALLOWED_LABEL}."
    )


def read_upload(file: UploadFile) -> StoredFile:
    """The whole file, checked for size, emptiness and type."""
    name = clean_file_name(file.filename)
    data = file.file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise field_error("file", f"{name} is larger than {MAX_FILE_LABEL}.")
    if not data:
        raise field_error("file", f"{name} is empty.")
    mime_type, ext = detect_type(data[:_HEADER_BYTES], name)
    return StoredFile(file_name=name, mime_type=mime_type, ext=ext, data=data)


def store(
    upload: StoredFile, *, company_id: UUID, document_id: UUID
) -> tuple[str, str]:
    """``(backend, key)``; the key never reuses the client's name."""
    return store_bytes(
        upload.data,
        subdir=f"{STORAGE_SUBDIR}/{company_id}/{document_id}",
        filename=f"{uuid.uuid4()}.{upload.ext}",
        mime_type=upload.mime_type,
        company_id=company_id,
    )


def read_verified(backend: str, key: str, checksum: str) -> bytes:
    """The stored bytes, refused if they no longer match the checksum taken at
    upload — a silently changed file must never be served as the original."""
    try:
        stream = open_stored(backend, key)
        try:
            data = stream.read()
        finally:
            stream.close()
    except Exception as exc:  # missing object / storage outage
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "The stored file could not be found. Ask an administrator to restore it.",
        ) from exc
    if hashlib.sha256(data).hexdigest() != checksum:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The stored file no longer matches the one uploaded (checksum "
            "mismatch). It has not been served. Ask an administrator to "
            "restore it from backup.",
        )
    return data
