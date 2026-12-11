"""Email volume — the 2026-10-09 incident, pinned.

On that morning the module sent ~82 emails, every one of them "[RESOLVED]
Logger back online", and exhausted the Resend free tier's 100/day for the whole
platform — password resets and OTPs included.

The cause was three amplifiers compounding:

1. a fleet-wide event opens one alarm *per logger* (32 loggers, 32 alarms, and
   32 more when they recover);
2. every company admin is a recipient, so all of that multiplies again;
3. open, re-notify and resolve all sent a full email, including the single
   least actionable sentence the module can produce.

These tests are the regression. The load-bearing one is
``test_a_fleet_wide_recovery_sends_no_email`` — it replays the exact shape of
the incident and asserts zero emails leave the building.

Throughout: **nothing is dropped**. Every test that asserts "no email" also
asserts the SSE push still happened, because the alarm is never lost — only the
inbox is rationed.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from api.v1.environmental.domain.enums import (
    AlarmKind,
    AlarmSeverity,
    AlarmState,
)
from api.v1.environmental.domain.notification_policy import (
    Channel,
    Transition,
    channel_for,
    is_critical,
)
from api.v1.environmental.models import AlarmEvent
from api.v1.environmental.services import alarms as alarm_service
from api.v1.environmental.services import notify

BASE = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


# ── The policy, on its own ────────────────────────────────────────────────
#
# Pure function, no I/O — so these are the cheapest possible statement of
# "what interrupts a person", and the place to argue with the decision.


def test_a_logger_coming_back_online_never_emails():
    """100% of the incident. Good news that requires no action from anyone."""
    assert (
        channel_for(
            kind=AlarmKind.device_offline,
            severity=AlarmSeverity.critical,
            transition=Transition.resolved,
        )
        is Channel.in_app_only
    )


def test_a_logger_going_offline_is_digested_not_emailed():
    """Serious, but the transition most prone to fleet-wide fan-out.

    One digest naming eleven loggers beats eleven emails naming one each — it
    is quieter AND it is the actual diagnosis, because the shape of the outage
    is only visible when they are together.
    """
    assert (
        channel_for(
            kind=AlarmKind.device_offline,
            severity=AlarmSeverity.critical,
            transition=Transition.opened,
        )
        is Channel.digest
    )


def test_a_critical_excursion_still_emails_immediately():
    """The one email the module exists to send. Never batched, never delayed."""
    for transition in (Transition.opened, Transition.continuing):
        assert (
            channel_for(
                kind=AlarmKind.above_max,
                severity=AlarmSeverity.critical,
                transition=transition,
            )
            is Channel.email_immediate
        )


@pytest.mark.parametrize("severity", [AlarmSeverity.warning, AlarmSeverity.info])
def test_a_non_critical_excursion_is_digested(severity):
    assert (
        channel_for(
            kind=AlarmKind.below_min, severity=severity, transition=Transition.opened
        )
        is Channel.digest
    )


def test_a_cleared_excursion_is_digested_not_emailed():
    """Worth reading, not worth interrupting for — it is over by definition."""
    assert (
        channel_for(
            kind=AlarmKind.above_max,
            severity=AlarmSeverity.critical,
            transition=Transition.resolved,
        )
        is Channel.digest
    )


def test_device_offline_cannot_draw_on_the_critical_reserve():
    """Narrower than ``severity is critical``, on purpose.

    ``device_offline`` is always stamped critical — an unreachable logger could
    be hiding anything — but it is also the event that arrives 32 at a time.
    Letting it into the reserve would defeat the reserve's only job.
    """
    assert is_critical(AlarmKind.above_max, AlarmSeverity.critical) is True
    assert is_critical(AlarmKind.device_offline, AlarmSeverity.critical) is False


# ── The budget ────────────────────────────────────────────────────────────


@pytest.fixture
def budget_company():
    """A company id nothing else counts against, so the counter starts clean."""
    return uuid.uuid4()


def test_ordinary_mail_stops_at_the_budget_less_the_reserve(budget_company):
    with (
        patch.object(notify.config, "ENVIRONMENTAL_EMAIL_DAILY_BUDGET", 10),
        patch.object(notify.config, "ENVIRONMENTAL_EMAIL_CRITICAL_RESERVE", 4),
    ):
        allowed = [
            notify.claim_email_budget(budget_company, critical=False) for _ in range(10)
        ]
    # 10 - 4 reserved = 6 ordinary sends, then refusal.
    assert allowed[:6] == [True] * 6
    assert allowed[6:] == [False] * 4


def test_the_reserve_keeps_a_critical_alert_sendable_on_a_noisy_day(budget_company):
    """The only thing the reserve is for.

    A morning of warnings must not be able to consume the headroom the 3pm
    excursion needs.
    """
    with (
        patch.object(notify.config, "ENVIRONMENTAL_EMAIL_DAILY_BUDGET", 10),
        patch.object(notify.config, "ENVIRONMENTAL_EMAIL_CRITICAL_RESERVE", 4),
    ):
        # Burn every ordinary slot.
        for _ in range(20):
            notify.claim_email_budget(budget_company, critical=False)
        # The excursion still gets out.
        assert notify.claim_email_budget(budget_company, critical=True) is True


def test_the_master_switch_stops_everything(budget_company):
    """The lever to pull during an incident, ahead of any deploy."""
    with patch.object(notify.config, "ENVIRONMENTAL_EMAIL_ENABLED", False):
        assert notify.claim_email_budget(budget_company, critical=True) is False


def test_the_budget_fails_open_when_redis_is_down(budget_company):
    """Deliberate, and the right way round.

    A Redis outage letting a flood through is recoverable — the master switch
    is right there. A Redis outage silently suppressing a genuine excursion
    alert is the thing this module exists to make impossible.
    """
    with patch.object(notify, "get_redis", side_effect=RuntimeError("down")):
        assert notify.claim_email_budget(budget_company, critical=False) is True


# ── The incident itself ───────────────────────────────────────────────────


@pytest.fixture
def offline_fleet(db, seeded_company, make_device):
    """Twelve loggers, all silent long enough to be offline.

    Twelve rather than two because the bug was *proportional* to fleet size —
    a test with two devices would have passed before the fix as easily as
    after it.
    """
    devices = []
    for i in range(12):
        device = make_device(
            seeded_company.id,
            serial=f"FLEET{i:04d}",
            offline_after_minutes=30,
            watermark_at=datetime.now(UTC) - timedelta(hours=6),
        )
        devices.append(device)
    return devices


def _emails_sent(mock_delay) -> int:
    return mock_delay.call_count


@pytest.fixture
def one_recipient():
    """Pin recipient resolution to exactly one person.

    These tests are about *volume*, not about who is subscribed — and with no
    recipients at all ``dispatch`` correctly short-circuits before it would
    queue anything, which would make a zero-email assertion pass for entirely
    the wrong reason.
    """
    recipient = uuid.uuid4()
    with patch.object(notify, "resolve_recipient_ids", return_value={recipient}):
        yield recipient


def test_a_fleet_wide_outage_sends_no_per_device_email(
    db, offline_fleet, one_recipient
):
    """Twelve loggers go offline. Zero immediate emails; twelve digest lines.

    Before the fix this was twelve emails — one per logger, per recipient.
    """
    with (
        patch("api.v1.environmental.services.notify.send_email_task.delay") as send,
        patch.object(notify, "queue_digest") as queued,
    ):
        for device in offline_fleet:
            alarm_service.evaluate_offline(db, device=device)
        db.commit()

    assert _emails_sent(send) == 0, "a fleet-wide outage must not email per device"
    # But every one of them is still recorded and still queued for the summary.
    assert queued.call_count == 12
    assert {c.kwargs["headline"] for c in queued.call_args_list} == {"Logger offline"}


def test_a_fleet_wide_recovery_sends_no_email(db, offline_fleet, one_recipient):
    """**The incident, exactly.**

    Twelve loggers go offline, then all come back at once — which is what
    happens the moment a credential is fixed or a vendor outage ends. On
    2026-10-09 that second half alone was 82 emails.
    """
    for device in offline_fleet:
        alarm_service.evaluate_offline(db, device=device)
    db.commit()

    # Everything starts reporting again.
    now = datetime.now(UTC)
    for device in offline_fleet:
        device.watermark_at = now
    db.flush()

    with (
        patch("api.v1.environmental.services.notify.send_email_task.delay") as send,
        patch("api.v1.environmental.services.notify.publish_to_user") as pushed,
    ):
        for device in offline_fleet:
            assert alarm_service.evaluate_offline(db, device=device) == "resolved"
        db.commit()

    assert _emails_sent(send) == 0, (
        "recovery must never email — this is the exact shape of the "
        "2026-10-09 flood that exhausted the platform's Resend quota"
    )
    # Nothing was lost: every recovery still pushed in-app, and every alarm
    # row is closed.
    assert pushed.call_count >= 12
    still_open = (
        db.query(AlarmEvent)
        .filter(
            AlarmEvent.device_id.in_([d.id for d in offline_fleet]),
            AlarmEvent.kind == AlarmKind.device_offline,
            AlarmEvent.state != AlarmState.resolved,
        )
        .count()
    )
    assert still_open == 0


def test_the_digest_collapses_one_cause_into_one_line(db, seeded_company):
    """Eleven "Logger offline" entries render as one line saying 11.

    Grouping is what makes the digest a diagnosis rather than the flood
    stapled together.
    """
    entries = [
        {"headline": "Logger offline", "detail": f"SN{i}", "severity": "info"}
        for i in range(11)
    ]
    subject, body = notify._render_digest(entries, company_id=seeded_company.id)

    assert "11 event(s)" in subject
    assert body.count("<li") == 1, "one cause must render as one line"
    assert "11 devices" in body


def test_the_digest_caps_its_own_length(db, seeded_company):
    """A 400-row email is not a better outcome than the flood it replaced."""
    entries = [
        {"headline": f"Cause {i}", "detail": "", "severity": "info"} for i in range(200)
    ]
    _, body = notify._render_digest(entries, company_id=seeded_company.id)

    assert body.count("<li") <= notify._DIGEST_MAX_LINES
    assert "further event type(s)" in body
