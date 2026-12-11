from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import WordException
from ..schemas import WordExceptionCreate


def list_word_exceptions(db: Session, *, company_id: UUID) -> list[WordException]:
    return (
        db.query(WordException)
        .filter(WordException.company_id == company_id)
        .order_by(WordException.word.asc())
        .all()
    )


def create_word_exception(
    db: Session, *, payload: WordExceptionCreate, company_id: UUID
) -> WordException:
    word = payload.word.strip().lower()
    existing = (
        db.query(WordException)
        .filter(
            WordException.company_id == company_id,
            WordException.word == word,
        )
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Word exception '{word}' already exists in this tenant",
        )
    row = WordException(company_id=company_id, word=word)
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def delete_word_exception(db: Session, *, exception_id: UUID, company_id: UUID) -> None:
    row = (
        db.query(WordException)
        .filter(
            WordException.id == exception_id,
            WordException.company_id == company_id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Word exception not found")
    db.delete(row)
    safe_commit(db)
