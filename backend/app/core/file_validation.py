"""
SEC-006 / SEC-007: Magic byte file validation and upload size enforcement.

Never trust Content-Type headers or file extensions supplied by the client.
This module inspects the raw bytes of every upload to determine the true
MIME type, then derives the extension from that — not from user input.

SEC-007: Every upload is checked against a caller-specified maximum size.
Content-Length is used for a fast early reject, then the stream is read
in chunks with a hard byte-count cutoff as the real safety net.
"""

import uuid

import magic
from fastapi import HTTPException, UploadFile

# Chunk size for size-limited streaming copy (64 KiB).
_COPY_CHUNK_SIZE = 64 * 1024

# Maps the canonical MIME type (as detected by libmagic) to a safe extension.
# This is the single source of truth — extensions are never taken from the
# client-supplied filename or Content-Type header.
#
# Adding an entry here only widens what a caller CAN allow — each caller still
# passes its own `allowed_mimes` set, so this never loosens an existing
# caller's own, narrower allow-list.
MIME_TO_EXT: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/svg+xml": "svg",
    "application/pdf": "pdf",
    # Common office/document formats (`attachments`, the generic
    # record-attached-file module, offers these alongside the above).
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "text/csv": "csv",
    "text/plain": "txt",
}

# Number of bytes to read for magic byte inspection.
# 2048 is enough for all common signatures while keeping memory pressure low.
_MAGIC_HEADER_SIZE = 2048


def _detect_mime(header: bytes, allowed_mimes: set[str]) -> str:
    """
    Run libmagic against the first bytes of the file and return the MIME type.

    SVG is XML text so libmagic sometimes returns 'text/xml' instead of
    'image/svg+xml'. When SVG is in the allow-list we apply a secondary
    byte-level check for the '<svg' marker.
    """
    detected = magic.from_buffer(header, mime=True)

    # libmagic may label SVG as text/xml — resolve the ambiguity ourselves.
    # bytes has no .lower(); decode to ASCII (SVG markup is always ASCII-safe)
    # before the case-insensitive search.
    if detected == "text/xml" and "image/svg+xml" in allowed_mimes:
        header_text = header.decode("ascii", errors="replace").lower()
        if "<svg" in header_text:
            detected = "image/svg+xml"

    return detected


def validate_upload(
    file: UploadFile,
    allowed_mimes: set[str],
) -> tuple[str, str]:
    """
    Validate an uploaded file using magic byte inspection.

    Reads the first 2 KiB of the stream, detects the true MIME type,
    rejects anything not in *allowed_mimes*, resets the stream pointer
    so downstream code can still read the full file, and returns a
    ``(detected_mime, safe_extension)`` tuple.

    Args:
        file: The FastAPI UploadFile object (sync interface via file.file).
        allowed_mimes: Set of MIME strings the caller considers acceptable.

    Returns:
        Tuple of (detected_mime, extension) where extension is derived
        from the detected MIME, never from the client-supplied filename.

    Raises:
        HTTPException 400 if the detected type is not in *allowed_mimes*
        or is not a type we have a known extension for.
    """
    header = file.file.read(_MAGIC_HEADER_SIZE)
    file.file.seek(0)  # reset so the full file can still be read/uploaded

    detected_mime = _detect_mime(header, allowed_mimes)

    if detected_mime not in allowed_mimes:
        raise HTTPException(
            status_code=400,
            detail=(
                f"File type not permitted. "
                f"Detected '{detected_mime}', "
                f"allowed: {sorted(allowed_mimes)}."
            ),
        )

    if detected_mime not in MIME_TO_EXT:
        # Shouldn't happen if allowed_mimes ⊆ MIME_TO_EXT keys, but be safe.
        raise HTTPException(status_code=400, detail="Unsupported file type.")

    return detected_mime, MIME_TO_EXT[detected_mime]


def validate_file_size(file: UploadFile, max_bytes: int) -> None:
    """
    SEC-007: Reject uploads that exceed *max_bytes*.

    Two layers of defence:
      1. Fast reject via Content-Length header (if present).
      2. Stream the file in chunks and count bytes — abort if exceeded.

    After validation the stream pointer is reset to 0 so the file can
    still be read by downstream code.

    Raises:
        HTTPException 413 if the file exceeds the limit.
    """
    # Layer 1: fast reject using the declared Content-Length (advisory only).
    if file.size is not None and file.size > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Maximum allowed size is {max_bytes} bytes.",
        )

    # Layer 2: stream the real bytes and count.
    total = 0
    while True:
        chunk = file.file.read(_COPY_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            file.file.seek(0)
            raise HTTPException(
                status_code=413,
                detail=f"File too large. Maximum allowed size is {max_bytes} bytes.",
            )
    file.file.seek(0)


def safe_filename(extension: str) -> str:
    """Return a random UUID-based filename with the given extension.

    Using a random name prevents directory traversal, null-byte injection,
    and filename collisions — the client never controls any part of the name.
    """
    return f"{uuid.uuid4()}.{extension}"
