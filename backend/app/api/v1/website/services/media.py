"""The media library: pictures and documents the site uses.

A picture is stored as uploaded plus smaller copies (1600, 800 and 400
pixels wide, only the widths it is wider than), so a phone is not sent a
camera-sized file. Pictures are JPEG or PNG and documents PDF: the three
types the front door serves from ``/uploads`` (infra/nginx).
"""

import io
import os
import uuid
from uuid import UUID

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import String, cast, func, or_
from sqlalchemy.orm import Session

from api.v1.user_profiles.models import UserProfile
from api.v1.users.models import User
from core.db import safe_commit, safe_flush
from core.file_validation import validate_file_size, validate_upload
from core.search import ilike_any
from core.sorting import apply_sort
from core.storage import delete_stored, store_bytes
from core.validators import field_error, normalize_name

from ..models import (
    MediaKind,
    WebEvent,
    WebMedia,
    WebPage,
    WebPost,
    WebSite,
)
from ..schemas import BulkDeleteFailure, BulkDeleteResult, MediaItem, MediaUpdate
from .common import (
    changes_text,
    conflict,
    many_text,
    media_file,
    not_found,
    site_note,
    user_ref,
)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
#: A picture wider or taller than this is refused: nobody needs it on a web
#: page and opening it could exhaust the server's memory.
MAX_PIXELS = 12_000

IMAGE_MIMES = {"image/jpeg", "image/png"}
DOCUMENT_MIMES = {"application/pdf"}

RENDITION_WIDTHS = (1600, 800, 400)
_TYPE_ENDINGS = frozenset({".jpg", ".jpeg", ".png", ".pdf"})
_FORMATS = {"image/jpeg": ("JPEG", "jpg"), "image/png": ("PNG", "png")}

MEDIA_SORT_COLUMNS = {
    "file_name": func.lower(WebMedia.file_name),
    "kind": WebMedia.kind,
    "size_bytes": WebMedia.size_bytes,
    "created_at": WebMedia.created_at,
    # The name the list shows: the person's, or their email without one.
    "uploaded_by": func.lower(
        func.coalesce(func.nullif(UserProfile.full_name, ""), User.email, "")
    ),
}


def _subdir(company_id: UUID) -> str:
    return f"website/{company_id}"


def _clean_file_name(raw: str | None, ext: str) -> str:
    base = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ch.isprintable())
    name = normalize_name(base) or f"file.{ext}"
    if len(name) > 255:
        stem, suffix = os.path.splitext(name)
        name = stem[: 255 - len(suffix)] + suffix
    return name


def _encode(img: Image.Image, fmt: str) -> bytes:
    buf = io.BytesIO()
    if fmt == "JPEG":
        img.convert("RGB").save(buf, format="JPEG", quality=85, optimize=True)
    else:
        img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _store_image(data: bytes, mime: str, company_id: UUID) -> dict:
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise field_error("file", "This file is not a picture we can open.") from exc
    if img.width > MAX_PIXELS or img.height > MAX_PIXELS:
        raise field_error(
            "file", f"Picture must be {MAX_PIXELS:,} pixels or fewer on each side."
        )
    fmt, ext = _FORMATS[mime]
    # Turn the picture the way the camera meant it, and drop what the camera
    # recorded about it (where and when it was taken): this goes public.
    upright = ImageOps.exif_transpose(img)
    subdir = _subdir(company_id)
    backend, key = store_bytes(
        _encode(upright, fmt),
        subdir=subdir,
        filename=f"{uuid.uuid4()}.{ext}",
        mime_type=mime,
    )
    renditions: dict[str, str] = {}
    for width in RENDITION_WIDTHS:
        if upright.width <= width:
            continue
        smaller = upright.copy()
        smaller.thumbnail((width, MAX_PIXELS))
        _, rendition_key = store_bytes(
            _encode(smaller, fmt),
            subdir=subdir,
            filename=f"{uuid.uuid4()}.{ext}",
            mime_type=mime,
        )
        renditions[str(width)] = rendition_key
    return {
        "storage_backend": backend,
        "storage_key": key,
        "renditions": renditions,
        "width": upright.width,
        "height": upright.height,
    }


def upload(
    db: Session,
    file: UploadFile,
    *,
    company_id: UUID,
    actor_id: UUID,
    alt_text: str | None = None,
) -> MediaItem:
    mime, ext = validate_upload(file, IMAGE_MIMES | DOCUMENT_MIMES)
    is_image = mime in IMAGE_MIMES
    validate_file_size(file, MAX_IMAGE_BYTES if is_image else MAX_DOCUMENT_BYTES)
    data = file.file.read()
    if not data:
        raise field_error("file", "File is empty.")
    if is_image:
        stored = _store_image(data, mime, company_id)
    else:
        backend, key = store_bytes(
            data,
            subdir=_subdir(company_id),
            filename=f"{uuid.uuid4()}.{ext}",
            mime_type=mime,
        )
        stored = {"storage_backend": backend, "storage_key": key, "renditions": {}}
    row = WebMedia(
        company_id=company_id,
        kind=MediaKind.image if is_image else MediaKind.document,
        file_name=_clean_file_name(file.filename, ext),
        mime_type=mime,
        size_bytes=len(data),
        alt_text=normalize_name(alt_text) if alt_text else None,
        uploaded_by_id=actor_id,
        **stored,
    )
    db.add(row)
    safe_flush(db)
    site_note(db, company_id, f"File uploaded: {row.file_name}.")
    db.refresh(row)
    return to_item(db, row)


# ── Where a file is used ──────────────────────────────────────────────────────


def usage(
    db: Session, company_id: UUID, media_ids: list[UUID]
) -> dict[UUID, list[str]]:
    """{media id: ["Page: Home", "Post: Sports day"]} for the files in use."""
    used: dict[UUID, list[str]] = {media_id: [] for media_id in media_ids}
    if not media_ids:
        return used

    def add(media_id: UUID | None, label: str) -> None:
        if media_id in used and label not in used[media_id]:
            used[media_id].append(label)

    site = db.query(WebSite).filter(WebSite.company_id == company_id).first()
    if site is not None:
        add(site.logo_media_id, "Site logo")
        add(site.favicon_media_id, "Site icon")
        add(site.share_media_id, "Site sharing picture")

    for post in db.query(WebPost).filter(
        WebPost.company_id == company_id, WebPost.cover_media_id.in_(media_ids)
    ):
        add(post.cover_media_id, f"Post: {post.title}")
    for event in db.query(WebEvent).filter(
        WebEvent.company_id == company_id, WebEvent.cover_media_id.in_(media_ids)
    ):
        add(event.cover_media_id, f"Event: {event.title}")

    # A block names its picture inside the page's JSON, so look for the id
    # in the text of it, then confirm against the real list of ids.
    from ..blocks import media_ids_in

    needles = [str(media_id) for media_id in media_ids]
    draft = cast(WebPage.draft_content, String)
    public = cast(WebPage.published_content, String)
    pages = db.query(WebPage).filter(
        WebPage.company_id == company_id,
        or_(
            WebPage.share_media_id.in_(media_ids),
            *[draft.contains(needle) for needle in needles],
            *[public.contains(needle) for needle in needles],
        ),
    )
    for page in pages:
        add(page.share_media_id, f"Page: {page.title}")
        found = media_ids_in(page.draft_content) | media_ids_in(page.published_content)
        for media_id in media_ids:
            if str(media_id) in found:
                add(media_id, f"Page: {page.title}")
    return used


def to_item(db: Session, row: WebMedia, used_in: list[str] | None = None) -> MediaItem:
    if used_in is None:
        used_in = usage(db, row.company_id, [row.id])[row.id]
    return MediaItem(
        **media_file(row).model_dump(),
        uploaded_by=user_ref(row.uploaded_by),
        created_at=row.created_at,
        used_in=used_in,
    )


def decorate(db: Session, rows: list[WebMedia]) -> list[MediaItem]:
    if not rows:
        return []
    used = usage(db, rows[0].company_id, [row.id for row in rows])
    return [to_item(db, row, used[row.id]) for row in rows]


# ── List, edit, delete ────────────────────────────────────────────────────────


def media_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    kind: MediaKind | None = None,
    missing_alt: bool = False,
    sort: str | None = None,
):
    query = db.query(WebMedia).filter(WebMedia.company_id == company_id)
    if kind is not None:
        query = query.filter(WebMedia.kind == kind)
    if missing_alt:
        # Pictures a screen reader has nothing to say about.
        query = query.filter(
            WebMedia.kind == MediaKind.image,
            or_(WebMedia.alt_text.is_(None), WebMedia.alt_text == ""),
        )
    if (sort or "").lstrip("-") == "uploaded_by":
        query = query.outerjoin(User, User.id == WebMedia.uploaded_by_id).outerjoin(
            UserProfile, UserProfile.user_id == User.id
        )
    search = ilike_any(q, WebMedia.file_name, WebMedia.alt_text)
    if search is not None:
        query = query.filter(search)
    return apply_sort(
        query,
        sort,
        MEDIA_SORT_COLUMNS,
        default=WebMedia.created_at.desc(),
        tiebreak=WebMedia.id,
    )


def get_media(db: Session, media_id: UUID, company_id: UUID) -> WebMedia:
    row = (
        db.query(WebMedia)
        .filter(WebMedia.id == media_id, WebMedia.company_id == company_id)
        .first()
    )
    if row is None:
        raise not_found("File")
    return row


def update_media(
    db: Session, media_id: UUID, data: MediaUpdate, *, company_id: UUID
) -> MediaItem:
    row = get_media(db, media_id, company_id)
    values = data.model_dump(exclude_unset=True)
    changes: list[tuple[str, object, object]] = []
    if "file_name" in values:
        if values["file_name"] is None:
            raise field_error("file_name", "File name is required.")
        # The type is the file's own, whatever the name says.
        # A file-type ending typed with the name is taken off (it may even
        # be the wrong one); anything else after a dot is part of the name,
        # so "report.v2" stays "report.v2.pdf".
        ext = os.path.splitext(row.file_name)[1]
        stem, typed = os.path.splitext(values["file_name"])
        if not stem or typed.lower() not in _TYPE_ENDINGS:
            stem = values["file_name"]
        new_name = (stem[: 255 - len(ext)] + ext) if ext else stem[:255]
        if new_name != row.file_name:
            changes.append(("File name", row.file_name, new_name))
            row.file_name = new_name
    if "alt_text" in values and values["alt_text"] != row.alt_text:
        changes.append(("Description", row.alt_text, values["alt_text"]))
        row.alt_text = values["alt_text"]
    if changes:
        site_note(
            db, company_id, f"File {row.file_name} changed. {changes_text(changes)}."
        )
    else:
        safe_commit(db)
    db.refresh(row)
    return to_item(db, row)


def _remove_files(row: WebMedia) -> None:
    delete_stored(row.storage_backend, row.storage_key)
    for key in (row.renditions or {}).values():
        delete_stored(row.storage_backend, key)


def _in_use_message(used_in: list[str]) -> str:
    shown = ", ".join(used_in[:3])
    more = len(used_in) - 3
    if more > 0:
        shown += f" and {more} more"
    return f"This file is used on the site ({shown}). Take it off there first."


def delete_media(db: Session, media_id: UUID, *, company_id: UUID) -> None:
    row = get_media(db, media_id, company_id)
    used_in = usage(db, company_id, [row.id])[row.id]
    if used_in:
        raise conflict(_in_use_message(used_in))
    db.delete(row)
    site_note(db, company_id, f"File deleted: {row.file_name}.")
    _remove_files(row)


def bulk_delete_media(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    rows = (
        db.query(WebMedia)
        .filter(WebMedia.company_id == company_id, WebMedia.id.in_(ids))
        .all()
    )
    used = usage(db, company_id, [row.id for row in rows])
    failed: list[BulkDeleteFailure] = []
    removed: list[WebMedia] = []
    for row in rows:
        if used[row.id]:
            failed.append(
                BulkDeleteFailure(
                    id=row.id, label=row.file_name, reason=_in_use_message(used[row.id])
                )
            )
            continue
        db.delete(row)
        removed.append(row)
    if removed:
        site_note(
            db,
            company_id,
            many_text("Files deleted", [row.file_name for row in removed]),
        )
    else:
        safe_commit(db)
    for row in removed:
        _remove_files(row)
    return BulkDeleteResult(deleted=len(removed), failed=failed)
