"""Phase 15b: the hourly job moves schools through their states."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from api.v1.tenants import accounts, lifecycle
from api.v1.tenants.models import AccountState, TntAccount, TntEvent, TntInvoice
from core.validators import company_today

from .conftest import put_on


def _run(db, account):
    with patch("api.v1.tenants.lifecycle.notify_admins") as notify:
        lifecycle.run(db, account_ids=[account.id])
    db.expire_all()
    return db.get(TntAccount, account.id), notify


def _paid(db, account):
    db.add(
        TntInvoice(
            account_id=account.id,
            invoice_id=uuid.uuid4(),
            period_start=account.covered_until - timedelta(days=365),
            period_end=account.covered_until,
            amount=100,
            applied_at=datetime.now(UTC),
        )
    )
    db.commit()


def test_a_running_trial_stays(db, school, plan):
    today = company_today(db, school.id)
    account = put_on(
        db, school, plan, state=AccountState.trial, covered_until=today + timedelta(20)
    )
    account, notify = _run(db, account)
    assert account.state == AccountState.trial
    notify.assert_not_called()


def test_trial_reminders_go_once(db, school, plan):
    today = company_today(db, school.id)
    account = put_on(
        db, school, plan, state=AccountState.trial, covered_until=today + timedelta(7)
    )
    account, notify = _run(db, account)
    notify.assert_called_once()
    assert notify.call_args.args[2] == "trial_ends"
    assert notify.call_args.kwargs["days_left"] == 7
    account, notify = _run(db, account)
    notify.assert_not_called()

    account.covered_until = today + timedelta(1)
    db.commit()
    account, notify = _run(db, account)
    notify.assert_called_once()
    assert notify.call_args.kwargs["days_left"] == 1


def test_an_ended_trial_becomes_read_only_then_off(db, school, plan):
    settings = accounts.get_settings(db)
    today = company_today(db, school.id)
    account = put_on(
        db, school, plan, state=AccountState.trial, covered_until=today - timedelta(1)
    )
    account, notify = _run(db, account)
    assert account.state == AccountState.read_only
    assert notify.call_args.args[2] == "read_only"
    assert notify.call_args.kwargs["was_trial"] is True
    event = (
        db.query(TntEvent)
        .filter(TntEvent.account_id == account.id, TntEvent.kind == "state")
        .one()
    )
    assert event.visible_to_school
    assert "The trial ended." in event.body

    account.covered_until = today - timedelta(days=settings.read_only_days + 1)
    db.commit()
    account, notify = _run(db, account)
    assert account.state == AccountState.off
    assert notify.call_args.args[2] == "off"


def test_a_paid_school_gets_its_grace(db, school, plan):
    settings = accounts.get_settings(db)
    today = company_today(db, school.id)
    account = put_on(
        db,
        school,
        plan,
        state=AccountState.active,
        covered_until=today - timedelta(days=settings.grace_days),
    )
    _paid(db, account)
    account, _ = _run(db, account)
    assert account.state == AccountState.active

    account.covered_until = today - timedelta(days=settings.grace_days + 1)
    db.commit()
    account, notify = _run(db, account)
    assert account.state == AccountState.read_only
    assert notify.call_args.kwargs["was_trial"] is False


def test_covered_again_works_again_at_once(db, school, plan):
    today = company_today(db, school.id)
    account = put_on(
        db, school, plan, state=AccountState.off, covered_until=today + timedelta(30)
    )
    account, _ = _run(db, account)
    # Never paid: back on its trial.
    assert account.state == AccountState.trial
    _paid(db, account)
    account.state = AccountState.read_only
    db.commit()
    account, _ = _run(db, account)
    assert account.state == AccountState.active


def test_held_schools_are_left_alone(db, school, plan):
    today = company_today(db, school.id)
    account = put_on(
        db, school, plan, state=AccountState.trial, covered_until=today - timedelta(5)
    )
    account.held = True
    db.commit()
    account, _ = _run(db, account)
    assert account.state == AccountState.trial


def test_a_free_plan_renews_itself(db, school, plan):
    plan.base_price = 0
    plan.per_student_price = 0
    plan.period_months = 1
    db.commit()
    today = company_today(db, school.id)
    account = put_on(
        db, school, plan, state=AccountState.active, covered_until=today - timedelta(3)
    )
    account, notify = _run(db, account)
    assert account.state == AccountState.active
    assert account.covered_until >= today
    notify.assert_not_called()


def test_schools_without_a_plan_are_never_touched(db, school):
    account = put_on(db, school, None, state=AccountState.active)
    account, _ = _run(db, account)
    assert account.state == AccountState.active


def test_add_months_keeps_the_month_end():
    from datetime import date

    from api.v1.tenants.services import add_months

    assert add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert add_months(date(2027, 11, 15), 3) == date(2028, 2, 15)
    assert add_months(date(2027, 1, 1), 12) == date(2028, 1, 1)
