"""Student photos.

A photo is kept twice: the image itself (at most ``FULL_SIZE`` px on its
longer side, JPEG) through ``core/storage.py``, and a ``THUMB_SIZE`` px
square JPEG in the student's row (``photo_thumb``), so a student list, a
register or the offline bundle never makes a storage round trip per student.

Every upload is opened with Pillow, turned upright from its EXIF
orientation and saved again as JPEG, which also drops the metadata a phone
writes (GPS position, device). Anything Pillow can't read as JPEG, PNG or
WebP is refused with a message saying what to do.
"""

from __future__ import annotations

import base64
import io
import uuid
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, Response
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.storage import delete_stored, open_stored, store_bytes
from core.validators import field_error

from ..models import SchStudent
from .common import get_or_404, post_note

STUDENT_MODEL = SchStudent.__chatter_model__

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
#: Refuse images with more pixels than a 48-megapixel phone camera takes:
#: decoding one costs memory in proportion to its pixels, not its file size.
MAX_PIXELS = 50_000_000
FULL_SIZE = 800
THUMB_SIZE = 200
CARD_SIZE = (300, 400)  # 3:4, the passport-photo shape of an ID card
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "MPO"}  # MPO: some phones' JPEGs
SUBDIR = "school/photos"


def photo_version(student: SchStudent) -> str | None:
    """What the browser keys its cached photo on: changes with the photo."""
    ts = student.photo_updated_at
    return str(int(ts.timestamp() * 1000)) if ts else None


def _unreadable() -> Exception:
    return field_error(
        "file", "This file isn't a photo we can read. Use a JPEG, PNG or WebP image."
    )


def _is_heic(head: bytes) -> bool:
    return head[4:8] == b"ftyp" and head[8:12] in {
        b"heic",
        b"heix",
        b"hevc",
        b"heim",
        b"heis",
        b"mif1",
        b"msf1",
        b"avif",
    }


def _open(data: bytes) -> Image.Image:
    if not data:
        raise field_error("file", "The file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise field_error(
            "file",
            f"The photo is {len(data) / 1024 / 1024:.1f} MB; the most is "
            f"{MAX_UPLOAD_BYTES // 1024 // 1024} MB.",
        )
    if _is_heic(data[:16]):
        raise field_error(
            "file",
            "This is an HEIC/HEIF photo (an iPhone's own format). Save it as JPEG "
            "first: on the iPhone, Settings → Camera → Formats → Most Compatible.",
        )
    try:
        img = Image.open(io.BytesIO(data))
        if img.format not in ALLOWED_FORMATS:
            raise _unreadable()
        width, height = img.size
        if width * height > MAX_PIXELS:
            raise field_error(
                "file", f"The photo is {width} × {height} pixels; that is too large."
            )
        img.load()
    except UnidentifiedImageError as exc:
        raise _unreadable() from exc
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise _unreadable() from exc
    img = ImageOps.exif_transpose(img) or img
    if img.mode not in ("RGB", "L"):
        # Flatten transparency onto white rather than black.
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        img = bg
    return img.convert("RGB")


def _jpeg(img: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=quality, optimize=True)
    return out.getvalue()


def process(data: bytes) -> tuple[bytes, bytes]:
    """(full JPEG, square thumbnail JPEG) from an uploaded image."""
    img = _open(data)
    full = img.copy()
    full.thumbnail((FULL_SIZE, FULL_SIZE), Image.Resampling.LANCZOS)
    # Centre crop, a little above the middle: heads sit in the top half of
    # a portrait.
    thumb = ImageOps.fit(
        img, (THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS, centering=(0.5, 0.4)
    )
    return _jpeg(full, 85), _jpeg(thumb, 80)


def delete_photo_files(backend: str | None, key: str | None) -> None:
    if backend and key:
        delete_stored(backend, key)


def _student(db: Session, student_id: UUID, company_id: UUID) -> SchStudent:
    return get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )


def set_photo(
    db: Session,
    student_id: UUID,
    data: bytes,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> SchStudent:
    student = _student(db, student_id, company_id)
    full, thumb = process(data)
    backend, key = store_bytes(
        full,
        subdir=f"{SUBDIR}/{company_id}",
        filename=f"{uuid.uuid4()}.jpg",
        mime_type="image/jpeg",
    )
    old = (student.photo_backend, student.photo_key)
    replaced = student.photo_key is not None
    student.photo_backend = backend
    student.photo_key = key
    student.photo_thumb = thumb
    student.photo_updated_at = datetime.now(UTC)
    try:
        post_note(
            db,
            res_model=STUDENT_MODEL,
            res_id=student.id,
            company_id=company_id,
            actor_id=actor_id,
            body="Photo replaced." if replaced else "Photo added.",
        )
    except Exception:
        db.rollback()
        delete_photo_files(backend, key)
        raise
    delete_photo_files(*old)
    db.refresh(student)
    return student


def remove_photo(
    db: Session, student_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> SchStudent:
    student = _student(db, student_id, company_id)
    if student.photo_key is None and student.photo_updated_at is None:
        return student
    old = (student.photo_backend, student.photo_key)
    student.photo_backend = None
    student.photo_key = None
    student.photo_thumb = None
    student.photo_updated_at = None
    post_note(
        db,
        res_model=STUDENT_MODEL,
        res_id=student.id,
        company_id=company_id,
        actor_id=actor_id,
        body="Photo removed.",
    )
    delete_photo_files(*old)
    db.refresh(student)
    return student


def thumb_bytes(db: Session, student_ids: list[UUID]) -> dict[UUID, bytes]:
    """The thumbnails of these students that have one (one query)."""
    if not student_ids:
        return {}
    rows = (
        db.query(SchStudent.id, SchStudent.photo_thumb)
        .filter(SchStudent.id.in_(student_ids), SchStudent.photo_thumb.isnot(None))
        .all()
    )
    return {r.id: r.photo_thumb for r in rows}


def data_uri(jpeg: bytes | None) -> str | None:
    if not jpeg:
        return None
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")


def read_photo(student: SchStudent, size: str) -> bytes | None:
    """The JPEG bytes of a student's photo, or None when there is none (or
    the stored file has gone missing)."""
    if size == "thumb":
        return student.photo_thumb
    if not (student.photo_backend and student.photo_key):
        return None
    try:
        with open_stored(student.photo_backend, student.photo_key) as handle:
            return handle.read()
    except Exception:
        # A file lost from storage: fall back to the thumbnail rather than
        # break the page.
        return student.photo_thumb


def photo_response(
    db: Session, student_id: UUID, size: str, *, company_id: UUID
) -> Response:
    """The photo as JPEG, privately cacheable: the browser asks with the
    photo's version in the query string, so a new photo is a new URL."""
    student = _student(db, student_id, company_id)
    data = read_photo(student, size)
    if not data:
        raise HTTPException(status_code=404, detail="This student has no photo.")
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=86400"},
    )


def card_photo(student: SchStudent) -> str | None:
    """A 3:4 crop for an ID card or report card, as a data URI."""
    data = read_photo(student, "full")
    if not data:
        return None
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return None
    img = ImageOps.fit(img, CARD_SIZE, Image.Resampling.LANCZOS, centering=(0.5, 0.4))
    return data_uri(_jpeg(img, 85))


def _stem(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    if "." in base:
        base = base.rsplit(".", 1)[0]
    return "".join(base.split()).lower()


def photo_matches(db: Session, names: list[str], *, company_id: UUID) -> list[dict]:
    """Which student each file name is for: its name without the extension
    (spaces and case ignored) is a student number."""
    stems = {_stem(n) for n in names if _stem(n)}
    found: dict[str, SchStudent] = {}
    if stems:
        key = func.lower(func.replace(SchStudent.student_number, " ", ""))
        for s in (
            db.query(SchStudent)
            .filter(SchStudent.company_id == company_id, key.in_(stems))
            .all()
        ):
            found["".join(s.student_number.split()).lower()] = s
    out = []
    for name in names:
        s = found.get(_stem(name))
        out.append(
            {
                "name": name,
                "student_id": s.id if s else None,
                "student_number": s.student_number if s else None,
                "full_name": s.full_name if s else None,
                "status": s.status if s else None,
                "has_photo": bool(s and s.photo_updated_at),
                "photo_version": photo_version(s) if s else None,
            }
        )
    return out
