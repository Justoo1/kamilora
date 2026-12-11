"""Files shared in Synapse (ADR 0001 D2).

Flow: the client uploads each file on its own (``stage_attachment`` — one file
per request keeps every request under nginx's 5 MB cap), gets back an id, and
posts the message with ``attachment_ids``; ``bind_attachments`` then ties the
staged rows to it. Staged files nobody attached are swept by a beat task.

The file's type is taken from its own bytes (libmagic, the same check as
``core.file_validation``), never from its name or the browser's Content-Type.
Downloads stream through ``open_attachment`` after a membership check — no
storage URL is ever handed to the client.
"""

import os
from datetime import UTC, datetime, timedelta
from urllib.parse import quote
from uuid import UUID, uuid4

import magic
from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from core.search import ilike_any
from core.sorting import apply_sort
from core.storage import delete_stored, open_stored, store_bytes
from core.validators import field_error

from . import live_docs
from .constants import (
    ATTACHMENT_TYPES,
    EDITABLE_MIME_TYPES,
    INLINE_MIME_TYPES,
    MAX_ATTACHMENT_BYTES,
    OOXML_BY_EXT,
    STAGED_ATTACHMENT_TTL_HOURS,
)
from .models import ChannelMessage, MessageAttachment
from .schemas import AttachmentResponse

_MAGIC_HEADER_SIZE = 2048

FILE_SORT_COLUMNS = {
    "file_name": MessageAttachment.file_name,
    "size": MessageAttachment.size_bytes,
    "created_at": MessageAttachment.created_at,
}


def content_disposition(name: str, *, inline: bool) -> str:
    """The real name for every browser (same approach as SOP attachments): an
    ASCII stand-in in ``filename=`` and the exact UTF-8 name in ``filename*``."""
    fallback = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in name
    )
    kind = "inline" if inline else "attachment"
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}"


def _clean_file_name(raw: str | None, ext: str) -> str:
    """The name shown to people: the uploader's own name, stripped of any path
    and control characters, truncated to the column, and ending in the
    extension the bytes actually are."""
    name = os.path.basename((raw or "").replace("\\", "/")).strip()
    name = "".join(ch for ch in name if ch.isprintable())
    stem = os.path.splitext(name)[0] or "file"
    return f"{stem[: 255 - len(ext) - 1]}.{ext}"


def _detect_type(data: bytes, file_name: str | None) -> tuple[str, str]:
    detected = magic.from_buffer(data[:_MAGIC_HEADER_SIZE], mime=True)
    claimed_ext = os.path.splitext(file_name or "")[1].lstrip(".").lower()
    if detected in ("application/zip", "application/octet-stream") and (
        claimed_ext in OOXML_BY_EXT
    ):
        detected = OOXML_BY_EXT[claimed_ext]
    ext = ATTACHMENT_TYPES.get(detected)
    if ext is None:
        shown = claimed_ext.upper() if claimed_ext else "This type of"
        raise field_error("file", f"{shown} files can't be attached.")
    return detected, ext


def _response(
    a: MessageAttachment, users: dict | None = None, sizes: dict | None = None
) -> AttachmentResponse:
    from .services import _user_mini

    return AttachmentResponse(
        id=a.id,
        file_name=a.file_name,
        mime_type=a.mime_type,
        # An edited file shows the size of its newest saved copy.
        size_bytes=(sizes or {}).get(a.id, a.size_bytes),
        is_image=a.mime_type in INLINE_MIME_TYPES,
        uploaded_by=_user_mini(users.get(a.uploaded_by)) if users else None,
        created_at=a.created_at,
        message_id=a.message_id,
        editable=live_docs.is_editable(a.mime_type),
    )


def _edited_sizes(db: Session, rows: list[MessageAttachment]) -> dict:
    return live_docs.current_sizes(
        db, [r.id for r in rows if r.mime_type in EDITABLE_MIME_TYPES]
    )


def stage_attachment(
    db: Session, *, channel_id: UUID, company_id: UUID, user_id: UUID, file: UploadFile
) -> AttachmentResponse:
    from .services import _require_channel, _require_member

    channel = _require_channel(db, channel_id, company_id)
    _require_member(db, channel, user_id)

    # Read one byte past the limit: enough to know it's too big without ever
    # holding more than the limit (+1) in memory.
    data = file.file.read(MAX_ATTACHMENT_BYTES + 1)
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise field_error(
            "file",
            f"File is too large. The limit is {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB.",
        )
    if not data:
        raise field_error("file", "File is empty.")
    mime, ext = _detect_type(data, file.filename)

    backend, key = store_bytes(
        data,
        subdir=f"synapse/{company_id}/{channel.id}",
        filename=f"{uuid4()}.{ext}",
        mime_type=mime,
    )
    row = MessageAttachment(
        company_id=company_id,
        channel_id=channel.id,
        uploaded_by=user_id,
        file_name=_clean_file_name(file.filename, ext),
        mime_type=mime,
        size_bytes=len(data),
        storage_backend=backend,
        storage_key=key,
    )
    db.add(row)
    try:
        db.commit()
    except Exception:
        db.rollback()
        delete_stored(backend, key)  # don't leave an orphaned object behind
        raise
    db.refresh(row)
    return _response(row)


def bind_attachments(
    db: Session, *, message: ChannelMessage, attachment_ids: list[UUID], user_id: UUID
) -> None:
    """Attach the caller's own staged uploads in this channel to ``message``.
    Flushed with the caller's transaction."""
    ids = set(attachment_ids)
    if not ids:
        return
    rows = (
        db.query(MessageAttachment)
        .filter(
            MessageAttachment.id.in_(ids),
            MessageAttachment.channel_id == message.channel_id,
            MessageAttachment.uploaded_by == user_id,
            MessageAttachment.message_id.is_(None),
        )
        .all()
    )
    if len(rows) != len(ids):
        raise field_error(
            "attachment_ids",
            "One or more files couldn't be found. Remove them and upload again.",
        )
    for row in rows:
        row.message_id = message.id


def attachments_for_messages(
    db: Session, message_ids: list[UUID]
) -> dict[UUID, list[AttachmentResponse]]:
    """Every attachment of a page of messages, in one query (D13)."""
    out: dict[UUID, list[AttachmentResponse]] = {}
    if not message_ids:
        return out
    rows = (
        db.query(MessageAttachment)
        .filter(MessageAttachment.message_id.in_(message_ids))
        .order_by(MessageAttachment.created_at.asc(), MessageAttachment.id.asc())
        .all()
    )
    sizes = _edited_sizes(db, rows)
    for row in rows:
        out.setdefault(row.message_id, []).append(_response(row, sizes=sizes))
    return out


def open_attachment(
    db: Session, *, attachment_id: UUID, company_id: UUID, user_id: UUID
):
    """Return ``(attachment, stream)`` if the caller may read it. Anything else
    is a 404, so a file's existence isn't revealed to non-members.

    With a live editor configured, a Word or Excel file is never handed to a
    browser: it opens in the editor only (``live_docs``)."""
    from .services import _assert_readable, _require_channel

    not_found = HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    row = (
        db.query(MessageAttachment)
        .filter(
            MessageAttachment.id == attachment_id,
            MessageAttachment.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise not_found
    try:
        _assert_readable(db, _require_channel(db, row.channel_id, company_id), user_id)
    except HTTPException:
        raise not_found from None
    if row.message_id is None:
        if row.uploaded_by != user_id:
            raise not_found
    else:
        message = db.get(ChannelMessage, row.message_id)
        if message is None or message.deleted_at is not None:
            raise not_found
    if live_docs.is_editable(row.mime_type):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This file opens in the editor and can't be downloaded.",
        )
    try:
        stream = open_stored(row.storage_backend, row.storage_key)
    except (FileNotFoundError, OSError):
        raise not_found from None
    return row, stream


def list_channel_files(
    db: Session,
    *,
    channel_id: UUID,
    company_id: UUID,
    user_id: UUID,
    q: str | None,
    sort: str | None,
):
    """The Shared tab: files on live (not deleted) messages, newest first by
    default. Returns a query for fastapi-pagination to page."""
    from .services import _assert_readable, _require_channel

    _assert_readable(db, _require_channel(db, channel_id, company_id), user_id)
    query = (
        db.query(MessageAttachment)
        .join(ChannelMessage, ChannelMessage.id == MessageAttachment.message_id)
        .filter(
            MessageAttachment.channel_id == channel_id,
            ChannelMessage.deleted_at.is_(None),
        )
    )
    match = ilike_any(q, MessageAttachment.file_name)
    if match is not None:
        query = query.filter(match)
    return apply_sort(
        query,
        sort,
        FILE_SORT_COLUMNS,
        default=MessageAttachment.created_at.desc(),
        tiebreak=MessageAttachment.id,
    )


def file_page_items(
    db: Session, rows: list[MessageAttachment]
) -> list[AttachmentResponse]:
    from .services import _users_map

    users = _users_map(db, [r.uploaded_by for r in rows])
    sizes = _edited_sizes(db, rows)
    return [_response(r, users, sizes) for r in rows]


def purge_staged(db: Session, *, now: datetime | None = None) -> int:
    """Delete staged uploads nobody attached within the TTL (beat task)."""
    cutoff = (now or datetime.now(UTC)) - timedelta(hours=STAGED_ATTACHMENT_TTL_HOURS)
    rows = (
        db.query(MessageAttachment)
        .filter(
            MessageAttachment.message_id.is_(None),
            MessageAttachment.created_at < cutoff,
        )
        .limit(1000)
        .all()
    )
    stored = [(r.storage_backend, r.storage_key) for r in rows]
    for r in rows:
        db.delete(r)
    db.commit()
    for backend, key in stored:
        delete_stored(backend, key)
    return len(rows)


def storage_keys_for_messages(
    db: Session, message_ids: list[UUID]
) -> list[tuple[str, str]]:
    """Storage objects behind these messages' attachments — read before a hard
    delete so the bytes can be removed after the rows cascade away."""
    if not message_ids:
        return []
    mine = MessageAttachment.message_id.in_(message_ids)
    return [
        (backend, key)
        for backend, key in db.query(
            MessageAttachment.storage_backend, MessageAttachment.storage_key
        ).filter(mine)
    ] + live_docs.version_storage_keys(db, mine)


def storage_keys_for_channel(db: Session, channel_id: UUID) -> list[tuple[str, str]]:
    """Every stored object in a channel — read before the channel is deleted."""
    mine = MessageAttachment.channel_id == channel_id
    return [
        (backend, key)
        for backend, key in db.query(
            MessageAttachment.storage_backend, MessageAttachment.storage_key
        ).filter(mine)
    ] + live_docs.version_storage_keys(db, mine)
