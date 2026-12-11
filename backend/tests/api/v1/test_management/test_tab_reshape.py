"""Four tabs reshaped to the colony staff's list (the users' UPDATES list, 2026-09-14).

TB testing takes Observation · Grading lines per reading hour and carries the
medication's lot, expiry and dose; procedures pick a type from a catalogue;
veterinary treatment is Prescribed · Frequency · Reason · Comment; dental is
Date · Reason · Comments and no longer falls due.
"""

from .conftest import BASE


def _post(client, headers, ts_id, path, body):
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/{path}", headers=headers, json=body
    )
    assert response.status_code == 201, response.text
    return response.json()


# ── TB testing ───────────────────────────────────────────────────────────────


def test_a_tb_test_keeps_its_readings_per_hour_in_order(
    client, user_headers, test_system
):
    ts = test_system["id"]
    created = _post(
        client,
        user_headers,
        ts,
        "tb-tests",
        {
            "tested_on": "2026-04-02",
            "medication": "Tuberculin PPD",
            "lot_number": "L-77",
            "expiration_date": "2027-01-31",
            "dose": "0.1 ml",
            "location": "Left eyelid",
            "readings": [
                {"hours": 24, "observation": "No reaction", "grading": "0"},
                {"hours": 24, "observation": "Slight redness", "grading": "1"},
                {"hours": 72, "observation": "Clear"},
            ],
        },
    )
    assert created["lot_number"] == "L-77"
    assert created["expiration_date"] == "2027-01-31"
    assert created["dose"] == "0.1 ml"
    # Two lines at 24 hours, in the order given; nothing at 48.
    assert [
        (r["hours"], r["observation"], r["grading"]) for r in created["readings"]
    ] == [
        (24, "No reaction", "0"),
        (24, "Slight redness", "1"),
        (72, "Clear", None),
    ]

    listed = client.get(
        f"{BASE}/test-systems/{ts}/tb-tests", headers=user_headers
    ).json()
    assert [r["hours"] for r in listed[0]["readings"]] == [24, 24, 72]


def test_sending_readings_on_update_replaces_them_and_omitting_keeps_them(
    client, admin_headers, test_system
):
    ts = test_system["id"]
    created = _post(
        client,
        admin_headers,
        ts,
        "tb-tests",
        {"tested_on": "2026-04-02", "readings": [{"hours": 24, "observation": "A"}]},
    )
    path = f"{BASE}/test-systems/{ts}/tb-tests/{created['id']}"

    kept = client.patch(path, headers=admin_headers, json={"comment": "noted"}).json()
    assert [r["observation"] for r in kept["readings"]] == ["A"]

    replaced = client.patch(
        path,
        headers=admin_headers,
        json={
            "readings": [
                {"hours": 48, "observation": "B"},
                {"hours": 72, "observation": "C"},
            ]
        },
    ).json()
    assert [(r["hours"], r["observation"]) for r in replaced["readings"]] == [
        (48, "B"),
        (72, "C"),
    ]

    cleared = client.patch(path, headers=admin_headers, json={"readings": []}).json()
    assert cleared["readings"] == []


def test_a_reading_hour_outside_24_48_72_is_refused(client, admin_headers, test_system):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/tb-tests",
        headers=admin_headers,
        json={
            "tested_on": "2026-04-02",
            "readings": [{"hours": 36, "observation": "?"}],
        },
    )
    assert response.status_code == 422, response.text


# ── Procedure types ──────────────────────────────────────────────────────────


def test_a_procedure_picks_its_type_from_the_catalogue(
    client, user_headers, test_system
):
    """A technician can add a type (create, like a location), and the
    procedure reads back with the type's name."""
    kind = client.post(
        f"{BASE}/procedure-types",
        headers=user_headers,
        json={"name": "Microchip check"},
    )
    assert kind.status_code == 201, kind.text
    procedure = _post(
        client,
        user_headers,
        test_system["id"],
        "procedures",
        {
            "performed_on": "2026-03-15",
            "procedure_type_id": kind.json()["id"],
            "reason": "Chip not reading",
        },
    )
    assert procedure["procedure_type"] == "Microchip check"
    assert procedure["procedure_type_id"] == kind.json()["id"]


def test_a_typed_procedure_type_still_reads_back(client, user_headers, test_system):
    """For the Odoo import and for what was typed before the catalogue existed."""
    procedure = _post(
        client,
        user_headers,
        test_system["id"],
        "procedures",
        {"performed_on": "2026-03-15", "procedure_type": "Nail trim"},
    )
    assert procedure["procedure_type"] == "Nail trim"
    assert procedure["procedure_type_id"] is None


def test_another_tenants_procedure_type_is_refused(
    client, admin_headers, other_tenant_headers, test_system
):
    theirs = client.post(
        f"{BASE}/procedure-types", headers=other_tenant_headers, json={"name": "Theirs"}
    ).json()
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/procedures",
        headers=admin_headers,
        json={"performed_on": "2026-03-15", "procedure_type_id": theirs["id"]},
    )
    assert response.status_code == 404, response.text


def test_a_procedure_type_in_use_cannot_be_deleted(
    client, manager_headers, test_system
):
    kind = client.post(
        f"{BASE}/procedure-types", headers=manager_headers, json={"name": "Blood draw"}
    ).json()
    _post(
        client,
        manager_headers,
        test_system["id"],
        "procedures",
        {"performed_on": "2026-03-15", "procedure_type_id": kind["id"]},
    )
    refused = client.delete(
        f"{BASE}/procedure-types/{kind['id']}", headers=manager_headers
    )
    assert refused.status_code == 409, refused.text
    # Deactivating is the way out, and it drops off the default list.
    off = client.patch(
        f"{BASE}/procedure-types/{kind['id']}",
        headers=manager_headers,
        json={"is_active": False},
    )
    assert off.status_code == 200, off.text
    names = [
        t["name"]
        for t in client.get(f"{BASE}/procedure-types", headers=manager_headers).json()
    ]
    assert "Blood draw" not in names


def test_a_user_cannot_edit_or_delete_procedure_types(client, user_headers):
    kind = client.post(
        f"{BASE}/procedure-types", headers=user_headers, json={"name": "Weigh"}
    ).json()
    assert (
        client.patch(
            f"{BASE}/procedure-types/{kind['id']}",
            headers=user_headers,
            json={"name": "X"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"{BASE}/procedure-types/{kind['id']}", headers=user_headers
        ).status_code
        == 403
    )


# ── Veterinary treatment and dental ──────────────────────────────────────────


def test_a_treatment_is_prescribed_frequency_reason_comment(
    client, user_headers, test_system
):
    row = _post(
        client,
        user_headers,
        test_system["id"],
        "veterinary-treatments",
        {
            "treated_on": "2026-06-10",
            "prescribed": "Meloxicam 0.1 mg/kg",
            "frequency": "Once daily, 3 days",
            "reason": "Lameness, right hind",
            "comment": "Resolved",
        },
    )
    assert row["prescribed"] == "Meloxicam 0.1 mg/kg"
    assert row["frequency"] == "Once daily, 3 days"
    assert row["reason"] == "Lameness, right hind"
    assert row["comment"] == "Resolved"
    assert "treatment_medication" not in row


def test_a_dental_record_is_date_reason_comments(client, user_headers, test_system):
    row = _post(
        client,
        user_headers,
        test_system["id"],
        "dental-records",
        {
            "recorded_on": "2026-05-04",
            "reason": "Tartar removal",
            "comment": "Under sedation",
        },
    )
    assert row["recorded_on"] == "2026-05-04"
    assert row["reason"] == "Tartar removal"
    assert "next_due_on" not in row and "is_required" not in row


def test_dental_no_longer_falls_due(client, user_headers, test_system):
    """The users replaced the due date with a plain record date, so the Due
    list has nothing dental to show — whatever the record says."""
    _post(
        client,
        user_headers,
        test_system["id"],
        "dental-records",
        {"recorded_on": "2020-01-01", "reason": "Old"},
    )
    due = client.get(
        f"{BASE}/dashboard/due?within_days=365", headers=user_headers
    ).json()
    assert all(item["kind"] != "dental" for item in due)
