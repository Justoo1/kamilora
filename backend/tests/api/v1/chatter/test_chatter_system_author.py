"""System-authored posts: post_message(author_id=None).

Background jobs / automation (e.g. SOP cron notifications) have no acting user.
A null author must produce a system-authored message (no Follower row for the
null author) while still notifying followers + mentioned users.
"""

import uuid

from api.v1.chatter.models import Follower, Message, MessageNotification
from api.v1.chatter.schemas import MessageCreate, MessageType
from api.v1.chatter.services import post_message


def test_system_authored_post_notifies_mention_without_author_follower(
    db, seeded_company, seeded_employee, hr_viewer
):
    res_id = uuid.UUID(seeded_employee["id"])

    msg = post_message(
        db,
        res_model="employees",
        res_id=res_id,
        company_id=seeded_company.id,
        author_id=None,  # system-authored
        data=MessageCreate(
            body="SOP review is due.",
            message_type=MessageType.note,
            is_internal=True,
            mentioned_user_ids=[hr_viewer["id"]],
        ),
    )

    # Message persisted, system-authored.
    row = db.query(Message).filter(Message.id == msg.id).first()
    assert row is not None
    assert row.author_id is None

    # No follower row was created for the null author.
    null_followers = (
        db.query(Follower)
        .filter(
            Follower.res_model == "employees",
            Follower.res_id == res_id,
            Follower.user_id.is_(None),
        )
        .count()
    )
    assert null_followers == 0

    # The mentioned user got a notification bound to this message.
    notif = (
        db.query(MessageNotification)
        .filter(
            MessageNotification.message_id == msg.id,
            MessageNotification.user_id == hr_viewer["id"],
        )
        .first()
    )
    assert notif is not None


def test_user_authored_post_still_autofollows(
    db, seeded_company, seeded_employee, hr_admin
):
    """Regression: a real author is still auto-subscribed as a follower."""
    res_id = uuid.UUID(seeded_employee["id"])

    post_message(
        db,
        res_model="employees",
        res_id=res_id,
        company_id=seeded_company.id,
        author_id=hr_admin["id"],
        data=MessageCreate(body="A human comment.", mentioned_user_ids=[]),
    )

    follower = (
        db.query(Follower)
        .filter(
            Follower.res_model == "employees",
            Follower.res_id == res_id,
            Follower.user_id == hr_admin["id"],
        )
        .first()
    )
    assert follower is not None


def test_authored_post_mentioning_author_excludes_self(
    db, seeded_company, seeded_employee, hr_admin
):
    """An authored post that mentions its own author creates no notification
    for the author — the self-exclusion actor-authored SOP events rely on
    ('you are not notified of your own action')."""
    res_id = uuid.UUID(seeded_employee["id"])

    msg = post_message(
        db,
        res_model="employees",
        res_id=res_id,
        company_id=seeded_company.id,
        author_id=hr_admin["id"],
        data=MessageCreate(
            body="Self-mention.",
            mentioned_user_ids=[hr_admin["id"]],
        ),
    )

    self_notifications = (
        db.query(MessageNotification)
        .filter(
            MessageNotification.message_id == msg.id,
            MessageNotification.user_id == hr_admin["id"],
        )
        .count()
    )
    assert self_notifications == 0


def test_authored_post_with_auto_follow_false_does_not_subscribe_author(
    db, seeded_company, seeded_employee, hr_admin
):
    """auto_follow=False (Odoo message_notify semantics — workflow event
    pings): the author is recorded on the message but NOT subscribed to the
    record, so acting on a record doesn't leak the actor into future
    follower fan-outs on its thread."""
    res_id = uuid.UUID(seeded_employee["id"])

    msg = post_message(
        db,
        res_model="employees",
        res_id=res_id,
        company_id=seeded_company.id,
        author_id=hr_admin["id"],
        auto_follow=False,
        data=MessageCreate(body="Workflow event ping.", mentioned_user_ids=[]),
    )

    row = db.query(Message).filter(Message.id == msg.id).first()
    assert row is not None
    assert row.author_id == hr_admin["id"]

    follower = (
        db.query(Follower)
        .filter(
            Follower.res_model == "employees",
            Follower.res_id == res_id,
            Follower.user_id == hr_admin["id"],
        )
        .first()
    )
    assert follower is None
