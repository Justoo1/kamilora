"""Copying one school between two databases (Phase 15f): restoring a school
from a backup without touching any other school.

The runbook ("Restoring one school from a backup" in
``docs/SERVER_SETUP_GUIDE.md``): restore the backup into a scratch database,
bring it to the code's migration head, then run
``backend/scripts/copy_school.py --from <scratch url> --company <id>``, which
calls :func:`copy_school` with the scratch database as ``source`` and the
live one as ``target``. Which rows are the school's is ``school_data``'s map,
the same one the export and the deletion read.

- The school must not exist in the target, or ``replace=True`` deletes it
  there first (``closing.purge``): the backup's copy then stands alone.
- Rows go in parents first, in one transaction of the caller's: anything the
  target refuses (an email now used by another school, a missing built-in row)
  stops it, and the caller rolls back.
- The school's account in the target (kept after a deletion, with its name
  and history) is pointed at the company again and gets a history line; with
  none there, the backup's is copied.
- Stored files are not in the database: :func:`copy_school` returns their keys
  so they can be restored from the storage backup.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from . import school_data
from .models import AccountState, TntAccount, TntEvent, TntStorageObject

BATCH = 1000


class RestoreError(Exception):
    """Something that stops the copy before it starts."""


@dataclass
class CopyResult:
    rows: dict[str, int] = field(default_factory=dict)
    #: (backend, key) of every stored file the school had in the source.
    files: list[tuple[str, str]] = field(default_factory=list)


def _companies(session: Session):
    return school_data._metadata().tables[school_data.COMPANIES]


def copy_school(
    source: Session, target: Session, school_id: UUID, *, replace: bool = False
) -> CopyResult:
    """Copy the school's rows from ``source`` into ``target``. Flushes
    ``target``, never commits."""
    companies = _companies(source)
    company = (
        source.execute(select(companies).where(companies.c.id == school_id))
        .mappings()
        .first()
    )
    if company is None:
        raise RestoreError(f"The source database has no company {school_id}.")
    there = target.execute(
        select(companies.c.id).where(companies.c.id == school_id)
    ).first()
    if there is not None:
        if not replace:
            raise RestoreError(
                "The school exists in the target database. Run with --replace to "
                "delete it there and put the backup's copy in its place."
            )
        from .closing import purge

        purge(target, school_id)

    plan = school_data.plan()
    # Keys inside a cycle, and keys to a row of the same table (a location
    # inside another), go in empty and are filled once every row exists.
    cycle_columns: dict[str, set[str]] = {}
    for fkc in plan.cycle_keys:
        cycle_columns.setdefault(fkc.parent.name, set()).update(
            c.name for c in fkc.columns
        )
    for table in plan.tables:
        for fkc in table.foreign_key_constraints:
            if fkc.referred_table is table:
                cycle_columns.setdefault(table.name, set()).update(
                    c.name for c in fkc.columns
                )

    result = CopyResult()
    target.execute(insert(companies), [dict(company)])
    result.rows[school_data.COMPANIES] = 1
    deferred: list[tuple] = []
    for table in plan.tables:
        empty = cycle_columns.get(table.name, set())
        rows = source.execute(
            select(table)
            .where(school_data.belongs(table, school_id))
            .execution_options(yield_per=BATCH)
        )
        count = 0
        for batch in rows.mappings().partitions(BATCH):
            values = []
            for row in batch:
                value = dict(row)
                if empty:
                    later = {k: value[k] for k in empty if value.get(k) is not None}
                    if later:
                        deferred.append((table, value, later))
                        for k in later:
                            value[k] = None
                values.append(value)
            target.execute(insert(table), values)
            count += len(values)
        if count:
            result.rows[table.name] = count
    for table, value, later in deferred:
        key = {c.name: value[c.name] for c in table.primary_key.columns}
        target.execute(
            update(table)
            .where(*[table.c[k] == v for k, v in key.items()])
            .values(**later)
        )

    _copy_storage_records(source, target, school_id, result)
    _point_account(source, target, school_id)
    target.flush()
    return result


def _copy_storage_records(
    source: Session, target: Session, school_id: UUID, result: CopyResult
) -> None:
    rows = (
        source.execute(
            select(TntStorageObject.__table__).where(
                TntStorageObject.school_id == school_id
            )
        )
        .mappings()
        .all()
    )
    if rows:
        target.execute(
            pg_insert(TntStorageObject.__table__)
            .values([dict(r) for r in rows])
            .on_conflict_do_nothing()
        )
    result.files = [(r["backend"], r["key"]) for r in rows]


def _point_account(source: Session, target: Session, school_id: UUID) -> None:
    backup = (
        source.execute(
            select(TntAccount.__table__).where(TntAccount.school_id == school_id)
        )
        .mappings()
        .first()
    )
    account = None
    if backup is not None:
        account = target.get(TntAccount, backup["id"])
    if account is None:
        account = (
            target.query(TntAccount).filter(TntAccount.school_id == school_id).first()
        )
    if account is None and backup is not None:
        values = dict(backup)
        from .models import TntPlan

        for key in ("plan_id", "next_plan_id"):
            if values.get(key) and target.get(TntPlan, values[key]) is None:
                values[key] = None
        target.execute(insert(TntAccount.__table__), [values])
        target.flush()
        account = target.get(TntAccount, values["id"])
    if account is None:
        return
    account.school_id = school_id
    account.deleted_at = None
    if backup is not None:
        account.state = backup["state"]
        account.closed_at = backup["closed_at"]
        account.delete_after = backup["delete_after"]
    elif account.state == AccountState.closed:
        account.state = AccountState.off
    target.add(
        TntEvent(
            account_id=account.id,
            kind="restored",
            body="Restored from a backup.",
            visible_to_school=True,
        )
    )
