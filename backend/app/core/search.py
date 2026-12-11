"""Free-text search helpers shared by every list endpoint.

A search box's text goes to Postgres as an ``ILIKE`` pattern. Passed through
raw, ``%`` and ``_`` in that text are wildcards, so searching for "%" matches
every row (QA common bug CB-15). Build every search filter through
``ilike_any`` (or ``contains_pattern`` + ``escape=LIKE_ESCAPE``) instead of
``f"%{q}%"``.
"""

from sqlalchemy import or_
from sqlalchemy.sql.elements import ColumnElement

LIKE_ESCAPE = "\\"


def escape_like(term: str) -> str:
    """Escape LIKE metacharacters so ``term`` matches only itself."""
    return (
        term.replace(LIKE_ESCAPE, LIKE_ESCAPE * 2)
        .replace("%", f"{LIKE_ESCAPE}%")
        .replace("_", f"{LIKE_ESCAPE}_")
    )


def contains_pattern(term: str) -> str:
    """``%<escaped term>%`` — pair it with ``escape=LIKE_ESCAPE`` on the ilike."""
    return f"%{escape_like(term.strip())}%"


def ilike_any(term: str | None, *columns) -> ColumnElement[bool] | None:
    """An OR of case-insensitive "contains" matches of ``term`` over ``columns``.

    Returns None for a blank term so callers can write::

        cond = ilike_any(q, Model.name, Model.code)
        if cond is not None:
            query = query.filter(cond)
    """
    if term is None or not term.strip():
        return None
    pattern = contains_pattern(term)
    return or_(*(column.ilike(pattern, escape=LIKE_ESCAPE) for column in columns))
