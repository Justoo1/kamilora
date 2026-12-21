"""Which rows are one school's, read from the tables themselves (Phase 15e).

The export and the deletion share this map, so what a school takes away is
exactly what is deleted. A row is the school's when:

- its ``company_id`` (or any column pointing at ``companies``) is the school, or
- it has no company of its own (a join table, or a row saved without one such
  as a user's profile, groups and sign-in tokens) and one of its foreign keys
  points at a row of the school's.

Rows with no company and nothing of the school's to point at are shared ones
(built-in security groups, global sequences, the stock locations every
company uses) and are never touched. ``tnt_*`` tables are the operator's
record of the school and are left to their own foreign keys.
"""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass
from functools import cache
from uuid import UUID

from sqlalchemy import ColumnElement, Table, and_, false, or_, select
from sqlalchemy.schema import ForeignKeyConstraint, sort_tables_and_constraints

COMPANIES = "companies"
#: Columns never written to an export: sign-in secrets and keys.
SECRET_COLUMN = re.compile(
    r"(password|secret|token|otp|_hash$|^hash$|encrypted|api_key|private_key)",
    re.IGNORECASE,
)
#: How far a row with no company is followed to find its school.
MAX_DEPTH = 4


def _skipped(table: Table) -> bool:
    return table.name == COMPANIES or table.name.startswith("tnt_")


@cache
def _metadata():
    from core.model import Base
    from core.model_loader import auto_import_models

    auto_import_models("api.v1")
    return Base.metadata


def company_columns(table: Table) -> list:
    return [
        c
        for c in table.columns
        for fk in c.foreign_keys
        if fk.column.table.name == COMPANIES
    ]


def _parent_links(table: Table) -> list[tuple]:
    """(column, parent table, parent column) for each foreign key to
    another table that can hold a school's rows."""
    out = []
    for column in table.columns:
        for fk in column.foreign_keys:
            parent = fk.column.table
            if parent is table or _skipped(parent):
                continue
            out.append((column, parent, fk.column))
    return out


def belongs(table: Table, school_id: UUID, depth: int = 0) -> ColumnElement[bool]:
    """The condition picking the school's rows of ``table``.

    A parent with a company column of its own is matched on it alone: rows
    saved without a company hang directly off one that has it (a profile off
    its user), never off another such row, so one step is enough and the
    query stays small. Join tables are followed up to :data:`MAX_DEPTH`.
    """
    own = company_columns(table)
    direct = or_(*[c == school_id for c in own]) if own else None
    if own and depth > 0:
        return direct
    if depth >= MAX_DEPTH:
        return direct if direct is not None else false()
    via = [
        column.in_(select(parent_column).where(belongs(parent, school_id, depth + 1)))
        for column, parent, parent_column in _parent_links(table)
    ]
    linked = or_(*via) if via else None
    if own and linked is not None:
        # Saved without a company: found through what it belongs to.
        return or_(direct, and_(*[c.is_(None) for c in own], linked))
    if own:
        return direct
    return linked if linked is not None else false()


@dataclass(frozen=True)
class Plan:
    #: Every table that can hold a school's rows, parents before children.
    tables: list[Table]
    #: Foreign keys inside a cycle: set to NULL in the school's rows first.
    cycle_keys: list[ForeignKeyConstraint]


@cache
def plan() -> Plan:
    metadata = _metadata()
    candidates = [t for t in metadata.tables.values() if not _skipped(t)]
    with warnings.catch_warnings():
        # Mutually dependent tables are reported back as cycle keys below.
        warnings.simplefilter("ignore")
        ordered = list(sort_tables_and_constraints(candidates))
    tables = [t for t, _ in ordered if t is not None]
    cycles: list[ForeignKeyConstraint] = []
    for t, fkcs in ordered:
        if t is None:
            cycles.extend(fkcs)
    reachable = [t for t in tables if company_columns(t) or _parent_links(t)]
    return Plan(tables=reachable, cycle_keys=cycles)


def exported_columns(table: Table) -> list:
    return [c for c in table.columns if not SECRET_COLUMN.search(c.name)]
