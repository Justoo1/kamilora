"""Emails to guardians: bills when posted, receipts, and fee reminders
(manual and on the schedule, never past the limit per bill). Each kind is
off unless switched on; a bill or receipt is emailed once."""

from datetime import date
from unittest.mock import patch

import pytest

from api.v1.company.models import EmailNotificationSetting
from core.email_settings import FEES_BILLS, FEES_RECEIPTS, FEES_REMINDERS

from .conftest import F, bills_of, fget, fpost, guardian, pay, run_billing, thread


def _switch(db, company_id, kind, enabled=True):
    db.query(EmailNotificationSetting).filter(
        EmailNotificationSetting.company_id == company_id,
        EmailNotificationSetting.category == kind,
    ).delete()
    db.add(
        EmailNotificationSetting(company_id=company_id, category=kind, enabled=enabled)
    )
    db.commit()


@pytest.fixture
def sent():
    with patch("core.mail_engines.send_email") as send:
        yield send


def _to(sent):
    return sorted(c.kwargs["to"].lower() for c in sent.call_args_list)


def test_bills_emailed_once_when_posted(
    client, db, school, manager, fee_manager, world, sent
):
    _switch(db, school.id, FEES_BILLS)
    _switch(db, school.id, FEES_RECEIPTS, False)
    kofi = world["kids"]["Kofi"]
    guardian(client, manager["headers"], kofi["id"], "Akua Mensah", "KWAME@example.com")
    h = fee_manager["headers"]
    run_billing(client, h, world["term"])
    assert _to(sent) == ["efua@example.com", "kwame@example.com"], (
        "one email per address; Yaw's guardian has none"
    )
    mail = next(
        c.kwargs
        for c in sent.call_args_list
        if c.kwargs["to"].lower() == "kwame@example.com"
    )
    assert mail["subject"].startswith("Kofi Mensah: fee bill ")
    assert "Kwame Mensah and Akua Mensah" in mail["html_body"]
    assert bytes(mail["attachments"][0]["content"]).startswith(b"%PDF")

    bill = bills_of(client, h, kofi["id"])[0]
    assert bill["emailed_at"] is not None
    r = client.post(f"{F}/bills/{bill['id']}/email", headers=h)
    assert r.status_code == 409 and "already been emailed" in r.text
    yaw_bill = bills_of(client, h, world["kids"]["Yaw"]["id"])[0]
    assert yaw_bill["emailed_at"] is None
    assert "no guardian of the student has an email address" in thread(
        client, h, "fee_bills", yaw_bill["id"]
    )

    # Once Yaw's guardian has an address, the Email button sends it.
    sent.reset_mock()
    guardian(
        client,
        manager["headers"],
        world["kids"]["Yaw"]["id"],
        "Abena Boateng",
        "abena@example.com",
    )
    assert fpost(client, h, f"/bills/{yaw_bill['id']}/email", {}, 200) == {
        "queued": 1,
        "no_address": 0,
    }
    assert _to(sent) == ["abena@example.com"]


def test_switched_off_sends_nothing(
    client, db, school, fee_manager, bursar, world, sent
):
    for kind in (FEES_BILLS, FEES_RECEIPTS, FEES_REMINDERS):
        _switch(db, school.id, kind, False)
    run_billing(client, fee_manager["headers"], world["term"])
    receipt = pay(
        client,
        bursar["headers"],
        world["kids"]["Kofi"]["id"],
        "10",
        world["journals"]["cash"]["id"],
    )
    assert sent.call_count == 0
    r = client.post(f"{F}/receipts/{receipt['id']}/email", headers=bursar["headers"])
    assert r.status_code == 409 and "switched off" in r.text
    r = client.post(
        f"{F}/reminders/send",
        headers=bursar["headers"],
        json={"student_ids": [world["kids"]["Kofi"]["id"]]},
    )
    assert r.status_code == 409 and "switched off" in r.text


def test_receipt_emailed_once(client, db, school, fee_manager, bursar, world, sent):
    _switch(db, school.id, FEES_BILLS, False)
    _switch(db, school.id, FEES_RECEIPTS)
    run_billing(client, fee_manager["headers"], world["term"])
    receipt = pay(
        client,
        bursar["headers"],
        world["kids"]["Ama"]["id"],
        "500",
        world["journals"]["momo"]["id"],
    )
    assert _to(sent) == ["efua@example.com"]
    mail = sent.call_args.kwargs
    assert mail["subject"] == f"Ama Owusu: receipt {receipt['number']}"
    assert "GHS 500.00" in mail["html_body"]
    out = fget(client, bursar["headers"], f"/receipts/{receipt['id']}")
    assert out["emailed_at"] is not None
    r = client.post(f"{F}/receipts/{receipt['id']}/email", headers=bursar["headers"])
    assert r.status_code == 409


def _settings(client, h, world, **changes):
    r = client.put(
        f"{F}/settings",
        headers=h,
        json={
            "sales_journal_id": world["journals"]["sales"]["id"],
            "payment_journal_ids": [world["journals"]["cash"]["id"]],
            "reminders_enabled": True,
            "reminder_first_after_days": 7,
            "reminder_repeat_days": 14,
            "reminder_max_count": 2,
            **changes,
        },
    )
    assert r.status_code == 200, r.text


def test_automatic_reminders_follow_the_schedule(
    client, db, school, clock, fee_manager, world, sent
):
    from api.v1.fees.models import ReminderKind
    from api.v1.fees.services.notices import send_reminder_emails

    _switch(db, school.id, FEES_BILLS, False)
    _switch(db, school.id, FEES_REMINDERS)
    h = fee_manager["headers"]
    _settings(client, h, world)
    run_billing(client, h, world["term"])  # due 19 Jan

    def run(day):
        clock.today = day
        sent.reset_mock()
        send_reminder_emails(db, school.id, kind=ReminderKind.automatic)
        return _to(sent)

    assert run(date(2026, 1, 25)) == [], "6 days overdue: not yet"
    assert run(date(2026, 1, 26)) == ["efua@example.com", "kwame@example.com"]
    mail = next(
        c.kwargs for c in sent.call_args_list if c.kwargs["to"] == "kwame@example.com"
    )
    assert mail["subject"] == "Kofi Mensah: fees overdue"
    assert "GHS 1,800.00" in mail["html_body"]
    assert run(date(2026, 2, 8)) == [], "13 days since the last"
    assert run(date(2026, 2, 9)) == ["efua@example.com", "kwame@example.com"]
    assert run(date(2026, 3, 9)) == [], "two reminders per bill at most"

    log = fget(client, h, "/reminders", student_id=world["kids"]["Kofi"]["id"])
    assert log["total"] == 2
    assert all(r["kind"] == "automatic" and r["amount"] == 1800 for r in log["items"])
    assert "Automatic fee reminder sent to kwame@example.com" in thread(
        client,
        h,
        "fee_bills",
        bills_of(client, h, world["kids"]["Kofi"]["id"])[0]["id"],
    )

    # A new bill can still be reminded about; the old one is not named again.
    clock.today = date(2026, 3, 10)
    fpost(
        client,
        h,
        "/bills/extra",
        {
            "student_id": world["kids"]["Kofi"]["id"],
            "date": "2026-03-10",
            "due_date": "2026-03-10",
            "lines": [
                {"fee_item_id": world["items"]["Transport"]["id"], "amount": "40"}
            ],
        },
    )
    assert run(date(2026, 3, 20)) == ["kwame@example.com"]
    assert "GHS 40.00" in sent.call_args.kwargs["html_body"]
    assert "1,800.00" not in sent.call_args.kwargs["html_body"]


def test_paid_bills_are_not_reminded(
    client, db, school, clock, fee_manager, bursar, world, sent
):
    from api.v1.fees.models import ReminderKind
    from api.v1.fees.services.notices import send_reminder_emails

    _switch(db, school.id, FEES_REMINDERS)
    _switch(db, school.id, FEES_RECEIPTS, False)
    _switch(db, school.id, FEES_BILLS, False)
    _settings(client, fee_manager["headers"], world)
    run_billing(client, fee_manager["headers"], world["term"])
    pay(
        client,
        bursar["headers"],
        world["kids"]["Ama"]["id"],
        "1800",
        world["journals"]["cash"]["id"],
    )
    clock.today = date(2026, 2, 1)
    send_reminder_emails(db, school.id, kind=ReminderKind.automatic)
    assert _to(sent) == ["kwame@example.com"]


def test_schedule_off_sends_no_automatic_reminders(
    client, db, school, clock, fee_manager, world, sent
):
    from api.v1.fees.models import ReminderKind
    from api.v1.fees.services.notices import send_reminder_emails

    _switch(db, school.id, FEES_REMINDERS)
    _switch(db, school.id, FEES_BILLS, False)
    _settings(client, fee_manager["headers"], world, reminders_enabled=False)
    run_billing(client, fee_manager["headers"], world["term"])
    clock.today = date(2026, 2, 1)
    assert send_reminder_emails(db, school.id, kind=ReminderKind.automatic) == 0
    assert sent.call_count == 0


def test_daily_run_goes_at_eight_on_the_school_clock(
    client, db, school, clock, fee_manager, world, sent
):
    from datetime import UTC, datetime

    from api.v1.fees.services.notices import run_daily_reminders

    _switch(db, school.id, FEES_REMINDERS)
    _switch(db, school.id, FEES_BILLS, False)
    _settings(client, fee_manager["headers"], world)
    run_billing(client, fee_manager["headers"], world["term"])
    clock.today = date(2026, 2, 1)
    run_daily_reminders(db, now=datetime(2026, 2, 1, 7, 30, tzinfo=UTC))
    assert "kwame@example.com" not in _to(sent), "07:30 in Accra"
    run_daily_reminders(db, now=datetime(2026, 2, 1, 8, 10, tzinfo=UTC))
    assert "kwame@example.com" in _to(sent)


def test_manual_reminders_from_the_outstanding_report(
    client, db, school, clock, fee_manager, bursar, world, sent
):
    _switch(db, school.id, FEES_REMINDERS)
    _switch(db, school.id, FEES_BILLS, False)
    _settings(
        client,
        fee_manager["headers"],
        world,
        reminder_max_count=1,
        reminders_enabled=False,
    )
    run_billing(client, fee_manager["headers"], world["term"])
    kids = world["kids"]
    ids = [kids["Kofi"]["id"], kids["Yaw"]["id"]]

    clock.today = date(2026, 1, 18)
    out = fpost(client, bursar["headers"], "/reminders/send", {"student_ids": ids}, 200)
    assert out["queued"] == 0 and len(out["skipped"]) == 2, "nothing is overdue yet"

    clock.today = date(2026, 1, 20)
    out = fpost(client, bursar["headers"], "/reminders/send", {"student_ids": ids}, 200)
    assert out["queued"] == 1
    assert [(s["student"]["full_name"], s["reason"]) for s in out["skipped"]] == [
        ("Yaw Boateng", "No guardian has an email address.")
    ]
    assert _to(sent) == ["kwame@example.com"]
    log = fget(client, bursar["headers"], "/reminders")["items"]
    assert [(r["student"]["full_name"], r["kind"]) for r in log] == [
        ("Kofi Mensah", "manual")
    ]

    # The limit (1 per bill) holds for manual reminders too.
    sent.reset_mock()
    out = fpost(
        client,
        bursar["headers"],
        "/reminders/send",
        {"student_ids": [kids["Kofi"]["id"]]},
        200,
    )
    assert (
        out["queued"] == 0
        and "most reminders a bill gets is 1" in out["skipped"][0]["reason"]
    )
    assert sent.call_count == 0

    report = fget(client, bursar["headers"], "/reports/outstanding")
    kofi_row = next(
        r
        for g in report["groups"]
        for r in g["rows"]
        if r["student"]["full_name"] == "Kofi Mensah"
    )
    assert kofi_row["reminders"] == 1 and kofi_row["last_reminded_at"]
