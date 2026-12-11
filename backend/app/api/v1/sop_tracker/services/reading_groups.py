import logging
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from api.v1.hr.models import Employee
from core.db import safe_commit

from ..models import (
    Document,
    Reading,
    ReadingGroup,
    SopReadingStatus,
    SopReadingStatusLabel,
    SopVersion,
    SopVersionState,
    sop_reading_group_employees,
)
from ..schemas import ReadingGroupCreate, ReadingGroupUpdate
from .readings import (
    _deactivate_superseded_pending_readings,
    _has_user_ever_read_document,
    _upsert_latest_read_status,
)
from .sop_chatter import sop_notify, sop_record

logger = logging.getLogger(__name__)


def _validate_unique_name(
    db: Session, *, company_id: UUID, name: str, exclude_id: UUID | None = None
) -> None:
    q = db.query(ReadingGroup).filter(
        ReadingGroup.company_id == company_id,
        ReadingGroup.name == name,
    )
    if exclude_id is not None:
        q = q.filter(ReadingGroup.id != exclude_id)
    if q.first():
        raise HTTPException(
            status_code=409,
            detail=f"A reading group named '{name}' already exists in this tenant",
        )


def create_reading_group(
    db: Session, *, payload: ReadingGroupCreate, company_id: UUID
) -> ReadingGroup:
    _validate_unique_name(db, company_id=company_id, name=payload.name)
    row = ReadingGroup(company_id=company_id, name=payload.name)
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def get_reading_group(
    db: Session, *, reading_group_id: UUID, company_id: UUID
) -> ReadingGroup:
    row = (
        db.query(ReadingGroup)
        .filter(
            ReadingGroup.id == reading_group_id,
            ReadingGroup.company_id == company_id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Reading group not found")
    return row


def list_reading_groups(db: Session, *, company_id: UUID) -> list[ReadingGroup]:
    return (
        db.query(ReadingGroup)
        .filter(ReadingGroup.company_id == company_id)
        .order_by(ReadingGroup.name.asc())
        .all()
    )


def update_reading_group(
    db: Session,
    *,
    reading_group_id: UUID,
    payload: ReadingGroupUpdate,
    company_id: UUID,
) -> ReadingGroup:
    row = get_reading_group(
        db, reading_group_id=reading_group_id, company_id=company_id
    )
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] != row.name:
        _validate_unique_name(
            db, company_id=company_id, name=data["name"], exclude_id=row.id
        )
    for field, value in data.items():
        setattr(row, field, value)
    safe_commit(db)
    db.refresh(row)
    return row


def delete_reading_group(
    db: Session, *, reading_group_id: UUID, company_id: UUID
) -> None:
    """Remove a reading group, but never one that still has assignments.

    Nothing in the database protects this. The two join tables CASCADE, so
    assignments vanish silently, and Reading carries no FK back to the group at
    all — the link is derived at fan-out time and never stored. So deleting a
    populated group strands every reading it created: still active, still in the
    reader's inbox, with no group left to explain why they must read it.

    Removing a reader or a document one at a time already deactivates the
    affected readings (see set_reading_group_employees / _documents). Requiring
    the group to be emptied first routes deletion through that same path instead
    of around it.
    """
    row = get_reading_group(
        db, reading_group_id=reading_group_id, company_id=company_id
    )

    blockers = []
    if row.employees:
        blockers.append(f"{len(row.employees)} reader(s)")
    if row.documents:
        blockers.append(f"{len(row.documents)} document(s)")
    if blockers:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot delete reading group '{row.name}': "
                f"{' and '.join(blockers)} still assigned. "
                f"Remove them from the group first."
            ),
        )

    db.delete(row)  # join-table rows CASCADE
    safe_commit(db)


def _latest_approved_version_for_doc(
    db: Session, *, document_id: UUID
) -> SopVersion | None:
    return (
        db.query(SopVersion)
        .filter(
            SopVersion.document_id == document_id,
            SopVersion.state == SopVersionState.approved,
        )
        .order_by(SopVersion.rev_number.desc())
        .first()
    )


def _validate_employee_ids_in_tenant(
    db: Session, *, employee_ids: list[UUID], company_id: UUID
) -> list[Employee]:
    """Return the Employee rows for the given ids, or 422 if any are missing
    or cross-tenant."""
    if not employee_ids:
        return []
    rows = (
        db.query(Employee)
        .filter(Employee.id.in_(employee_ids), Employee.company_id == company_id)
        .all()
    )
    found_ids = {r.id for r in rows}
    missing = set(employee_ids) - found_ids
    if missing:
        raise HTTPException(
            status_code=422,
            detail=(
                f"One or more employees do not belong to this tenant: "
                f"{sorted(str(m) for m in missing)}"
            ),
        )
    return rows


def _sibling_groups_contain_doc_for_employee(
    db: Session,
    *,
    employee_id: UUID,
    document_id: UUID,
    exclude_group_id: UUID,
    company_id: UUID,
) -> bool:
    """Does the employee belong to ANY OTHER reading group (in this tenant)
    that also contains the given document? If yes, the per-employee Reading
    for this doc stays active when removed from `exclude_group_id`."""
    row = (
        db.query(ReadingGroup.id)
        .join(
            sop_reading_group_employees,
            sop_reading_group_employees.c.reading_group_id == ReadingGroup.id,
        )
        .filter(
            sop_reading_group_employees.c.employee_id == employee_id,
            ReadingGroup.company_id == company_id,
            ReadingGroup.id != exclude_group_id,
            ReadingGroup.documents.any(Document.id == document_id),
        )
        .first()
    )
    return row is not None


def _compute_version_code(document: Document, version: SopVersion) -> str:
    """Snapshot the doc.code at the moment of Reading creation, for inbox
    display. Matches services/documents.compute_document_code; inlined here
    to avoid a circular import."""
    type_ = document.type
    prefix = type_.code_prefix if type_ else "SOP"
    return f"{prefix}:{document.type_count:03d}:{version.rev_number:02d}"


def _report_skipped(
    db: Session,
    *,
    group,
    company_id: UUID,
    skipped: list[tuple[str, str]],
) -> None:
    """Note on the reading group which members were not assigned, and why.

    Silent skipping would trade a false audit finding for an invisible one — the
    administrator would believe everyone in the group is covered. Mirrors the
    existing note for an employee with no linked user account: same thread, same
    system-authored shape, addressed to a SOP admin.
    """
    if not skipped:
        return
    admin_uid = _find_a_sop_admin(db, company_id)
    lines = "; ".join(f"{who} — {why}" for who, why in skipped)
    # sop_record, not sop_notify: the note must land even when the tenant has no
    # SOP administrator to address it to. sop_notify would drop it entirely.
    sop_record(
        db,
        res_model="sop_reading_groups",
        res_id=group.id,
        company_id=company_id,
        subject=f"Readings not assigned in '{group.name}'",
        body=(
            "These members were not given readings because they could not read "
            f"the document: {lines}"
        ),
        mention=[admin_uid] if admin_uid else (),
    )


def _skip_reason(db: Session, *, user_id: UUID, document: Document) -> str | None:
    """Why this member must not be assigned this document, or None if they may.

    Two distinct reasons, kept apart on purpose. "No SOP role at all" is almost
    always an administrator's mistake and should be fixed; "role does not cover
    this document" is legitimate and expected in a mixed reading group. Folding
    them into one silent skip would hide the misconfiguration.
    """
    from .documents import doc_in_role_scope
    from .rights import caller_sop_rights

    if doc_in_role_scope(db, doc=document, user_id=user_id):
        return None
    if not caller_sop_rights(db, user_id):
        return "has no SOP role, so cannot read anything"
    return "their SOP role does not cover this document"


def _create_reading_if_absent(
    db: Session,
    *,
    user_id: UUID,
    version: SopVersion,
    document: Document,
    company_id: UUID,
) -> str | None:
    """Insert a Reading row for (user, version) if it doesn't already exist.

    Returns None when a reading exists or was created, or a reason string when
    the member was SKIPPED because they could never read this document.

    Reading groups are employee-based and used to ignore SOP roles entirely, so
    an external reviewer sitting in a group of business procedures was handed
    readings for documents they cannot open. Those rows are invisible and grant
    nothing, but they are `active`, and the compliance report counts active
    unread rows — producing a false audit finding against someone who was never
    permitted to read the document.
    """
    reason = _skip_reason(db, user_id=user_id, document=document)
    if reason is not None:
        return reason

    existing = (
        db.query(Reading.id)
        .filter(Reading.user_id == user_id, Reading.version_id == version.id)
        .first()
    )
    if existing is not None:
        # Already there. If it was deactivated by a prior removal, re-activate.
        db.query(Reading).filter(
            Reading.user_id == user_id, Reading.version_id == version.id
        ).update({Reading.active: True})
        row = db.get(Reading, existing.id)
        if row is not None:
            db.flush()  # the session does not autoflush; see below
            _upsert_latest_read_status(db, reading=row, company_id=company_id)
        return None
    # Unread only if this reader has never actually read a prior version of
    # this document — not based on the version's rev_number.
    has_read_before = _has_user_ever_read_document(
        db, user_id=user_id, document_id=document.id
    )
    _deactivate_superseded_pending_readings(
        db, user_id=user_id, document_id=document.id, keep_version_id=version.id
    )
    reading = Reading(
        company_id=company_id,
        user_id=user_id,
        version_id=version.id,
        document_id=document.id,
        version_code=_compute_version_code(document, version),
        status=SopReadingStatusLabel.update
        if has_read_before
        else SopReadingStatusLabel.new,
        read_status=SopReadingStatus.updated
        if has_read_before
        else SopReadingStatus.unread,
        active=True,
    )
    db.add(reading)
    # The document's Readers tab lists LatestDocumentReadStatus, not Reading:
    # without this the new reader stays off that tab until they sign (TS4-7).
    # Flush first so the snapshot can point at the reading's id, and so the
    # upsert's lookup sees a snapshot queued by an earlier call in this request.
    db.flush()
    _upsert_latest_read_status(db, reading=reading, company_id=company_id)


def _find_a_sop_admin(db: Session, company_id: UUID) -> UUID | None:
    """One user in the tenant who can administer readings, or None.

    The fallback assignee when a reading group needs an owner. Anyone holding
    `manage_readings` qualifies — the Document Admin tier or the Reading Admin
    add-on.
    """
    from .rights import users_with_sop_right

    matched = users_with_sop_right(db, company_id=company_id, right="manage_readings")
    return matched[0] if matched else None


def set_reading_group_employees(
    db: Session,
    *,
    reading_group_id: UUID,
    employee_ids: list[UUID],
    company_id: UUID,
) -> ReadingGroup:
    """Replace the group's employee membership.

    - Added employees → create Reading rows for all (employee, group-document,
      latest-approved-version) triples. Reactivates any pre-existing
      deactivated Reading rows.
    - Removed employees → deactivate Reading rows whose document is unique to
      this group for that employee.
    """
    group = get_reading_group(
        db, reading_group_id=reading_group_id, company_id=company_id
    )

    new_ids = set(employee_ids)
    existing_ids = {e.id for e in group.employees}
    to_add_ids = new_ids - existing_ids
    to_remove_ids = existing_ids - new_ids

    all_target_ids = list(new_ids)
    # Validate the full target set (catches cross-tenant employee_ids).
    _validate_employee_ids_in_tenant(
        db, employee_ids=all_target_ids, company_id=company_id
    )
    added_employees = _validate_employee_ids_in_tenant(
        db, employee_ids=sorted(to_add_ids), company_id=company_id
    )

    # Members who could never read the document — reported below rather
    # than silently dropped.
    skipped: list[tuple[str, str]] = []

    # ── PROPAGATE ADDS ────────────────────────────────────────────────────
    for emp in added_employees:
        if emp.user_id is None:
            # Skip employees that have no linked user account. Notify a
            # sop_admin if one exists in the tenant; otherwise log + skip.
            admin_uid = _find_a_sop_admin(db, company_id)
            if admin_uid is not None:
                # System-authored note on the reading-group's own thread,
                # mentioning the admin. Must be system-authored: the acting
                # admin and the recipient can be the same person, and chatter
                # excludes the author from fan-out.
                sop_notify(
                    db,
                    res_model="sop_reading_groups",
                    res_id=group.id,
                    company_id=company_id,
                    subject=(
                        f"Cannot assign readings to {emp.first_name} {emp.last_name}"
                    ),
                    body=(
                        f"Employee {emp.id} has no linked user account; "
                        f"reading-group membership added in '{group.name}' "
                        f"but no Reading rows created."
                    ),
                    mention=[admin_uid],
                )
            else:
                logger.warning(
                    "Employee %s has no linked user account and no sop_admin "
                    "exists in tenant %s; skipping Reading creation for "
                    "reading group '%s'.",
                    emp.id,
                    company_id,
                    group.name,
                )
            continue
        for doc in group.documents:
            latest = _latest_approved_version_for_doc(db, document_id=doc.id)
            if latest is None:
                continue  # no approved version yet — nothing to read
            reason = _create_reading_if_absent(
                db,
                user_id=emp.user_id,
                version=latest,
                document=doc,
                company_id=company_id,
            )
            if reason:
                skipped.append(
                    (f"{emp.first_name} {emp.last_name} / {doc.name}", reason)
                )

    # ── PROPAGATE REMOVES ─────────────────────────────────────────────────
    removed_employees = (
        db.query(Employee).filter(Employee.id.in_(to_remove_ids)).all()
        if to_remove_ids
        else []
    )
    for emp in removed_employees:
        if emp.user_id is None:
            continue
        for doc in group.documents:
            unique_to_this_group = not _sibling_groups_contain_doc_for_employee(
                db,
                employee_id=emp.id,
                document_id=doc.id,
                exclude_group_id=group.id,
                company_id=company_id,
            )
            if unique_to_this_group:
                db.query(Reading).filter(
                    Reading.user_id == emp.user_id,
                    Reading.document_id == doc.id,
                    Reading.active.is_(True),
                ).update({Reading.active: False})

    # ── APPLY MEMBERSHIP ──────────────────────────────────────────────────
    target_emps = (
        db.query(Employee).filter(Employee.id.in_(all_target_ids)).all()
        if all_target_ids
        else []
    )
    group.employees = target_emps

    _report_skipped(db, group=group, company_id=company_id, skipped=skipped)
    safe_commit(db)
    db.refresh(group)
    return group


def _validate_document_ids_in_tenant(
    db: Session, *, document_ids: list[UUID], company_id: UUID
) -> list[Document]:
    """Return Document rows for the given ids; raise 422 on cross-tenant
    or archived (active=False) entries."""
    if not document_ids:
        return []
    rows = (
        db.query(Document)
        .filter(Document.id.in_(document_ids), Document.company_id == company_id)
        .all()
    )
    found_ids = {r.id for r in rows}
    missing = set(document_ids) - found_ids
    if missing:
        raise HTTPException(
            status_code=422,
            detail=(
                f"One or more documents do not belong to this tenant: "
                f"{sorted(str(m) for m in missing)}"
            ),
        )
    archived = [r for r in rows if not r.active]
    if archived:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Cannot attach archived documents to a reading group: "
                f"{sorted(str(r.id) for r in archived)}"
            ),
        )
    return rows


def set_reading_group_documents(
    db: Session,
    *,
    reading_group_id: UUID,
    document_ids: list[UUID],
    company_id: UUID,
) -> ReadingGroup:
    """Replace the group's document membership.

    - Added documents → create Reading rows for all (group-employee × new-doc ×
      latest-approved-version) triples.
    - Removed documents → deactivate Reading rows where this group was the
      only one connecting the (employee, document) pair.
    """
    group = get_reading_group(
        db, reading_group_id=reading_group_id, company_id=company_id
    )

    new_ids = set(document_ids)
    existing_ids = {d.id for d in group.documents}
    to_add_ids = new_ids - existing_ids
    to_remove_ids = existing_ids - new_ids

    # Validate the FULL new set, not just the deltas — both for tenant safety
    # and for the archived-doc rejection.
    all_target_docs = _validate_document_ids_in_tenant(
        db, document_ids=list(new_ids), company_id=company_id
    )
    added_docs = [d for d in all_target_docs if d.id in to_add_ids]

    # Members who could never read the document — reported below rather
    # than silently dropped.
    skipped: list[tuple[str, str]] = []

    # ── PROPAGATE ADDS ────────────────────────────────────────────────────
    for doc in added_docs:
        latest = _latest_approved_version_for_doc(db, document_id=doc.id)
        if latest is None:
            continue  # nothing readable yet
        for emp in group.employees:
            if emp.user_id is None:
                # Skip silently — SOP-401a already covered the notify
                # path when the employee was first added to the group.
                continue
            reason = _create_reading_if_absent(
                db,
                user_id=emp.user_id,
                version=latest,
                document=doc,
                company_id=company_id,
            )
            if reason:
                skipped.append(
                    (f"{emp.first_name} {emp.last_name} / {doc.name}", reason)
                )

    # ── PROPAGATE REMOVES ─────────────────────────────────────────────────
    removed_docs = (
        db.query(Document).filter(Document.id.in_(to_remove_ids)).all()
        if to_remove_ids
        else []
    )
    for doc in removed_docs:
        for emp in group.employees:
            if emp.user_id is None:
                continue
            unique_to_this_group = not _sibling_groups_contain_doc_for_employee(
                db,
                employee_id=emp.id,
                document_id=doc.id,
                exclude_group_id=group.id,
                company_id=company_id,
            )
            if unique_to_this_group:
                db.query(Reading).filter(
                    Reading.user_id == emp.user_id,
                    Reading.document_id == doc.id,
                    Reading.active.is_(True),
                ).update({Reading.active: False})

    # ── APPLY MEMBERSHIP ──────────────────────────────────────────────────
    group.documents = all_target_docs

    _report_skipped(db, group=group, company_id=company_id, skipped=skipped)
    safe_commit(db)
    db.refresh(group)
    return group
