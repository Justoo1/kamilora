"""Weights — one stored number, and which row counts as "current".

The addon kept the same measurement twice (kilograms in `name`, grams in
`weight_grams`) and picked the current one with `weight[-1]`. Both are tested
against here.
"""

from decimal import Decimal

from .conftest import BASE


def _weigh(client, headers, ts_id, value, unit, weighed_on, **extra):
    payload = {"value": str(value), "unit": unit, "weighed_on": weighed_on}
    payload.update(extra)
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/weights", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


def _current_grams(client, headers, ts_id):
    response = client.get(f"{BASE}/test-systems/{ts_id}", headers=headers)
    assert response.status_code == 200, response.text
    raw = response.json()["current_weight_grams"]
    return None if raw is None else Decimal(raw)


def test_kilograms_are_stored_as_grams_and_read_back_as_kilograms(
    client, admin_headers, test_system
):
    """One canonical number. `value_entered` is derived from it, not a second
    stored copy that can disagree."""
    row = _weigh(
        client, admin_headers, test_system["id"], "12.5", "kilograms", "2026-09-01"
    )
    assert Decimal(row["grams"]) == Decimal("12500")
    assert Decimal(row["value_entered"]) == Decimal("12.5")
    assert row["unit_entered"] == "kilograms"


def test_grams_are_stored_and_read_back_as_grams(client, admin_headers, test_system):
    row = _weigh(client, admin_headers, test_system["id"], "340", "grams", "2026-09-01")
    assert Decimal(row["grams"]) == Decimal("340")
    assert Decimal(row["value_entered"]) == Decimal("340")
    assert row["unit_entered"] == "grams"


def test_a_backdated_weight_does_not_become_the_current_one(
    client, admin_headers, test_system
):
    """The addon took `weight[-1]` — the last row inserted. A technician
    catching up on last Tuesday's weighing would silently replace the animal's
    current weight with an older number, and it would stay replaced."""
    _weigh(client, admin_headers, test_system["id"], "13", "kilograms", "2026-09-10")
    assert _current_grams(client, admin_headers, test_system["id"]) == Decimal("13000")

    # Entered afterwards, but weighed earlier.
    _weigh(client, admin_headers, test_system["id"], "9", "kilograms", "2026-09-02")
    assert _current_grams(client, admin_headers, test_system["id"]) == Decimal("13000")


def test_the_newest_weighing_date_wins_whatever_order_rows_arrive(
    client, admin_headers, species
):
    """Two animals, the same two weighings, entered in opposite orders. Picking
    by insertion order gets exactly one of them wrong in either direction."""
    created = []
    for _ in range(2):
        response = client.post(
            f"{BASE}/test-systems",
            headers=admin_headers,
            json={"species_id": str(species.id)},
        )
        assert response.status_code == 201, response.text
        created.append(response.json())

    early, late = "2026-09-02", "2026-09-10"

    _weigh(client, admin_headers, created[0]["id"], "9", "kilograms", early)
    _weigh(client, admin_headers, created[0]["id"], "13", "kilograms", late)

    _weigh(client, admin_headers, created[1]["id"], "13", "kilograms", late)
    _weigh(client, admin_headers, created[1]["id"], "9", "kilograms", early)

    for ts in created:
        assert _current_grams(client, admin_headers, ts["id"]) == Decimal("13000")


def test_changing_the_unit_reconverts_the_stored_grams(
    client, admin_headers, test_system
):
    """Value and unit are two halves of one number. Switching a row from
    kilograms to grams without reconverting would leave 12500 g on a row that
    now reads "12.5 g"."""
    row = _weigh(
        client, admin_headers, test_system["id"], "12.5", "kilograms", "2026-09-01"
    )

    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/weights/{row['id']}",
        headers=admin_headers,
        json={"unit": "grams"},
    )
    assert response.status_code == 200, response.text
    # The number the user typed is unchanged; its meaning is now grams.
    assert Decimal(response.json()["grams"]) == Decimal("12.5")
    assert Decimal(response.json()["value_entered"]) == Decimal("12.5")


def test_changing_only_the_value_keeps_the_existing_unit(
    client, admin_headers, test_system
):
    row = _weigh(
        client, admin_headers, test_system["id"], "12.5", "kilograms", "2026-09-01"
    )
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/weights/{row['id']}",
        headers=admin_headers,
        json={"value": "14"},
    )
    assert response.status_code == 200, response.text
    assert Decimal(response.json()["grams"]) == Decimal("14000")


def test_a_weight_of_zero_is_refused(client, admin_headers, test_system):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/weights",
        headers=admin_headers,
        json={"value": "0", "unit": "kilograms", "weighed_on": "2026-09-01"},
    )
    assert response.status_code == 422, response.text


def test_weights_are_listed_newest_first(client, admin_headers, test_system):
    _weigh(client, admin_headers, test_system["id"], "9", "kilograms", "2026-09-02")
    _weigh(client, admin_headers, test_system["id"], "13", "kilograms", "2026-09-10")

    response = client.get(
        f"{BASE}/test-systems/{test_system['id']}/weights", headers=admin_headers
    )
    assert response.status_code == 200, response.text
    rows = response.json()
    assert len(rows) == 2, "the loop below asserts nothing against an empty list"
    assert [r["weighed_on"] for r in rows] == ["2026-09-10", "2026-09-02"]


def test_an_animal_with_no_weighings_has_no_current_weight(
    client, admin_headers, test_system
):
    """Blank is a real answer. Zero would read as an animal that weighs
    nothing rather than one nobody has put on a scale yet."""
    assert _current_grams(client, admin_headers, test_system["id"]) is None


# ── The Weight tab's columns (the users' UPDATES list, 2026-09-14) ───────────────────────


def _weigh_g(client, headers, ts_id, day, grams, **over):
    body = {"weighed_on": day, "value": grams, "unit": "grams", **over}
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/weights", headers=headers, json=body
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_each_weighing_carries_its_change_from_the_one_before(
    client, admin_headers, test_system
):
    """In grams and as a percentage, against the previous weighing BY DATE —
    not by the order they were typed in."""
    ts = test_system["id"]
    _weigh_g(client, admin_headers, ts, "2026-07-24", "463.9")
    _weigh_g(client, admin_headers, ts, "2026-08-20", "469.3")
    # Typed last, but it sits between the other two by date.
    _weigh_g(client, admin_headers, ts, "2026-08-05", "458.3")

    rows = client.get(f"{BASE}/test-systems/{ts}/weights", headers=admin_headers).json()
    by_date = {r["weighed_on"]: r for r in rows}
    assert by_date["2026-07-24"]["change_grams"] is None
    assert by_date["2026-07-24"]["change_percent"] is None
    assert by_date["2026-08-05"]["change_grams"] == "-5.60"
    assert by_date["2026-08-05"]["change_percent"] == "-1.21"
    assert by_date["2026-08-20"]["change_grams"] == "11.00"
    assert by_date["2026-08-20"]["change_percent"] == "2.40"


def test_bcs_score_takes_half_steps_only(client, admin_headers, test_system):
    ts = test_system["id"]
    ok = _weigh_g(client, admin_headers, ts, "2026-08-20", "469.3", bcs_score="3.5")
    assert ok["bcs_score"] == "3.5"
    refused = client.post(
        f"{BASE}/test-systems/{ts}/weights",
        headers=admin_headers,
        json={
            "weighed_on": "2026-08-21",
            "value": "470",
            "unit": "grams",
            "bcs_score": "3.7",
        },
    )
    assert refused.status_code == 422, refused.text
    assert "half steps" in refused.text


def test_performed_by_can_be_picked_and_defaults_to_the_recorder(
    client, admin_headers, user_headers, test_system
):
    ts = test_system["id"]
    mine = _weigh_g(client, admin_headers, ts, "2026-08-20", "469.3")
    assert mine["recorded_by"] is not None
    directory = client.get("/users/directory", headers=admin_headers).json()
    colleague = next(u["id"] for u in directory if u["id"] != mine["recorded_by"]["id"])
    theirs = _weigh_g(
        client, admin_headers, ts, "2026-08-21", "470", recorded_by_id=colleague
    )
    assert theirs["recorded_by"]["id"] == colleague


def test_a_species_can_be_shown_under_its_own_name_and_in_grams(
    client, admin_headers, species, test_system
):
    """'Non-Human Primate is supposed to be labelled as Marmoset' — without
    renaming HR's shared species list, which is how the label got undone
    before. The unit is display only; the stored value is grams."""
    ts = test_system["id"]
    _weigh_g(client, admin_headers, ts, "2026-08-20", "469.3")
    saved = client.put(
        f"{BASE}/species-policies",
        headers=admin_headers,
        json={
            "species_id": str(species.id),
            "display_name": "Marmoset",
            "weight_unit": "grams",
        },
    )
    assert saved.status_code == 200, saved.text

    animal = client.get(f"{BASE}/test-systems/{ts}", headers=admin_headers).json()
    assert animal["species"]["name"] == "Marmoset"
    assert animal["species"]["id"] == str(species.id)
    assert animal["weight_unit"] == "grams"
    assert animal["current_weight_grams"] == "469.3000"

    board = client.get(f"{BASE}/dashboard/species", headers=admin_headers).json()
    card = next(r for r in board if r["species_id"] == str(species.id))
    assert card["species_name"] == "Marmoset"
    assert card["weight_unit"] == "grams"

    # Clearing the label falls back to HR's name.
    client.put(
        f"{BASE}/species-policies",
        headers=admin_headers,
        json={"species_id": str(species.id), "display_name": None},
    )
    animal = client.get(f"{BASE}/test-systems/{ts}", headers=admin_headers).json()
    assert animal["species"]["name"] == "Beagle Dog"
