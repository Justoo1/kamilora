"""The per-species board and the due-date list.

Both are queries. The addon materialised a `test.dashboard` row per species and
recomputed it only when somebody pressed a button in Configuration, so a
species added afterwards did not appear and nothing changed when an animal
died.
"""

from datetime import date, timedelta
from decimal import Decimal

from .conftest import BASE, make_species


def _create(client, headers, species, **extra):
    payload = {"species_id": str(species.id)}
    payload.update(extra)
    response = client.post(f"{BASE}/test-systems", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _weigh(client, headers, ts_id, kg, on="2026-09-01"):
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/weights",
        headers=headers,
        json={"value": str(kg), "unit": "kilograms", "weighed_on": on},
    )
    assert response.status_code == 201, response.text


def _board(client, headers):
    response = client.get(f"{BASE}/dashboard/species", headers=headers)
    assert response.status_code == 200, response.text
    return {row["species_name"]: row for row in response.json()}


def test_the_board_counts_by_species_and_sex(client, admin_headers, species):
    _create(client, admin_headers, species, sex="male")
    _create(client, admin_headers, species, sex="male")
    _create(client, admin_headers, species, sex="female")

    row = _board(client, admin_headers)["Beagle Dog"]
    assert row["total"] == 3
    assert row["alive"] == 3
    assert row["male"] == 2
    assert row["female"] == 1
    assert row["available"] == 3


def test_a_dead_animal_leaves_the_alive_and_available_counts(
    client, admin_headers, species
):
    alive = _create(client, admin_headers, species, sex="male")
    dead = _create(client, admin_headers, species, sex="male")
    client.patch(
        f"{BASE}/test-systems/{dead['id']}",
        headers=admin_headers,
        json={"date_of_death": "2026-09-01"},
    )

    row = _board(client, admin_headers)["Beagle Dog"]
    assert row["total"] == 2, "the colony record still exists"
    assert row["alive"] == 1
    assert row["available"] == 1
    assert row["male"] == 1, "sex counts are of the living"
    assert alive["id"] is not None


def test_a_species_with_no_animals_is_left_off_the_board(
    client, db, admin_headers, tms_company, species
):
    """A board listing every species in the catalog at zero is a permanent row
    of noughts nobody reads."""
    make_species(db, tms_company.id, name="Never Used Species")
    _create(client, admin_headers, species)

    board = _board(client, admin_headers)
    assert "Beagle Dog" in board
    assert "Never Used Species" not in board


def test_weight_ranges_are_per_sex_and_typed_the_same_way(
    client, admin_headers, species
):
    """The addon returned the female range as formatted strings and the male
    range as floats, so one rendered "0.00" and the other 0.0."""
    male = _create(client, admin_headers, species, sex="male")
    female = _create(client, admin_headers, species, sex="female")
    _weigh(client, admin_headers, male["id"], "13.5")
    _weigh(client, admin_headers, female["id"], "11.0")

    row = _board(client, admin_headers)["Beagle Dog"]
    assert Decimal(row["min_weight_grams"]) == Decimal("11000")
    assert Decimal(row["max_weight_grams"]) == Decimal("13500")
    assert Decimal(row["male_min_weight_grams"]) == Decimal("13500")
    assert Decimal(row["female_max_weight_grams"]) == Decimal("11000")


def test_a_group_nobody_has_weighed_reports_blank_not_zero(
    client, admin_headers, species
):
    """Blank is a real answer. Zero would read as an animal weighing nothing
    rather than one nobody has put on a scale."""
    _create(client, admin_headers, species, sex="male")

    row = _board(client, admin_headers)["Beagle Dog"]
    assert row["min_weight_grams"] is None
    assert row["max_weight_grams"] is None


def test_the_board_flags_a_species_with_no_rest_policy(
    client, admin_headers, manager_headers, species
):
    """Availability treats a missing policy as no rest period, so the gap has
    to be visible somewhere or it reads as "everything is ready now"."""
    _create(client, admin_headers, species)
    assert _board(client, admin_headers)["Beagle Dog"]["has_policy"] is False

    client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={"species_id": str(species.id), "rest_days_after_study": 30},
    )
    assert _board(client, admin_headers)["Beagle Dog"]["has_policy"] is True


def test_the_board_does_not_show_another_tenants_animals(
    client, admin_headers, other_tenant_headers, species
):
    _create(client, admin_headers, species)
    response = client.get(f"{BASE}/dashboard/species", headers=other_tenant_headers)
    assert response.status_code == 200, response.text
    assert response.json() == []


# ── Due dates ────────────────────────────────────────────────────────────────


def _due(client, headers, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    response = client.get(
        f"{BASE}/dashboard/due" + (f"?{query}" if query else ""), headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_a_vaccination_inside_the_window_is_due(client, admin_headers, test_system):
    given = date.today() - timedelta(days=355)
    client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": given.isoformat(),
            "interval_count": 365,
            "interval_unit": "days",
        },
    )
    items = _due(client, admin_headers)
    assert len(items) == 1
    assert items[0]["kind"] == "vaccination"
    assert items[0]["label"] == "Rabies"
    assert items[0]["days_until_due"] == 10
    assert items[0]["is_overdue"] is False


def test_an_overdue_vaccination_sorts_first_and_is_marked(
    client, admin_headers, species
):
    """The addon fired only when the gap was exactly fourteen days, so anything
    that slipped past was never mentioned again. A list that hides the overdue
    ones is worse than no list."""
    soon = _create(client, admin_headers, species)
    late = _create(client, admin_headers, species)

    client.post(
        f"{BASE}/test-systems/{soon['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": (date.today() - timedelta(days=355)).isoformat(),
            "interval_count": 365,
            "interval_unit": "days",
        },
    )
    client.post(
        f"{BASE}/test-systems/{late['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": (date.today() - timedelta(days=400)).isoformat(),
            "interval_count": 365,
            "interval_unit": "days",
        },
    )

    items = _due(client, admin_headers)
    assert len(items) == 2
    assert items[0]["test_system_id"] == late["id"]
    assert items[0]["is_overdue"] is True
    assert items[0]["days_until_due"] == -35
    assert items[1]["is_overdue"] is False


def test_a_vaccination_outside_the_window_is_not_due(
    client, admin_headers, test_system
):
    """The row that must be EXCLUDED — "is in the list" is trivially true when
    nothing is filtered."""
    client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": date.today().isoformat(),
            "interval_count": 365,
            "interval_unit": "days",
        },
    )
    assert _due(client, admin_headers) == []
    # And it appears once the window is widened past it.
    assert len(_due(client, admin_headers, within_days=365)) == 1


def test_a_superseded_vaccination_is_not_still_due(client, admin_headers, test_system):
    """Only the latest dose of a type is outstanding; an earlier one's date was
    satisfied by the dose that replaced it."""
    for given in (date.today() - timedelta(days=400), date.today()):
        client.post(
            f"{BASE}/test-systems/{test_system['id']}/vaccinations",
            headers=admin_headers,
            json={
                "vaccine_type": "rabies",
                "given_on": given.isoformat(),
                "interval_count": 365,
                "interval_unit": "days",
            },
        )
    assert _due(client, admin_headers) == []


def test_a_dead_animal_is_never_due_for_anything(client, admin_headers, species):
    animal = _create(client, admin_headers, species)
    client.post(
        f"{BASE}/test-systems/{animal['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": (date.today() - timedelta(days=400)).isoformat(),
            "interval_count": 365,
            "interval_unit": "days",
        },
    )
    assert len(_due(client, admin_headers)) == 1

    client.patch(
        f"{BASE}/test-systems/{animal['id']}",
        headers=admin_headers,
        json={"date_of_death": date.today().isoformat()},
    )
    assert _due(client, admin_headers) == []


def test_dental_records_do_not_fall_due(client, admin_headers, test_system):
    """The users replaced dental's due date with a plain record date (Kamilora
    UPDATES, 2026-09-14), so a dental record is never on the Due list."""
    created = client.post(
        f"{BASE}/test-systems/{test_system['id']}/dental-records",
        headers=admin_headers,
        json={"recorded_on": date.today().isoformat(), "reason": "Tartar removal"},
    )
    assert created.status_code == 201, created.text
    assert _due(client, admin_headers) == []


def test_a_physical_falls_due_on_the_species_interval(
    client, admin_headers, manager_headers, species, test_system
):
    client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={"species_id": str(species.id), "physical_interval_months": 6},
    )
    client.post(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams",
        headers=admin_headers,
        json={
            "examined_on": (date.today() - timedelta(days=200)).isoformat(),
            "findings": [],
        },
    )
    items = _due(client, admin_headers)
    assert len(items) == 1
    assert items[0]["kind"] == "physical"
    assert items[0]["is_overdue"] is True


def test_an_animal_never_examined_is_not_overdue_for_a_physical(
    client, admin_headers, test_system
):
    """Never examined and overdue are different things, and the due list reads
    them differently."""
    assert _due(client, admin_headers) == []


def test_the_due_list_does_not_cross_tenants(
    client, admin_headers, other_tenant_headers, test_system
):
    client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": (date.today() - timedelta(days=400)).isoformat(),
            "interval_count": 365,
            "interval_unit": "days",
        },
    )
    assert len(_due(client, admin_headers)) == 1
    assert _due(client, other_tenant_headers) == []


# ── The range and the unweighed ───────────────────────────────────────────────


def _assign(client, headers, ts_id, **fields):
    payload = {"study_number": "1125-9054"}
    payload.update(fields)
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/study-assignments", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text


def test_the_range_leaves_out_the_unweighed_and_counts_them(
    client, admin_headers, species
):
    """The addon read an animal with no weigh-ins as 0 kg, so one unweighed
    animal made every range "0 – x". The range is of the weighed, and the card
    says how many it left out, per group (Nii, 2026-11-10)."""
    weighed = _create(client, admin_headers, species, sex="male")
    _weigh(client, admin_headers, weighed["id"], "13.5")
    _create(client, admin_headers, species, sex="male")
    _create(client, admin_headers, species, sex="female")
    _create(client, admin_headers, species, sex="female")

    row = _board(client, admin_headers)["Beagle Dog"]
    assert row["available"] == 4
    assert Decimal(row["min_weight_grams"]) == Decimal("13500")
    assert Decimal(row["max_weight_grams"]) == Decimal("13500")
    assert row["unweighed"] == 3
    assert row["male_unweighed"] == 1
    assert row["female_unweighed"] == 2
    assert row["female_min_weight_grams"] is None


def test_the_range_and_the_unweighed_are_of_the_available_only(
    client, admin_headers, species
):
    """An animal on a study is neither in the range nor among the unweighed:
    every figure on the card is of the animals the Available count counts."""
    busy = _create(client, admin_headers, species, sex="male")
    _weigh(client, admin_headers, busy["id"], "20.0")
    _assign(client, admin_headers, busy["id"], initiated_on="2026-09-01")
    never_weighed_busy = _create(client, admin_headers, species, sex="male")
    _assign(client, admin_headers, never_weighed_busy["id"], initiated_on="2026-09-01")
    free = _create(client, admin_headers, species, sex="male")
    _weigh(client, admin_headers, free["id"], "10.0")

    row = _board(client, admin_headers)["Beagle Dog"]
    assert row["alive"] == 3
    assert row["available"] == 1
    assert Decimal(row["max_weight_grams"]) == Decimal("10000")
    assert row["unweighed"] == 0
    assert row["male_unweighed"] == 0


def test_the_current_weight_is_the_latest_by_date_not_by_entry(
    client, admin_headers, species
):
    """A weighing typed in today for last month does not become the animal's
    current weight. The addon's `weight[-1]` was the last row inserted."""
    animal = _create(client, admin_headers, species, sex="male")
    _weigh(client, admin_headers, animal["id"], "12.0", on="2026-09-10")
    _weigh(client, admin_headers, animal["id"], "9.0", on="2026-08-01")

    row = _board(client, admin_headers)["Beagle Dog"]
    assert Decimal(row["min_weight_grams"]) == Decimal("12000")
    assert Decimal(row["max_weight_grams"]) == Decimal("12000")
