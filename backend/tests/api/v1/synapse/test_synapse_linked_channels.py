"""Phase 5 (ADR 0001 D11 + amendment): a study's team channel, kept in step
with the study's personnel from Synapse's own session hook."""

import uuid

import pytest

from tests.helpers.users import create_verified_user


@pytest.fixture
def study_reader(db, user_a, seeded_company):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    group = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "study_radar",
            SecurityGroup.name == "Study Technician",
        )
        .first()
    )
    assert group is not None
    db.add(
        UserGroup(user_id=user_a["id"], group_id=group.id, company_id=seeded_company.id)
    )
    db.commit()
    return user_a


def _person(db, seeded_company):
    user = create_verified_user(
        db, email=f"sr_{uuid.uuid4().hex[:8]}@test.com", password="TestPassword123!"
    )
    user.company_id = seeded_company.id
    db.commit()
    return user


@pytest.fixture
def study(db, seeded_company, user_b):
    from api.v1.study_radar.models import Study

    s = Study(
        company_id=seeded_company.id,
        title="Linked channel study",
        study_number=f"T{uuid.uuid4().hex[:6].upper()}",
        study_director_id=user_b["id"],
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def _open(client, user, study):
    return client.post(
        "/synapse/linked-channels",
        json={"res_model": "sr_study", "res_id": str(study.id)},
        headers=user["headers"],
    )


def _members(client, user, cid):
    detail = client.get(f"/synapse/channels/{cid}", headers=user["headers"]).json()
    return {m["id"]: m for m in detail["members"]}


def test_declared_team_columns_exist():
    """A rename in Study Radar must fail here, not silently stop the sync."""
    from api.v1.chatter.registry import get_chatter_meta
    from api.v1.synapse.linked_channels import PROVIDERS

    for provider in PROVIDERS.values():
        meta = get_chatter_meta(provider.res_model)
        assert meta is not None, provider.res_model
        columns = meta.model.__table__.columns.keys()
        for field in (
            *provider.team_fields,
            *provider.admin_fields,
            provider.glp_field,
        ):
            if field:
                assert field in columns, f"{provider.res_model}.{field}"


def test_open_needs_read_access(client, user_b, study):
    # user_b directs the study but holds no study_radar group.
    assert _open(client, user_b, study).status_code == 404


def test_open_creates_once_with_team(client, study_reader, user_b, study):
    first = _open(client, study_reader, study)
    assert first.status_code == 200, first.text
    channel = first.json()
    assert channel["name"] == f"Study {study.study_number}"
    assert channel["is_private"] is True
    assert channel["linked"]["href"] == f"/study-radar/studies/{study.id}"
    members = _members(client, study_reader, channel["id"])
    assert members[str(user_b["id"])]["managed"] is True
    assert members[str(user_b["id"])]["is_admin"] is True  # the Study Director
    assert members[str(study_reader["id"])]["managed"] is False  # joined by opening

    again = _open(client, study_reader, study).json()
    assert again["id"] == channel["id"]


def test_personnel_change_syncs_on_any_save(
    client, db, study_reader, user_b, study, seeded_company
):
    cid = _open(client, study_reader, study).json()["id"]
    coordinator = _person(db, seeded_company)

    # A plain ORM save — no Synapse call — is enough.
    study.study_director_id = None
    study.study_coordinator_id = coordinator.id
    db.commit()

    members = _members(client, study_reader, cid)
    assert str(user_b["id"]) not in members  # removed from the study → loses access
    assert members[str(coordinator.id)]["managed"] is True
    assert str(study_reader["id"]) in members  # joined by hand → stays

    gone = client.get(f"/synapse/channels/{cid}/messages", headers=user_b["headers"])
    assert gone.status_code in (403, 404)


def test_managed_member_cant_be_removed_by_hand(
    client, db, study_reader, user_b, study
):
    cid = _open(client, study_reader, study).json()["id"]
    # user_b is the director → channel admin; try removing a managed member.
    director_id = str(user_b["id"])
    resp = client.delete(
        f"/synapse/channels/{cid}/members/{director_id}", headers=user_b["headers"]
    )
    assert resp.status_code == 409


def test_glp_study_is_held_and_never_auto_released(client, db, study_reader, study):
    cid = _open(client, study_reader, study).json()["id"]
    assert _members(client, study_reader, cid)  # opened, not held yet
    study.is_glp = True
    db.commit()
    detail = client.get(
        f"/synapse/channels/{cid}", headers=study_reader["headers"]
    ).json()
    assert detail["legal_hold"]["reason"] == f"GLP study {study.study_number}"

    study.is_glp = False
    db.commit()
    detail = client.get(
        f"/synapse/channels/{cid}", headers=study_reader["headers"]
    ).json()
    assert detail["legal_hold"] is not None


def test_sync_failure_never_breaks_the_study_save(
    db, monkeypatch, study, seeded_company
):
    from api.v1.synapse import linked_channels
    from api.v1.synapse.models import Channel

    db.add(
        Channel(
            company_id=seeded_company.id,
            name="x",
            linked_res_model="sr_study",
            linked_res_id=study.id,
        )
    )
    db.commit()

    def boom(*a, **k):
        raise RuntimeError("sync down")

    monkeypatch.setattr(linked_channels, "sync_linked_channel", boom)
    study.study_coordinator_id = study.study_director_id
    study.title = "Saved anyway"
    db.commit()
    db.refresh(study)
    assert study.title == "Saved anyway"
