"""The hourly job that moves schools through their states (Phase 15).

Task ``app.tasks.tenants.lifecycle``, every hour. Each school is judged by its
own date (its time zone), so a school becomes read-only on its own midnight,
not the server's. Running it again the same day changes nothing.

For a school with a plan and a ``covered_until`` date, not held, not closed:

- **Free plan:** a period that has ended rolls on (no invoice), and the next
  plan, if one was chosen, starts.
- **Lapsed** = days since ``covered_until``. The grace is ``grace_days`` once
  the school has paid an invoice, none for a trial:
  - lapsed > grace → read-only;
  - lapsed > grace + ``read_only_days`` → switched off.
- **Covered again** (an operator moved the date, a payment extended it): a
  read-only or switched-off school works again at once.
- **Emails** (kind ``platform``, sent even to a switched-off school): the
  trial ends in 7 days, in 1 day; the school became read-only; it was
  switched off. Sent to the school's administrators.

Billing (15d, ``billing.cycle``) runs first for each school: paid invoices
move ``covered_until``, a paid period's plan takes over, and the next invoice
is issued ``invoice_days_before`` days before the cover ends.
"""

from __future__ import annotations

import logging
from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from . import billing
from .accounts import day_text, get_settings, log, set_state, today_for
from .models import AccountState, TntAccount, TntInvoice, TntSettings
from .notices import notify_admins

_log = logging.getLogger(__name__)

TRIAL_NOTICES = (7, 1)


def has_paid(db: Session, account: TntAccount) -> bool:
    return (
        db.query(TntInvoice.id)
        .filter(TntInvoice.account_id == account.id, TntInvoice.applied_at.isnot(None))
        .first()
        is not None
    )


def working_state(db: Session, account: TntAccount) -> AccountState:
    """What a covered school goes back to: active once it has paid (or is on
    a free plan), else still on trial."""
    from .services import is_free

    if account.plan is not None and is_free(account.plan):
        return AccountState.active
    return AccountState.active if has_paid(db, account) else AccountState.trial


def start_next_period(db: Session, account: TntAccount) -> None:
    """A new period starts: the plan chosen for it takes over."""
    if account.next_plan_id is None:
        return
    before = account.plan.name if account.plan else "No plan"
    account.plan_id = account.next_plan_id
    account.next_plan_id = None
    db.flush()
    db.refresh(account)
    log(
        db,
        account,
        "plan",
        f"Plan: {before} → {account.plan.name} (new period).",
        visible_to_school=True,
    )


def _renew_free(db: Session, account: TntAccount, today: date) -> None:
    from .services import add_months, is_free

    if not is_free(account.plan) or account.state == AccountState.trial:
        return
    if account.covered_until >= today:
        return
    until = account.covered_until
    while until < today:
        until = add_months(until, account.plan.period_months)
    account.covered_until = until
    log(db, account, "cover", f"Free plan renewed until {day_text(until)}.")
    start_next_period(db, account)


def _notice_key(kind: str, account: TntAccount) -> str:
    return f"{kind}@{account.covered_until.isoformat()}"


def _trial_notices(db: Session, account: TntAccount, today: date) -> None:
    if account.state != AccountState.trial:
        return
    left = (account.covered_until - today).days
    sent = set(account.notices_sent or [])
    for days in TRIAL_NOTICES:
        key = _notice_key(f"trial_{days}", account)
        if left <= days and key not in sent:
            # Only the most pressing one: a trial extended to 3 days left
            # gets the 7-day email, not both.
            due = [d for d in TRIAL_NOTICES if left <= d]
            notify_admins(db, account, "trial_ends", days_left=max(left, 0))
            for d in due:
                sent.add(_notice_key(f"trial_{d}", account))
            break
    current = account.covered_until.isoformat()
    account.notices_sent = sorted(k for k in sent if k.endswith(current))


def step(db: Session, account: TntAccount, settings: TntSettings, today: date) -> None:
    """One school, one run. Flushes, never commits."""
    if account.held or account.state == AccountState.closed:
        return
    if account.plan is None or account.covered_until is None:
        return
    _renew_free(db, account, today)
    lapsed = (today - account.covered_until).days
    grace = settings.grace_days if has_paid(db, account) else 0
    shut_after = grace + settings.read_only_days
    state = account.state
    if lapsed <= 0:
        if state in (AccountState.read_only, AccountState.off):
            set_state(
                db,
                account,
                working_state(db, account),
                reason="Covered again.",
            )
        _trial_notices(db, account, today)
        return
    was_trial = state == AccountState.trial
    if state in (AccountState.trial, AccountState.active, AccountState.read_only):
        if lapsed > shut_after:
            set_state(
                db,
                account,
                AccountState.off,
                reason=(
                    f"Read-only for {settings.read_only_days} days with nothing paid."
                ),
            )
            notify_admins(db, account, "off")
        elif lapsed > grace and state != AccountState.read_only:
            set_state(
                db,
                account,
                AccountState.read_only,
                reason=(
                    "The trial ended."
                    if was_trial
                    else f"Unpaid {grace} days after the period ended."
                ),
            )
            notify_admins(db, account, "read_only", was_trial=was_trial)


def run(db: Session, *, account_ids: list[UUID] | None = None) -> int:
    """Every school (or the ones named); returns how many changed state."""
    settings = get_settings(db)
    query = db.query(TntAccount).filter(
        TntAccount.school_id.isnot(None),
        TntAccount.deleted_at.is_(None),
        TntAccount.plan_id.isnot(None),
        TntAccount.covered_until.isnot(None),
    )
    if account_ids is not None:
        query = query.filter(TntAccount.id.in_(account_ids))
    changed = 0
    for account_id in [a.id for a in query.all()]:
        account = db.get(TntAccount, account_id)
        before = account.state
        today = today_for(db, account.school_id)
        try:
            billing.cycle(db, account, settings, today)
        except Exception:
            # A school whose invoice can't be issued still gets its state step.
            db.rollback()
            _log.exception("tenants: billing failed for account %s", account_id)
            account = db.get(TntAccount, account_id)
        try:
            step(db, account, settings, today)
            db.commit()
        except Exception:
            db.rollback()
            _log.exception("tenants: lifecycle failed for account %s", account_id)
            continue
        if account.state != before:
            changed += 1
    if account_ids is None:
        try:
            from .export import drop_expired, give_up_stale

            give_up_stale(db)
            drop_expired(db)
        except Exception:
            db.rollback()
            _log.exception("tenants: dropping expired exports failed")
    return changed
