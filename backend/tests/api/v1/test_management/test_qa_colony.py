"""QA round, the colony (2026-10-12).

- A date of death still to come leaves the animal living: alive, available,
  on the board and the due list, and not yet in the deaths report.
- The list's tabs: archived animals only, or everything.
- An ID number or a chip ID belongs to one animal, whatever its case; the
  migration stops on data that already breaks that.
- A cage movement starts where the animal is and takes it where it goes; the
  latest by date decides where that is.
"""

import importlib.util
from datetime import date, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa

from .conftest import BASE

TODAY = date.today()
TOMORROW = TODAY + timedelta(days=1)
MIGRATION = (
    Path(__file__).resolve().parents[4]
    / "app"
    / "alembic"
    / "versions"
    / "6d1f3b8a2c47_tms_test_system_id_and_chip_unique_ci.py"
)


def _animal(client, headers, species, **body):
    response = client.post(
        f"{BASE}/test-systems",
        headers=headers,
        json={"species_id": str(species.id), **body},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _listed(client, headers, **params):
    response = client.get(f"{BASE}/test-systems", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return {row["name"]: row for row in response.json()["items"]}


def _location(client, headers, name):
    return client.post(f"{BASE}/locations", headers=headers, json={"name": name}).json()


def _move(client, headers, animal, place, on=TODAY, **body):
    return client.post(
        f"{BASE}/test-systems/{animal['id']}/cage-movements",
        headers=headers,
        json={"moved_on": on.isoformat(), "move_to_id": place["id"], **body},
    )


def _where(client, headers, animal):
    location = client.get(
        f"{BASE}/test-systems/{animal['id']}", headers=headers
    ).json()["location"]
    return location["name"] if location else None


# ── A date of death still to come ───────────────────────────────────────────


def test_a_planned_death_leaves_the_animal_living_until_the_day(
    client, admin_headers, species
):
    _animal(
        client, admin_headers, species, name="P-1", date_of_death=TOMORROW.isoformat()
    )
    _animal(client, admin_headers, species, name="D-1", date_of_death=TODAY.isoformat())

    rows = _listed(client, admin_headers)
    assert rows["P-1"]["is_alive"] is True
    assert rows["P-1"]["is_available"] is True
    assert rows["D-1"]["is_alive"] is False
    assert rows["D-1"]["unavailable_reason"] == "Deceased"
    assert set(_listed(client, admin_headers, alive_only=True)) == {"P-1"}

    # On the day it is dead, whichever list asks.
    as_at = {"on": TOMORROW.isoformat()}
    assert _listed(client, admin_headers, alive_only=True, **as_at) == {}
    board = client.get(f"{BASE}/dashboard/species", headers=admin_headers).json()
    assert next(r for r in board if r["species_name"] == species.name)["alive"] == 1
    board = client.get(
        f"{BASE}/dashboard/species", headers=admin_headers, params=as_at
    ).json()
    assert next(r for r in board if r["species_name"] == species.name)["alive"] == 0


def test_a_planned_death_is_not_in_the_deaths_report_yet(
    client, admin_headers, manager_headers, species
):
    _animal(
        client, admin_headers, species, name="P-1", date_of_death=TOMORROW.isoformat()
    )
    _animal(client, admin_headers, species, name="D-1", date_of_death=TODAY.isoformat())
    sheet = client.get(f"{BASE}/reports/deaths", headers=manager_headers).json()[
        "sheets"
    ][0]
    assert [row[1] for row in sheet["rows"]] == ["D-1"]


def test_a_planned_death_still_has_things_coming_due(client, admin_headers, species):
    animal = _animal(
        client, admin_headers, species, name="P-1", date_of_death=TOMORROW.isoformat()
    )
    response = client.post(
        f"{BASE}/test-systems/{animal['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": (TODAY - timedelta(days=360)).isoformat(),
            "interval_count": 12,
            "interval_unit": "months",
        },
    )
    assert response.status_code == 201, response.text
    due = client.get(f"{BASE}/dashboard/due", headers=admin_headers).json()
    assert any(item["test_system_name"] == "P-1" for item in due), due


# ── The list's tabs ─────────────────────────────────────────────────────────


def test_archived_only_lists_the_archived_and_all_lists_everything(
    client, admin_headers, species
):
    _animal(client, admin_headers, species, name="ACT-1")
    gone = _animal(client, admin_headers, species, name="ARC-1")
    response = client.patch(
        f"{BASE}/test-systems/{gone['id']}",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert response.status_code == 200, response.text

    assert set(_listed(client, admin_headers)) == {"ACT-1"}
    assert set(_listed(client, admin_headers, archived_only=True)) == {"ARC-1"}
    assert set(_listed(client, admin_headers, include_archived=True)) == {
        "ACT-1",
        "ARC-1",
    }


# ── One animal per ID number and per chip ID ───────────────────────────────


def test_an_id_number_differing_only_in_case_is_refused(client, admin_headers, species):
    _animal(client, admin_headers, species, name="TS00001")
    response = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "name": "ts00001"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["message"] == (
        "There is already a test system with the ID number TS00001."
    )


def test_renaming_to_a_case_twin_is_refused_but_its_own_case_may_change(
    client, admin_headers, species
):
    _animal(client, admin_headers, species, name="TS00001")
    other = _animal(client, admin_headers, species, name="TS00002")
    url = f"{BASE}/test-systems/{other['id']}"
    response = client.patch(url, headers=admin_headers, json={"name": "ts00001"})
    assert response.status_code == 409, response.text
    response = client.patch(url, headers=admin_headers, json={"name": "ts00002"})
    assert response.status_code == 200, response.text


def test_a_chip_id_already_assigned_is_refused_naming_the_animal(
    client, admin_headers, species
):
    _animal(client, admin_headers, species, name="C-1", chip_id="ABC123")
    for chip in ("ABC123", " abc123 "):
        response = client.post(
            f"{BASE}/test-systems",
            headers=admin_headers,
            json={"species_id": str(species.id), "chip_id": chip},
        )
        assert response.status_code == 409, response.text
        assert response.json()["message"] == "This Chip ID is already assigned to C-1."

    other = _animal(client, admin_headers, species, name="C-2")
    response = client.patch(
        f"{BASE}/test-systems/{other['id']}",
        headers=admin_headers,
        json={"chip_id": "abc123"},
    )
    assert response.status_code == 409, response.text


def test_animals_without_a_chip_do_not_clash(client, admin_headers, species):
    _animal(client, admin_headers, species, name="N-1")
    _animal(client, admin_headers, species, name="N-2", chip_id="")
    _animal(client, admin_headers, species, name="N-3")


# ── A chip ID is at least 4 characters (Nii, 2026-10-12) ───────────────────


def test_a_chip_id_under_four_characters_is_refused(client, admin_headers, species):
    for chip in ("A12", " 123 "):
        response = client.post(
            f"{BASE}/test-systems",
            headers=admin_headers,
            json={"species_id": str(species.id), "chip_id": chip},
        )
        assert response.status_code == 422, response.text
        assert response.json()["message"] == "A chip ID is at least 4 characters."
    _animal(client, admin_headers, species, name="F-4", chip_id="A123")


def test_changing_to_a_short_chip_is_refused(client, admin_headers, species):
    animal = _animal(client, admin_headers, species, name="S-1", chip_id="A123")
    response = client.patch(
        f"{BASE}/test-systems/{animal['id']}",
        headers=admin_headers,
        json={"chip_id": "12"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["message"] == "A chip ID is at least 4 characters."


def test_an_older_short_chip_does_not_block_other_edits(
    client, db, admin_headers, species
):
    """A chip saved before the rule is fixed when someone gets to it; until
    then the form, which sends it back unchanged, still saves."""
    from api.v1.test_management.models import TestSystem

    animal = _animal(client, admin_headers, species, name="O-1", chip_id="A123")
    db.query(TestSystem).filter(TestSystem.name == "O-1").update({"chip_id": "12"})
    db.commit()
    response = client.patch(
        f"{BASE}/test-systems/{animal['id']}",
        headers=admin_headers,
        json={"chip_id": "12", "temperament": "Calm"},
    )
    assert response.status_code == 200, response.text


def test_the_weight_import_matches_a_chip_whatever_its_case(
    client, admin_headers, species
):
    _animal(client, admin_headers, species, name="W-1", chip_id="AB12CD")
    content = (
        "id,weight,Weighing Date\nab12cd,12.5," + TODAY.isoformat() + "\n"
    ).encode()
    response = client.post(
        f"{BASE}/weights/import/preview",
        headers=admin_headers,
        files={"file": ("w.csv", content, "text/csv")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["errors"] == 0, response.json()
    assert response.json()["rows"][0]["test_system_name"] == "W-1"


def _migration():
    spec = importlib.util.spec_from_file_location("tms_unique_ci", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_stops_on_animals_that_already_clash(
    client, db, admin_headers, species
):
    """Nothing here can know which of two animals is right, so the upgrade
    names them and leaves them to be fixed by hand."""
    from core.db import engine

    for name in ("TS-A", "TS-B", "TS-C"):
        _animal(client, admin_headers, species, name=name)
    db.rollback()
    mig = _migration()

    conn = engine.connect()
    trans = conn.begin()
    try:
        conn.execute(sa.text("SET LOCAL lock_timeout = '15s'"))
        # Clean data passes. (Two species sharing an ID number, allowed since
        # e7a9c1d3f5b6, would have been a clash to this older migration: other
        # tests may have left some, and they are not these animals.)
        try:
            mig.refuse_clashes(conn)
        except RuntimeError as earlier:
            assert "TS-" not in str(earlier)
        conn.execute(sa.text("DROP INDEX uq_tms_test_systems_name_ci"))
        conn.execute(sa.text("DROP INDEX uq_tms_test_systems_chip_ci"))
        conn.execute(
            sa.text("UPDATE tms_test_systems SET name = 'ts-a' WHERE name = 'TS-B'")
        )
        conn.execute(
            sa.text(
                "UPDATE tms_test_systems SET chip_id = 'X1' WHERE name = 'TS-A';"
                "UPDATE tms_test_systems SET chip_id = ' x1' WHERE name = 'TS-C'"
            )
        )
        with pytest.raises(RuntimeError) as refused:
            mig.refuse_clashes(conn)
        assert "ID numbers differing only in case: TS-A, ts-a" in str(refused.value)
        assert "Animals sharing a chip ID: TS-A, TS-C" in str(refused.value)
    finally:
        trans.rollback()
        conn.close()


# ── Cage movements ──────────────────────────────────────────────────────────


def test_a_movement_needs_somewhere_to_go(client, admin_headers, test_system):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/cage-movements",
        headers=admin_headers,
        json={"moved_on": TODAY.isoformat()},
    )
    assert response.status_code == 422, response.text


def test_it_starts_where_the_animal_is_whatever_was_sent(
    client, admin_headers, test_system
):
    a = _location(client, admin_headers, "Cage A")
    b = _location(client, admin_headers, "Cage B")
    elsewhere = _location(client, admin_headers, "Elsewhere")
    assert _move(client, admin_headers, test_system, a).status_code == 201
    response = _move(
        client, admin_headers, test_system, b, move_from_id=elsewhere["id"]
    )
    assert response.status_code == 201, response.text
    assert response.json()["move_from"]["name"] == "Cage A"
    assert _where(client, admin_headers, test_system) == "Cage B"


def test_moving_to_where_it_already_is_is_refused(client, admin_headers, test_system):
    a = _location(client, admin_headers, "Cage A")
    _move(client, admin_headers, test_system, a)
    response = _move(client, admin_headers, test_system, a)
    assert response.status_code == 422, response.text
    assert response.json()["message"] == f"{test_system['name']} is already at Cage A."


def test_a_backdated_movement_is_history_and_moves_nothing(
    client, admin_headers, test_system
):
    a = _location(client, admin_headers, "Cage A")
    b = _location(client, admin_headers, "Cage B")
    _move(client, admin_headers, test_system, a)
    response = _move(
        client, admin_headers, test_system, b, on=TODAY - timedelta(days=10)
    )
    assert response.status_code == 201, response.text
    assert _where(client, admin_headers, test_system) == "Cage A"


def test_editing_the_latest_movement_moves_the_animal(
    client, admin_headers, test_system
):
    a = _location(client, admin_headers, "Cage A")
    b = _location(client, admin_headers, "Cage B")
    move = _move(client, admin_headers, test_system, a).json()
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/cage-movements/{move['id']}",
        headers=admin_headers,
        json={"move_to_id": b["id"]},
    )
    assert response.status_code == 200, response.text
    assert _where(client, admin_headers, test_system) == "Cage B"


def test_deleting_the_latest_movement_puts_the_animal_back(
    client, admin_headers, test_system
):
    a = _location(client, admin_headers, "Cage A")
    b = _location(client, admin_headers, "Cage B")
    first = _move(client, admin_headers, test_system, a, on=TODAY - timedelta(days=5))
    second = _move(client, admin_headers, test_system, b)
    url = f"{BASE}/test-systems/{test_system['id']}/cage-movements"

    assert (
        client.delete(f"{url}/{second.json()['id']}", headers=admin_headers).status_code
        == 204
    )
    assert _where(client, admin_headers, test_system) == "Cage A"
    # The only one left: back to where it started, which was nowhere.
    assert (
        client.delete(f"{url}/{first.json()['id']}", headers=admin_headers).status_code
        == 204
    )
    assert _where(client, admin_headers, test_system) is None


def test_setting_the_location_on_edit_logs_no_movement(
    client, admin_headers, test_system
):
    a = _location(client, admin_headers, "Cage A")
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=admin_headers,
        json={"location_id": a["id"]},
    )
    assert response.status_code == 200, response.text
    moves = client.get(
        f"{BASE}/test-systems/{test_system['id']}/cage-movements", headers=admin_headers
    ).json()
    assert moves == []


def test_a_movement_before_birth_is_refused(client, admin_headers, species):
    animal = _animal(
        client, admin_headers, species, name="B-1", date_of_birth="2024-03-06"
    )
    a = _location(client, admin_headers, "Cage A")
    response = _move(client, admin_headers, animal, a, on=date(2024, 3, 1))
    assert response.status_code == 422, response.text
    assert response.json()["message"] == (
        "The date is before B-1's date of birth, 03/06/2024."
    )
