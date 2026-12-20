"""Word and Excel attachments opened in the live editor (Collabora Online).

The editor is a separate server beside Kamilora. It never sees a Kamilora sign-in:
``start_session`` hands the browser a short-lived pass for one user and one
attachment, and the editor shows that pass each time it asks Kamilora for the
file's details, its bytes, or to save it back (the three ``wopi_*`` calls,
which follow the WOPI protocol the editor speaks).

Nothing here hands the file to a browser. With an editor configured
(``COLLABORA_URL``) the download endpoint refuses these two types
(``attachments.open_attachment``), so the editor is the only way to open them.

The upload is never overwritten. Each editing session adds one
``AttachmentVersion``; the newest is what everyone opens. ``AttachmentEvent``
records every open and save.

The versions screen (``list_versions``, ``version_changes``,
``restore_version``) reads those copies without the editor. Restoring an
earlier one adds a new version holding its bytes; nothing is removed.
"""

import hashlib
import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlsplit
from uuid import UUID, uuid4

import httpx
from fastapi import HTTPException, status
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.cache import get_redis
from core.config import config
from core.loggers import logger
from core.storage import delete_stored, open_stored, store_bytes

from . import doc_diff
from .constants import (
    EDIT_SESSION_GAP_MINUTES,
    EDITABLE_MIME_TYPES,
    EDITOR_PASS_HOURS,
    MAX_CHANGE_BLOCKS,
    MAX_EDITED_BYTES,
)
from .models import (
    AttachmentEvent,
    AttachmentVersion,
    ChannelMessage,
    MessageAttachment,
)
from .schemas import (
    AttachmentHistory,
    AttachmentVersionItem,
    EditorSession,
    VersionChanges,
)

_PASS_SALT = "synapse-live-doc"
_PASS_SECONDS = EDITOR_PASS_HOURS * 3600
_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
_NO_PASS = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not allowed")

# The editor's page address changes with its version; ask it, then remember.
_editor_page: dict[str, tuple[float, str]] = {}
_EDITOR_PAGE_TTL = 300

# Whether the browser can reach the editor (``_route_ready``). Once it can,
# that is remembered: in this process, and in Redis for the other workers.
_ROUTE_KEY = "synapse:live_editor:route"
_ROUTE_RETRY_SECONDS = 60
_route_ok = False
_route_checked: float | None = None


def enabled() -> bool:
    if not (config.COLLABORA_URL and config.WOPI_BASE_URL):
        return False
    return not config.COLLABORA_CHECK_ROUTE or _route_ready()


def _route_ready() -> bool:
    """Whether the editor answers at the address browsers will use.

    For a deployment whose web server is set up by hand (production: the
    ``/editor/`` block of infra/nginx/kamilora.conf.template). Until that route is
    there the feature stays off and files download as before, instead of
    opening on a page that isn't there. Asked at most once a minute until the
    editor answers; never again after that.
    """
    global _route_ok, _route_checked
    if _route_ok:
        return True
    now = time.monotonic()
    if _route_checked is not None and now - _route_checked < _ROUTE_RETRY_SECONDS:
        return False
    first_try = _route_checked is None
    _route_checked = now
    try:
        if get_redis().get(_ROUTE_KEY) == config.COLLABORA_URL:
            _route_ok = True
            return True
    except Exception as exc:  # no cache: ask the editor instead
        logger.warning(f"Live editor: route cache not readable: {exc}")
    try:
        # The editor answers "OK" at its own root: the path it is served
        # under ("/editor" behind our web server), which Kamilora's own address
        # for it already carries.
        root = urlsplit(config.COLLABORA_INTERNAL_URL).path.rstrip("/")
        reply = httpx.get(
            f"{config.COLLABORA_URL}{root}/", timeout=5, follow_redirects=False
        )
        found = reply.status_code == 200 and reply.text.strip() == "OK"
    except httpx.HTTPError:
        found = False
    if not found:
        if first_try:
            logger.warning(
                f"Live editing is off: the editor does not answer at "
                f"{config.COLLABORA_URL} yet (web server route missing, or "
                f"the editor is not running). Checking again every minute."
            )
        return False
    _route_ok = True
    logger.info(f"Live editing is on: the editor answers at {config.COLLABORA_URL}")
    try:
        get_redis().set(_ROUTE_KEY, config.COLLABORA_URL)
    except Exception as exc:
        logger.warning(f"Live editor: route cache not writable: {exc}")
    return True


def is_editable(mime_type: str) -> bool:
    return enabled() and mime_type in EDITABLE_MIME_TYPES


# ── The pass ──────────────────────────────────────────────────────────────────


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(config.SECRET_KEY, salt=_PASS_SALT)


def issue_pass(
    *, user_id: UUID, attachment_id: UUID, company_id: UUID, can_write: bool
) -> str:
    return _signer().dumps(
        {
            "u": str(user_id),
            "a": str(attachment_id),
            "c": str(company_id),
            "w": can_write,
        }
    )


def _read_pass(token: str, attachment_id: UUID) -> dict:
    """The pass's claims, if it is genuine, in date and for this file."""
    try:
        claims = _signer().loads(token, max_age=_PASS_SECONDS)
    except BadSignature:  # includes an expired pass
        raise _NO_PASS from None
    if claims.get("a") != str(attachment_id):
        raise _NO_PASS
    return claims


# ── Finding the file ──────────────────────────────────────────────────────────


def _load(
    db: Session, *, attachment_id: UUID, company_id: UUID, user_id: UUID
) -> tuple[MessageAttachment, bool]:
    """The attachment and whether this user may change it. Members edit;
    someone who can only see a public channel reads. Anything else is a 404,
    as for a download."""
    from .services import _assert_readable, _require_channel

    row = (
        db.query(MessageAttachment)
        .filter(
            MessageAttachment.id == attachment_id,
            MessageAttachment.company_id == company_id,
        )
        .first()
    )
    if row is None or row.message_id is None:
        raise _NOT_FOUND
    if row.mime_type not in EDITABLE_MIME_TYPES:
        raise _NOT_FOUND
    message = db.get(ChannelMessage, row.message_id)
    if message is None or message.deleted_at is not None:
        raise _NOT_FOUND
    try:
        member = _assert_readable(
            db, _require_channel(db, row.channel_id, company_id), user_id
        )
    except HTTPException:
        raise _NOT_FOUND from None
    return row, member is not None


def _latest(db: Session, attachment_id: UUID) -> AttachmentVersion | None:
    return (
        db.query(AttachmentVersion)
        .filter(AttachmentVersion.attachment_id == attachment_id)
        .order_by(AttachmentVersion.version_no.desc())
        .first()
    )


def _stamp(moment: datetime | None) -> str:
    moment = moment or datetime.now(UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def current_sizes(db: Session, attachment_ids: list[UUID]) -> dict[UUID, int]:
    """The newest saved size of each edited attachment, in one query."""
    if not attachment_ids or not enabled():
        return {}
    rows = (
        db.query(
            AttachmentVersion.attachment_id,
            AttachmentVersion.version_no,
            AttachmentVersion.size_bytes,
        )
        .filter(AttachmentVersion.attachment_id.in_(attachment_ids))
        .order_by(AttachmentVersion.version_no.asc())
        .all()
    )
    return {attachment_id: size for attachment_id, _, size in rows}


def version_storage_keys(db: Session, *filters) -> list[tuple[str, str]]:
    """Stored objects behind edited copies, read before their rows cascade away."""
    return [
        (backend, key)
        for backend, key in db.query(
            AttachmentVersion.storage_backend, AttachmentVersion.storage_key
        )
        .join(
            MessageAttachment, MessageAttachment.id == AttachmentVersion.attachment_id
        )
        .filter(*filters)
    ]


# ── Opening the editor ────────────────────────────────────────────────────────


def _editor_page_path(ext: str) -> str:
    """The path of the editor's page for this kind of file."""
    cached = _editor_page.get(ext)
    if cached and time.monotonic() - cached[0] < _EDITOR_PAGE_TTL:
        return cached[1]
    try:
        reply = httpx.get(
            f"{config.COLLABORA_INTERNAL_URL}/hosting/discovery", timeout=10
        )
        reply.raise_for_status()
        root = ET.fromstring(reply.text)
    except (httpx.HTTPError, ET.ParseError) as exc:
        logger.warning(f"Live editor not reachable: {exc}")
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The editor is not available right now. Try again in a moment.",
        ) from None
    for action in root.iter("action"):
        if action.get("ext") == ext and action.get("name") == "edit":
            parts = urlsplit(action.get("urlsrc") or "")
            path = parts.path + "?"
            _editor_page[ext] = (time.monotonic(), path)
            return path
    raise HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE, "The editor can't open this kind of file."
    )


def start_session(
    db: Session, *, attachment_id: UUID, company_id: UUID, user_id: UUID
) -> EditorSession:
    if not enabled():
        raise _NOT_FOUND
    row, can_write = _load(
        db, attachment_id=attachment_id, company_id=company_id, user_id=user_id
    )
    page = _editor_page_path(EDITABLE_MIME_TYPES[row.mime_type])
    wopi_src = f"{config.WOPI_BASE_URL}/synapse/wopi/files/{row.id}"
    token = issue_pass(
        user_id=user_id,
        attachment_id=row.id,
        company_id=company_id,
        can_write=can_write,
    )
    db.add(
        AttachmentEvent(
            company_id=company_id,
            attachment_id=row.id,
            user_id=user_id,
            action="open" if can_write else "view",
        )
    )
    db.commit()
    return EditorSession(
        url=f"{config.COLLABORA_URL}{page}WOPISrc={quote(wopi_src, safe='')}",
        access_token=token,
        access_token_ttl=int((time.time() + _PASS_SECONDS) * 1000),
        file_name=row.file_name,
        can_edit=can_write,
    )


# ── The editor's three calls (WOPI) ───────────────────────────────────────────


def _for_editor(
    db: Session, attachment_id: UUID, token: str
) -> tuple[MessageAttachment, dict, bool]:
    claims = _read_pass(token, attachment_id)
    row, member = _load(
        db,
        attachment_id=attachment_id,
        company_id=UUID(claims["c"]),
        user_id=UUID(claims["u"]),
    )
    return row, claims, bool(claims.get("w")) and member


def wopi_file_info(db: Session, *, attachment_id: UUID, token: str) -> dict:
    from .services import _user_mini, _users_map

    row, claims, can_write = _for_editor(db, attachment_id, token)
    latest = _latest(db, row.id)
    user_id = UUID(claims["u"])
    user = _user_mini(_users_map(db, [user_id]).get(user_id))
    return {
        "BaseFileName": row.file_name,
        "Size": latest.size_bytes if latest else row.size_bytes,
        "OwnerId": str(row.channel_id),
        "UserId": str(user_id),
        "UserFriendlyName": user.full_name if user else "Member",
        "UserCanWrite": can_write,
        "LastModifiedTime": _stamp(latest.updated_at if latest else row.created_at),
        # No file leaves the editor: no Save As, no export, no print.
        "UserCanNotWriteRelative": True,
        "DisableExport": True,
        "HideExportOption": True,
        "DisablePrint": True,
        "HidePrintOption": True,
        # Stricter, off by default: text can't be copied out of the document
        # (copy and paste inside it still works).
        "DisableCopy": config.COLLABORA_BLOCK_COPY,
    }


def wopi_read(db: Session, *, attachment_id: UUID, token: str):
    """The newest bytes: the latest saved copy, or the upload itself."""
    row, _, _ = _for_editor(db, attachment_id, token)
    latest = _latest(db, row.id)
    backend, key = (
        (latest.storage_backend, latest.storage_key)
        if latest
        else (row.storage_backend, row.storage_key)
    )
    try:
        return open_stored(backend, key)
    except (FileNotFoundError, OSError):
        raise _NOT_FOUND from None


def wopi_save(
    db: Session, *, attachment_id: UUID, token: str, data: bytes, last_save: bool
) -> dict:
    """Every save is kept, including one from a copy the editor loaded before
    a version was restored: it becomes the newest version, on top of the
    restored one. Refusing it (the editor's "changed in storage" prompt, a 409
    with COOLStatusCode 1010) was tried: a person who closes the file without
    answering the prompt loses what they typed, so nothing is refused."""
    row, claims, can_write = _for_editor(db, attachment_id, token)
    if not can_write:
        raise _NO_PASS
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Empty file")
    if len(data) > MAX_EDITED_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large")

    user_id = claims["u"]
    backend, key = store_bytes(
        data,
        subdir=f"synapse/{row.company_id}/{row.channel_id}",
        filename=f"{uuid4()}.{EDITABLE_MIME_TYPES[row.mime_type]}",
        mime_type=row.mime_type,
        company_id=row.company_id,
    )
    now = datetime.now(UTC)
    latest = _latest(db, row.id)
    same_session = (
        latest is not None
        and latest.closed_at is None
        and now - latest.updated_at < timedelta(minutes=EDIT_SESSION_GAP_MINUTES)
    )
    replaced: tuple[str, str] | None = None
    if same_session:
        version = latest
        replaced = (version.storage_backend, version.storage_key)
        session_start = version.created_at
    else:
        if latest is not None and latest.closed_at is None:
            latest.closed_at = latest.updated_at
        session_start = latest.closed_at if latest else row.created_at
        version = AttachmentVersion(
            company_id=row.company_id,
            attachment_id=row.id,
            version_no=(latest.version_no if latest else 0) + 1,
            editor_ids=[],
        )
        db.add(version)
    # The editor saves with one person's pass, usually the last to leave, so
    # the version names everyone who had the file open to edit this session.
    opened = (
        db.query(AttachmentEvent.user_id)
        .filter(
            AttachmentEvent.attachment_id == row.id,
            AttachmentEvent.action == "open",
            AttachmentEvent.created_at >= session_start,
            AttachmentEvent.user_id.isnot(None),
        )
        .distinct()
    )
    version.editor_ids = sorted(
        {*version.editor_ids, user_id, *(str(u) for (u,) in opened)}
    )
    version.saved_by = UUID(user_id)
    version.size_bytes = len(data)
    version.sha256 = hashlib.sha256(data).hexdigest()
    version.storage_backend = backend
    version.storage_key = key
    version.updated_at = now
    if last_save:
        version.closed_at = now
    db.add(
        AttachmentEvent(
            company_id=row.company_id,
            attachment_id=row.id,
            user_id=UUID(user_id),
            action="save",
            version_no=version.version_no,
        )
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        delete_stored(backend, key)  # don't leave an orphaned object behind
        raise
    if replaced:
        delete_stored(*replaced)
    return {"LastModifiedTime": _stamp(now)}


# ── The versions screen ───────────────────────────────────────────────────────


def _version_bytes(db: Session, row: MessageAttachment, version_no: int) -> bytes:
    """One saved copy; 0 is the file as it was uploaded."""
    if version_no == 0:
        backend, key = row.storage_backend, row.storage_key
    else:
        version = (
            db.query(AttachmentVersion)
            .filter(
                AttachmentVersion.attachment_id == row.id,
                AttachmentVersion.version_no == version_no,
            )
            .first()
        )
        if version is None:
            raise _NOT_FOUND
        backend, key = version.storage_backend, version.storage_key
    try:
        stream = open_stored(backend, key)
    except (FileNotFoundError, OSError):
        raise _NOT_FOUND from None
    try:
        return stream.read()
    finally:
        stream.close()


def list_versions(
    db: Session, *, attachment_id: UUID, company_id: UUID, user_id: UUID
) -> AttachmentHistory:
    """Every saved copy, newest first, ending with the upload. Anyone who can
    open the file can see this; only a member can restore."""
    from .services import _user_mini, _users_map

    if not enabled():
        raise _NOT_FOUND
    row, can_write = _load(
        db, attachment_id=attachment_id, company_id=company_id, user_id=user_id
    )
    versions = (
        db.query(AttachmentVersion)
        .filter(AttachmentVersion.attachment_id == row.id)
        .order_by(AttachmentVersion.version_no.desc())
        .all()
    )
    users = _users_map(
        db,
        [row.uploaded_by, *(UUID(e) for v in versions for e in v.editor_ids)],
    )

    def people(ids) -> list:
        found = (_user_mini(users.get(i)) for i in ids)
        return sorted((u for u in found if u), key=lambda u: u.full_name.lower())

    items = [
        AttachmentVersionItem(
            version_no=v.version_no,
            saved_at=v.updated_at,
            editors=people(UUID(e) for e in v.editor_ids),
            restored_from=v.restored_from,
            size_bytes=v.size_bytes,
            is_current=v is versions[0],
        )
        for v in versions
    ]
    items.append(
        AttachmentVersionItem(
            version_no=0,
            saved_at=row.created_at,
            editors=people([row.uploaded_by]),
            size_bytes=row.size_bytes,
            is_current=not versions,
        )
    )
    return AttachmentHistory(
        file_name=row.file_name, can_restore=can_write, versions=items
    )


def version_changes(
    db: Session,
    *,
    attachment_id: UUID,
    version_no: int,
    company_id: UUID,
    user_id: UUID,
) -> VersionChanges:
    """The text one version removed and added, compared with the one before."""
    if not enabled() or version_no < 1:
        raise _NOT_FOUND
    row, _ = _load(
        db, attachment_id=attachment_id, company_id=company_id, user_id=user_id
    )
    after = _version_bytes(db, row, version_no)
    before = _version_bytes(db, row, version_no - 1)
    try:
        blocks = doc_diff.changes(before, after, EDITABLE_MIME_TYPES[row.mime_type])
    except doc_diff.Unreadable as exc:
        logger.warning(f"Synapse versions: can't compare {row.id} v{version_no}: {exc}")
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "These two versions can't be compared.",
        ) from None
    return VersionChanges(
        version_no=version_no,
        compared_with=version_no - 1,
        blocks=blocks[:MAX_CHANGE_BLOCKS],
        total=len(blocks),
    )


def restore_version(
    db: Session,
    *,
    attachment_id: UUID,
    version_no: int,
    company_id: UUID,
    user_id: UUID,
) -> AttachmentHistory:
    """Make an earlier copy the newest version. Adds a version; removes none."""
    if not enabled():
        raise _NOT_FOUND
    row, can_write = _load(
        db, attachment_id=attachment_id, company_id=company_id, user_id=user_id
    )
    if not can_write:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only members of this channel can restore."
        )
    latest = _latest(db, row.id)
    current_no = latest.version_no if latest else 0
    if version_no == current_no:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "This is already the current version."
        )
    data = _version_bytes(db, row, version_no)
    backend, key = store_bytes(
        data,
        subdir=f"synapse/{row.company_id}/{row.channel_id}",
        filename=f"{uuid4()}.{EDITABLE_MIME_TYPES[row.mime_type]}",
        mime_type=row.mime_type,
        company_id=row.company_id,
    )
    now = datetime.now(UTC)
    if latest is not None and latest.closed_at is None:
        latest.closed_at = latest.updated_at
    db.add(
        AttachmentVersion(
            company_id=row.company_id,
            attachment_id=row.id,
            version_no=current_no + 1,
            saved_by=user_id,
            editor_ids=[str(user_id)],
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            storage_backend=backend,
            storage_key=key,
            updated_at=now,
            closed_at=now,
            restored_from=version_no,
        )
    )
    db.add(
        AttachmentEvent(
            company_id=row.company_id,
            attachment_id=row.id,
            user_id=user_id,
            action="restore",
            version_no=current_no + 1,
        )
    )
    try:
        db.commit()
    except IntegrityError:  # someone saved or restored at the same moment
        db.rollback()
        delete_stored(backend, key)
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The file just changed. Try again."
        ) from None
    except Exception:
        db.rollback()
        delete_stored(backend, key)
        raise
    return list_versions(
        db, attachment_id=attachment_id, company_id=company_id, user_id=user_id
    )
