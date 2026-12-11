from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import DocumentType
from ..schemas import DocumentTypeCreate, DocumentTypeUpdate


def _validate_unique(
    db: Session,
    *,
    company_id: UUID,
    name: str | None,
    code_prefix: str | None,
    exclude_id: UUID | None = None,
) -> None:
    """Pre-insert uniqueness check that produces a clean 409 with the offending field name."""
    if name is not None:
        q = db.query(DocumentType).filter(
            DocumentType.company_id == company_id,
            DocumentType.name == name,
        )
        if exclude_id is not None:
            q = q.filter(DocumentType.id != exclude_id)
        if q.first():
            raise HTTPException(
                status_code=409,
                detail=f"A document type with name '{name}' already exists in this tenant",
            )
    if code_prefix is not None:
        q = db.query(DocumentType).filter(
            DocumentType.company_id == company_id,
            DocumentType.code_prefix == code_prefix,
        )
        if exclude_id is not None:
            q = q.filter(DocumentType.id != exclude_id)
        if q.first():
            raise HTTPException(
                status_code=409,
                detail=f"A document type with code prefix '{code_prefix}' already exists in this tenant",
            )


def document_type_sequence(db: Session, company_id: UUID, code_prefix: str):
    """Provision the 1:1 Sequence documents of this type are numbered from.

    ``sop_document_types.sequence_id`` is NOT NULL (migration 4c5d6e7f8a9b),
    which backfilled existing rows but left new-type creation without a
    sequence — so this mirrors the shape that migration used: the type's own
    code prefix, no_gap, padding 3.
    """
    from api.v1.sequences.models import SequenceImplementation
    from api.v1.sequences.schemas import SequenceCreate
    from api.v1.sequences.services import create_sequence

    return create_sequence(
        db,
        SequenceCreate(
            name=f"SOP {code_prefix} Counter",
            implementation=SequenceImplementation.no_gap,
            prefix="",
            number_next=1,
            number_increment=1,
            padding=3,
            company_id=company_id,
        ),
    )


def create_document_type(
    db: Session, *, payload: DocumentTypeCreate, company_id: UUID
) -> DocumentType:
    _validate_unique(
        db, company_id=company_id, name=payload.name, code_prefix=payload.code_prefix
    )
    row = DocumentType(
        company_id=company_id,
        name=payload.name,
        code_prefix=payload.code_prefix,
        excluded_index=payload.excluded_index,
        is_internal=payload.is_internal,
        sequence_id=document_type_sequence(db, company_id, payload.code_prefix).id,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def list_document_types(db: Session, *, company_id: UUID) -> list[DocumentType]:
    return (
        db.query(DocumentType)
        .filter(DocumentType.company_id == company_id)
        .order_by(DocumentType.name.asc())
        .all()
    )


def get_document_type(db: Session, *, type_id: UUID, company_id: UUID) -> DocumentType:
    row = (
        db.query(DocumentType)
        .filter(DocumentType.id == type_id, DocumentType.company_id == company_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Document type not found")
    return row


def update_document_type(
    db: Session,
    *,
    type_id: UUID,
    payload: DocumentTypeUpdate,
    company_id: UUID,
) -> DocumentType:
    row = get_document_type(db, type_id=type_id, company_id=company_id)
    data = payload.model_dump(exclude_unset=True)
    _validate_unique(
        db,
        company_id=company_id,
        name=data.get("name"),
        code_prefix=data.get("code_prefix"),
        exclude_id=row.id,
    )
    # Flipping is_internal moves every document under this type across the
    # internal/external line, under readers who never moved. Their readings have
    # to be re-checked afterwards.
    internal_changed = "is_internal" in data and data["is_internal"] != row.is_internal
    for field, value in data.items():
        setattr(row, field, value)
    safe_commit(db)
    db.refresh(row)

    if internal_changed:
        from .reading_scope import reconcile_readings_for_document_type

        reconcile_readings_for_document_type(db, type_id=row.id)

    return row


def delete_document_type(db: Session, *, type_id: UUID, company_id: UUID) -> None:
    row = get_document_type(db, type_id=type_id, company_id=company_id)
    # Pre-delete check: refuse if any Document references this type. The FK has
    # ondelete=RESTRICT so PG would also reject at commit-time, but that surfaces
    # as a generic 409. Surfacing a specific message here is friendlier.
    from ..models import Document

    referencing = (
        db.query(Document)
        .filter(Document.type_id == row.id, Document.company_id == company_id)
        .count()
    )
    if referencing > 0:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot delete document type: {referencing} document(s) "
                f"reference it. Reassign or delete those documents first."
            ),
        )
    db.delete(row)
    safe_commit(db)
