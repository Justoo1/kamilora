"""Closing a school, and deleting its data for good (Phase 15e).

Closing (an operator, with a reason) switches the school off at once and
sets ``delete_after`` to today + ``delete_after_days``; its administrators
can still sign in, see Settings → Subscription and export. Until then an
operator can reopen it. After that date an operator deletes it, typing its
name: the task ``app.tasks.tenants.delete_school`` removes every row of the
school's (``school_data``), its stored files and exports, then the company.
``tnt_accounts`` (with the name) and ``tnt_events`` stay as the record.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from core import storage
from core.db import safe_commit
from core.validators import field_error

from . import accounts, school_data
from .accounts import log, set_state
from .models import AccountState, TntAccount, TntExport, TntStorageObject

logger = logging.getLogger(__name__)


def _not_billing_company(db: Session, account: TntAccount) -> None:
    if (
        account.school_id is not None
        and account.school_id == accounts.billing_company_id(db)
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This is the billing company, which runs the server: it can't be closed.",
        )


def close(
    db: Session, account: TntAccount, *, reason: str, actor_id: UUID
) -> TntAccount:
    if account.deleted_at is not None or account.school_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This school's data is deleted.")
    if account.state == AccountState.closed:
        raise HTTPException(status.HTTP_409_CONFLICT, "This school is already closed.")
    _not_billing_company(db, account)
    settings = accounts.get_settings(db)
    today = accounts.today_for(db, account.school_id)
    set_state(db, account, AccountState.closed, reason=reason, actor_id=actor_id)
    account.closed_at = accounts.now()
    account.delete_after = today + timedelta(days=settings.delete_after_days)
    account.support_until = None
    log(
        db,
        account,
        "closed",
        f"Closed. Its data can be deleted from {accounts.day_text(account.delete_after)}; "
        "until then its administrators can sign in and export it.",
        actor_id=actor_id,
        visible_to_school=True,
    )
    safe_commit(db)
    accounts.forget(account.school_id)
    return account


def reopen(
    db: Session, account: TntAccount, *, reason: str, actor_id: UUID
) -> TntAccount:
    """Back to work: switched off for a moment, then judged by the hourly
    rules at once (covered → trial or active, else read-only or off)."""
    if account.deleted_at is not None or account.school_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This school's data is deleted.")
    if account.state != AccountState.closed:
        raise HTTPException(status.HTTP_409_CONFLICT, "This school isn't closed.")
    judged = account.plan_id is not None and account.covered_until is not None
    # A school with no plan or no end date is never judged: it simply works.
    set_state(
        db,
        account,
        AccountState.off if judged else AccountState.active,
        reason=f"Reopened. {reason}",
        actor_id=actor_id,
    )
    safe_commit(db)
    if judged:
        from .lifecycle import run

        run(db, account_ids=[account.id])
        db.refresh(account)
    return account


def check_delete(db: Session, account: TntAccount, typed_name: str) -> None:
    if account.deleted_at is not None or account.school_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This school's data is already deleted."
        )
    if account.state != AccountState.closed or account.delete_after is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Close the school before deleting it."
        )
    _not_billing_company(db, account)
    today = accounts.today_for(db, account.school_id)
    if today < account.delete_after:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Its data is kept until {accounts.day_text(account.delete_after)}: it can be "
            "deleted from that day.",
        )
    if (
        " ".join(typed_name.split()).casefold()
        != " ".join(account.school_name.split()).casefold()
    ):
        raise field_error("name", "Type the school's name exactly as shown.")


def request_delete(
    db: Session, account: TntAccount, *, typed_name: str, actor_id: UUID
) -> None:
    check_delete(db, account, typed_name)
    log(
        db,
        account,
        "deleting",
        "Deleting the school's data for good.",
        actor_id=actor_id,
    )
    safe_commit(db)
    from app.tasks.tenants import delete_school

    delete_school.delay(str(account.id), str(actor_id))


# ── The deletion itself (the task) ────────────────────────────────────────────


def purge(db: Session, school_id: UUID) -> dict[str, int]:
    """Delete every row of the school's, then the company. One transaction:
    anything refusing (a row elsewhere still pointing at the school's) rolls
    all of it back. Returns the rows deleted per table. Files are deleted
    after the commit by :func:`delete_school`."""
    from api.v1.company.models import Company

    plan = school_data.plan()
    # Keys inside a cycle can't be ordered: empty them in the school's rows.
    for fkc in plan.cycle_keys:
        table = fkc.parent
        values = {c.name: None for c in fkc.columns}
        db.execute(
            update(table)
            .where(school_data.belongs(table, school_id))
            .values(**values)
            .execution_options(synchronize_session=False)
        )
    counts: dict[str, int] = {}
    for table in reversed(plan.tables):
        result = db.execute(
            delete(table)
            .where(school_data.belongs(table, school_id))
            .execution_options(synchronize_session=False)
        )
        if result.rowcount:
            counts[table.name] = result.rowcount
    db.execute(delete(Company).where(Company.id == school_id))
    return counts


def delete_school(db: Session, account_id: UUID, actor_id: UUID | None) -> bool:
    """Runs on the worker. Never raises; a failure is written to the
    school's history and leaves everything as it was."""
    account = db.get(TntAccount, account_id)
    if account is None or account.school_id is None or account.deleted_at is not None:
        return False
    school_id = account.school_id
    files = [
        (o.backend, o.key)
        for o in db.query(TntStorageObject).filter(
            TntStorageObject.school_id == school_id
        )
    ] + [
        (e.backend, e.key)
        for e in db.query(TntExport).filter(
            TntExport.school_id == school_id, TntExport.key.isnot(None)
        )
    ]
    try:
        counts = purge(db, school_id)
        account = db.get(TntAccount, account_id)
        account.deleted_at = accounts.now()
        log(
            db,
            account,
            "deleted",
            f"Deleted for good: {sum(counts.values())} rows in {len(counts)} tables "
            f"and {accounts.count_text(len(files), 'file')}.",
            actor_id=actor_id,
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001 — reported in the history
        logger.exception("tenants: deleting school %s failed", school_id)
        db.rollback()
        account = db.get(TntAccount, account_id)
        log(
            db,
            account,
            "deleting",
            f"Deleting failed, nothing was deleted: {str(exc)[:300]}",
            actor_id=actor_id,
        )
        db.commit()
        return False
    accounts.forget(school_id)
    for backend, key in files:
        storage.delete_stored(backend, key, _record_gone=False)
    return True
