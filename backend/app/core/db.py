import logging
import re

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.exc import DataError, IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

from core.config import config

logger = logging.getLogger(__name__)

# sync database setup
engine = create_engine(config.DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# async database setup (if needed)
async_engine = create_async_engine(config.ASYNC_DATABASE_URL)
AsyncSessionLocal = sessionmaker(
    bind=async_engine, class_=AsyncSession, expire_on_commit=False
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


async def get_async_db():
    async with AsyncSessionLocal() as db:
        yield db


# ── Constraint → message ─────────────────────────────────────────────────────
#
# Every IntegrityError used to read "A conflicting record already exists.",
# whatever the cause — a date-order CHECK, a delete of a row still in use, a
# duplicate code — so users couldn't tell what to fix (QA common bug CB-19).
# The message now follows the Postgres error class, and a module can register
# the exact wording for one of its own constraints:
#
#     register_constraint_message(
#         "ck_chem_expiry_after_received",
#         "Expiration must be on or after Date received.",
#     )
#
# Prefer checking in the service before the write (it can name the record that
# already holds a value); this is the backstop for what slips through.

_CONSTRAINT_MESSAGES: dict[str, str] = {}

GENERIC_CONFLICT = "A conflicting record already exists."


def register_constraint_message(constraint_name: str, message: str) -> None:
    _CONSTRAINT_MESSAGES[constraint_name] = message


def _label(column: str) -> str:
    if column.endswith("_id"):
        column = column[:-3]
    text = column.replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else "Value"


def _key_columns(detail: str) -> list[str]:
    match = re.search(r"Key \((.+?)\)=", detail or "")
    if not match:
        return []
    columns = []
    for part in match.group(1).split(","):
        # "lower((name)::text)" → "name"
        name = re.sub(r"[^a-z0-9_]", " ", part.lower()).split()
        name = [n for n in name if n not in ("lower", "text", "trim", "upper", "btrim")]
        if name:
            columns.append(name[-1])
    return [c for c in columns if c != "company_id"]


def integrity_message(exc: IntegrityError) -> str:
    orig = getattr(exc, "orig", None)
    state = getattr(orig, "sqlstate", None)
    diag = getattr(orig, "diag", None)
    constraint = getattr(diag, "constraint_name", None)
    detail = getattr(diag, "message_detail", None) or ""

    if constraint and constraint in _CONSTRAINT_MESSAGES:
        return _CONSTRAINT_MESSAGES[constraint]
    if state == "23505":  # unique_violation
        columns = _key_columns(detail)
        if columns:
            names = " and ".join(_label(c) for c in columns)
            return f"That {names.lower()} is already used by another record."
        return "A record with these details already exists."
    if state == "23503":  # foreign_key_violation
        if "still referenced" in detail:
            return (
                "This record is used by other records and can't be deleted. "
                "Archive it instead."
            )
        columns = _key_columns(detail)
        if columns:
            return f"The selected {_label(columns[0]).lower()} doesn't exist."
        return "A selected record doesn't exist."
    if state == "23502":  # not_null_violation
        column = getattr(diag, "column_name", None)
        return (
            f"{_label(column)} is required."
            if column
            else "A required value is missing."
        )
    if state == "23514":  # check_violation
        return "One of the values isn't allowed. Check the dates and amounts and try again."
    if state == "23P01":  # exclusion_violation
        return "This overlaps an existing record."
    return GENERIC_CONFLICT


def data_error_message(exc: DataError) -> str:
    """Input Postgres refused outright — oversize number or text (CB-07)."""
    state = getattr(getattr(exc, "orig", None), "sqlstate", None)
    if state == "22001":
        return "A text value is too long for its field."
    if state == "22003":
        return "A number is too large for its field."
    if state in ("22007", "22008"):
        return "A date or time is out of range."
    return "One of the values is invalid."


def safe_commit(db: Session) -> None:
    """Commit the current transaction, translating DB errors to HTTP exceptions.
    IntegrityError  → 409 Conflict   (duplicate key, FK violation, etc.)
    SQLAlchemyError → 500 Internal   (connection drop, constraint, etc.)
    The actual exception is always logged at ERROR level before re-raising.
    """
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        logger.exception("Database integrity error")
        raise HTTPException(status_code=409, detail=integrity_message(exc)) from exc
    except DataError as exc:
        db.rollback()
        logger.exception("Database data error")
        raise HTTPException(status_code=422, detail=data_error_message(exc)) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Database error")
        raise HTTPException(
            status_code=500, detail="A database error occurred. Please try again later."
        ) from exc


def safe_flush(db: Session) -> None:
    """Flush pending changes, translating DB errors the way safe_commit does.

    A service that needs a generated id before it commits — to write an audit
    event against the new row, say — has to flush first, and the INSERT happens
    *there*, not at commit. Without this, a CHECK or UNIQUE violation on
    user-supplied data escapes the safe_commit further down as a raw
    IntegrityError and surfaces as a 500 instead of a 409.

    Same translation as safe_commit, so the two are interchangeable from a
    caller's point of view.
    """
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        logger.exception("Database integrity error")
        raise HTTPException(status_code=409, detail=integrity_message(exc)) from exc
    except DataError as exc:
        db.rollback()
        logger.exception("Database data error")
        raise HTTPException(status_code=422, detail=data_error_message(exc)) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Database error")
        raise HTTPException(
            status_code=500, detail="A database error occurred. Please try again later."
        ) from exc


def init_database():
    from .model import BaseModel
    from .model_loader import auto_import_models

    auto_import_models("api.v1")
    # SQLite only — used in tests. PostgreSQL schema is managed by Alembic.
    if config.DATABASE_URL.startswith("sqlite"):
        BaseModel.metadata.create_all(bind=engine)
