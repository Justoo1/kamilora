"""Regression tests for the QA "common bugs" fixed in Environmental.

ENV-BUG-04/05  dashboard / register statuses contradicted each other
ENV-BUG-07     validation messages that named no field
ENV-BUG-08     metric codes shown instead of labels
ENV-BUG-09     threshold creation (and delete) missing from the audit trail
plus the platform rules every list now meets: escaped search, click-to-sort,
in-use deletes refused with a clear 409.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from api.v1.chatter.models import Message, MessageType

BASE = "/environmental"


def _h(headers: dict) -> dict:
    return {k: v for k, v in headers.items() if not k.startswith("_")}


def _uid() -> str:
    return uuid.uuid4().hex[:8].upper()


def _messages(db, res_model, res_id, message_type=None):
    db.expire_all()
    query = db.query(Message).filter(
        Message.res_model == res_model, Message.res_id == res_id
    )
    if message_type is not None:
        query = query.filter(Message.message_type == message_type)
    return query.all()


def _device_threshold(client, headers, target_device_id, **overrides):
    payload = {
        "name": f"Band {_uid()}",
        "metric": "temperature",
        "scope": "device",
        "device_id": str(target_device_id),
        "min_value": 18,
        "max_value": 24,
    }
    payload.update(overrides)
    return client.post(f"{BASE}/thresholds", headers=headers, json=payload)


# ── ENV-BUG-09: audit trail ──────────────────────────────────────────────────


def test_threshold_create_edit_and_delete_are_on_the_audit_trail(
    client, db, seeded_company, env_admin_headers, make_device
):
    headers = _h(env_admin_headers)
    device = make_device(seeded_company.id)

    created = _device_threshold(client, headers, device.id)
    assert created.status_code == 201, created.text
    threshold_id = uuid.UUID(created.json()["id"])

    notes = _messages(db, "env_threshold", threshold_id, MessageType.note)
    assert len(notes) == 1
    body = notes[0].body
    assert "created" in body
    # Readable: the label, the unit, the user — never a code or an id.
    assert "Temperature" in body and "temperature" not in body
    assert "18 – 24 °C" in body
    assert str(notes[0].author_id) == env_admin_headers["_user_id"]

    edited = client.patch(
        f"{BASE}/thresholds/{threshold_id}",
        headers=headers,
        json={"metric": "relative_humidity", "max_value": 60, "severity": "critical"},
    )
    assert edited.status_code == 200, edited.text
    tracking = _messages(db, "env_threshold", threshold_id, MessageType.tracking)
    values = {tv.field_name: tv for m in tracking for tv in m.tracking_values}
    assert values["metric"].old_value == "Temperature"
    assert values["metric"].new_value == "Relative Humidity"
    # Each side in its own metric's unit.
    assert values["max_value"].old_value == "24 °C"
    assert values["max_value"].new_value == "60 %"
    assert values["severity"].old_value == "Warning"
    assert values["severity"].new_value == "Critical"
    # One entry per save, not one from chatter's tracker plus one from ours.
    assert len(tracking) == 1

    deleted = client.post(
        f"{BASE}/thresholds/bulk-delete",
        headers=headers,
        json={"ids": [str(threshold_id)]},
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["deleted"] == 1
    bodies = [m.body for m in _messages(db, "env_threshold", threshold_id)]
    assert any("deleted" in (b or "") for b in bodies), bodies
    # The deleted record's page is gone, so the logger's History carries it too.
    device_bodies = [
        m.body for m in _messages(db, "env_device", device.id, MessageType.note)
    ]
    assert any("deleted" in (b or "") for b in device_bodies), device_bodies


def test_device_create_and_status_change_are_readable_in_history(
    client, db, env_admin_headers
):
    headers = _h(env_admin_headers)
    created = client.post(
        f"{BASE}/devices",
        headers=headers,
        json={"serial_number": f"HIST-{_uid()}", "label": "  "},
    )
    assert created.status_code == 201, created.text
    device_id = uuid.UUID(created.json()["id"])
    # Whitespace-only is empty, not a label of two spaces.
    assert created.json()["label"] is None

    notes = _messages(db, "env_device", device_id, MessageType.note)
    assert any("Device created" in n.body and "HOBOlink" in n.body for n in notes)

    resp = client.patch(
        f"{BASE}/devices/{device_id}",
        headers=headers,
        json={"status": "returned_to_vendor"},
    )
    assert resp.status_code == 200, resp.text
    tracking = _messages(db, "env_device", device_id, MessageType.tracking)
    values = {tv.field_name: tv for m in tracking for tv in m.tracking_values}
    assert values["status"].old_value == "Active"
    assert values["status"].new_value == "Returned to vendor"

    client.post(
        f"{BASE}/devices/bulk-delete", headers=headers, json={"ids": [str(device_id)]}
    )


# ── ENV-BUG-07: messages name their field ────────────────────────────────────


def test_threshold_band_error_is_filed_under_maximum(
    client, seeded_company, env_admin_headers, make_device
):
    device = make_device(seeded_company.id)
    resp = _device_threshold(
        client, _h(env_admin_headers), device.id, min_value=30, max_value=20
    )
    assert resp.status_code == 422
    fields = resp.json()["details"]["fields"]
    assert fields["max_value"] == "Maximum must be greater than Minimum."


def test_threshold_band_is_checked_against_the_merged_row_on_edit(
    client, seeded_company, env_admin_headers, make_device
):
    headers = _h(env_admin_headers)
    device = make_device(seeded_company.id)
    created = _device_threshold(client, headers, device.id)
    assert created.status_code == 201, created.text

    resp = client.patch(
        f"{BASE}/thresholds/{created.json()['id']}",
        headers=headers,
        json={"max_value": 10},  # below the stored minimum of 18
    )
    assert resp.status_code == 422
    assert "max_value" in resp.json()["details"]["fields"]


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"scope": "device", "device_id": None}, "device_id"),
        ({"scope": "room", "device_id": None}, "room_id"),
        ({"min_value": None, "max_value": None}, "min_value"),
        ({"name": "   "}, "name"),
        ({"min_value": 1e300}, "min_value"),
        ({"min_duration_minutes": 10**12}, "min_duration_minutes"),
    ],
)
def test_threshold_errors_name_the_field(
    client, seeded_company, env_admin_headers, make_device, payload, field
):
    device = make_device(seeded_company.id)
    resp = _device_threshold(client, _h(env_admin_headers), device.id, **payload)
    assert resp.status_code == 422, resp.text
    assert field in resp.json()["details"]["fields"], resp.json()


def test_duplicate_active_limit_names_the_holder_with_a_label(
    client, seeded_company, env_admin_headers, make_device
):
    headers = _h(env_admin_headers)
    device = make_device(seeded_company.id)
    first = _device_threshold(client, headers, device.id, metric="relative_humidity")
    assert first.status_code == 201, first.text

    second = _device_threshold(client, headers, device.id, metric="relative_humidity")
    assert second.status_code == 409
    message = second.json()["details"]["fields"]["metric"]
    assert first.json()["name"] in message
    assert "Relative Humidity" in message
    assert "relative_humidity" not in message


def test_threshold_names_are_unique_ignoring_case_and_spaces(
    client, seeded_company, env_admin_headers, make_device
):
    headers = _h(env_admin_headers)
    name = f"Rodent Room Band {_uid()}"
    first = _device_threshold(
        client, headers, make_device(seeded_company.id).id, name=name
    )
    assert first.status_code == 201, first.text

    clash = _device_threshold(
        client,
        headers,
        make_device(seeded_company.id).id,
        name=f"  {name.upper().replace(' ', '   ')} ",
    )
    assert clash.status_code == 409
    assert "name" in clash.json()["details"]["fields"]


def test_device_serial_clash_ignores_case_and_names_the_field(
    client, env_admin_headers
):
    headers = _h(env_admin_headers)
    serial = f"case-{_uid()}"
    first = client.post(
        f"{BASE}/devices", headers=headers, json={"serial_number": serial}
    )
    assert first.status_code == 201, first.text

    clash = client.post(
        f"{BASE}/devices", headers=headers, json={"serial_number": serial.upper()}
    )
    assert clash.status_code == 409
    assert serial in clash.json()["details"]["fields"]["serial_number"]

    client.post(
        f"{BASE}/devices/bulk-delete",
        headers=headers,
        json={"ids": [first.json()["id"]]},
    )


def test_oversize_device_numbers_are_a_422_not_a_500(client, env_admin_headers):
    resp = client.post(
        f"{BASE}/devices",
        headers=_h(env_admin_headers),
        json={"serial_number": f"BIG-{_uid()}", "poll_interval_seconds": 10**12},
    )
    assert resp.status_code == 422
    assert "poll_interval_seconds" in resp.json()["details"]["fields"]


def test_backfill_range_errors_name_the_end_field(
    client, seeded_company, env_admin_headers, make_device
):
    device = make_device(seeded_company.id)
    start = datetime(2026, 6, 2, tzinfo=UTC)
    resp = client.post(
        f"{BASE}/devices/{device.id}/backfill",
        headers=_h(env_admin_headers),
        json={
            "range_start": start.isoformat(),
            "range_end": (start - timedelta(hours=1)).isoformat(),
        },
    )
    assert resp.status_code == 422
    assert resp.json()["details"]["fields"]["range_end"] == "To must be after From."


def test_reading_window_error_names_the_end_field(
    client, seeded_company, env_admin_headers, make_device
):
    device = make_device(seeded_company.id)
    resp = client.get(
        f"{BASE}/readings/table",
        headers=_h(env_admin_headers),
        params={
            "device_id": str(device.id),
            "date_from": "2026-06-02T00:00:00Z",
            "date_to": "2026-06-01T00:00:00Z",
        },
    )
    assert resp.status_code == 422
    assert "date_to" in resp.json()["details"]["fields"]


# ── ENV-BUG-04/05: one health derivation ─────────────────────────────────────


def test_device_health_is_derived_once_and_the_counts_add_up(
    client, seeded_company, env_admin_headers, make_device
):
    from api.v1.environmental.domain.enums import DeviceStatus, PollStatus

    now = datetime.now(UTC)
    tag = _uid()
    expected = {
        make_device(seeded_company.id, f"H-{tag}-NEVER").id: "never_reported",
        make_device(seeded_company.id, f"H-{tag}-OK", watermark_at=now).id: "reporting",
        make_device(
            seeded_company.id,
            f"H-{tag}-SILENT",
            watermark_at=now - timedelta(hours=2),
            offline_after_minutes=30,
        ).id: "offline",
        make_device(
            seeded_company.id,
            f"H-{tag}-AUTH",
            watermark_at=now,
            last_poll_status=PollStatus.auth_failed,
            consecutive_failures=2,
        ).id: "failing",
        make_device(
            seeded_company.id,
            f"H-{tag}-RETIRED",
            status=DeviceStatus.retired,
            watermark_at=now - timedelta(days=30),
        ).id: "not_monitored",
    }

    headers = _h(env_admin_headers)
    listed = client.get(
        f"{BASE}/devices", headers=headers, params={"q": f"H-{tag}", "size": 50}
    )
    assert listed.status_code == 200, listed.text
    got = {uuid.UUID(d["id"]): d["health"] for d in listed.json()["items"]}
    assert got == expected

    summary = client.get(f"{BASE}/dashboard", headers=headers).json()
    # Mutually exclusive: an offline logger is not also "failing".
    assert (
        summary["devices_reporting"]
        + summary["devices_offline"]
        + summary["devices_never_reported"]
        + summary["devices_failing"]
        == summary["devices_active"]
    )


def test_dashboard_with_no_devices_is_all_zeros(db):
    from api.v1.company.models import Company
    from api.v1.environmental.schemas import DashboardResponse
    from api.v1.environmental.services import dashboard

    company = Company(id=uuid.uuid4(), company_name=f"Env Empty {_uid()}")
    db.add(company)
    db.commit()
    body = DashboardResponse.model_validate(
        dashboard.summary(db, company_id=company.id)
    ).model_dump()
    for key, value in body.items():
        if key.endswith("_at"):
            assert value is None
        else:
            assert value == 0, key


# ── Search and sort ──────────────────────────────────────────────────────────


def test_device_search_treats_percent_literally_and_sorts_both_ways(
    client, seeded_company, env_admin_headers, make_device
):
    tag = _uid()
    make_device(seeded_company.id, f"S-{tag}-b", label="100% humidity rack")
    make_device(seeded_company.id, f"S-{tag}-A", label="Rack A")
    make_device(seeded_company.id, f"S-{tag}-c", label="Rack C")
    headers = _h(env_admin_headers)

    percent = client.get(
        f"{BASE}/devices", headers=headers, params={"q": f"{tag}-b"}
    ).json()
    assert [d["serial_number"] for d in percent["items"]] == [f"S-{tag}-b"]
    literal = client.get(f"{BASE}/devices", headers=headers, params={"q": "100%"})
    assert all("%" in (d["label"] or "") for d in literal.json()["items"])

    asc = client.get(
        f"{BASE}/devices",
        headers=headers,
        params={"q": f"S-{tag}", "sort": "serial_number"},
    ).json()
    # Case-insensitive: A, b, c — not A, b… with capitals first.
    assert [d["serial_number"] for d in asc["items"]] == [
        f"S-{tag}-A",
        f"S-{tag}-b",
        f"S-{tag}-c",
    ]
    desc = client.get(
        f"{BASE}/devices",
        headers=headers,
        params={"q": f"S-{tag}", "sort": "-serial_number"},
    ).json()
    assert [d["serial_number"] for d in desc["items"]] == [
        f"S-{tag}-c",
        f"S-{tag}-b",
        f"S-{tag}-A",
    ]
    # An unknown key falls back to the default order rather than erroring.
    assert (
        client.get(
            f"{BASE}/devices", headers=headers, params={"sort": "nonsense"}
        ).status_code
        == 200
    )


def test_threshold_search_and_sort(
    client, seeded_company, env_admin_headers, make_device
):
    headers = _h(env_admin_headers)
    tag = _uid()
    for name, sev in (("Zeta", "info"), ("alpha", "critical"), ("Mid", "warning")):
        resp = _device_threshold(
            client,
            headers,
            make_device(seeded_company.id).id,
            name=f"{tag} {name}",
            severity=sev,
        )
        assert resp.status_code == 201, resp.text

    by_name = client.get(
        f"{BASE}/thresholds", headers=headers, params={"q": tag, "sort": "name"}
    ).json()
    assert [t["name"] for t in by_name["items"]] == [
        f"{tag} alpha",
        f"{tag} Mid",
        f"{tag} Zeta",
    ]
    by_severity = client.get(
        f"{BASE}/thresholds", headers=headers, params={"q": tag, "sort": "-severity"}
    ).json()
    assert [t["severity"] for t in by_severity["items"]] == [
        "critical",
        "warning",
        "info",
    ]
    nothing = client.get(f"{BASE}/thresholds", headers=headers, params={"q": "_%_"})
    assert nothing.json()["total"] == 0


def test_alarm_list_search_and_sort(
    client, db, seeded_company, env_admin_headers, make_device
):
    from api.v1.environmental.domain.enums import (
        AlarmKind,
        AlarmSeverity,
        AlarmState,
        Metric,
    )
    from api.v1.environmental.models import AlarmEvent

    tag = _uid()
    device = make_device(seeded_company.id, f"ALM-{tag}")
    t0 = datetime(2026, 5, 1, tzinfo=UTC)
    for i, metric in enumerate((Metric.temperature, Metric.relative_humidity)):
        db.add(
            AlarmEvent(
                company_id=seeded_company.id,
                device_id=device.id,
                metric=metric,
                kind=AlarmKind.above_max,
                severity=AlarmSeverity.warning,
                state=AlarmState.resolved,
                first_breach_at=t0 + timedelta(hours=i),
                opened_at=t0 + timedelta(hours=i),
                resolved_at=t0 + timedelta(hours=i + 1),
                trigger_value=30.0 + i,
                peak_value=31.0 + i,
            )
        )
    db.commit()

    headers = _h(env_admin_headers)
    asc = client.get(
        f"{BASE}/alarms", headers=headers, params={"q": tag, "sort": "opened_at"}
    ).json()
    assert [a["metric"] for a in asc["items"]] == ["temperature", "relative_humidity"]
    desc = client.get(
        f"{BASE}/alarms", headers=headers, params={"q": tag, "sort": "-peak_value"}
    ).json()
    assert [a["peak_value"] for a in desc["items"]] == [32.0, 31.0]


# ── In-use deletes ───────────────────────────────────────────────────────────


def test_a_logger_with_readings_cannot_be_deleted(
    client, db, seeded_company, env_admin_headers, make_device
):
    from api.v1.environmental.domain.enums import Metric
    from api.v1.environmental.models import Reading

    device = make_device(seeded_company.id, f"KEEP-{_uid()}")
    db.add(
        Reading(
            company_id=seeded_company.id,
            device_id=device.id,
            metric=Metric.temperature,
            reading_at=datetime(2026, 6, 1, tzinfo=UTC),
            value=21.0,
        )
    )
    db.commit()

    resp = client.post(
        f"{BASE}/devices/bulk-delete",
        headers=_h(env_admin_headers),
        json={"ids": [str(device.id)]},
    )
    assert resp.status_code == 409
    message = resp.json()["message"]
    assert device.serial_number in message
    assert "1 reading" in message
    assert "Retired" in message


def test_a_threshold_that_raised_alarms_cannot_be_deleted(
    client, db, seeded_company, env_admin_headers, make_device
):
    from api.v1.environmental.domain.enums import (
        AlarmKind,
        AlarmSeverity,
        AlarmState,
        Metric,
    )
    from api.v1.environmental.models import AlarmEvent

    headers = _h(env_admin_headers)
    device = make_device(seeded_company.id)
    created = _device_threshold(client, headers, device.id)
    assert created.status_code == 201, created.text
    t0 = datetime(2026, 5, 1, tzinfo=UTC)
    db.add(
        AlarmEvent(
            company_id=seeded_company.id,
            device_id=device.id,
            threshold_id=uuid.UUID(created.json()["id"]),
            metric=Metric.temperature,
            kind=AlarmKind.above_max,
            severity=AlarmSeverity.warning,
            state=AlarmState.resolved,
            first_breach_at=t0,
            opened_at=t0,
            resolved_at=t0 + timedelta(hours=1),
            trigger_value=30.0,
            peak_value=31.0,
        )
    )
    db.commit()

    resp = client.post(
        f"{BASE}/thresholds/bulk-delete",
        headers=headers,
        json={"ids": [created.json()["id"]]},
    )
    assert resp.status_code == 409
    assert created.json()["name"] in resp.json()["message"]
    assert "Active" in resp.json()["message"]


# ── ENV-BUG-08: labels in user-facing text ───────────────────────────────────


def test_every_enum_value_has_a_label():
    from api.v1.environmental.domain import enums

    for enum_type, labels in enums.ENUM_LABELS.items():
        assert set(labels) == set(enum_type), enum_type
        for member in enum_type:
            assert enums.label_of(member) == labels[member]
            assert "_" not in labels[member]


def test_readings_table_sorts_oldest_first_on_request(
    client, db, seeded_company, env_admin_headers, make_device
):
    from api.v1.environmental.domain.enums import Metric
    from api.v1.environmental.models import Reading

    device = make_device(seeded_company.id)
    t0 = datetime(2026, 6, 1, tzinfo=UTC)
    for i in range(3):
        db.add(
            Reading(
                company_id=seeded_company.id,
                device_id=device.id,
                metric=Metric.temperature,
                reading_at=t0 + timedelta(minutes=5 * i),
                value=20.0 + i,
            )
        )
    db.commit()

    params = {
        "device_id": str(device.id),
        "date_from": t0.isoformat(),
        "date_to": (t0 + timedelta(hours=1)).isoformat(),
    }
    headers = _h(env_admin_headers)
    newest = client.get(f"{BASE}/readings/table", headers=headers, params=params)
    oldest = client.get(
        f"{BASE}/readings/table",
        headers=headers,
        params={**params, "sort": "reading_at"},
    )
    values_newest = [
        r["measurements"]["temperature"]["value"] for r in newest.json()["items"]
    ]
    values_oldest = [
        r["measurements"]["temperature"]["value"] for r in oldest.json()["items"]
    ]
    assert values_newest == [22.0, 21.0, 20.0]
    assert values_oldest == [20.0, 21.0, 22.0]
