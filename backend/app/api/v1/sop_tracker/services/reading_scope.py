"""Keep readings inside the reader's current role.

A Reading is an obligation created under whatever role its owner held at the
time. Roles change: a Document Reader External becomes a Document Reader
Internal, and the external-facing SOPs they were legitimately assigned are
suddenly outside what they may read. Documents change too — switching a type
from external-facing to internal moves every document under it.

The obligation follows the new reality rather than outliving it. When a document
falls out of a reader's scope the reading is DEACTIVATED, which drops it from My
Readings and (because the row rule only ever consulted active readings) takes
the access with it. A chatter note on the document records the withdrawal, so a
compliance obligation is never dropped without a trace.

Deactivated, not deleted: the row is the audit trail of what was assigned and
whether it had been read, and the reading-group paths reactivate an existing row
rather than inserting a second one.
"""

import logging
from uuid import UUID

from sqlalchemy.orm import Session, joinedload

from api.v1.security_groups.models import SecurityGroup, UserGroup
from core.db import safe_commit

from ..models import Document, Reading, SopReadingStatus, SopVersion
from .documents import doc_in_role_scope
from .sop_chatter import sop_record, user_display_name

logger = logging.getLogger(__name__)

# How far the reader had got, for the withdrawal note (CB-17: labels, not codes).
_READ_STATUS_LABELS = {
    SopReadingStatus.unread: "Unread",
    SopReadingStatus.updated: "Updated — must be read",
    SopReadingStatus.read: "Read",
}


def users_in_scope_for(
    db: Session, *, pairs: set[tuple[UUID, UUID]]
) -> set[tuple[UUID, UUID]]:
    """Batch form of doc_in_role_scope for many (user_id, document_id) pairs.

    The compliance report and the per-document read-status grid each evaluate a
    whole page of DIFFERENT readers against DIFFERENT documents. Calling the
    single-row check per row is an N+1 over users, groups and invitations, so
    this resolves each input once and decides in Python:

      * one query for every reader's sop_tracker verbs
      * one for which of them are platform admins
      * one for the documents' is_internal
      * one for the external invitations that actually matter

    Returns the subset of `pairs` that are in scope.
    """
    from api.v1.users.models import User

    from ..models import Document, DocumentType, sop_document_external_users

    if not pairs:
        return set()

    user_ids = {u for u, _ in pairs}
    doc_ids = {d for _, d in pairs}

    admins = {
        row[0]
        for row in db.query(User.id)
        .filter(User.id.in_(user_ids), User.is_admin.is_(True))
        .all()
    }

    rights: dict[UUID, set[str]] = {uid: set() for uid in user_ids}
    for uid, perms in (
        db.query(UserGroup.user_id, SecurityGroup.permissions)
        .join(SecurityGroup, SecurityGroup.id == UserGroup.group_id)
        .filter(
            UserGroup.user_id.in_(user_ids),
            SecurityGroup.app_name == "sop_tracker",
        )
        .all()
    ):
        rights[uid].update(p.strip() for p in (perms or "").split(",") if p.strip())

    internal: dict[UUID, bool | None] = {}
    for did, is_internal in (
        db.query(Document.id, DocumentType.is_internal)
        .outerjoin(DocumentType, DocumentType.id == Document.type_id)
        .filter(Document.id.in_(doc_ids))
        .all()
    ):
        internal[did] = is_internal

    # Only needed for readers who actually rely on an invitation.
    external_readers = {
        uid for uid in user_ids if "read_external" in rights.get(uid, set())
    }
    invited: set[tuple[UUID, UUID]] = set()
    if external_readers:
        invited = {
            (row[1], row[0])
            for row in db.query(
                sop_document_external_users.c.document_id,
                sop_document_external_users.c.user_id,
            )
            .filter(
                sop_document_external_users.c.document_id.in_(doc_ids),
                sop_document_external_users.c.user_id.in_(external_readers),
            )
            .all()
        }

    in_scope: set[tuple[UUID, UUID]] = set()
    for uid, did in pairs:
        if uid in admins:
            in_scope.add((uid, did))
            continue
        r = rights.get(uid, set())
        if "read" in r:
            in_scope.add((uid, did))
            continue
        is_internal = internal.get(did)
        if "read_internal_only" in r and is_internal is True:
            in_scope.add((uid, did))
            continue
        if "read_external" in r and is_internal is False and (uid, did) in invited:
            in_scope.add((uid, did))
    return in_scope


def _withdraw(db: Session, *, reading: Reading, doc: Document, reason: str) -> None:
    """Deactivate one reading and record why on the document's thread."""
    from api.v1.users.models import User

    reading.active = False

    reader = db.query(User).filter(User.id == reading.user_id).first()
    rev = (
        db.query(SopVersion.rev_number)
        .filter(SopVersion.id == reading.version_id)
        .scalar()
    )
    # Addressed to the document owner: the reader losing access can no longer
    # open this thread, so notifying them here would go nowhere. The owner is
    # the one who needs to know their reader pool changed.
    sop_record(
        db,
        res_model="sop_documents",
        res_id=doc.id,
        company_id=doc.company_id,
        subject=f"Reading withdrawn: {doc.name}",
        body=(
            f"Reader: {user_display_name(reader)}"
            f"{f' (Rev {rev})' if rev is not None else ''}. "
            f"Status when withdrawn: "
            f"{_READ_STATUS_LABELS.get(reading.read_status, reading.read_status)}.\n"
            f"{reason}"
        ),
        mention=[doc.owner_id] if doc.owner_id else (),
    )


def reconcile_readings_for_user(db: Session, *, user_id: UUID) -> int:
    """Withdraw this user's readings for documents their role can no longer see.

    Called after a user's security groups change. Returns how many were
    withdrawn.
    """
    rows = (
        db.query(Reading, Document)
        .join(Document, Document.id == Reading.document_id)
        # Document is an entity in this query, so its type loads eagerly here.
        # (Reading has no `document` relationship — only the FK column.)
        .options(joinedload(Document.type))
        .filter(Reading.user_id == user_id, Reading.active.is_(True))
        .all()
    )
    withdrawn = 0
    for reading, doc in rows:
        if doc_in_role_scope(db, doc=doc, user_id=user_id):
            continue
        _withdraw(
            db,
            reading=reading,
            doc=doc,
            reason=(
                "Withdrawn automatically: the assigned reader's SOP role no "
                "longer covers this document."
            ),
        )
        withdrawn += 1

    if withdrawn:
        safe_commit(db)
    return withdrawn


def reconcile_readings_for_document(db: Session, *, document_id: UUID) -> int:
    """Withdraw readings on this document from anyone whose role no longer
    covers it.

    Called after a document's TYPE changes — flipping `is_internal` moves the
    document across the internal/external line under readers who never moved.
    """
    doc = (
        db.query(Document)
        .options(joinedload(Document.type))
        .filter(Document.id == document_id)
        .first()
    )
    if doc is None:
        return 0

    readings = (
        db.query(Reading)
        .filter(Reading.document_id == doc.id, Reading.active.is_(True))
        .all()
    )
    withdrawn = 0
    for reading in readings:
        if doc_in_role_scope(db, doc=doc, user_id=reading.user_id):
            continue
        _withdraw(
            db,
            reading=reading,
            doc=doc,
            reason=(
                "Withdrawn automatically: this document's type changed and the "
                "assigned reader's SOP role no longer covers it."
            ),
        )
        withdrawn += 1

    if withdrawn:
        safe_commit(db)
    return withdrawn


def reconcile_readings_for_document_type(db: Session, *, type_id: UUID) -> int:
    """Every document under a type whose `is_internal` just changed."""
    ids = [
        row[0]
        for row in db.query(Document.id).filter(Document.type_id == type_id).all()
    ]
    return sum(reconcile_readings_for_document(db, document_id=i) for i in ids)


def reconcile_user_readings_safely(db: Session, user_id: UUID) -> None:
    """Fire-and-forget wrapper for the group-change path.

    Changing someone's groups must not fail because a SOP reconciliation did.
    The reads are defensive anyway — list_readings_for_me filters out-of-scope
    rows regardless, so the worst case of a swallowed error is a stale row in a
    compliance report until the next reconcile.
    """
    try:
        reconcile_readings_for_user(db, user_id=user_id)
    except Exception:  # pragma: no cover - defensive
        logger.exception("SOP reading reconciliation failed for user %s", user_id)
