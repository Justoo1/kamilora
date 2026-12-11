"""The colony list is paged in the database.

After the Odoo import the colony is 8,031 animals, and a list that loaded all
of them to show 25 was a three-second wait on the All, Deceased and Available
tabs (Nii, 2026-11-10). Every filter and sortable column is now SQL, the
derived ones (availability, current weight, next due) through the same
subqueries the page's own figures are read from — so each test here puts the
list's answer beside the animal page's and expects the same.
"""

from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from .conftest import BASE, make_species
from .test_qa_colony import _animal

TODAY = date.today()


def _page(client, headers, **params):
    response = client.get(f"{BASE}/test-systems", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _names(client, headers, **params):
    return [row["name"] for row in _page(client, headers, **params)["items"]]


def _read(client, headers, ts_id):
    response = client.get(f"{BASE}/test-systems/{ts_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _assign(client, headers, ts_id, **fields):
    payload = {"study_number": "1125-9054"}
    payload.update(fields)
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/study-assignments", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text


def _policy(client, headers, species, **fields):
    response = client.put(
        f"{BASE}/species-policies",
        headers=headers,
        json={"species_id": str(species.id), **fields},
    )
    assert response.status_code == 200, response.text


def _days_ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


def test_a_page_is_a_slice_of_the_whole_ordered_list(client, admin_headers, species):
    for name in ("P-1", "P-2", "P-3", "P-4", "P-5"):
        _animal(client, admin_headers, species, name=name)

    first = _page(client, admin_headers, size=2, page=1)
    assert first["total"] == 5
    assert first["pages"] == 3
    assert [row["name"] for row in first["items"]] == ["P-1", "P-2"]
    assert _names(client, admin_headers, size=2, page=2) == ["P-3", "P-4"]
    assert _names(client, admin_headers, size=2, page=3) == ["P-5"]
    # Sorted the other way, the pages run the other way.
    assert _names(client, admin_headers, size=2, page=1, sort="-name") == ["P-5", "P-4"]
    # A filtered total counts the matches, not the colony.
    assert _page(client, admin_headers, q="P-5")["total"] == 1


def test_available_for_study_is_decided_in_the_database_as_on_the_animal_page(
    client, admin_headers, manager_headers, species
):
    """Every branch of availability, with the list's filter put beside the
    animal page's own answer for each. One animal of each kind, so a filter
    that got a branch wrong would show up as a name on the wrong side."""
    _policy(
        client,
        manager_headers,
        species,
        rest_days_after_study=30,
        rest_days_after_routine_check=7,
    )
    _animal(client, admin_headers, species, name="NEVER")
    on_study = _animal(client, admin_headers, species, name="ON-STUDY")
    _assign(client, admin_headers, on_study["id"], initiated_on=_days_ago(10))
    resting = _animal(client, admin_headers, species, name="RESTING")
    _assign(
        client,
        admin_headers,
        resting["id"],
        initiated_on=_days_ago(40),
        closed_on=_days_ago(5),
    )
    rested = _animal(client, admin_headers, species, name="RESTED")
    _assign(
        client,
        admin_headers,
        rested["id"],
        initiated_on=_days_ago(70),
        closed_on=_days_ago(30),
    )
    # A routine check rests for seven days, not thirty.
    checked = _animal(client, admin_headers, species, name="CHECKED")
    _assign(
        client,
        admin_headers,
        checked["id"],
        initiated_on=_days_ago(12),
        closed_on=_days_ago(10),
        is_routine_check=True,
    )
    just_checked = _animal(client, admin_headers, species, name="JUST-CHECKED")
    _assign(
        client,
        admin_headers,
        just_checked["id"],
        initiated_on=_days_ago(4),
        closed_on=_days_ago(3),
        is_routine_check=True,
    )
    # The most recent close decides: a long-rested study behind a fresh one.
    back_again = _animal(client, admin_headers, species, name="BACK-AGAIN")
    _assign(
        client,
        admin_headers,
        back_again["id"],
        initiated_on=_days_ago(400),
        closed_on=_days_ago(300),
    )
    _assign(
        client,
        admin_headers,
        back_again["id"],
        study_number="2125-0001",
        initiated_on=_days_ago(20),
        closed_on=_days_ago(2),
    )
    _animal(client, admin_headers, species, name="DEAD", date_of_death=_days_ago(1))
    _animal(
        client,
        admin_headers,
        species,
        name="PLANNED",
        date_of_death=(TODAY + timedelta(days=1)).isoformat(),
    )
    archived = _animal(client, admin_headers, species, name="ARCHIVED")
    client.patch(
        f"{BASE}/test-systems/{archived['id']}",
        headers=admin_headers,
        json={"is_active": False},
    )

    free = {"NEVER", "RESTED", "CHECKED", "PLANNED"}
    listed = _page(
        client, admin_headers, available_only=True, include_archived=True, size=50
    )
    assert {row["name"] for row in listed["items"]} == free
    assert listed["total"] == 4

    everyone = _page(client, admin_headers, include_archived=True, size=50)["items"]
    assert len(everyone) == 10, "the whole cast, so each branch below is checked"
    for row in everyone:
        page = _read(client, admin_headers, row["id"])
        assert page["is_available"] == row["is_available"], row["name"]
        assert row["is_available"] == (row["name"] in free), row["name"]

    # The reasons still come from the same reading of the study records.
    by_name = {row["name"]: row for row in everyone}
    assert by_name["ON-STUDY"]["unavailable_reason"] == "On study 1125-9054"
    assert by_name["RESTING"]["unavailable_reason"] == "Resting 5 of 30 days · 25 to go"
    assert (
        by_name["JUST-CHECKED"]["unavailable_reason"] == "Resting 3 of 7 days · 4 to go"
    )
    assert (
        by_name["BACK-AGAIN"]["unavailable_reason"] == "Resting 2 of 30 days · 28 to go"
    )


def test_the_columns_read_from_other_tables_sort_with_blanks_last(
    client, db, admin_headers, manager_headers, tms_company, species
):
    room_b = client.post(
        f"{BASE}/locations", headers=manager_headers, json={"name": "Room B"}
    ).json()
    room_a = client.post(
        f"{BASE}/locations", headers=manager_headers, json={"name": "room a"}
    ).json()
    quarantine = client.post(
        f"{BASE}/colony-statuses", headers=manager_headers, json={"name": "Quarantine"}
    ).json()
    breeding = client.post(
        f"{BASE}/colony-statuses", headers=manager_headers, json={"name": "breeding"}
    ).json()
    aardvark = make_species(db, tms_company.id, name="Aardvark")
    # The species column shows this module's name for a species when one is
    # set, so that is what it sorts by: "Zebra Hound" puts the beagles last.
    _policy(client, manager_headers, species, display_name="Zebra Hound")

    _animal(
        client,
        admin_headers,
        species,
        name="ONE",
        sex="male",
        chip_id="ZZ-100",
        location_id=room_b["id"],
        status_id=quarantine["id"],
    )
    _animal(
        client,
        admin_headers,
        species,
        name="TWO",
        sex="female",
        chip_id="aa-200",
        location_id=room_a["id"],
        status_id=breeding["id"],
    )
    _animal(client, admin_headers, species, name="THREE")
    response = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(aardvark.id), "name": "FOUR", "sex": "male"},
    )
    assert response.status_code == 201, response.text

    assert _names(client, admin_headers, sort="location") == [
        "TWO",
        "ONE",
        "FOUR",
        "THREE",
    ]
    assert _names(client, admin_headers, sort="-location") == [
        "ONE",
        "TWO",
        "FOUR",
        "THREE",
    ]
    assert _names(client, admin_headers, sort="status") == [
        "TWO",
        "ONE",
        "FOUR",
        "THREE",
    ]
    assert _names(client, admin_headers, sort="chip_id") == [
        "TWO",
        "ONE",
        "FOUR",
        "THREE",
    ]
    # By the word: female before male, as the page shows them.
    assert _names(client, admin_headers, sort="sex") == ["TWO", "FOUR", "ONE", "THREE"]
    assert _names(client, admin_headers, sort="species") == [
        "FOUR",
        "ONE",
        "THREE",
        "TWO",
    ]
    assert _names(client, admin_headers, sort="-species") == [
        "ONE",
        "THREE",
        "TWO",
        "FOUR",
    ]


def test_needs_attention_is_found_and_ordered_in_the_database(
    client, admin_headers, manager_headers, species
):
    """The due date the filter and the Next due heading use is the one the
    page shows: the soonest of the latest vaccination of each type and the
    last physical plus the species' interval, calendar months and all."""
    _policy(client, manager_headers, species, physical_interval_months=6)
    examined = _animal(client, admin_headers, species, name="EXAM")
    exam_on = TODAY - timedelta(days=200)
    response = client.post(
        f"{BASE}/test-systems/{examined['id']}/physical-exams",
        headers=admin_headers,
        json={"examined_on": exam_on.isoformat(), "findings": []},
    )
    assert response.status_code == 201, response.text
    vaccinated = _animal(client, admin_headers, species, name="VAC")
    later = _animal(client, admin_headers, species, name="LATER")
    dead = _animal(
        client, admin_headers, species, name="DEAD", date_of_death=_days_ago(1)
    )
    for animal, days_ago in ((vaccinated, 355), (later, 30), (dead, 400)):
        response = client.post(
            f"{BASE}/test-systems/{animal['id']}/vaccinations",
            headers=admin_headers,
            json={
                "vaccine_type": "rabies",
                "given_on": _days_ago(days_ago),
                "interval_count": 365,
                "interval_unit": "days",
            },
        )
        assert response.status_code == 201, response.text
    _animal(client, admin_headers, species, name="NOTHING")

    due = _page(client, admin_headers, due_within_days=30, size=50)
    assert due["total"] == 2
    # Overdue first; the dead have nothing due, whatever their records say.
    assert [row["name"] for row in due["items"]] == ["EXAM", "VAC"]
    exam, vac = due["items"]
    assert exam["next_due_label"] == "Physical exam"
    assert exam["next_due_on"] == (exam_on + relativedelta(months=6)).isoformat()
    assert vac["next_due_label"] == "Vaccination"

    assert _names(client, admin_headers, sort="next_due") == [
        "EXAM",
        "VAC",
        "LATER",
        "DEAD",
        "NOTHING",
    ]
    assert _names(client, admin_headers, sort="-next_due") == [
        "LATER",
        "VAC",
        "EXAM",
        "DEAD",
        "NOTHING",
    ]


def test_search_treats_percent_and_underscore_literally(client, admin_headers, species):
    _animal(client, admin_headers, species, name="N%1")
    _animal(client, admin_headers, species, name="N21")
    _animal(client, admin_headers, species, name="N_3", chip_id="CHIP-77")

    assert _names(client, admin_headers, q="%") == ["N%1"]
    assert _names(client, admin_headers, q="_") == ["N_3"]
    assert _names(client, admin_headers, q="chip-7") == ["N_3"]
