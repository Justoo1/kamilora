"""Bring the files attached to a record type's records into the library
(design §8.3).

Each ``attachments`` row of the given record types becomes a document whose
version 1 is that file — its bytes *copied* into the library's storage and
checked against the SHA-256 taken when it was attached — filed into its
record's own folder and linked to the record. The original uploader and
time stay on the version and the link; both threads get a note. The
attachment row and its bytes are left exactly as they were: they are the
record of what was attached, and the Attachments API keeps them read-only
(``attachments/registry.py``).

Safe to run again: ``dl_import_map`` remembers every attachment already
moved. Each file is committed on its own, so one unreadable file is
reported and skipped without holding back the rest.
"""

from __future__ import annotations

import hashlib
import logging
import os
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.attachments.models import Attachment
from api.v1.chatter.registry import get_chatter_meta
from core.storage import delete_stored, open_stored, store_bytes

from ..models import DlDocument, DlDocumentLink, DlDocumentVersion, DlImportMap
from ..registry import get_link_target
from . import integration
from .common import format_size, note, now, user_name, users_map
from .files import ALLOWED_TYPES, STORAGE_SUBDIR

logger = logging.getLogger(__name__)

SOURCE = "attachment"


@dataclass
class MigrationReport:
    moved: int = 0
    already: int = 0
    #: ``(attachment id, file name, reason)`` for every file left where it was.
    skipped: list[tuple[str, str, str]] = field(default_factory=list)


class _Skip(Exception):
    pass


def _free_document_name(db: Session, folder_id: UUID, name: str) -> str:
    """``name``, or ``stem (2).ext``… when a live document in the folder holds it."""
    from sqlalchemy import func

    stem, ext = os.path.splitext(name)
    candidate, n = name, 2
    while (
        db.query(DlDocument.id)
        .filter(
            DlDocument.folder_id == folder_id,
            DlDocument.state == "active",
            func.lower(DlDocument.name) == candidate.lower(),
        )
        .first()
        is not None
    ):
        candidate = f"{stem[:240]} ({n}){ext}"
        n += 1
    return candidate


def _read(row: Attachment) -> bytes:
    try:
        stream = open_stored(row.storage_backend, row.storage_key)
        try:
            data = stream.read()
        finally:
            stream.close()
    except Exception as exc:
        raise _Skip("the stored file could not be read") from exc
    if hashlib.sha256(data).hexdigest() != row.checksum_sha256:
        raise _Skip("the stored file no longer matches its checksum")
    return data


def _move_one(db: Session, row: Attachment) -> None:
    target = get_link_target(row.res_model)
    meta = get_chatter_meta(row.res_model)
    if target is None or target.folder_path is None or meta is None:
        raise _Skip(f"{row.res_model} records have no folder in the library")
    record = db.get(meta.model, row.res_id)
    if record is None or getattr(record, "company_id", None) != row.company_id:
        raise _Skip("its record no longer exists")

    data = _read(row)
    folder = integration.record_folder(
        db,
        company_id=row.company_id,
        res_model=row.res_model,
        res_id=row.res_id,
        actor_id=None,
    )
    name = _free_document_name(db, folder.id, row.file_name)
    document = DlDocument(
        company_id=row.company_id,
        folder_id=folder.id,
        name=name,
        owner_id=row.uploaded_by_id,
        source="attachment_migration",
    )
    db.add(document)
    db.flush()

    ext = (
        ALLOWED_TYPES.get(row.mime_type)
        or os.path.splitext(name)[1].lstrip(".")
        or "bin"
    )
    stored = store_bytes(
        data,
        subdir=f"{STORAGE_SUBDIR}/{row.company_id}/{document.id}",
        filename=f"{uuid.uuid4()}.{ext}",
        mime_type=row.mime_type,
        company_id=row.company_id,
    )
    try:
        version = DlDocumentVersion(
            company_id=row.company_id,
            document_id=document.id,
            version_no=1,
            file_name=row.file_name,
            mime_type=row.mime_type,
            size_bytes=len(data),
            storage_backend=stored[0],
            storage_key=stored[1],
            checksum_sha256=row.checksum_sha256,
            uploaded_by_id=row.uploaded_by_id,
            uploaded_at=row.created_at or now(),
        )
        db.add(version)
        db.flush()
        document.current_version_id = version.id
        title = getattr(record, meta.title_field, None)
        db.add(
            DlDocumentLink(
                company_id=row.company_id,
                document_id=document.id,
                res_model=row.res_model,
                res_id=row.res_id,
                res_name=row.res_name
                or (str(title)[:255] if title is not None else None),
                linked_by_id=row.uploaded_by_id,
                linked_at=row.created_at or now(),
            )
        )
        db.add(
            DlImportMap(
                company_id=row.company_id,
                source=SOURCE,
                source_key=str(row.id),
                document_id=document.id,
            )
        )
        uploader = user_name(
            users_map(db, [row.uploaded_by_id]).get(row.uploaded_by_id)
        )
        note(
            db,
            company_id=row.company_id,
            res_model="dl_document",
            res_id=document.id,
            actor_id=None,
            body=(
                f"Moved from the {meta.label}'s Attachments: {row.file_name} "
                f"({format_size(len(data))}), first attached by {uploader}. "
                "SHA-256 checked against the original."
            ),
        )
        note(
            db,
            company_id=row.company_id,
            res_model=row.res_model,
            res_id=row.res_id,
            actor_id=None,
            body=f"Attachment moved to the Document Library: {row.file_name}.",
        )
        db.flush()
    except Exception:
        delete_stored(*stored)
        raise


def migrate_attachments(
    db: Session, *, res_models: Iterable[str], company_id: UUID | None = None
) -> MigrationReport:
    """Move every not-yet-moved attachment of ``res_models``. Commits per file."""
    models = list(res_models)
    report = MigrationReport()
    query = db.query(Attachment).filter(Attachment.res_model.in_(models))
    if company_id is not None:
        query = query.filter(Attachment.company_id == company_id)
    rows = query.order_by(Attachment.created_at, Attachment.id).all()
    if not rows:
        return report
    done = {
        (company, key)
        for company, key in db.query(
            DlImportMap.company_id, DlImportMap.source_key
        ).filter(DlImportMap.source == SOURCE)
    }
    for row in rows:
        if (row.company_id, str(row.id)) in done:
            report.already += 1
            continue
        try:
            _move_one(db, row)
            db.commit()
            report.moved += 1
        except _Skip as exc:
            db.rollback()
            report.skipped.append((str(row.id), row.file_name, str(exc)))
        except Exception:
            db.rollback()
            logger.exception(
                "Moving attachment %s to the Document Library failed", row.id
            )
            report.skipped.append((str(row.id), row.file_name, "an unexpected error"))
    if report.moved or report.skipped:
        logger.info(
            "Attachments moved to the Document Library: %s moved, %s already moved, %s skipped %s",
            report.moved,
            report.already,
            len(report.skipped),
            report.skipped,
        )
    return report
