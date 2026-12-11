"""The rest of the colony record.

Nine record types share one implementation (`records.py`), so the rules that
matter — tenancy, the parent check, the ordering — are tested once **across
every type** rather than nine times against one. A generic implementation with
a test for only one of its callers is how the ninth one ships broken.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from .conftest import BASE

TODAY = date.today()
NEW_LOCATION = "a new location"

# Every shared-shape record type, with a minimal valid body and its date field.
# Driven from one table so adding a tenth type to `records.SPECS` and
# forgetting it here is a visible omission rather than a silent one.
RECORD_TYPES = [
    ("wormings", {"wormed_on": TODAY.isoformat()}, "wormed_on"),
    ("tb-tests", {"tested_on": TODAY.isoformat()}, "tested_on"),
    ("fecal-tests", {"tested_on": TODAY.isoformat()}, "tested_on"),
    ("procedures", {"performed_on": TODAY.isoformat()}, "performed_on"),
    ("supplementations", {"given_on": TODAY.isoformat()}, "given_on"),
    ("veterinary-treatments", {"treated_on": TODAY.isoformat()}, "treated_on"),
    ("birth-records", {"born_on": TODAY.isoformat()}, "born_on"),
    # A movement goes somewhere: _fill makes a location for each one.
    (
        "cage-movements",
        {"moved_on": TODAY.isoformat(), "move_to_id": NEW_LOCATION},
        "moved_on",
    ),
    (
        "notable-events",
        {"occurred_on": TODAY.isoformat(), "notable_event": "Escaped the pen"},
        "occurred_on",
    ),
]

PATHS = [t[0] for t in RECORD_TYPES]


def _fill(client, headers, body):
    """The body with a fresh location wherever it asks for one, so two
    movements in one test never move the animal to where it already is."""
    if body.get("move_to_id") != NEW_LOCATION:
        return body
    place = client.post(
        f"{BASE}/locations",
        headers=headers,
        json={"name": f"Cage {uuid.uuid4().hex[:6]}"},
    ).json()
    return {**body, "move_to_id": place["id"]}


def test_every_spec_has_a_test(monkeypatch):
    """The list above must cover `records.SPECS`.

    Without this, adding a tenth record type and not adding it here leaves the
    new type with no coverage at all — and every test below would still pass.
    """
    from api.v1.test_management import records

    assert set(PATHS) == set(records.SPECS), (
        "RECORD_TYPES and records.SPECS have drifted apart"
    )


# ── The shared shape ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(("path", "body", "date_field"), RECORD_TYPES)
def test_a_record_can_be_added_and_listed(
    client, admin_headers, test_system, path, body, date_field
):
    created = client.post(
        f"{BASE}/test-systems/{test_system['id']}/{path}",
        headers=admin_headers,
        json=_fill(client, admin_headers, body),
    )
    assert created.status_code == 201, created.text

    listing = client.get(
        f"{BASE}/test-systems/{test_system['id']}/{path}", headers=admin_headers
    )
    assert listing.status_code == 200, listing.text
    assert len(listing.json()) == 1
    assert listing.json()[0][date_field] == TODAY.isoformat()


@pytest.mark.parametrize(("path", "body", "date_field"), RECORD_TYPES)
def test_records_are_listed_newest_first(
    client, admin_headers, test_system, path, body, date_field
):
    older = dict(body, **{date_field: (TODAY - timedelta(days=30)).isoformat()})
    for payload in (body, older):
        response = client.post(
            f"{BASE}/test-systems/{test_system['id']}/{path}",
            headers=admin_headers,
            json=_fill(client, admin_headers, payload),
        )
        assert response.status_code == 201, response.text

    rows = client.get(
        f"{BASE}/test-systems/{test_system['id']}/{path}", headers=admin_headers
    ).json()
    assert len(rows) == 2, "the assertion below says nothing about one row"
    assert rows[0][date_field] > rows[1][date_field]


@pytest.mark.parametrize(("path", "body", "date_field"), RECORD_TYPES)
def test_a_foreign_admin_cannot_read_or_add(
    client, admin_headers, other_tenant_headers, test_system, path, body, date_field
):
    """404, not 403 — a 403 confirms the animal exists."""
    assert (
        client.get(
            f"{BASE}/test-systems/{test_system['id']}/{path}",
            headers=other_tenant_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{BASE}/test-systems/{test_system['id']}/{path}",
            headers=other_tenant_headers,
            json=_fill(client, admin_headers, body),
        ).status_code
        == 404
    )


@pytest.mark.parametrize(("path", "body", "date_field"), RECORD_TYPES)
def test_a_record_cannot_be_reached_through_another_animals_url(
    client, admin_headers, species, test_system, path, body, date_field
):
    """The row id is real and the caller owns both animals — only the parent is
    wrong. Without the parent filter this files an edit against animal B using
    animal A's record."""
    other = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id)},
    )
    assert other.status_code == 201, other.text

    created = client.post(
        f"{BASE}/test-systems/{test_system['id']}/{path}",
        headers=admin_headers,
        json=_fill(client, admin_headers, body),
    )
    assert created.status_code == 201, created.text

    response = client.patch(
        f"{BASE}/test-systems/{other.json()['id']}/{path}/{created.json()['id']}",
        headers=admin_headers,
        json=_fill(client, admin_headers, body),
    )
    assert response.status_code == 404, response.text


@pytest.mark.parametrize(("path", "body", "date_field"), RECORD_TYPES)
def test_a_viewer_cannot_add(
    client, admin_headers, viewer_headers, test_system, path, body, date_field
):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/{path}",
        headers=viewer_headers,
        json=_fill(client, admin_headers, body),
    )
    assert response.status_code == 403, response.text


@pytest.mark.parametrize(("path", "body", "date_field"), RECORD_TYPES)
def test_a_record_can_be_edited_and_deleted(
    client, admin_headers, test_system, path, body, date_field
):
    created = client.post(
        f"{BASE}/test-systems/{test_system['id']}/{path}",
        headers=admin_headers,
        json=_fill(client, admin_headers, body),
    )
    row_id = created.json()["id"]
    moved = (TODAY - timedelta(days=1)).isoformat()

    edited = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/{path}/{row_id}",
        headers=admin_headers,
        json={date_field: moved},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()[date_field] == moved

    removed = client.delete(
        f"{BASE}/test-systems/{test_system['id']}/{path}/{row_id}",
        headers=admin_headers,
    )
    assert removed.status_code == 204, removed.text
    assert (
        client.get(
            f"{BASE}/test-systems/{test_system['id']}/{path}", headers=admin_headers
        ).json()
        == []
    )


# ── The fields each type carries that the others do not ──────────────────────


def test_a_worming_derives_its_next_due_date(client, admin_headers, test_system):
    """Calendar arithmetic, the same as a vaccination interval — months are not
    30 days."""
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/wormings",
        headers=admin_headers,
        json={
            "wormed_on": "2026-01-31",
            "duration_count": 3,
            "duration_unit": "months",
            "medication": "Panacur",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["next_due_on"] == "2026-04-30"


def test_a_worming_with_no_duration_has_no_due_date(client, admin_headers, test_system):
    """Blank, not today. A worming with no stated cover is a fact, not a
    schedule, and a due date invented for it would nag forever."""
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/wormings",
        headers=admin_headers,
        json={"wormed_on": TODAY.isoformat(), "medication": "Panacur"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["next_due_on"] is None


def test_a_tb_test_keeps_all_three_readings_apart(client, admin_headers, test_system):
    """The test IS the sequence. One result field would lose which reading a
    grading belongs to."""
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/tb-tests",
        headers=admin_headers,
        json={
            "tested_on": TODAY.isoformat(),
            "medication": "Mammalian old tuberculin",
            "location": "Left eyelid",
            "readings": [
                {"hours": 24, "observation": "Slight swelling", "grading": "1"},
                {"hours": 48, "observation": "No change"},
                {"hours": 72, "observation": "Resolved"},
            ],
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert [(r["hours"], r["observation"], r["grading"]) for r in body["readings"]] == [
        (24, "Slight swelling", "1"),
        (48, "No change", None),
        (72, "Resolved", None),
    ]
    # The injection site, not a cage.
    assert body["location"] == "Left eyelid"


def test_a_birth_record_keeps_the_three_outcomes_apart(
    client, admin_headers, test_system
):
    """Stillborn, found dead and euthanised are different events with different
    reporting consequences; one "losses" figure loses the distinction."""
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/birth-records",
        headers=admin_headers,
        json={
            "born_on": TODAY.isoformat(),
            "sire": "TS00007",
            "total_birth": 6,
            "number": 4,
            "born_stillborn": 1,
            "found_dead": 1,
            "euthanized": 0,
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["born_stillborn"], body["found_dead"], body["euthanized"]) == (1, 1, 0)


def test_a_negative_count_is_refused(client, admin_headers, test_system):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/birth-records",
        headers=admin_headers,
        json={"born_on": TODAY.isoformat(), "total_birth": -1},
    )
    assert response.status_code == 422, response.text


def test_a_notable_event_needs_a_description(client, admin_headers, test_system):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/notable-events",
        headers=admin_headers,
        json={"occurred_on": TODAY.isoformat(), "notable_event": "   "},
    )
    assert response.status_code == 422, response.text


# ── Blood collection ─────────────────────────────────────────────────────────


def test_a_blood_collection_records_volume_vein_and_purpose(
    client, admin_headers, test_system
):
    """The addon carried a date and a comment. A running volume per animal is
    what governs how soon it may be bled again, and a comment cannot be
    totalled."""
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/blood-work",
        headers=admin_headers,
        json={
            "drawn_on": TODAY.isoformat(),
            "quantity_ml": "4.5",
            "vein_used": "Cephalic",
            "purpose": "Haematology",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert Decimal(body["quantity_ml"]) == Decimal("4.5")
    assert body["vein_used"] == "Cephalic"
    assert body["purpose"] == "Haematology"


def test_a_zero_volume_draw_is_refused(client, admin_headers, test_system):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/blood-work",
        headers=admin_headers,
        json={"drawn_on": TODAY.isoformat(), "quantity_ml": "0"},
    )
    assert response.status_code == 422, response.text


def test_times_bled_counts_the_collections(client, admin_headers, test_system):
    """Derived from the rows, like times dosed — a header figure nobody has to
    remember to maintain."""
    for offset in range(3):
        client.post(
            f"{BASE}/test-systems/{test_system['id']}/blood-work",
            headers=admin_headers,
            json={"drawn_on": (TODAY - timedelta(days=offset)).isoformat()},
        )
    read = client.get(f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers)
    assert read.json()["times_bled"] == 3


# ── Body weight percentage change ────────────────────────────────────────────


def test_weight_percent_change_uses_the_two_most_recent_weighings(
    client, admin_headers, test_system
):
    for weighed_on, kg in (("2026-09-01", "10"), ("2026-09-15", "11")):
        client.post(
            f"{BASE}/test-systems/{test_system['id']}/weights",
            headers=admin_headers,
            json={"value": kg, "unit": "kilograms", "weighed_on": weighed_on},
        )
    read = client.get(f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers)
    assert Decimal(read.json()["body_weight_percent_change"]) == Decimal("10.00")


def test_weight_loss_reads_as_a_negative(client, admin_headers, test_system):
    for weighed_on, kg in (("2026-09-01", "10"), ("2026-09-15", "9")):
        client.post(
            f"{BASE}/test-systems/{test_system['id']}/weights",
            headers=admin_headers,
            json={"value": kg, "unit": "kilograms", "weighed_on": weighed_on},
        )
    read = client.get(f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers)
    assert Decimal(read.json()["body_weight_percent_change"]) == Decimal("-10.00")


def test_one_weighing_is_a_point_not_a_change(client, admin_headers, test_system):
    """Blank, not 0.00 — "it held its weight" is a clinical claim nobody made."""
    client.post(
        f"{BASE}/test-systems/{test_system['id']}/weights",
        headers=admin_headers,
        json={"value": "10", "unit": "kilograms", "weighed_on": "2026-09-01"},
    )
    read = client.get(f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers)
    assert read.json()["body_weight_percent_change"] is None


def test_a_backdated_weighing_does_not_become_the_latest(
    client, admin_headers, test_system
):
    """Same ordering rule as the current weight: by date, not by insertion."""
    client.post(
        f"{BASE}/test-systems/{test_system['id']}/weights",
        headers=admin_headers,
        json={"value": "10", "unit": "kilograms", "weighed_on": "2026-09-01"},
    )
    client.post(
        f"{BASE}/test-systems/{test_system['id']}/weights",
        headers=admin_headers,
        json={"value": "11", "unit": "kilograms", "weighed_on": "2026-09-15"},
    )
    # Entered last, weighed in between — it is the PREVIOUS weighing, not the
    # latest, so the change is 11 against 10.5 rather than against 10.
    client.post(
        f"{BASE}/test-systems/{test_system['id']}/weights",
        headers=admin_headers,
        json={"value": "10.5", "unit": "kilograms", "weighed_on": "2026-09-08"},
    )
    read = client.get(f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers)
    change = Decimal(read.json()["body_weight_percent_change"])
    assert change == Decimal("4.76"), change


# ── Locations and colony status ──────────────────────────────────────────────


def test_a_location_can_be_created_from_the_animal_form(
    client, user_headers, test_system
):
    """`create`, not `configure`: Odoo's field carries `can_create="true"`, and
    gating it behind Configuration sends a technician to find a manager
    mid-form."""
    response = client.post(
        f"{BASE}/locations", headers=user_headers, json={"name": "Rack 3 / Cage 12"}
    )
    assert response.status_code == 201, response.text


def test_an_animal_can_be_housed_and_given_a_status(client, admin_headers, test_system):
    location = client.post(
        f"{BASE}/locations", headers=admin_headers, json={"name": "Pen A"}
    ).json()
    statuses = client.get(f"{BASE}/colony-statuses", headers=admin_headers).json()
    assert statuses, "the seed provides the starting set"
    breeder = next(s for s in statuses if s["name"] == "Breeder")

    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=admin_headers,
        json={"location_id": location["id"], "status_id": breeder["id"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["location"]["name"] == "Pen A"
    assert response.json()["status"]["name"] == "Breeder"


def test_a_foreign_location_cannot_be_used(
    client, admin_headers, other_tenant_headers, test_system
):
    """The FK alone would accept it — Postgres has no opinion about which
    company a location belongs to."""
    foreign = client.post(
        f"{BASE}/locations", headers=other_tenant_headers, json={"name": "Their Pen"}
    ).json()
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=admin_headers,
        json={"location_id": foreign["id"]},
    )
    assert response.status_code == 404, response.text


def test_a_cage_movement_records_both_ends(client, admin_headers, test_system):
    """It starts where the animal is and the animal goes where it ends
    (QA, 2026-10-12)."""
    a = client.post(
        f"{BASE}/locations", headers=admin_headers, json={"name": "Cage A"}
    ).json()
    b = client.post(
        f"{BASE}/locations", headers=admin_headers, json={"name": "Cage B"}
    ).json()
    client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=admin_headers,
        json={"location_id": a["id"]},
    )

    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/cage-movements",
        headers=admin_headers,
        json={
            "moved_on": TODAY.isoformat(),
            "move_to_id": b["id"],
            "reason": "Group housing",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["move_from"]["name"] == "Cage A"
    assert response.json()["move_to"]["name"] == "Cage B"
    animal = client.get(
        f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers
    ).json()
    assert animal["location"]["name"] == "Cage B"


def test_an_arrival_has_no_move_from(client, admin_headers, test_system):
    """An animal with no location yet arrives from nowhere: forcing a
    placeholder would put fictional cages in the catalogue."""
    to = client.post(
        f"{BASE}/locations", headers=admin_headers, json={"name": "Quarantine"}
    ).json()
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/cage-movements",
        headers=admin_headers,
        json={"moved_on": TODAY.isoformat(), "move_to_id": to["id"]},
    )
    assert response.status_code == 201, response.text
    assert response.json()["move_from"] is None


def test_a_movement_cannot_reference_another_tenants_location(
    client, admin_headers, other_tenant_headers, test_system
):
    foreign = client.post(
        f"{BASE}/locations", headers=other_tenant_headers, json={"name": "Their Cage"}
    ).json()
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/cage-movements",
        headers=admin_headers,
        json={"moved_on": TODAY.isoformat(), "move_to_id": foreign["id"]},
    )
    assert response.status_code == 404, response.text


def test_a_location_in_use_cannot_be_deleted(
    client, admin_headers, manager_headers, test_system
):
    """The FK is SET NULL, so the delete would succeed and blank the location
    of every animal in it."""
    location = client.post(
        f"{BASE}/locations", headers=admin_headers, json={"name": "Pen Z"}
    ).json()
    client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=admin_headers,
        json={"location_id": location["id"]},
    )

    response = client.delete(
        f"{BASE}/locations/{location['id']}", headers=manager_headers
    )
    assert response.status_code == 409, response.text
    assert "housed" in response.json()["message"]


def test_a_location_with_movement_history_cannot_be_deleted(
    client, admin_headers, manager_headers, test_system
):
    location = client.post(
        f"{BASE}/locations", headers=admin_headers, json={"name": "Old Cage"}
    ).json()
    new = client.post(
        f"{BASE}/locations", headers=admin_headers, json={"name": "New Cage"}
    ).json()
    for place in (location, new):
        client.post(
            f"{BASE}/test-systems/{test_system['id']}/cage-movements",
            headers=admin_headers,
            json={"moved_on": TODAY.isoformat(), "move_to_id": place["id"]},
        )
    response = client.delete(
        f"{BASE}/locations/{location['id']}", headers=manager_headers
    )
    assert response.status_code == 409, response.text


def test_a_status_in_use_cannot_be_deleted(
    client, admin_headers, manager_headers, test_system
):
    statuses = client.get(f"{BASE}/colony-statuses", headers=admin_headers).json()
    stock = next(s for s in statuses if s["name"] == "Stock")
    client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=admin_headers,
        json={"status_id": stock["id"]},
    )
    response = client.delete(
        f"{BASE}/colony-statuses/{stock['id']}", headers=manager_headers
    )
    assert response.status_code == 409, response.text


def test_a_user_cannot_configure_statuses(client, user_headers):
    response = client.post(
        f"{BASE}/colony-statuses", headers=user_headers, json={"name": "Invented"}
    )
    assert response.status_code == 403, response.text


def test_catalogues_do_not_cross_tenants(client, admin_headers, other_tenant_headers):
    client.post(f"{BASE}/locations", headers=admin_headers, json={"name": "Mine Only"})
    theirs = client.get(f"{BASE}/locations", headers=other_tenant_headers).json()
    assert all(row["name"] != "Mine Only" for row in theirs)

    mine = client.get(f"{BASE}/colony-statuses", headers=admin_headers).json()
    other = client.get(f"{BASE}/colony-statuses", headers=other_tenant_headers).json()
    # Both tenants get the same seeded names; they must still be distinct rows.
    assert {s["id"] for s in mine}.isdisjoint({s["id"] for s in other})


# ── Parentage and origin ─────────────────────────────────────────────────────


def test_parentage_and_origin_round_trip(client, admin_headers, species):
    created = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={
            "species_id": str(species.id),
            "maternal_chip_id": "985141000000111",
            "paternal_chip_id": "985141000000222",
            "born_in_house": True,
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["maternal_chip_id"] == "985141000000111"
    assert body["paternal_chip_id"] == "985141000000222"
    assert body["born_in_house"] is True


def test_origin_left_blank_is_not_recorded_rather_than_no(
    client, admin_headers, test_system
):
    """NULL is "nobody wrote it down". An animal whose origin was never
    recorded is not an animal that was bought in."""
    read = client.get(f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers)
    assert read.json()["born_in_house"] is None


def test_a_study_assignment_carries_its_own_study_date(
    client, admin_headers, test_system
):
    """Distinct from initiation: a study is dated and scheduled before the
    animal is first dosed on it."""
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments",
        headers=admin_headers,
        json={
            "study_number": "1125-9054",
            "study_date": "2026-05-01",
            "initiated_on": "2026-06-01",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["study_date"] == "2026-05-01"


def test_the_dashboard_carries_num_of_female(client, admin_headers, species):
    """The addon's own field name for the figure, which the dashboard spec
    names."""
    for sex in ("female", "female", "male"):
        client.post(
            f"{BASE}/test-systems",
            headers=admin_headers,
            json={"species_id": str(species.id), "sex": sex},
        )
    board = client.get(f"{BASE}/dashboard/species", headers=admin_headers).json()
    row = next(r for r in board if r["species_name"] == "Beagle Dog")
    assert row["num_of_female"] == 2
    assert row["num_of_female"] == row["female"]


# ── Fecal results ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("result", ["positive", "negative"])
def test_a_fecal_result_is_positive_or_negative(
    client, user_headers, test_system, result
):
    """The users asked for Positive / Negative in place of Odoo's
    Normal / Abnormal. A technician, not an admin, records these."""
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/fecal-tests",
        headers=user_headers,
        json={"tested_on": TODAY.isoformat(), "result": result},
    )
    assert response.status_code == 201, response.text
    assert response.json()["result"] == result


@pytest.mark.parametrize("result", ["normal", "abnormal", "Positive", "looks fine"])
def test_any_other_fecal_result_is_refused(client, admin_headers, test_system, result):
    # "Positive" with a capital is refused too: the dropdown sends the
    # lower-case value, and two spellings of one result would split a report.
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/fecal-tests",
        headers=admin_headers,
        json={"tested_on": TODAY.isoformat(), "result": result},
    )
    assert response.status_code == 422, response.text


def test_a_fecal_result_cannot_be_edited_to_a_free_text_value(
    client, admin_headers, test_system
):
    created = client.post(
        f"{BASE}/test-systems/{test_system['id']}/fecal-tests",
        headers=admin_headers,
        json={"tested_on": TODAY.isoformat(), "result": "negative"},
    ).json()
    path = f"{BASE}/test-systems/{test_system['id']}/fecal-tests/{created['id']}"

    assert (
        client.patch(
            path, headers=admin_headers, json={"result": "abnormal"}
        ).status_code
        == 422
    )
    changed = client.patch(path, headers=admin_headers, json={"result": "positive"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["result"] == "positive"


def test_an_older_free_text_result_still_reads_back(
    client, db, admin_headers, test_system
):
    """The rule is on writes through the API. A result brought in from Odoo
    ("Normal") keeps reading back as written rather than failing the list."""
    from uuid import UUID

    from api.v1.test_management.models import FecalTest, TestSystem

    animal = db.get(TestSystem, UUID(test_system["id"]))
    db.add(
        FecalTest(
            company_id=animal.company_id,
            test_system_id=animal.id,
            tested_on=TODAY,
            result="Normal",
        )
    )
    db.commit()

    listing = client.get(
        f"{BASE}/test-systems/{test_system['id']}/fecal-tests", headers=admin_headers
    )
    assert listing.status_code == 200, listing.text
    assert [r["result"] for r in listing.json()] == ["Normal"]
