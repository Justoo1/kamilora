"""Alarm notifications are released by the commit, not by the flush.

``evaluate()`` runs inside the poll's transaction and only ``flush()``es — the
commit happens later, back in ``tasks.poll_batch``. Sending from ``evaluate()``
meant a failed commit left excursion emails on the broker announcing an alarm
row that no longer existed: the record says nothing happened, the inbox says a
room went out of range.

These pin the seam. They are about *when* a send leaves, not what it says.
"""

from __future__ import annotations

import uuid

import pytest

from api.v1.environmental.services import notify


@pytest.fixture
def recipient(db, seeded_company):
    """One admin of the seeded company, so ``resolve_recipient_ids`` is non-empty.

    Admin rather than a group member: the point here is the timing of the send,
    and ``resolve_recipient_ids`` already has its own coverage in the permission
    matrix tests.
    """
    from api.v1.users.models import User

    user = User(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        email=f"env_outbox_{uuid.uuid4().hex[:8]}@test.com",
        email_verified=True,
        active=True,
        is_admin=True,
    )
    db.add(user)
    db.commit()
    yield user
    db.delete(user)
    db.commit()


@pytest.fixture
def channels(monkeypatch):
    """Capture both out-of-band channels without touching broker or Redis."""
    emails: list[tuple] = []
    pushes: list[tuple] = []

    class _FakeTask:
        @staticmethod
        def delay(*args, **kwargs):
            # The kind, so Settings → Technical → Email Configuration can stop it.
            assert kwargs["category"] == "environmental_alarms"
            emails.append(args)

    monkeypatch.setattr(notify, "send_email_task", _FakeTask)
    monkeypatch.setattr(notify, "publish_to_user", lambda *args: pushes.append(args))
    return emails, pushes


def _dispatch(db, company_id):
    return notify.dispatch(
        db,
        company_id=company_id,
        subject="[CRITICAL] temperature excursion — AS-L-001",
        html_body="<p>27.4 °C</p>",
        event_type="environmental_alarm",
        event_payload={"state": "opened"},
    )


def test_nothing_leaves_before_the_commit(db, seeded_company, recipient, channels):
    emails, pushes = channels

    reached = _dispatch(db, seeded_company.id)

    assert reached >= 1, "the admin should have been resolved as a recipient"
    assert emails == [], "an email left the process before the transaction committed"
    assert pushes == [], "an SSE push left the process before the transaction committed"

    db.commit()

    # One email per resolved recipient — not "exactly one": seeded_company is
    # shared across the suite, and other tests leave their own Environmental
    # Admins in it, so how many people an alarm reaches depends on test order
    # (it failed in CI with three). What this test pins is *when* they leave.
    assert len(emails) == reached
    assert recipient.email in {email[0] for email in emails}
    assert len(pushes) == reached


def test_a_rollback_discards_the_queued_sends(db, seeded_company, recipient, channels):
    """The failure this whole mechanism exists for.

    ``poll_batch`` rolls back and re-raises on any exception. Before the outbox,
    the emails were already gone by then.
    """
    emails, pushes = channels

    _dispatch(db, seeded_company.id)
    db.rollback()

    assert emails == []
    assert pushes == []

    # And the discarded batch is not resurrected by the next commit.
    db.commit()
    assert emails == []
    assert pushes == []


def test_the_outbox_does_not_leak_into_the_next_transaction(
    db, seeded_company, recipient, channels
):
    """One queued notification is sent once, not again on every later commit.

    The session is long-lived (one per worker task, one per request); a queue
    that was drained but not cleared would re-send on every subsequent commit.
    """
    emails, _ = channels

    # Counted against `reached`, not a fixed 1 — see
    # test_nothing_leaves_before_the_commit on the shared seeded_company.
    reached = _dispatch(db, seeded_company.id)
    db.commit()
    assert len(emails) == reached

    db.commit()
    assert len(emails) == reached
