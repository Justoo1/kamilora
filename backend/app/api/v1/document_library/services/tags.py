"""Tag categories and tags (Document Manager configuration)."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import field_error, name_taken

from ..models import DlTag, DlTagCategory, dl_document_tag
from ..schemas import (
    TagCategoryCreate,
    TagCategoryResponse,
    TagCreate,
    TagResponse,
)
from .access import Viewer


def _require_configure(viewer: Viewer) -> None:
    if not viewer.can("configure"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You'll need 'configure' access rights: Contact your Administrator",
        )


def list_categories(db: Session, viewer: Viewer) -> list[TagCategoryResponse]:
    rows = (
        db.query(DlTagCategory)
        .filter(DlTagCategory.company_id == viewer.company_id)
        .order_by(
            DlTagCategory.sequence, func.lower(DlTagCategory.name), DlTagCategory.id
        )
        .all()
    )
    return [TagCategoryResponse.model_validate(r) for r in rows]


def _category_or_404(db: Session, viewer: Viewer, category_id: UUID) -> DlTagCategory:
    row = (
        db.query(DlTagCategory)
        .filter(
            DlTagCategory.id == category_id,
            DlTagCategory.company_id == viewer.company_id,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tag category not found")
    return row


def _tag_or_404(db: Session, viewer: Viewer, tag_id: UUID) -> DlTag:
    row = (
        db.query(DlTag)
        .filter(DlTag.id == tag_id, DlTag.company_id == viewer.company_id)
        .first()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tag not found")
    return row


def _check_category_name(
    db: Session, viewer: Viewer, name: str, exclude_id: UUID | None = None
) -> None:
    if name_taken(
        db,
        DlTagCategory.name,
        name,
        scope=(DlTagCategory.company_id == viewer.company_id,),
        exclude_id=exclude_id,
        id_column=DlTagCategory.id,
    ):
        raise field_error("name", f"A tag category named '{name}' already exists.", 409)


def _check_tag_name(
    db: Session,
    category_id: UUID,
    name: str,
    exclude_id: UUID | None = None,
) -> None:
    if name_taken(
        db,
        DlTag.name,
        name,
        scope=(DlTag.category_id == category_id,),
        exclude_id=exclude_id,
        id_column=DlTag.id,
    ):
        raise field_error(
            "name", f"A tag named '{name}' already exists in this category.", 409
        )


def create_category(
    db: Session, viewer: Viewer, data: TagCategoryCreate
) -> TagCategoryResponse:
    _require_configure(viewer)
    _check_category_name(db, viewer, data.name)
    row = DlTagCategory(
        company_id=viewer.company_id, name=data.name, sequence=data.sequence
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return TagCategoryResponse.model_validate(row)


def update_category(
    db: Session, viewer: Viewer, category_id: UUID, changes: dict
) -> TagCategoryResponse:
    _require_configure(viewer)
    row = _category_or_404(db, viewer, category_id)
    if changes.get("name") is not None:
        _check_category_name(db, viewer, changes["name"], exclude_id=row.id)
        row.name = changes["name"]
    if changes.get("sequence") is not None:
        row.sequence = changes["sequence"]
    safe_commit(db)
    db.refresh(row)
    return TagCategoryResponse.model_validate(row)


def delete_category(db: Session, viewer: Viewer, category_id: UUID) -> None:
    _require_configure(viewer)
    row = _category_or_404(db, viewer, category_id)
    if row.tags:
        count = len(row.tags)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{row.name}' still has {count} tag{'s' if count != 1 else ''}; "
            "delete them first.",
        )
    db.delete(row)
    safe_commit(db)


def create_tag(db: Session, viewer: Viewer, data: TagCreate) -> TagResponse:
    _require_configure(viewer)
    category = _category_or_404(db, viewer, data.category_id)
    _check_tag_name(db, category.id, data.name)
    row = DlTag(
        company_id=viewer.company_id,
        category_id=category.id,
        name=data.name,
        color=data.color,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return TagResponse.model_validate(row)


def update_tag(db: Session, viewer: Viewer, tag_id: UUID, changes: dict) -> TagResponse:
    _require_configure(viewer)
    row = _tag_or_404(db, viewer, tag_id)
    if changes.get("name") is not None:
        _check_tag_name(db, row.category_id, changes["name"], exclude_id=row.id)
        row.name = changes["name"]
    if "color" in changes:
        row.color = changes["color"]
    safe_commit(db)
    db.refresh(row)
    return TagResponse.model_validate(row)


def delete_tag(db: Session, viewer: Viewer, tag_id: UUID) -> None:
    _require_configure(viewer)
    row = _tag_or_404(db, viewer, tag_id)
    used = (
        db.query(func.count())
        .select_from(dl_document_tag)
        .filter(dl_document_tag.c.tag_id == row.id)
        .scalar()
    )
    if used:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"The tag '{row.name}' is used by {used} document"
            f"{'s' if used != 1 else ''}; remove it from them first.",
        )
    db.delete(row)
    safe_commit(db)


def resolve_tags(db: Session, viewer: Viewer, tag_ids: list[UUID]) -> list[DlTag]:
    """The company's tags for ``tag_ids``, refusing any that don't exist."""
    if not tag_ids:
        return []
    wanted = set(tag_ids)
    rows = (
        db.query(DlTag)
        .filter(DlTag.id.in_(wanted), DlTag.company_id == viewer.company_id)
        .all()
    )
    if len(rows) != len(wanted):
        raise field_error("tag_ids", "One or more of the tags no longer exist.")
    return sorted(rows, key=lambda t: t.name.lower())
