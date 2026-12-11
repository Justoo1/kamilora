"""DB-level constraint tests for the synapse models (no HTTP)."""

from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError


def test_channel_member_unique_per_user(db, seeded_company):
    from api.v1.synapse.models import Channel, ChannelMember, ChannelType
    from api.v1.users.models import User

    user = User(
        email=f"member_{uuid4().hex[:6]}@test.com",
        active=True,
        company_id=seeded_company.id,
    )
    db.add(user)
    db.commit()

    channel = Channel(
        name="constraint-check",
        channel_type=ChannelType.channel,
        company_id=seeded_company.id,
    )
    db.add(channel)
    db.commit()

    db.add(
        ChannelMember(
            channel_id=channel.id, user_id=user.id, company_id=seeded_company.id
        )
    )
    db.commit()

    db.add(
        ChannelMember(
            channel_id=channel.id, user_id=user.id, company_id=seeded_company.id
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    # Cleanup
    db.query(ChannelMember).filter(ChannelMember.channel_id == channel.id).delete()
    db.delete(channel)
    db.delete(user)
    db.commit()
