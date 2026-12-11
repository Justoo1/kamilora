"""DB-level constraint tests for Chatter models (no HTTP).

Validates the deliberate schema decisions: follower uniqueness, the
``Message`` → owned-children CASCADE, and the polymorphic, cascade-free target
(a message points at a record by string/uuid, with no FK to the parent table).
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from api.v1.chatter.models import (
    Follower,
    Message,
    MessageNotification,
    MessageTrackingValue,
    MessageType,
)


def test_follower_uniqueness(db, seeded_company, hr_admin):
    res_id = uuid.uuid4()
    f1 = Follower(
        res_model="employees",
        res_id=res_id,
        user_id=hr_admin["id"],
        company_id=seeded_company.id,
    )
    db.add(f1)
    db.commit()

    dup = Follower(
        res_model="employees",
        res_id=res_id,
        user_id=hr_admin["id"],
        company_id=seeded_company.id,
    )
    db.add(dup)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    db.delete(f1)
    db.commit()


def test_message_owns_tracking_and_notifications_cascade(db, seeded_company, hr_admin):
    """Deleting a message removes its tracking values and notifications (CASCADE)."""
    message = Message(
        res_model="employees",
        res_id=uuid.uuid4(),
        author_id=hr_admin["id"],
        message_type=MessageType.tracking,
        is_internal=True,
        company_id=seeded_company.id,
    )
    message.tracking_values.append(
        MessageTrackingValue(
            field_name="status",
            field_label="Status",
            old_value="active",
            new_value="on_leave",
            company_id=seeded_company.id,
        )
    )
    message.notifications.append(
        MessageNotification(user_id=hr_admin["id"], company_id=seeded_company.id)
    )
    db.add(message)
    db.commit()
    message_id = message.id

    assert (
        db.query(MessageTrackingValue)
        .filter(MessageTrackingValue.message_id == message_id)
        .count()
        == 1
    )
    assert (
        db.query(MessageNotification)
        .filter(MessageNotification.message_id == message_id)
        .count()
        == 1
    )

    db.delete(message)
    db.commit()

    assert (
        db.query(MessageTrackingValue)
        .filter(MessageTrackingValue.message_id == message_id)
        .count()
        == 0
    )
    assert (
        db.query(MessageNotification)
        .filter(MessageNotification.message_id == message_id)
        .count()
        == 0
    )


def test_polymorphic_target_is_cascade_free(db, seeded_company, hr_admin):
    """A message can target a res_id that is not a real row — there is no FK to the
    parent table, so a record's thread survives the record being deleted (audit)."""
    ghost_id = uuid.uuid4()  # no employee with this id exists
    message = Message(
        res_model="employees",
        res_id=ghost_id,
        author_id=hr_admin["id"],
        message_type=MessageType.comment,
        body="orphaned thread entry",
        company_id=seeded_company.id,
    )
    db.add(message)
    db.commit()  # must not raise — no FK constraint on (res_model, res_id)

    assert db.query(Message).filter(Message.res_id == ghost_id).count() == 1

    db.delete(message)
    db.commit()
