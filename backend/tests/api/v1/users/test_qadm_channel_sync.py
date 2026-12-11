"""Group assignment has a QADM-specific side effect: `users/services.py`'s
group-mutation endpoints call into `qadm/services/channel_sync.py` (lazily,
same pattern as the existing sop_tracker reading reconciliation) to keep
each Document Format review role's private Synapse channel in sync with
who holds that role's permission — see that module's docstring.

Lives under `tests/api/v1/users/` (not `tests/api/v1/qadm/`) because it is
fundamentally exercising the generic group-assignment endpoints and their
side effects, not QADM's own API surface.
"""

from __future__ import annotations


def _make_target_user(client, db, unique_email, user_password, seeded_company):
    from api.v1.users.models import User

    client.post(
        "/auth/register", json={"email": unique_email, "password": user_password}
    )
    user = db.query(User).filter(User.email == unique_email).first()
    from core.security import generate_otp

    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": unique_email, "otp": otp})
    db.refresh(user)
    user.company_id = seeded_company.id
    db.commit()
    db.refresh(user)
    return user


def test_adding_document_format_dm_group_joins_the_dm_channel(
    client, db, admin_auth_headers, seeded_company, fresh_email, user_password
):
    """Uses `fresh_email`, not `unique_email` — `admin_auth_headers` already
    pulls in `unique_email` via its own `privileged_user`/`admin_user` chain,
    and fixtures are memoized per test, so reusing `unique_email` here would
    silently register the *admin* caller's own email as the "target" user."""
    from api.v1.security_groups.models import SecurityGroup
    from api.v1.synapse.models import Channel, ChannelMember, ChannelType

    target = _make_target_user(client, db, fresh_email, user_password, seeded_company)
    dm_group = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "qadm",
            SecurityGroup.name == "Report Production DM",
        )
        .first()
    )
    assert dm_group is not None, "synced from qadm/permissions.py at startup"

    resp = client.patch(
        f"/users/add-to-groups/{target.id}",
        json={"group_ids": [str(dm_group.id)]},
        headers=admin_auth_headers,
    )
    assert resp.status_code == 200, resp.text

    channel = (
        db.query(Channel)
        .filter(
            Channel.company_id == seeded_company.id,
            Channel.name == "QADM: Document Management",
            Channel.channel_type == ChannelType.channel,
        )
        .first()
    )
    assert channel is not None, (
        "role channel should be created on first qualifying member"
    )
    membership = (
        db.query(ChannelMember)
        .filter(
            ChannelMember.channel_id == channel.id, ChannelMember.user_id == target.id
        )
        .first()
    )
    assert membership is not None

    # The Owner-field lookup should now surface this user for the DM role.
    lookup = client.get(
        "/qadm/document-formats/owners/lookup",
        params={"role": "dm"},
        headers=admin_auth_headers,
    )
    assert lookup.status_code == 200, lookup.text
    assert str(target.id) in {u["id"] for u in lookup.json()}

    # Removing the group drops channel membership too.
    resp = client.patch(
        f"/users/remove-from-group/{target.id}",
        json={"group_ids": [str(dm_group.id)]},
        headers=admin_auth_headers,
    )
    assert resp.status_code == 200, resp.text

    db.expire_all()
    membership_after = (
        db.query(ChannelMember)
        .filter(
            ChannelMember.channel_id == channel.id, ChannelMember.user_id == target.id
        )
        .first()
    )
    assert membership_after is None

    lookup_after = client.get(
        "/qadm/document-formats/owners/lookup",
        params={"role": "dm"},
        headers=admin_auth_headers,
    )
    assert str(target.id) not in {u["id"] for u in lookup_after.json()}
