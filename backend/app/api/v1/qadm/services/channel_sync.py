"""Keeps each Document Format review role's private Synapse channel in
sync with who currently holds that role's permission.

Mirrors the ``sop_tracker`` precedent for cross-module side effects of a
group-membership change (``reconcile_user_readings_safely``, called from
``users/services.py``): this module is imported *lazily* from there so
``users`` never depends on ``qadm`` or ``synapse`` at import time, and the
entry point below swallows every error so a sync failure can never block the
group change that triggered it.

Membership is permission-based, not literal-group-based: a Quality Admin or
QA Lead already holds ``report_qa_action`` through their ladder role, not
through the narrow "Report Production QA" add-on, and lands in the QA
channel exactly the same as someone holding the add-on directly — same
reasoning as ``dependencies.py::held_verbs``, including the admin bypass.
"""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy.orm import Session, joinedload

from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.synapse.models import Channel, ChannelMember, ChannelType
from api.v1.users.models import User
from core.db import safe_commit

logger = logging.getLogger(__name__)

APP_NAME = "qadm"

#: verb -> channel display name. Looked up by (company_id, name,
#: channel_type) to get-or-create idempotently, lazily on first member —
#: there is no dedicated slug column, so hand-renaming one of these channels
#: will cause a fresh one to be created next time membership is reconciled.
ROLE_CHANNELS: dict[str, str] = {
    "report_dm_action": "QADM: Document Management",
    "report_qa_action": "QADM: Quality Assurance",
    "report_sd_action": "QADM: Study Director Review",
}


def _verb_group_ids(db: Session, verb: str) -> list[UUID]:
    return [
        g.id
        for g in db.query(SecurityGroup)
        .filter(SecurityGroup.app_name == APP_NAME)
        .all()
        if verb in (g.permissions or "").split(",")
    ]


def user_holds_verb(
    db: Session, *, user_id: UUID, user_is_admin: bool, verb: str
) -> bool:
    if user_is_admin:
        return True
    group_ids = _verb_group_ids(db, verb)
    if not group_ids:
        return False
    return (
        db.query(UserGroup)
        .filter(UserGroup.user_id == user_id, UserGroup.group_id.in_(group_ids))
        .first()
        is not None
    )


def users_with_verb(db: Session, *, company_id: UUID, verb: str) -> list[User]:
    """Everyone in `company_id` who holds `verb` on qadm — via a group that
    grants it, or via being a platform admin. Backs both the Owner-field
    picker and (indirectly, user by user) this module's channel sync."""
    group_ids = _verb_group_ids(db, verb)
    query = (
        db.query(User)
        .options(joinedload(User.profile))
        .filter(User.company_id == company_id)
    )
    if not group_ids:
        return query.filter(User.is_admin.is_(True)).order_by(User.email).all()

    member_ids = db.query(UserGroup.user_id).filter(UserGroup.group_id.in_(group_ids))
    return (
        query.filter((User.is_admin.is_(True)) | (User.id.in_(member_ids)))
        .order_by(User.email)
        .all()
    )


def _get_channel(db: Session, *, company_id: UUID, verb: str) -> Channel | None:
    return (
        db.query(Channel)
        .filter(
            Channel.company_id == company_id,
            Channel.name == ROLE_CHANNELS[verb],
            Channel.channel_type == ChannelType.channel,
        )
        .first()
    )


def _create_channel(db: Session, *, company_id: UUID, verb: str) -> Channel:
    channel = Channel(
        company_id=company_id,
        name=ROLE_CHANNELS[verb],
        channel_type=ChannelType.channel,
        is_private=True,
        description=(
            "Auto-managed by QADM: membership follows who currently holds "
            f"the '{verb}' review permission."
        ),
    )
    db.add(channel)
    db.flush()
    return channel


def reconcile_user_qadm_channels(db: Session, user_id: UUID) -> None:
    """Add/remove `user_id` from each of the three role channels to match
    the verbs they currently hold. Call after any change to their groups.

    Deliberately does not create a role's channel just to confirm there is
    no membership to remove — only the first user who actually qualifies
    for a role causes that role's channel to spring into existence, so a
    company that never touches Document Format never sees these appear.
    """
    user = db.query(User).filter(User.id == user_id).first()
    if user is None or user.company_id is None:
        return

    changed = False
    for verb in ROLE_CHANNELS:
        holds = user_holds_verb(
            db, user_id=user_id, user_is_admin=user.is_admin, verb=verb
        )
        channel = _get_channel(db, company_id=user.company_id, verb=verb)

        if holds:
            if channel is None:
                channel = _create_channel(db, company_id=user.company_id, verb=verb)
            membership = (
                db.query(ChannelMember)
                .filter(
                    ChannelMember.channel_id == channel.id,
                    ChannelMember.user_id == user_id,
                )
                .first()
            )
            if membership is None:
                db.add(
                    ChannelMember(
                        channel_id=channel.id,
                        user_id=user_id,
                        company_id=user.company_id,
                    )
                )
                changed = True
        elif channel is not None:
            membership = (
                db.query(ChannelMember)
                .filter(
                    ChannelMember.channel_id == channel.id,
                    ChannelMember.user_id == user_id,
                )
                .first()
            )
            if membership is not None:
                db.delete(membership)
                changed = True

    if changed:
        safe_commit(db)


def reconcile_user_qadm_channels_safely(db: Session, user_id: UUID) -> None:
    """Fire-and-forget wrapper for the group-change path — same spirit as
    sop_tracker's ``reconcile_user_readings_safely``: changing someone's
    groups must not fail because a QADM channel sync did."""
    try:
        reconcile_user_qadm_channels(db, user_id)
    except Exception:  # pragma: no cover - defensive
        logger.exception("QADM channel reconciliation failed for user %s", user_id)
