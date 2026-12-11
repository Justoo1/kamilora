import html as html_lib
import re
from datetime import UTC, date, datetime, time, timedelta
from difflib import SequenceMatcher
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import asc, desc, func, nulls_last
from sqlalchemy.orm import Session

from api.v1.users.models import User
from core.config import config
from core.db import safe_commit
from core.validators import company_zone, field_error

from ..models import (
    Document,
    Procedure,
    Signature,
    SignatureKind,
    SopVersion,
    SopVersionDuration,
    SopVersionState,
)
from ..schemas import VersionCreate, VersionUpdate
from .attachments import carry_forward as carry_forward_attachments
from .pin import verify_user_pin
from .procedures import copy_procedures
from .sop_chatter import sop_record, user_display_name


def _load_document_for_version_create(
    db: Session, document_id: UUID, company_id: UUID, current_user_id: UUID
) -> Document:
    doc = (
        db.query(Document)
        .filter(Document.id == document_id, Document.company_id == company_id)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    # Row rule, not just the tenant. This was tenant-scoped only, which was
    # harmless while `submit` implied broad `read` — the scoped readers now hold
    # `submit` too, and without this one of them could revise any document in
    # the tenant by id, including internal ones they cannot even open.
    from .documents import document_visible_to_user

    if not document_visible_to_user(db, document_id=doc.id, user_id=current_user_id):
        raise HTTPException(status_code=404, detail="Document not found")
    if not doc.active:
        raise HTTPException(status_code=422, detail="Document is archived")
    if not doc.can_modify:
        raise HTTPException(
            status_code=422,
            detail="Another version is in flight; complete or reject it before creating a new one",
        )
    return doc


REASON_FOR_CHANGE_REQUIRED = "Reason for Change is required."


def _latest_version(db: Session, document_id: UUID) -> SopVersion | None:
    return (
        db.query(SopVersion)
        .filter(SopVersion.document_id == document_id)
        .order_by(SopVersion.created_at.desc())
        .first()
    )


def create_version(
    db: Session,
    *,
    document_id: UUID,
    payload: VersionCreate,
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    doc = _load_document_for_version_create(
        db, document_id, company_id, current_user_id
    )
    prev = _latest_version(db, document_id)
    # A revision has to say why it exists; the first version has nothing to
    # explain a change from (approve fills in "Original" for it).
    reason_for_change = (payload.reason_for_change or "").strip() or None
    if prev is not None and reason_for_change is None:
        raise field_error("reason_for_change", REASON_FOR_CHANGE_REQUIRED)

    version = SopVersion(
        company_id=company_id,
        document_id=doc.id,
        state=SopVersionState.draft,
        owner_id=current_user_id,
        document_owner_id=doc.owner_id,
        # A draft under construction is not locked; approval is what freezes it.
        locked=False,
        # rev_number stays at prev's value until approve increments it.
        rev_number=prev.rev_number if prev else 0,
        revision_count=prev.revision_count if prev else 0,
        reason_for_change=reason_for_change,
        content=payload.content,
        definitions=payload.definitions,
        safety=payload.safety,
        equipment_and_materials=payload.equipment_and_materials,
        references=payload.references,
        attachments_appendices=payload.attachments_appendices,
    )
    db.add(version)
    db.flush()  # so version.id is available for the notify() below if needed

    carried_files: list[str] = []
    if prev is not None:
        copy_procedures(
            db,
            prev_version_id=prev.id,
            new_version_id=version.id,
            company_id=company_id,
        )
        # Odoo's copy_procedures carried attachment_ids forward too.
        carried_files = carry_forward_attachments(
            db,
            prev_version_id=prev.id,
            new_version_id=version.id,
            company_id=company_id,
        )

    doc.can_modify = False

    sop_record(
        db,
        res_model="sop_versions",
        res_id=version.id,
        company_id=company_id,
        subject=f"New version drafted: {doc.name}",
        body=reason_for_change,
        mention=[doc.owner_id],
        author_id=current_user_id,
    )
    if carried_files:
        # On the document thread, next to the per-file add/remove entries, so
        # the history of a revision's files reads from one place.
        sop_record(
            db,
            res_model="sop_documents",
            res_id=doc.id,
            company_id=company_id,
            author_id=current_user_id,
            subject="New revision started with the previous revision's files",
            body="\n".join(carried_files),
        )

    safe_commit(db)
    db.refresh(version)
    return version


def _load_version_for_transition(
    db: Session, version_id: UUID, company_id: UUID
) -> SopVersion:
    version = (
        db.query(SopVersion)
        .filter(
            SopVersion.id == version_id,
            SopVersion.company_id == company_id,
        )
        .first()
    )
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    return version


def _require_doc_owner_or_admin(
    db: Session,
    *,
    version: SopVersion,
    current_user_id: UUID,
    action: str,
) -> Document:
    """Owner-based custodial guard: only the OWNER of the version's parent
    document (or a platform admin) may perform the action — locking and
    unlocking a version. Deciding a version (approve / reject) is not this
    rule; it belongs to the approve right alone.
    Returns the loaded Document for reuse; raises 403 otherwise.
    """
    doc = db.query(Document).filter(Document.id == version.document_id).first()
    user = db.query(User).filter(User.id == current_user_id).first()
    if (user is not None and user.is_admin) or (
        doc is not None and doc.owner_id == current_user_id
    ):
        return doc
    raise HTTPException(
        status_code=403,
        detail=f"Only the document owner may {action}",
    )


def _deciders_for(db: Session, *, doc: Document | None, company_id: UUID) -> list[UUID]:
    """Who may decide this version: every holder of `approve` (SOP Approver,
    or a platform admin).

    Mirrors approve_version and reject_version — the notification audience and
    the permission check have to be the same set, or the role that can act is
    not the role that gets told. Owning the document is not in it: the owner
    signs as author and decides nothing (validation TS2-5).
    """
    from .rights import users_with_sop_right

    return users_with_sop_right(db, company_id=company_id, right="approve")


def submit_version(
    db: Session,
    *,
    version_id: UUID,
    payload,
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    version = _load_version_for_transition(db, version_id, company_id)

    if version.state != SopVersionState.draft:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot submit version in state '{version.state.value}'",
        )
    if version.owner_id != current_user_id:
        raise HTTPException(
            status_code=403,
            detail="Only the version owner may submit it",
        )

    verify_user_pin(db, current_user_id, payload.pin)

    doc = db.query(Document).filter(Document.id == version.document_id).first()
    doc_name = doc.name if doc else f"version {version.id}"
    submitter_owns_document = (
        _version_document_owner_id(version, doc) == current_user_id
    )

    version.is_rejected = False
    version.reason_for_reject = None
    version.can_edit = False

    if not submitter_owns_document:
        # The author signature is the document owner's (Nii, 2026-11-11: the
        # submitter submits, the document owner signs, an approver approves).
        # The submitter confirms with the PIN only, so a version never holds
        # two author signatures.
        _send_to_owner_for_signature(
            db,
            version=version,
            doc=doc,
            doc_name=doc_name,
            company_id=company_id,
            current_user_id=current_user_id,
            resubmitted=False,
        )
        safe_commit(db)
        db.refresh(version)
        return version

    if not payload.signature_image:
        raise field_error("signature_image", "Signature is required.")
    _store_author_signature(
        db,
        version=version,
        company_id=company_id,
        image=payload.signature_image,
        signer_id=current_user_id,
    )
    version.document_owner_id = current_user_id
    _send_on_after_author_signature(
        db,
        version=version,
        doc=doc,
        doc_name=doc_name,
        company_id=company_id,
        current_user_id=current_user_id,
        verb="submitted",
    )

    safe_commit(db)
    db.refresh(version)
    return version


def _version_document_owner_id(
    version: SopVersion, doc: Document | None
) -> UUID | None:
    """Who signs this version as author: the document owner recorded on the
    version (set when it was created, changed with Update Document Owner),
    else the document's own owner for a row nothing has stamped."""
    if version.document_owner_id is not None:
        return version.document_owner_id
    return doc.owner_id if doc is not None else None


def _store_author_signature(
    db: Session, *, version: SopVersion, company_id: UUID, image: str, signer_id: UUID
) -> None:
    """One author signature per version: a later signing replaces the image,
    the signer and the date."""
    existing = (
        db.query(Signature)
        .filter(
            Signature.version_id == version.id,
            Signature.kind == SignatureKind.submitter,
        )
        .first()
    )
    if existing is None:
        db.add(
            Signature(
                company_id=company_id,
                version_id=version.id,
                kind=SignatureKind.submitter,
                image_base64=image,
                signed_by_user_id=signer_id,
            )
        )
    else:
        existing.image_base64 = image
        existing.signed_by_user_id = signer_id
        existing.signed_at = func.now()


def _send_to_owner_for_signature(
    db: Session,
    *,
    version: SopVersion,
    doc: Document | None,
    doc_name: str,
    company_id: UUID,
    current_user_id: UUID,
    resubmitted: bool,
) -> None:
    """Park the version for the document owner's author signature and tell
    them. An author signature from an earlier round was made over content
    that has since changed hands, so it goes: the owner signs what is in
    front of them now."""
    db.query(Signature).filter(
        Signature.version_id == version.id,
        Signature.kind == SignatureKind.submitter,
    ).delete()
    version.state = SopVersionState.awaiting_owner
    signer_id = _version_document_owner_id(version, doc)
    version.document_owner_id = signer_id
    sop_record(
        db,
        res_model="sop_versions",
        res_id=version.id,
        company_id=company_id,
        subject=(
            f"Version {'re-submitted' if resubmitted else 'submitted'}, "
            f"awaiting your signature: {doc_name}"
        ),
        mention=[signer_id] if signer_id else [],
        author_id=current_user_id,
    )


def _send_on_after_author_signature(
    db: Session,
    *,
    version: SopVersion,
    doc: Document | None,
    doc_name: str,
    company_id: UUID,
    current_user_id: UUID,
    verb: str,
) -> None:
    """The author signature is on: to review where this region has the
    reviewer step, else to the approval queue."""
    if config.FEATURE_SOP_REVIEWER:
        from .rights import users_with_sop_right

        # This region requires reviewer sign-off before a version reaches
        # `inqueue`. Notify reviewers now; deciders only hear about it once
        # review_version() moves it into `inqueue`.
        version.state = SopVersionState.in_review
        subject = f"Version {verb} for review: {doc_name}"
        mention = users_with_sop_right(db, company_id=company_id, right="review")
    else:
        version.state = SopVersionState.inqueue
        subject = f"Version {verb} for approval: {doc_name}"
        # Everyone who can actually decide this. Without the approvers here
        # the SOP Approver add-on is technically able and practically useless:
        # nothing would ever tell them a version is waiting, so they would
        # have to browse the corpus looking for `inqueue`. chatter drops the
        # author from the fan-out, so a signer who also holds `approve` is
        # not pinged about their own signing.
        mention = _deciders_for(db, doc=doc, company_id=company_id)

    signer = db.query(User).filter(User.id == current_user_id).first()
    sop_record(
        db,
        res_model="sop_versions",
        res_id=version.id,
        company_id=company_id,
        subject=subject,
        body=(
            f"Rev {version.rev_number} of '{doc_name}' signed as author by "
            f"{user_display_name(signer)}."
        ),
        mention=mention,
        author_id=current_user_id,
    )


def owner_sign_version(
    db: Session,
    *,
    version_id: UUID,
    payload,  # OwnerSignVersionRequest
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    """The document owner signs a version someone else submitted: theirs is
    the author signature ("Prepared by"). Only the document's owner may, not
    an administrator standing in: a signature is the signer's own."""
    version = _load_version_for_transition(db, version_id, company_id)

    if version.state != SopVersionState.awaiting_owner:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot sign version in state '{version.state.value}'",
        )
    doc = db.query(Document).filter(Document.id == version.document_id).first()
    if _version_document_owner_id(version, doc) != current_user_id:
        raise HTTPException(
            status_code=403,
            detail="Only the document owner may sign this version",
        )

    verify_user_pin(db, current_user_id, payload.pin)

    _store_author_signature(
        db,
        version=version,
        company_id=company_id,
        image=payload.signature_image,
        signer_id=current_user_id,
    )
    version.document_owner_id = current_user_id
    _send_on_after_author_signature(
        db,
        version=version,
        doc=doc,
        doc_name=doc.name if doc else f"version {version.id}",
        company_id=company_id,
        current_user_id=current_user_id,
        verb="signed by its owner, submitted",
    )

    safe_commit(db)
    db.refresh(version)
    return version


def review_version(
    db: Session,
    *,
    version_id: UUID,
    payload,  # ReviewVersionRequest — annotated at controller call site
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    """Reviewer sign-off: moves a version from `in_review` to `inqueue`.

    Gated behind FEATURE_SOP_REVIEWER — 404s outright if the region hasn't
    turned the reviewer sub-feature on, even for a caller who happens to hold
    the `review` verb (e.g. a stale grant from before the flag was flipped
    off again). Pool-based like approve_version: any holder of `review` may
    sign off any version awaiting review, no per-document assignment.
    Review is sign-off only — a reviewer cannot reject; see reject_version.
    """
    if not config.FEATURE_SOP_REVIEWER:
        raise HTTPException(
            status_code=404,
            detail="The reviewer feature is not enabled for this region",
        )

    version = _load_version_for_transition(db, version_id, company_id)

    if version.state != SopVersionState.in_review:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot review version in state '{version.state.value}'",
        )

    verify_user_pin(db, current_user_id, payload.pin)

    existing = (
        db.query(Signature)
        .filter(
            Signature.version_id == version.id,
            Signature.kind == SignatureKind.reviewer,
        )
        .first()
    )
    if existing is None:
        db.add(
            Signature(
                company_id=company_id,
                version_id=version.id,
                kind=SignatureKind.reviewer,
                image_base64=payload.signature_image,
                signed_by_user_id=current_user_id,
            )
        )
    else:
        existing.image_base64 = payload.signature_image
        existing.signed_by_user_id = current_user_id

    version.state = SopVersionState.inqueue

    doc = db.query(Document).filter(Document.id == version.document_id).first()
    doc_name = doc.name if doc else f"version {version.id}"
    # Deciders first hear about this version now that review is done — not
    # at submit time, so an approver never has to guess whether review has
    # already happened.
    sop_record(
        db,
        res_model="sop_versions",
        res_id=version.id,
        company_id=company_id,
        subject=f"Version reviewed, awaiting approval: {doc_name}",
        mention=_deciders_for(db, doc=doc, company_id=company_id),
        author_id=current_user_id,
    )

    safe_commit(db)
    db.refresh(version)
    return version


# A version can be rejected while it's awaiting review or awaiting approval —
# an approver may reject at either stage (review is sign-off only; a
# reviewer cannot reject). `in_review` is only ever reached when
# FEATURE_SOP_REVIEWER is on, so including it here is a no-op otherwise.
_REJECTABLE_STATES = {
    SopVersionState.inqueue,
    SopVersionState.in_review,
    # The document owner sends it back instead of signing it.
    SopVersionState.awaiting_owner,
}


def reject_version(
    db: Session,
    *,
    version_id: UUID,
    reason: str,
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    version = _load_version_for_transition(db, version_id, company_id)

    if version.state not in _REJECTABLE_STATES:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot reject version in state '{version.state.value}'",
        )

    # Rejecting is a decision, and deciding belongs to the approve right
    # (SOP Approver, or a platform admin), exactly as approving does. Owning
    # the document is not enough: the owner signs as author, and an author
    # rejecting their own submission put a rejection on the record that no
    # reviewer made (validation TS2-5). An approver may reject at either the
    # review or the approval stage — review is sign-off only, a reviewer has
    # no reject power of their own. The one exception is the person asked to
    # sign a version as its document owner, who may send it back instead of
    # signing; that happens before it is submitted for a decision.
    asked_to_sign = (
        version.state == SopVersionState.awaiting_owner
        and version.document_owner_id == current_user_id
    )
    if not asked_to_sign:
        from .rights import has_sop_right

        if not has_sop_right(db, current_user_id, "approve"):
            raise HTTPException(
                status_code=403,
                detail="Only a SOP Approver may reject this version",
            )

    version.state = SopVersionState.rejected
    version.reason_for_reject = reason
    version.is_rejected = True
    version.is_master_reject = False
    version.approver_id = None
    version.can_edit = False
    # Submitter signature row stays — see SOP-205 design note. The version
    # remembers who signed it last; resubmit re-uses the existing signature
    # without requiring re-sign. Reject is an audit event, not a destructive one.
    #
    # The reviewer sign-off, if any, does NOT stay: rejection means the
    # content is changing, so a reviewer's sign-off on the pre-reject content
    # must not silently carry over to the resubmission. Deleting it forces a
    # fresh review on the next submit -> in_review cycle.
    db.query(Signature).filter(
        Signature.version_id == version.id,
        Signature.kind == SignatureKind.reviewer,
    ).delete()

    doc = db.query(Document).filter(Document.id == version.document_id).first()
    doc_name = doc.name if doc else f"version {version.id}"

    sop_record(
        db,
        res_model="sop_versions",
        res_id=version.id,
        company_id=company_id,
        subject=f"Your version was rejected: {doc_name}",
        body=reason,
        mention=[version.owner_id],
        author_id=current_user_id,
    )

    safe_commit(db)
    db.refresh(version)
    return version


def resubmit_version(
    db: Session,
    *,
    version_id: UUID,
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    version = _load_version_for_transition(db, version_id, company_id)

    if version.state != SopVersionState.rejected:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot resubmit version in state '{version.state.value}'",
        )
    if version.owner_id != current_user_id:
        raise HTTPException(
            status_code=403,
            detail="Only the version owner may resubmit it",
        )

    version.is_rejected = False
    version.reason_for_reject = None
    version.can_edit = False

    doc = db.query(Document).filter(Document.id == version.document_id).first()
    doc_name = doc.name if doc else f"version {version.id}"

    # A document owner resubmitting their own version keeps the author
    # signature they already made (SOP-205: resubmit does not re-sign).
    # Anyone else's resubmission, or one with no author signature on it,
    # goes to the document owner to sign, as a first submission does.
    owner_already_signed = (
        _version_document_owner_id(version, doc) == current_user_id
        and db.query(Signature)
        .filter(
            Signature.version_id == version.id,
            Signature.kind == SignatureKind.submitter,
            Signature.signed_by_user_id == current_user_id,
        )
        .first()
        is not None
    )
    if owner_already_signed:
        # Reject cleared the prior reviewer sign-off, so a resubmission goes
        # through review again, not straight back to `inqueue`.
        _send_on_after_author_signature(
            db,
            version=version,
            doc=doc,
            doc_name=doc_name,
            company_id=company_id,
            current_user_id=current_user_id,
            verb="re-submitted",
        )
    else:
        _send_to_owner_for_signature(
            db,
            version=version,
            doc=doc,
            doc_name=doc_name,
            company_id=company_id,
            current_user_id=current_user_id,
            resubmitted=True,
        )

    safe_commit(db)
    db.refresh(version)
    return version


def approve_version(
    db: Session,
    *,
    version_id: UUID,
    payload,  # ApproveVersionRequest — annotated at controller call site
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    version = _load_version_for_transition(db, version_id, company_id)

    if version.state != SopVersionState.inqueue:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot approve version in state '{version.state.value}'",
        )

    submitter_sig = (
        db.query(Signature)
        .filter(
            Signature.version_id == version.id,
            Signature.kind == SignatureKind.submitter,
        )
        .first()
    )
    if submitter_sig is None:
        raise HTTPException(
            status_code=422,
            detail="Cannot approve a version that has not been signed by its submitter",
        )

    # Approval belongs to the approve right (SOP Approver, or a platform
    # admin), as in Odoo's group-based approval. Owning the document is not
    # enough since the owner signs as author; an owner who also holds the
    # right may approve what they signed (Nii, 2026-11-11).
    from .rights import has_sop_right

    if not has_sop_right(db, current_user_id, "approve"):
        raise HTTPException(
            status_code=403,
            detail="Only a SOP Approver may approve this version",
        )

    verify_user_pin(db, current_user_id, payload.pin)

    # Approver signature row. UNIQUE(version_id, kind) protects against double-signing.
    existing = (
        db.query(Signature)
        .filter(
            Signature.version_id == version.id,
            Signature.kind == SignatureKind.approver,
        )
        .first()
    )
    if existing is None:
        db.add(
            Signature(
                company_id=company_id,
                version_id=version.id,
                kind=SignatureKind.approver,
                image_base64=payload.signature_image,
                signed_by_user_id=current_user_id,
            )
        )
    else:
        existing.image_base64 = payload.signature_image
        existing.signed_by_user_id = current_user_id

    now = datetime.now(UTC)
    version.state = SopVersionState.approved
    version.approver_id = current_user_id
    version.datetime_approved = now
    version.date_effective = now + timedelta(days=14)
    version.revision_count = version.revision_count + 1
    version.rev_number = version.rev_number + 1
    version.duration = SopVersionDuration.new
    # Approval freezes the revision permanently: `approved` is not in
    # _EDIT_ENTERABLE_STATES, so a correction means a new revision. `locked`
    # records that freeze; it is not what enforces it.
    version.locked = True
    version.can_edit = False

    # Mark prior approved version (if any) as old.
    prev_approved = (
        db.query(SopVersion)
        .filter(
            SopVersion.document_id == version.document_id,
            SopVersion.id != version.id,
            SopVersion.state == SopVersionState.approved,
            SopVersion.duration == SopVersionDuration.new,
        )
        .first()
    )
    if prev_approved is not None:
        prev_approved.duration = SopVersionDuration.old

    # If this is the very first approved version, write the "Original" placeholder
    # into reason_for_change (port of Odoo's mark_approved:721).
    if version.rev_number == 1 and not version.reason_for_change:
        version.reason_for_change = "Original"

    # Flip the parent document back to modifiable now that the in-flight version is approved.
    doc = db.query(Document).filter(Document.id == version.document_id).first()
    if doc is not None:
        doc.can_modify = True

    # Notify the version owner.
    approver = db.query(User).filter(User.id == current_user_id).first()
    sop_record(
        db,
        res_model="sop_versions",
        res_id=version.id,
        company_id=company_id,
        subject=f"Your version was approved: {doc.name if doc else version.id}",
        body=(
            f"Approved and signed as Rev {version.rev_number} by "
            f"{user_display_name(approver)}. Effective "
            f"{_local_day(version.date_effective, company_zone(db, company_id))}."
        ),
        mention=[version.owner_id],
        author_id=current_user_id,
    )

    # Fan out reading records to every employee in every reading group attached
    # to this document. Synchronous — atomic with the approval transition.
    from .readings import create_readings_for_approved_version

    reading_summary = create_readings_for_approved_version(db, version=version)
    # reading_summary contains {readings_created, readers_notified} for logging /
    # future audit hooks — not surfaced to the API response in Sprint 4.
    _ = reading_summary

    safe_commit(db)
    db.refresh(version)
    return version


# Approval is terminal. An approved revision is the signed record — correcting it
# means issuing a new revision, not reopening the old one, which is why
# approve_version flips doc.can_modify back to True and create_version carries the
# procedures forward. Draft and rejected are the only revisions still in progress.
_EDIT_ENTERABLE_STATES = {
    SopVersionState.draft,
    SopVersionState.rejected,
}


def _is_admin_in_sop_tracker(db: Session, user_id: UUID) -> bool:
    """The override that lets a non-owner act on someone else's version.

    Was the Version Admin group; now the Document Admin tier (plus platform
    admins). Nobody inherits this automatically — the collapse migration sends
    every retired-group member to Document User, so an old Version Admin has to
    be re-granted Document Admin deliberately.
    """
    from .rights import is_sop_administrator

    return is_sop_administrator(db, user_id)


# Content is editable only while the version is being worked on — a draft, or
# explicitly put into edit mode (mirrors Odoo, where the modification-request
# form fields are writable in draft/edit). Approved/in-queue content is frozen.
_CONTENT_EDITABLE_STATES = {
    SopVersionState.draft,
    SopVersionState.edit,
}


def update_version(
    db: Session,
    *,
    version_id: UUID,
    payload: VersionUpdate,
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    """Patch the content sections of a draft / in-edit version. Owner-or-admin
    only; partial (omitted fields untouched)."""
    version = _load_version_for_transition(db, version_id, company_id)

    if version.state not in _CONTENT_EDITABLE_STATES:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot edit version content in state '{version.state.value}'",
        )

    if version.owner_id != current_user_id and not _is_admin_in_sop_tracker(
        db, current_user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="Only the version owner or an admin may edit it",
        )

    data = payload.model_dump(exclude_unset=True)
    if "reason_for_change" in data:
        data["reason_for_change"] = (data["reason_for_change"] or "").strip() or None
        if data["reason_for_change"] is None and _is_revision(db, version):
            raise field_error("reason_for_change", REASON_FOR_CHANGE_REQUIRED)
    for field, value in data.items():
        setattr(version, field, value)

    safe_commit(db)
    db.refresh(version)
    return version


def _is_revision(db: Session, version: SopVersion) -> bool:
    """True when an earlier version of the same document exists, i.e. this
    one revises something and so needs a reason for change."""
    return (
        db.query(SopVersion.id)
        .filter(
            SopVersion.document_id == version.document_id,
            SopVersion.id != version.id,
            SopVersion.created_at < version.created_at,
        )
        .first()
        is not None
    )


def get_version_signatures(
    db: Session, *, version_id: UUID, company_id: UUID
) -> list[Signature]:
    """Return the signature rows (submitter / approver) for a version, scoped
    to the tenant. 404 if the version doesn't exist in this company."""
    _load_version_for_transition(db, version_id, company_id)  # tenant 404 guard
    return (
        db.query(Signature)
        .filter(Signature.version_id == version_id)
        .order_by(Signature.created_at.asc())
        .all()
    )


def enter_edit_mode(
    db: Session,
    *,
    version_id: UUID,
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    version = _load_version_for_transition(db, version_id, company_id)

    if version.state not in _EDIT_ENTERABLE_STATES:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot enter edit mode from state '{version.state.value}'",
        )

    # Approved revisions no longer reach this point at all, so this guard is not
    # what keeps an approval final — the state check above is. It remains because
    # lock_version can still freeze a draft or rejected revision on purpose, and
    # unlock_version is the matching way back out.
    if version.locked:
        raise HTTPException(
            status_code=409,
            detail="Version is locked. Unlock it before entering edit mode.",
        )

    if version.owner_id != current_user_id and not _is_admin_in_sop_tracker(
        db, current_user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="Only the version owner or an admin may enter edit mode",
        )

    version.prior_state = version.state
    version.state = SopVersionState.edit
    version.can_edit = True

    safe_commit(db)
    db.refresh(version)
    return version


def exit_edit_mode(
    db: Session,
    *,
    version_id: UUID,
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    version = _load_version_for_transition(db, version_id, company_id)

    if version.state != SopVersionState.edit:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot exit edit mode from state '{version.state.value}'",
        )

    if version.owner_id != current_user_id and not _is_admin_in_sop_tracker(
        db, current_user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="Only the version owner or an admin may exit edit mode",
        )

    restored = version.prior_state or SopVersionState.draft
    version.state = restored
    version.prior_state = None

    safe_commit(db)
    db.refresh(version)
    return version


def unlock_version(
    db: Session,
    *,
    version_id: UUID,
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    """Clear the lock on a revision that lock_version froze.

    Governed by the document owner rather than a permission verb, to match
    lock_version. Note this does not reopen an approved revision for editing —
    `approved` is not edit-enterable regardless of the lock; issue a new revision
    instead. No UI calls this today; it is kept for API use.
    """
    version = _load_version_for_transition(db, version_id, company_id)

    if not version.locked:
        raise HTTPException(
            status_code=409,
            detail="Version is already unlocked",
        )

    doc = _require_doc_owner_or_admin(
        db,
        version=version,
        current_user_id=current_user_id,
        action="unlock this version",
    )

    version.locked = False
    version.can_edit = True

    doc_name = doc.name if doc else f"version {version.id}"
    sop_record(
        db,
        res_model="sop_versions",
        res_id=version.id,
        company_id=company_id,
        subject=f"Version unlocked: {doc_name}",
        body=f"Rev {version.rev_number} was unlocked and can now be edited.",
        mention=[version.owner_id],
        author_id=current_user_id,
    )

    safe_commit(db)
    db.refresh(version)
    return version


def lock_version(
    db: Session,
    *,
    version_id: UUID,
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    """Re-freeze a revision that was unlocked for correction."""
    version = _load_version_for_transition(db, version_id, company_id)

    if version.locked:
        raise HTTPException(
            status_code=409,
            detail="Version is already locked",
        )

    if version.state == SopVersionState.edit:
        raise HTTPException(
            status_code=409,
            detail="Version is in edit mode. Exit edit mode before locking it.",
        )

    doc = _require_doc_owner_or_admin(
        db,
        version=version,
        current_user_id=current_user_id,
        action="lock this version",
    )

    version.locked = True
    version.can_edit = False

    doc_name = doc.name if doc else f"version {version.id}"
    sop_record(
        db,
        res_model="sop_versions",
        res_id=version.id,
        company_id=company_id,
        subject=f"Version locked: {doc_name}",
        body=f"Rev {version.rev_number} was locked and is now read-only.",
        mention=[version.owner_id],
        author_id=current_user_id,
    )

    safe_commit(db)
    db.refresh(version)
    return version


def set_version_effective_date(
    db: Session,
    *,
    version_id: UUID,
    company_id: UUID,
    date_effective: datetime | date,
    current_user_id: UUID,
) -> SopVersion:
    """Admin override of an approved version's effective date.

    Exists for two reasons: correcting a mis-set date, and letting a SOP
    Administrator move the date backward/forward to test or force the
    14-day grace period (see approve_version) without waiting on a clock.
    Gated at the router by the `delete` verb — the same "most privileged"
    tier reset_document_revision_count uses — so no owner check here.
    """
    version = _load_version_for_transition(db, version_id, company_id)

    if version.state != SopVersionState.approved:
        raise HTTPException(
            status_code=409,
            detail="Only an approved version has an effective date",
        )

    zone = company_zone(db, company_id)
    if not isinstance(date_effective, datetime):
        # A picked day takes effect when that day starts where the company
        # is. Read as UTC midnight it was the evening before in Kansas, so
        # the page showed one day early (validation TS3-15).
        date_effective = datetime.combine(date_effective, time.min, tzinfo=zone)

    previous = version.date_effective
    version.date_effective = date_effective
    version.is_effective = date_effective <= datetime.now(UTC)

    doc = db.query(Document).filter(Document.id == version.document_id).first()
    doc_name = doc.name if doc else f"version {version.id}"
    previous_label = _local_day(previous, zone) if previous else "unset"
    new_label = _local_day(date_effective, zone)
    sop_record(
        db,
        res_model="sop_versions",
        res_id=version.id,
        company_id=company_id,
        subject=f"Effective date changed: {doc_name}",
        body=(
            f"Rev {version.rev_number} of '{doc_name}' effective date changed "
            f"from {previous_label} to {new_label}."
        ),
        mention=[version.owner_id],
        author_id=current_user_id,
    )

    safe_commit(db)
    db.refresh(version)
    return version


def _local_day(value: datetime, zone) -> str:
    """``value``'s calendar day in the company's time zone (naive = UTC)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(zone).strftime("%Y-%m-%d")


# An approved revision's owner is the author of record on a signed document.
# Reassignment exists so in-flight work survives someone leaving, not so history
# can be rewritten after the fact.
_OWNER_REASSIGNABLE_STATES = {
    SopVersionState.draft,
    SopVersionState.awaiting_owner,
    SopVersionState.in_review,
    SopVersionState.inqueue,
    SopVersionState.rejected,
    SopVersionState.edit,
}


def reassign_version_owner(
    db: Session,
    *,
    version_id: UUID,
    new_owner_id: UUID,
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    """Hand a modification request to a different author.

    The version owner is the only user who may submit, edit or resubmit it, so
    without this an in-flight revision whose author leaves the company is stuck
    with nobody able to move it. Distinct from Document.owner_id, which is
    reassigned through update_document.
    """
    from .documents import _validate_owner_in_tenant

    version = _load_version_for_transition(db, version_id, company_id)

    if version.state not in _OWNER_REASSIGNABLE_STATES:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot reassign the owner of a version in state "
                f"'{version.state.value}' — its author is part of the signed record"
            ),
        )

    _validate_owner_in_tenant(db, new_owner_id, company_id)

    # The outgoing author may hand the work on; so may the document owner, who
    # is accountable for the document, and platform admins, who cover the case
    # where the author's account is already gone.
    doc = db.query(Document).filter(Document.id == version.document_id).first()
    is_current_owner = version.owner_id == current_user_id
    is_doc_owner = doc is not None and doc.owner_id == current_user_id
    if not (
        is_current_owner
        or is_doc_owner
        or _is_admin_in_sop_tracker(db, current_user_id)
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "Only the version owner, the document owner or an admin "
                "may reassign this version"
            ),
        )

    if new_owner_id == version.owner_id:
        return version

    previous_owner = db.query(User).filter(User.id == version.owner_id).first()
    previous_name = user_display_name(previous_owner, fallback="the previous owner")
    new_owner = db.query(User).filter(User.id == new_owner_id).first()
    new_name = user_display_name(new_owner, fallback="the new owner")
    version.owner_id = new_owner_id

    doc_name = doc.name if doc else f"version {version.id}"
    # Notify before the commit: post_message commits internally, so the transfer
    # and its notification persist together (the update_document pattern).
    sop_record(
        db,
        res_model="sop_versions",
        res_id=version.id,
        company_id=company_id,
        subject=f"Modification request transferred to you: {doc_name}",
        body=(
            f"Rev {version.rev_number} of '{doc_name}' owner changed from "
            f"{previous_name} to {new_name}."
        ),
        mention=[new_owner_id],
        author_id=current_user_id,
    )

    safe_commit(db)
    db.refresh(version)
    return version


def get_version(db: Session, *, version_id: UUID, company_id: UUID) -> SopVersion:
    version = (
        db.query(SopVersion)
        .filter(
            SopVersion.id == version_id,
            SopVersion.company_id == company_id,
        )
        .first()
    )
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    return version


_BLOCK_TAG_RE = re.compile(r"<(p|div|li|h[1-6]|br)\b[^>]*>", re.IGNORECASE)
_TABLE_ROW_TAG_RE = re.compile(r"<tr\b[^>]*>", re.IGNORECASE)
_TABLE_CELL_TAG_RE = re.compile(r"<t[dh]\b[^>]*>", re.IGNORECASE)
_LEADING_CELL_SEP_RE = re.compile(r"^\|\s*")
_TAG_RE = re.compile(r"<[^>]+>")


def _html_to_diff_lines(raw: str | None) -> list[str]:
    """Turn rich-text HTML into paragraph-sized plain-text lines for diffing,
    so the diff table shows readable prose instead of raw markup.

    Table rows become their own line, with cells joined by " | ", so an edit
    inside a table diffs as a single changed cell instead of every cell in
    the table getting silently concatenated into one unreadable blob (there
    is no whitespace between adjacent `<td>`s otherwise).
    """
    text = _BLOCK_TAG_RE.sub("\n", raw or "")
    text = _TABLE_ROW_TAG_RE.sub("\n", text)
    text = _TABLE_CELL_TAG_RE.sub(" | ", text)
    text = _TAG_RE.sub("", text)
    text = html_lib.unescape(text)
    lines: list[str] = []
    for line in text.splitlines():
        line = _LEADING_CELL_SEP_RE.sub("", line.strip()).strip()
        if line:
            lines.append(line)
    return lines


# Mirrors the section labels shown on the Details tab (see SECTIONS in the
# frontend), so a diff heading always matches the field name the user edited.
_DIFF_SECTION_LABELS: list[tuple[str, str]] = [
    ("content", "Purpose & Scope"),
    ("definitions", "Definitions"),
    ("safety", "Safety"),
    ("equipment_and_materials", "Equipment & Materials"),
    ("references", "References"),
    ("attachments_appendices", "Attachments & Appendices"),
]

_WORD_RE = re.compile(r"(\s+)")
_DIFF_CONTEXT_LINES = 3
_DIFF_COLLAPSE_THRESHOLD = _DIFF_CONTEXT_LINES * 2 + 1


def _word_diff_html(old_line: str, new_line: str) -> tuple[str, str]:
    """Word-level diff of one changed line, returning (old_html, new_html)
    with the changed words wrapped in add/del spans — the inline highlighting
    GitHub shows on a modified line, not just a whole-line highlight."""
    old_tokens = _WORD_RE.split(old_line)
    new_tokens = _WORD_RE.split(new_line)
    matcher = SequenceMatcher(None, old_tokens, new_tokens, autojunk=False)
    old_html: list[str] = []
    new_html: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            text = html_lib.escape("".join(old_tokens[i1:i2]))
            old_html.append(text)
            new_html.append(text)
            continue
        if i1 != i2:
            old_html.append(
                f'<span class="sop-diff-word-del">{html_lib.escape("".join(old_tokens[i1:i2]))}</span>'
            )
        if j1 != j2:
            new_html.append(
                f'<span class="sop-diff-word-add">{html_lib.escape("".join(new_tokens[j1:j2]))}</span>'
            )
    return "".join(old_html), "".join(new_html)


def _diff_cell(
    marker: str, marker_class: str, side_class: str, state_class: str, html_text: str
) -> str:
    return (
        f'<div class="sop-diff-cell {side_class} {state_class}">'
        f'<span class="sop-diff-marker {marker_class}">{marker}</span>'
        f'<span class="sop-diff-text">{html_text}</span>'
        f"</div>"
    )


def _empty_cell(side_class: str) -> str:
    return f'<div class="sop-diff-cell {side_class} sop-diff-cell-empty"></div>'


def _equal_row(line: str) -> str:
    text = html_lib.escape(line)
    return _diff_cell(
        " ", "", "sop-diff-cell-left", "sop-diff-cell-equal", text
    ) + _diff_cell(" ", "", "sop-diff-cell-right", "sop-diff-cell-equal", text)


def _del_row(html_text: str) -> str:
    return _diff_cell(
        "-", "sop-diff-marker-del", "sop-diff-cell-left", "sop-diff-cell-del", html_text
    ) + _empty_cell("sop-diff-cell-right")


def _add_row(html_text: str) -> str:
    return _empty_cell("sop-diff-cell-left") + _diff_cell(
        "+",
        "sop-diff-marker-add",
        "sop-diff-cell-right",
        "sop-diff-cell-add",
        html_text,
    )


def _render_section_diff(before: list[str], after: list[str]) -> str:
    """Render a two-column, GitHub-split-style diff: removed lines on the
    left, added lines on the right, with inline word highlighting on changed
    lines — laid out as a CSS grid rather than difflib's HtmlDiff table so
    each cell wraps instead of overflowing a narrow panel."""
    rows: list[str] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(
        None, before, after, autojunk=False
    ).get_opcodes():
        if tag == "equal":
            block = before[i1:i2]
            if len(block) > _DIFF_COLLAPSE_THRESHOLD:
                head = block[:_DIFF_CONTEXT_LINES]
                tail = block[-_DIFF_CONTEXT_LINES:]
                hidden = len(block) - len(head) - len(tail)
                rows.extend(_equal_row(line) for line in head)
                rows.append(
                    f'<div class="sop-diff-skip">⋮ {hidden} unchanged line'
                    f"{'s' if hidden != 1 else ''} ⋮</div>"
                )
                rows.extend(_equal_row(line) for line in tail)
            else:
                rows.extend(_equal_row(line) for line in block)
        elif tag == "delete":
            rows.extend(_del_row(html_lib.escape(line)) for line in before[i1:i2])
        elif tag == "insert":
            rows.extend(_add_row(html_lib.escape(line)) for line in after[j1:j2])
        elif tag == "replace":
            old_block, new_block = before[i1:i2], after[j1:j2]
            paired = min(len(old_block), len(new_block))
            for k in range(paired):
                old_html, new_html = _word_diff_html(old_block[k], new_block[k])
                rows.append(
                    _diff_cell(
                        "-",
                        "sop-diff-marker-del",
                        "sop-diff-cell-left",
                        "sop-diff-cell-del",
                        old_html,
                    )
                    + _diff_cell(
                        "+",
                        "sop-diff-marker-add",
                        "sop-diff-cell-right",
                        "sop-diff-cell-add",
                        new_html,
                    )
                )
            rows.extend(_del_row(html_lib.escape(line)) for line in old_block[paired:])
            rows.extend(_add_row(html_lib.escape(line)) for line in new_block[paired:])
    return "".join(rows)


def _procedure_diff_lines(db: Session, version_id: UUID) -> list[str]:
    """Flatten a version's procedure tree into ordered, indented lines so
    added/removed/renamed procedures show up in the diff like any other
    section, instead of being invisible to a diff scoped to `content` alone."""
    rows = (
        db.query(Procedure)
        .filter(Procedure.version_id == version_id)
        .order_by(Procedure.depth.asc(), Procedure.sequence.asc())
        .all()
    )
    lines: list[str] = []
    for row in rows:
        indent = "  " * row.depth
        lines.append(f"{indent}- {row.name}")
        lines.extend(f"{indent}  {line}" for line in _html_to_diff_lines(row.content))
    return lines


def compute_versions_diff(db: Session, before: SopVersion, after: SopVersion) -> str:
    """Return an HTML diff between two versions of the same document, across
    every diffable section (the six content fields plus the procedure tree).
    `before` is always rendered as the left/removed side and `after` as the
    right/added side — the caller decides which is which (this does NOT
    resort by revision number), so a "compare any two versions" UI can let a
    user pick either version into either slot and always see it rendered in
    that same slot.
    """
    sections: list[str] = []

    def add_section(
        label: str, before_lines: list[str], after_lines: list[str]
    ) -> None:
        if before_lines == after_lines:
            return
        body = _render_section_diff(before_lines, after_lines)
        sections.append(
            f'<div class="sop-diff-section">'
            f'<h4 class="sop-diff-heading">{html_lib.escape(label)}</h4>'
            f'<div class="sop-diff-body">{body}</div></div>'
        )

    for field, label in _DIFF_SECTION_LABELS:
        add_section(
            label,
            _html_to_diff_lines(getattr(before, field)),
            _html_to_diff_lines(getattr(after, field)),
        )

    add_section(
        "Procedures",
        _procedure_diff_lines(db, before.id),
        _procedure_diff_lines(db, after.id),
    )

    if not sections:
        return '<p class="sop-diff-empty">No changes detected in this revision.</p>'

    meta = (
        f'<p class="sop-diff-meta">rev {before.rev_number} → rev {after.rev_number}</p>'
    )
    return '<div class="sop-diff">' + meta + "".join(sections) + "</div>"


def compute_version_diff(db: Session, version: SopVersion) -> str | None:
    """Return an HTML diff comparing this version against the immediately-prior
    version of the same document, across every diffable section (the six
    content fields plus the procedure tree) — not just `content` — so the
    diff actually points at whichever section the change happened in. Returns
    None when there is no prior version.
    """
    prev = (
        db.query(SopVersion)
        .filter(
            SopVersion.document_id == version.document_id,
            SopVersion.id != version.id,
            SopVersion.created_at < version.created_at,
        )
        .order_by(SopVersion.created_at.desc())
        .first()
    )
    if not prev:
        return None
    return compute_versions_diff(db, prev, version)


def get_versions_for_compare(
    db: Session, *, version_id_a: UUID, version_id_b: UUID, company_id: UUID
) -> tuple[SopVersion, SopVersion]:
    """Load two arbitrary versions for the "compare any two versions" page.

    404s (via get_version) if either is missing or belongs to another tenant.
    422s if they belong to different documents — comparing across documents
    isn't meaningful, the six sections don't correspond to the same content.

    Always returns them ordered (older, newer) by rev_number, falling back to
    created_at to break ties — regardless of which order the caller's two ids
    were given in. Red/removed-on-the-left, green/added-on-the-right is a
    near-universal diff convention tied to *time* (older → newer), not to
    whichever picker slot a user happened to put a version into; resorting
    here is what keeps that convention true no matter which version a user
    picks into "Version A" vs "Version B" on the compare page.
    """
    version_a = get_version(db, version_id=version_id_a, company_id=company_id)
    version_b = get_version(db, version_id=version_id_b, company_id=company_id)

    if version_a.document_id != version_b.document_id:
        raise HTTPException(
            status_code=422,
            detail="The two versions belong to different documents",
        )

    older, newer = sorted(
        (version_a, version_b), key=lambda v: (v.rev_number, v.created_at)
    )
    return older, newer


def list_versions_for_document(
    db: Session, *, document_id: UUID, company_id: UUID
) -> list[SopVersion]:
    """Return all versions of a document ordered for the inbox view:
    state ascending (draft < inqueue < approved < rejected < edit by enum order),
    then datetime_approved DESC NULLS LAST so the latest approved sits first
    within the approved bucket.
    """
    return (
        db.query(SopVersion)
        .filter(
            SopVersion.document_id == document_id,
            SopVersion.company_id == company_id,
        )
        .order_by(
            asc(SopVersion.state),
            nulls_last(desc(SopVersion.datetime_approved)),
            desc(SopVersion.created_at),
        )
        .all()
    )


# The document owner of a version can change only while the version carries
# no author signature that would then sit under another name: before it is
# submitted, while it waits for the owner's signature, or after a rejection
# (the resubmission is signed afresh). Once signed and moving to approval, or
# approved, the owner is part of the signed record.
_DOCUMENT_OWNER_CHANGEABLE_STATES = {
    SopVersionState.draft,
    SopVersionState.edit,
    SopVersionState.awaiting_owner,
    SopVersionState.rejected,
}


def change_version_document_owner(
    db: Session,
    *,
    version_id: UUID,
    new_owner_id: UUID,
    current_user_id: UUID,
    company_id: UUID,
) -> SopVersion:
    """Name a different document owner for this version: the person who signs
    it as author and is printed beside "Prepared by" (Update Document Owner on
    the version panel; Nii, 2026-11-12). The submitter (owner_id) and the
    document's own owner are untouched.
    """
    from .documents import _validate_owner_in_tenant

    version = _load_version_for_transition(db, version_id, company_id)

    if version.state not in _DOCUMENT_OWNER_CHANGEABLE_STATES:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot change the document owner of a version in state "
                f"'{version.state.value}': it is part of the signed record"
            ),
        )

    _validate_owner_in_tenant(db, new_owner_id, company_id)

    doc = db.query(Document).filter(Document.id == version.document_id).first()
    current_owner_id = _version_document_owner_id(version, doc)
    # The outgoing document owner may hand it on; so may the owner of the
    # document itself, and SOP administrators.
    if not (
        current_owner_id == current_user_id
        or (doc is not None and doc.owner_id == current_user_id)
        or _is_admin_in_sop_tracker(db, current_user_id)
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "Only the document owner or a SOP administrator may change "
                "this version's document owner"
            ),
        )

    if new_owner_id == current_owner_id:
        return version

    previous_owner = db.query(User).filter(User.id == current_owner_id).first()
    previous_name = user_display_name(previous_owner, fallback="the previous owner")
    new_owner = db.query(User).filter(User.id == new_owner_id).first()
    new_name = user_display_name(new_owner, fallback="the new owner")
    version.document_owner_id = new_owner_id
    # An author signature from before the change (a rejected version keeps
    # its own) belongs to the outgoing owner: the new owner signs their own.
    db.query(Signature).filter(
        Signature.version_id == version.id,
        Signature.kind == SignatureKind.submitter,
        Signature.signed_by_user_id != new_owner_id,
    ).delete()

    doc_name = doc.name if doc else f"version {version.id}"
    waiting = version.state == SopVersionState.awaiting_owner
    sop_record(
        db,
        res_model="sop_versions",
        res_id=version.id,
        company_id=company_id,
        subject=(
            f"You are now the document owner of a version"
            f"{', awaiting your signature' if waiting else ''}: {doc_name}"
        ),
        body=(
            f"Rev {version.rev_number} of '{doc_name}' document owner changed "
            f"from {previous_name} to {new_name}."
        ),
        mention=[new_owner_id],
        author_id=current_user_id,
    )

    safe_commit(db)
    db.refresh(version)
    return version
