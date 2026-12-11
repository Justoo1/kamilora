"""Tenant scoping.

Every query in this module filters on ``company_id``, and every client-supplied
foreign key is re-queried by ``id`` AND ``company_id`` together — so a
wrong-tenant id is indistinguishable from a nonexistent one rather than
producing a cross-tenant link that only surfaces much later.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from api.v1.environmental.domain.enums import Metric
from api.v1.environmental.services import devices as device_service
from api.v1.environmental.services import ingest
from api.v1.environmental.services import readings as reading_service
from api.v1.environmental.services.hobolink import VendorReading

BASE = "/environmental"
AT = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def test_devices_are_not_visible_across_tenants(
    client, db, seeded_company, other_company, make_device, env_admin_headers
):
    mine = make_device(seeded_company.id, serial="MINE-0001")
    theirs = make_device(other_company.id, serial="THEIRS-0001")

    response = client.get(
        f"{BASE}/devices", headers=env_admin_headers, params={"size": 100}
    )
    assert response.status_code == 200
    serials = {item["serial_number"] for item in response.json()["items"]}

    assert mine.serial_number in serials
    assert theirs.serial_number not in serials


def test_fetching_another_tenants_device_by_id_is_a_404_not_a_403(
    client, db, other_company, make_device, env_admin_headers
):
    """404, deliberately: a 403 would confirm the id exists, which is itself a
    small leak of another tenant's data."""
    theirs = make_device(other_company.id, serial="THEIRS-0002")

    response = client.get(f"{BASE}/devices/{theirs.id}", headers=env_admin_headers)
    assert response.status_code == 404


def test_cannot_patch_another_tenants_device(
    client, other_company, make_device, env_admin_headers
):
    theirs = make_device(other_company.id, serial="THEIRS-0003")
    response = client.patch(
        f"{BASE}/devices/{theirs.id}",
        headers=env_admin_headers,
        json={"label": "hijacked"},
    )
    assert response.status_code == 404


def test_bulk_delete_cannot_reach_another_tenants_devices(
    client, db, other_company, make_device, env_admin_headers
):
    from api.v1.environmental.models import Device

    theirs = make_device(other_company.id, serial="THEIRS-0004")

    response = client.post(
        f"{BASE}/devices/bulk-delete",
        headers=env_admin_headers,
        json={"ids": [str(theirs.id)]},
    )
    assert response.status_code == 200
    assert response.json()["deleted"] == 0

    assert db.query(Device).filter(Device.id == theirs.id).first() is not None


def test_assigning_another_tenants_room_is_rejected(
    client, db, seeded_company, other_company, make_device, env_admin_headers
):
    """The ``_COMPANY_SCOPED_REF_FIELDS`` check. A generic ``setattr`` would
    happily point our device at their room."""
    from api.v1.facility.models import Floor, Room

    floor = Floor(company_id=other_company.id, name="Their floor")
    db.add(floor)
    db.flush()
    their_room = Room(
        company_id=other_company.id,
        name="Their room",
        floor_id=floor.id,
        capacity=1,
    )
    db.add(their_room)
    db.commit()

    mine = make_device(seeded_company.id, serial="MINE-0002")

    response = client.post(
        f"{BASE}/devices/{mine.id}/assign-room",
        headers=env_admin_headers,
        json={"room_id": str(their_room.id)},
    )
    assert response.status_code == 422

    db.delete(their_room)
    db.delete(floor)
    db.commit()


def test_readings_are_scoped_to_their_company(
    db, seeded_company, other_company, make_device
):
    """Two tenants, same serial, same instant — and no collision, because
    ``company_id`` leads the natural key."""
    mine = make_device(seeded_company.id, serial="SHARED-SERIAL")
    theirs = make_device(other_company.id, serial="SHARED-SERIAL")

    for company_id, device in ((seeded_company.id, mine), (other_company.id, theirs)):
        ingest.upsert_readings(
            db,
            company_id=company_id,
            device_ids_by_serial={device.serial_number: device.id},
            readings=[VendorReading("SHARED-SERIAL", "", Metric.temperature, AT, 21.0)],
        )
    db.commit()

    mine_series = reading_service.series(
        db,
        company_id=seeded_company.id,
        device_id=mine.id,
        date_from=AT - timedelta(hours=1),
        date_to=AT + timedelta(hours=1),
    )
    assert sum(len(s["points"]) for s in mine_series["series"]) == 1

    # Asking for THEIR device under OUR company id returns nothing, rather
    # than quietly reading across the boundary.
    crossed = reading_service.series(
        db,
        company_id=seeded_company.id,
        device_id=theirs.id,
        date_from=AT - timedelta(hours=1),
        date_to=AT + timedelta(hours=1),
    )
    assert crossed["series"] == []


def test_pollable_devices_can_cross_tenants_only_for_the_beat_task(
    db, seeded_company, other_company, make_device
):
    """``company_id=None`` is deliberate and used only by the beat task, which
    has no request and must sweep every company."""
    mine = make_device(seeded_company.id, serial="POLL-MINE")
    theirs = make_device(other_company.id, serial="POLL-THEIRS")

    everything = device_service.pollable_devices(db)
    ids = {d.id for d in everything}
    assert mine.id in ids
    assert theirs.id in ids

    scoped = device_service.pollable_devices(db, company_id=seeded_company.id)
    scoped_ids = {d.id for d in scoped}
    assert mine.id in scoped_ids
    assert theirs.id not in scoped_ids


def test_alarms_are_not_visible_across_tenants(
    client, db, other_company, make_device, env_admin_headers
):
    from api.v1.environmental.domain.enums import (
        AlarmKind,
        AlarmSeverity,
        AlarmState,
    )
    from api.v1.environmental.models import AlarmEvent

    theirs = make_device(other_company.id, serial="THEIRS-ALARM")
    alarm = AlarmEvent(
        company_id=other_company.id,
        device_id=theirs.id,
        metric=Metric.temperature,
        kind=AlarmKind.above_max,
        severity=AlarmSeverity.critical,
        state=AlarmState.open,
        first_breach_at=AT,
        opened_at=AT,
        trigger_value=30.0,
        peak_value=30.0,
    )
    db.add(alarm)
    db.commit()

    listing = client.get(
        f"{BASE}/alarms", headers=env_admin_headers, params={"size": 100}
    )
    assert listing.status_code == 200
    assert str(alarm.id) not in {item["id"] for item in listing.json()["items"]}

    detail = client.get(f"{BASE}/alarms/{alarm.id}", headers=env_admin_headers)
    assert detail.status_code == 404

    db.delete(alarm)
    db.commit()
