"""The list's Deceased tab and its sortable columns.

Nii, 2026-11-07: after the Odoo import most of a colony is history, and
"what is active about a deceased animal?". The dead are found the way the
living are, and any column sorts, on the server, because the list is paged.
`sort` is a column key, `-`-prefixed for descending, as every list takes it.
"""

from datetime import date, timedelta

from .conftest import BASE
from .test_qa_colony import _animal, _listed

TODAY = date.today()
YESTERDAY = (TODAY - timedelta(days=1)).isoformat()
TOMORROW = (TODAY + timedelta(days=1)).isoformat()


def _order(client, headers, **params):
    return list(_listed(client, headers, **params))


def test_deceased_lists_the_dead_and_only_them(client, admin_headers, species):
    _animal(client, admin_headers, species, name="LIV-1")
    _animal(client, admin_headers, species, name="DEAD-1", date_of_death=YESTERDAY)
    # A planned end is still living until the day (QA, 2026-10-12).
    _animal(client, admin_headers, species, name="PLAN-1", date_of_death=TOMORROW)

    assert set(_listed(client, admin_headers, dead_only=True)) == {"DEAD-1"}
    assert set(_listed(client, admin_headers, alive_only=True)) == {"LIV-1", "PLAN-1"}
    assert set(_listed(client, admin_headers)) == {"LIV-1", "DEAD-1", "PLAN-1"}


def test_any_column_sorts_both_ways_with_blanks_last(client, admin_headers, species):
    _animal(client, admin_headers, species, name="B-2020", date_of_birth="2020-01-01")
    _animal(client, admin_headers, species, name="A-2022", date_of_birth="2022-01-01")
    _animal(client, admin_headers, species, name="C-NONE")

    assert _order(client, admin_headers) == ["A-2022", "B-2020", "C-NONE"]
    assert _order(client, admin_headers, sort="date_of_birth") == [
        "B-2020",
        "A-2022",
        "C-NONE",
    ]
    assert _order(client, admin_headers, sort="-date_of_birth") == [
        "A-2022",
        "B-2020",
        "C-NONE",
    ]
    # Youngest first: age runs the other way from the date of birth.
    assert _order(client, admin_headers, sort="age") == ["A-2022", "B-2020", "C-NONE"]
    assert _order(client, admin_headers, sort="-name") == ["C-NONE", "B-2020", "A-2022"]
    # An unknown key leaves the default order, as every list endpoint does.
    assert _order(client, admin_headers, sort="colour") == [
        "A-2022",
        "B-2020",
        "C-NONE",
    ]
    assert (
        client.get(
            f"{BASE}/test-systems", headers=admin_headers, params={"sort": "colour"}
        ).status_code
        == 200
    )


def test_sorting_by_weight_puts_the_unweighed_last(client, admin_headers, species):
    light = _animal(client, admin_headers, species, name="W-LIGHT")
    heavy = _animal(client, admin_headers, species, name="W-HEAVY")
    _animal(client, admin_headers, species, name="W-NONE")
    for animal, kg in ((light, "0.4"), (heavy, "0.9")):
        response = client.post(
            f"{BASE}/test-systems/{animal['id']}/weights",
            headers=admin_headers,
            json={"value": kg, "unit": "kilograms", "weighed_on": TODAY.isoformat()},
        )
        assert response.status_code == 201, response.text

    assert _order(client, admin_headers, sort="current_weight") == [
        "W-LIGHT",
        "W-HEAVY",
        "W-NONE",
    ]
    assert _order(client, admin_headers, sort="-current_weight") == [
        "W-HEAVY",
        "W-LIGHT",
        "W-NONE",
    ]


def test_the_dead_sort_by_their_date_of_death(client, admin_headers, species):
    _animal(client, admin_headers, species, name="D-LATE", date_of_death=YESTERDAY)
    _animal(client, admin_headers, species, name="D-EARLY", date_of_death="2020-01-01")
    _animal(client, admin_headers, species, name="LIV-2")

    assert _order(client, admin_headers, dead_only=True, sort="date_of_death") == [
        "D-EARLY",
        "D-LATE",
    ]
    assert _order(client, admin_headers, dead_only=True, sort="-date_of_death") == [
        "D-LATE",
        "D-EARLY",
    ]
