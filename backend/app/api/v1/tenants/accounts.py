"""A school's account: its plan, its state and its history (Phase 15).

Every company has one ``TntAccount``. A company that existed before Phase 15,
or the company that runs the server, has one with no plan: no limits, never
billed, never switched off by the daily job.

The guard (``guard.py``) asks ``state_of`` on every signed-in request, so the
answer is cached in-process for ``STATE_TTL`` seconds; anything that changes a
state calls ``forget`` so this process sees it at once (other processes within
the TTL).
"""

from __future__ import annotations

import time
from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit

from .models import (
    STATE_LABELS,
    AccountState,
    SignupVia,
    TntAccount,
    TntEvent,
    TntSettings,
)

STATE_TTL = 30.0
_cache: dict[UUID, tuple[float, AccountState, bool]] = {}

#: States in which the school's staff work normally.
WORKING = (AccountState.trial, AccountState.active)
#: States in which nothing answers but sign-in, subscription and export.
SHUT = (AccountState.off, AccountState.closed)


def now() -> datetime:
    return datetime.now(UTC)


# ── Settings ──────────────────────────────────────────────────────────────────


def day_text(value: date) -> str:
    """A date in history lines and emails: "21 Jan 2027", the same for every
    school whatever its date format, and never read the wrong way round."""
    return f"{value.day} {value.strftime('%b %Y')}"


def count_text(n: int, word: str) -> str:
    """ "1 file", "3 files"."""
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def get_settings(db: Session) -> TntSettings:
    row = db.query(TntSettings).order_by(TntSettings.created_at).first()
    if row is None:
        row = TntSettings()
        db.add(row)
        safe_commit(db)
        db.refresh(row)
    return row


def billing_company_id(db: Session) -> UUID | None:
    return get_settings(db).billing_company_id


def billing_currency(db: Session) -> str:
    """The currency plans are priced and invoiced in: the billing company's."""
    from api.v1.company.models import Company

    company_id = billing_company_id(db)
    company = db.get(Company, company_id) if company_id else None
    return ((company.default_currency if company else None) or "USD").upper()


# ── Accounts ──────────────────────────────────────────────────────────────────


def find_account(db: Session, school_id: UUID) -> TntAccount | None:
    return db.query(TntAccount).filter(TntAccount.school_id == school_id).first()


def account_for(db: Session, school_id: UUID) -> TntAccount:
    """The school's account, made (active, no plan) the first time it is
    asked for, as for a company that existed before Phase 15."""
    row = find_account(db, school_id)
    if row is not None:
        return row
    from api.v1.company.models import Company

    company = db.get(Company, school_id)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "School not found.")
    row = TntAccount(
        school_id=school_id,
        school_name=company.company_name,
        state=AccountState.active,
        signed_up_via=SignupVia.existing,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def account_or_404(db: Session, account_id: UUID) -> TntAccount:
    row = db.get(TntAccount, account_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "School not found.")
    return row


# ── State, cached for the guard ───────────────────────────────────────────────


def state_of(db: Session, school_id: UUID | None) -> tuple[AccountState, bool]:
    """(state, support access on) for the guard. A company with no account
    yet works normally (``account_for`` makes one when someone looks)."""
    if school_id is None:
        return AccountState.active, False
    hit = _cache.get(school_id)
    clock = time.monotonic()
    if hit is not None and clock - hit[0] < STATE_TTL:
        return hit[1], hit[2]
    row = (
        db.query(TntAccount.state, TntAccount.support_until)
        .filter(TntAccount.school_id == school_id)
        .first()
    )
    state = row.state if row else AccountState.active
    support = bool(row and row.support_until and row.support_until > now())
    _cache[school_id] = (clock, state, support)
    return state, support


def school_shut(db: Session, school_id: UUID | None) -> bool:
    """Switched off or closed: nothing of the school answers in public."""
    return state_of(db, school_id)[0] in SHUT


def forget(school_id: UUID | None = None) -> None:
    if school_id is None:
        _cache.clear()
    else:
        _cache.pop(school_id, None)


# ── History ───────────────────────────────────────────────────────────────────


def actor_label(db: Session, actor_id: UUID | None) -> str | None:
    if actor_id is None:
        return None
    from api.v1.users.models import User

    user = db.get(User, actor_id)
    if user is None:
        return None
    name = user.profile.full_name if user.profile else None
    return name or user.email


def log(
    db: Session,
    account: TntAccount,
    kind: str,
    body: str,
    *,
    actor_id: UUID | None = None,
    visible_to_school: bool = False,
) -> TntEvent:
    """Add a line to the school's history. Flushes, never commits."""
    event = TntEvent(
        account_id=account.id,
        actor_id=actor_id,
        actor_name=actor_label(db, actor_id),
        kind=kind,
        body=body,
        visible_to_school=visible_to_school,
    )
    db.add(event)
    db.flush()
    return event


def set_state(
    db: Session,
    account: TntAccount,
    state: AccountState,
    *,
    reason: str,
    actor_id: UUID | None = None,
) -> bool:
    """Move the school to ``state`` and log it (visible to the school).
    Returns False when it was already there. Flushes, never commits."""
    if account.state == state:
        return False
    before = account.state
    account.state = state
    account.state_since = now()
    account.state_reason = reason
    if state == AccountState.closed:
        account.closed_at = now()
    elif before == AccountState.closed:
        account.closed_at = None
        account.delete_after = None
    log(
        db,
        account,
        "state",
        f"{STATE_LABELS[before]} → {STATE_LABELS[state]}: {reason}",
        actor_id=actor_id,
        visible_to_school=True,
    )
    db.flush()
    forget(account.school_id)
    return True


def today_for(db: Session, school_id: UUID | None) -> date:
    """Today in the school's own time zone (UTC for a deleted school)."""
    if school_id is None:
        return now().date()
    from core.validators import company_today

    return company_today(db, school_id)
