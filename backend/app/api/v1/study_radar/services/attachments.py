"""Study documents, versioned rather than overwritten (spec 4.5).

Uploading a replacement supersedes the previous version; it does not replace
it. In a GLP setting the superseded copy is part of the record — "what did the\nprotocol say in March" has to have an answer, and an overwrite destroys it.

Blobs go to ``core/storage.py``; the row keeps ``(backend, key)``. The legacy
module used Odoo's generic ``ir.attachment`` and emailed hardcoded recipients a
link to ``http://example.org:2450/...``, which is neither portable nor
something to reproduce — notification is the notification service's job (Phase
7), and the host belongs in configuration.
"""

from __future__ import annotations

from datetime import date as date_type
from uuid import UUID

from fastapi import HTTPException, UploadFile
from fastapi import status as http_status
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.storage import delete_stored, open_stored, store_upload

from ..models import Study, StudyAttachment
from . import chatter_log
from ._scope import get_or_404, scoped

ENTITY = "sr_study_attachment"
STORAGE_SUBDIR = "study_radar/attachments"

#: Fields a PATCH may touch. The storage key, the version number and the
#: supersession chain are the record of what happened, not settings.
ATTACHMENT_WRITABLE = frozenset({"name", "document_type_code"})

#: The review fields move together through their own endpoint, because the
#: database CHECK insists a review has a reviewer and a date.
REVIEW_WRITABLE = frozenset(
    {"outcome_of_review", "costing_value", "is_invoiced", "date_reviewed"}
)


def list_attachments(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    document_type_code: str | None = None,
    include_superseded: bool = False,
) -> list[StudyAttachment]:
    """A study's documents.

    Current versions only by default: the superseded ones are kept for the
    record, not for the file list, and showing five protocols by default is how
    somebody opens the wrong one.
    """
    query = scoped(db, StudyAttachment, company_id).filter(
        StudyAttachment.study_id == study_id
    )
    if document_type_code:
        query = query.filter(StudyAttachment.document_type_code == document_type_code)
    if not include_superseded:
        query = query.filter(StudyAttachment.is_current.is_(True))
    return query.order_by(
        StudyAttachment.document_type_code, StudyAttachment.version_no.desc()
    ).all()


def get_attachment(
    db: Session, attachment_id: UUID, *, company_id: UUID
) -> StudyAttachment:
    return get_or_404(
        db, StudyAttachment, attachment_id, company_id, label="Attachment"
    )


def history(
    db: Session, attachment_id: UUID, *, company_id: UUID
) -> list[StudyAttachment]:
    """Every version of one document, newest first.

    Walks the supersession chain from whichever version was asked for, so the
    caller does not have to know which end they started at.
    """
    attachment = get_attachment(db, attachment_id, company_id=company_id)
    return (
        scoped(db, StudyAttachment, company_id)
        .filter(
            StudyAttachment.study_id == attachment.study_id,
            StudyAttachment.document_type_code == attachment.document_type_code,
        )
        .order_by(StudyAttachment.version_no.desc())
        .all()
    )


def _current(
    db: Session, study_id: UUID, document_type_code: str, *, company_id: UUID
) -> StudyAttachment | None:
    return (
        scoped(db, StudyAttachment, company_id)
        .filter(
            StudyAttachment.study_id == study_id,
            StudyAttachment.document_type_code == document_type_code,
            StudyAttachment.is_current.is_(True),
        )
        .first()
    )


def upload(
    db: Session,
    study_id: UUID,
    file: UploadFile,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    name: str | None,
    document_type_code: str,
    reason: str | None = None,
) -> StudyAttachment:
    """Store a document, superseding the current version of its type.

    One transaction. The previous version keeps its bytes and its row; it stops
    being ``is_current`` and the new row points back at it. A partial unique
    index makes "which one is the current protocol" a question with exactly one
    answer -- and the order of operations below matters because of it.
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")

    extension = ""
    if file.filename and "." in file.filename:
        extension = file.filename.rsplit(".", 1)[-1].lower()[:16]

    backend, key, size = store_upload(
        file, subdir=f"{STORAGE_SUBDIR}/{study.id}", ext=extension or "bin"
    )

    previous = _current(db, study.id, document_type_code, company_id=company_id)
    if previous is not None:
        # Cleared before the new row is added: the partial unique index allows
        # one current version per type, and inserting first would collide.
        previous.is_current = False
        db.flush()

    attachment = StudyAttachment(
        company_id=company_id,
        study_id=study.id,
        name=name or file.filename or f"{document_type_code}.{extension or 'bin'}",
        document_type_code=document_type_code,
        version_no=(previous.version_no + 1) if previous else 1,
        supersedes_id=previous.id if previous else None,
        is_current=True,
        backend=backend,
        storage_key=key,
        mime_type=file.content_type,
        size_bytes=size,
        uploaded_by_id=actor_id,
    )
    db.add(attachment)
    safe_flush(db)

    # Upload and supersession are one act; two notes would make it read like
    # somebody separately retired the old version.
    body = f"Document uploaded: {attachment.name} v{attachment.version_no}"
    if previous is not None:
        body += f"\nSupersedes v{previous.version_no}."
    if reason:
        body += f"\nReason: {reason}"
    chatter_log.log(
        db,
        company_id=company_id,
        res_id=attachment.study_id,
        actor_id=actor_id,
        body=body,
    )

    safe_commit(db)
    db.refresh(attachment)
    return attachment


def open_attachment(db: Session, attachment_id: UUID, *, company_id: UUID):
    """The stored bytes, for download.

    Superseded versions are downloadable too, deliberately: being able to read
    what the protocol used to say is the reason they are kept.
    """
    attachment = get_attachment(db, attachment_id, company_id=company_id)
    return attachment, open_stored(attachment.backend, attachment.storage_key)


def update_attachment(
    db: Session,
    attachment_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> StudyAttachment:
    """Rename or re-file a document. The bytes are not editable."""
    attachment = get_attachment(db, attachment_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    reason = payload.pop("reason", None)

    rejected = set(payload) - ATTACHMENT_WRITABLE
    if rejected:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "attachment.field_not_writable",
                "message": (
                    "These fields cannot be set directly: "
                    + ", ".join(sorted(rejected))
                    + ". Replacing a document means uploading a new version; the "
                    "review fields go through /review."
                ),
                "fields": sorted(rejected),
            },
        )

    if (
        "document_type_code" in payload
        and payload["document_type_code"] != attachment.document_type_code
        and attachment.is_current
        and _current(
            db,
            attachment.study_id,
            payload["document_type_code"],
            company_id=company_id,
        )
        is not None
    ):
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "attachment.type_already_current",
                "message": (
                    "That document type already has a current version on this "
                    "study. Upload this file as a new version of it instead."
                ),
            },
        )

    changes: dict[str, tuple] = {}
    for field, new in payload.items():
        old = getattr(attachment, field)
        if old != new:
            changes[field] = (old, new)
            setattr(attachment, field, new)

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=attachment.study_id,
        changes=changes,
        actor_id=actor_id,
        what=f"Document “{attachment.name}”",
        reason=reason,
    )
    safe_commit(db)
    db.refresh(attachment)
    return attachment


def review(
    db: Session,
    attachment_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID,
) -> StudyAttachment:
    """Record a costing review against a document.

    The reviewer and the date move with the flag because the database CHECK
    insists on it -- a review with no reviewer is a claim nobody made.
    """
    attachment = get_attachment(db, attachment_id, company_id=company_id)

    payload = data.model_dump(exclude_unset=True)
    rejected = set(payload) - REVIEW_WRITABLE
    if rejected:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "attachment.field_not_writable",
                "message": (
                    "These fields cannot be set here: " + ", ".join(sorted(rejected))
                ),
                "fields": sorted(rejected),
            },
        )

    changes: dict[str, tuple] = {
        "is_reviewed": (attachment.is_reviewed, True),
        "reviewed_by_id": (attachment.reviewed_by_id, actor_id),
    }
    attachment.is_reviewed = True
    attachment.reviewed_by_id = actor_id
    attachment.date_reviewed = payload.get("date_reviewed") or date_type.today()

    for field in ("outcome_of_review", "costing_value", "is_invoiced"):
        if field in payload:
            old = getattr(attachment, field)
            if old != payload[field]:
                changes[field] = (old, payload[field])
            setattr(attachment, field, payload[field])

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=attachment.study_id,
        changes=changes,
        actor_id=actor_id,
        what=f"Document “{attachment.name}” reviewed",
        reason=payload.get("outcome_of_review"),
        obj=attachment,
    )
    safe_commit(db)
    db.refresh(attachment)
    return attachment


def delete_attachment(
    db: Session,
    attachment_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str,
) -> None:
    """Delete a document, and its bytes.

    Only a version nothing supersedes -- deleting a middle link would leave the
    chain broken and the history unreadable, which is the one thing versioning
    exists to prevent. Deleting the current version promotes its predecessor,
    because a document type with a history but no current version is a state
    nobody can act on.
    """
    attachment = get_attachment(db, attachment_id, company_id=company_id)

    superseded_by = (
        scoped(db, StudyAttachment, company_id)
        .filter(StudyAttachment.supersedes_id == attachment.id)
        .first()
    )
    if superseded_by is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "attachment.superseded_by_another",
                "message": (
                    f"Version {superseded_by.version_no} was uploaded to replace "
                    "this one. Deleting it would break the history that explains "
                    "the replacement."
                ),
            },
        )

    if attachment.is_reviewed:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "attachment.reviewed",
                "message": (
                    "This document has been reviewed for costing. Its review is "
                    "part of the commercial record."
                ),
            },
        )

    predecessor = (
        db.query(StudyAttachment)
        .filter(
            StudyAttachment.id == attachment.supersedes_id,
            StudyAttachment.company_id == company_id,
        )
        .first()
        if attachment.supersedes_id
        else None
    )

    backend, key = attachment.backend, attachment.storage_key

    study_id = attachment.study_id
    body = f"Document deleted: {attachment.name} v{attachment.version_no}"
    if reason:
        body += f"\nReason: {reason}"
    if attachment.is_current and predecessor is not None:
        body += f"\nv{predecessor.version_no} is current again."
    chatter_log.log(
        db,
        company_id=company_id,
        res_id=study_id,
        actor_id=actor_id,
        body=body,
    )
    db.delete(attachment)
    db.flush()

    if attachment.is_current and predecessor is not None:
        predecessor.is_current = True

    safe_commit(db)
    # After the commit: a failed delete must not have already destroyed the
    # bytes, and an orphaned blob is a smaller problem than a row pointing at
    # nothing.
    delete_stored(backend, key)
