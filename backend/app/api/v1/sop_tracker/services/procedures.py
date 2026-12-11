from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import Procedure, SopVersion
from ..schemas import ProcedureCreate, ProcedureUpdate

MAX_PROCEDURE_DEPTH = 5


def _load_version_for_tenant(
    db: Session, *, version_id: UUID, company_id: UUID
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


def _require_version_owner_or_admin(
    db: Session, *, version: SopVersion, current_user_id: UUID
) -> None:
    """Procedures are part of authoring a version, so editing them is scoped to
    the version OWNER (or an admin) — same rule as editing the content sections.
    Without this, any submit-holder could edit another author's procedures."""
    # Lazy import avoids a circular import (versions imports procedures).
    from .versions import _is_admin_in_sop_tracker

    if version.owner_id != current_user_id and not _is_admin_in_sop_tracker(
        db, current_user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="Only the version owner or an admin may edit its procedures",
        )


def _load_procedure_for_tenant(
    db: Session, *, procedure_id: UUID, company_id: UUID
) -> Procedure:
    proc = (
        db.query(Procedure)
        .filter(
            Procedure.id == procedure_id,
            Procedure.company_id == company_id,
        )
        .first()
    )
    if not proc:
        raise HTTPException(status_code=404, detail="Procedure not found")
    return proc


def _next_sequence_under_parent(
    db: Session, *, version_id: UUID, parent_id: UUID | None
) -> int:
    max_seq = (
        db.query(Procedure.sequence)
        .filter(
            Procedure.version_id == version_id,
            Procedure.parent_id == parent_id,
        )
        .order_by(Procedure.sequence.desc())
        .limit(1)
        .scalar()
    )
    return (max_seq + 1) if max_seq is not None else 0


def create_procedure(
    db: Session,
    *,
    version_id: UUID,
    payload: ProcedureCreate,
    company_id: UUID,
    current_user_id: UUID,
) -> Procedure:
    version = _load_version_for_tenant(db, version_id=version_id, company_id=company_id)
    _require_version_owner_or_admin(
        db, version=version, current_user_id=current_user_id
    )

    parent: Procedure | None = None
    if payload.parent_id is not None:
        parent = _load_procedure_for_tenant(
            db, procedure_id=payload.parent_id, company_id=company_id
        )
        if parent.version_id != version_id:
            raise HTTPException(
                status_code=422,
                detail="parent procedure belongs to a different version",
            )

    depth = (parent.depth + 1) if parent else 0
    if depth > MAX_PROCEDURE_DEPTH:
        raise HTTPException(
            status_code=422,
            detail=f"Cannot nest procedure deeper than {MAX_PROCEDURE_DEPTH} levels",
        )

    sequence = (
        payload.sequence
        if payload.sequence is not None
        else _next_sequence_under_parent(
            db, version_id=version_id, parent_id=payload.parent_id
        )
    )

    proc = Procedure(
        company_id=company_id,
        version_id=version_id,
        parent_id=payload.parent_id,
        sequence=sequence,
        name=payload.name,
        content=payload.content,
        depth=depth,
    )
    db.add(proc)
    safe_commit(db)
    db.refresh(proc)
    return proc


def list_procedure_tree(
    db: Session, *, version_id: UUID, company_id: UUID
) -> list[dict]:
    """Return the procedure tree as nested dicts ready for ProcedureNode validation."""
    _load_version_for_tenant(db, version_id=version_id, company_id=company_id)

    rows = (
        db.query(Procedure)
        .filter(
            Procedure.version_id == version_id,
            Procedure.company_id == company_id,
        )
        .order_by(Procedure.depth.asc(), Procedure.sequence.asc())
        .all()
    )

    by_id: dict[UUID, dict] = {}
    roots: list[dict] = []

    for row in rows:
        node = {
            "id": row.id,
            "version_id": row.version_id,
            "parent_id": row.parent_id,
            "name": row.name,
            "content": row.content,
            "sequence": row.sequence,
            "depth": row.depth,
            "children": [],
        }
        by_id[row.id] = node
        if row.parent_id is None:
            roots.append(node)
        else:
            parent = by_id.get(row.parent_id)
            if parent is not None:
                parent["children"].append(node)
            else:
                # Defensive: parent not yet in the dict (shouldn't happen given
                # the order_by). Promote to root.
                roots.append(node)

    return roots


def update_procedure(
    db: Session,
    *,
    procedure_id: UUID,
    payload: ProcedureUpdate,
    company_id: UUID,
    current_user_id: UUID,
) -> Procedure:
    proc = _load_procedure_for_tenant(
        db, procedure_id=procedure_id, company_id=company_id
    )
    version = _load_version_for_tenant(
        db, version_id=proc.version_id, company_id=company_id
    )
    _require_version_owner_or_admin(
        db, version=version, current_user_id=current_user_id
    )
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(proc, field, value)
    safe_commit(db)
    db.refresh(proc)
    return proc


def delete_procedure(
    db: Session, *, procedure_id: UUID, company_id: UUID, current_user_id: UUID
) -> None:
    proc = _load_procedure_for_tenant(
        db, procedure_id=procedure_id, company_id=company_id
    )
    version = _load_version_for_tenant(
        db, version_id=proc.version_id, company_id=company_id
    )
    _require_version_owner_or_admin(
        db, version=version, current_user_id=current_user_id
    )
    db.delete(proc)  # FK CASCADE removes descendants
    safe_commit(db)


def copy_procedures(
    db: Session,
    *,
    prev_version_id: UUID,
    new_version_id: UUID,
    company_id: UUID,
) -> int:
    """Clone the procedure tree from `prev_version_id` into `new_version_id`.

    Walks rows in `depth ASC` order so parents are inserted (and have their
    new ids assigned) before their children. Returns the number of cloned
    procedures.

    Does NOT commit — caller (create_version) handles safe_commit.
    """
    prev_rows = (
        db.query(Procedure)
        .filter(
            Procedure.version_id == prev_version_id,
            Procedure.company_id == company_id,
        )
        .order_by(Procedure.depth.asc(), Procedure.sequence.asc())
        .all()
    )
    if not prev_rows:
        return 0

    import uuid as _uuid

    id_map: dict[UUID, UUID] = {}
    for old in prev_rows:
        new_id = _uuid.uuid4()
        id_map[old.id] = new_id
        new_parent_id = id_map.get(old.parent_id) if old.parent_id is not None else None
        db.add(
            Procedure(
                id=new_id,
                company_id=company_id,
                version_id=new_version_id,
                parent_id=new_parent_id,
                sequence=old.sequence,
                name=old.name,
                content=old.content,
                depth=old.depth,
            )
        )
    db.flush()  # ensure rows are visible to subsequent queries in the same transaction
    return len(prev_rows)


def _descendants(db: Session, root_id: UUID) -> list[Procedure]:
    """BFS walk of all descendants of root (excluding root itself)."""
    results: list[Procedure] = []
    frontier = [root_id]
    while frontier:
        children = db.query(Procedure).filter(Procedure.parent_id.in_(frontier)).all()
        if not children:
            break
        results.extend(children)
        frontier = [c.id for c in children]
    return results


def _max_relative_depth_of_subtree(db: Session, root: Procedure) -> int:
    """Return the maximum depth of any descendant relative to root.

    A leaf root returns 0. A root with direct children returns 1. Etc.
    """
    descendants = _descendants(db, root.id)
    if not descendants:
        return 0
    return max(d.depth - root.depth for d in descendants)


def move_procedure(
    db: Session,
    *,
    procedure_id: UUID,
    new_parent_id: UUID | None,
    new_sequence: int,
    company_id: UUID,
    current_user_id: UUID,
) -> Procedure:
    proc = _load_procedure_for_tenant(
        db, procedure_id=procedure_id, company_id=company_id
    )
    version = _load_version_for_tenant(
        db, version_id=proc.version_id, company_id=company_id
    )
    _require_version_owner_or_admin(
        db, version=version, current_user_id=current_user_id
    )

    new_parent: Procedure | None = None
    if new_parent_id is not None:
        new_parent = _load_procedure_for_tenant(
            db, procedure_id=new_parent_id, company_id=company_id
        )
        if new_parent.version_id != proc.version_id:
            raise HTTPException(
                status_code=422,
                detail="Cannot move procedure across versions",
            )

        # Cycle check: walk up from new_parent; if we hit `proc`, that's a cycle.
        cursor: Procedure | None = new_parent
        visited: set[UUID] = set()
        while cursor is not None:
            if cursor.id == proc.id:
                raise HTTPException(
                    status_code=422,
                    detail="Cannot move a procedure under itself or one of its descendants",
                )
            if cursor.id in visited:
                break  # defensive — pre-existing cycle in data
            visited.add(cursor.id)
            cursor = (
                db.query(Procedure).filter(Procedure.id == cursor.parent_id).first()
                if cursor.parent_id
                else None
            )

    # Depth-overflow check:
    new_root_depth = (new_parent.depth + 1) if new_parent else 0
    subtree_depth = _max_relative_depth_of_subtree(db, proc)
    if new_root_depth + subtree_depth > MAX_PROCEDURE_DEPTH:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Move would exceed depth {MAX_PROCEDURE_DEPTH}: new parent "
                f"depth {new_root_depth} + subtree depth {subtree_depth} > "
                f"{MAX_PROCEDURE_DEPTH}"
            ),
        )

    # Apply: update parent_id, sequence, and depths for proc + every descendant.
    depth_delta = new_root_depth - proc.depth
    proc.parent_id = new_parent_id
    proc.sequence = new_sequence
    proc.depth = new_root_depth
    if depth_delta != 0:
        for descendant in _descendants(db, proc.id):
            descendant.depth = descendant.depth + depth_delta

    safe_commit(db)
    db.refresh(proc)
    return proc
