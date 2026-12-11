"""Odoo's two group reports on the Reports page (Nii, 2026-10-12).

Due Dates (Vaccination Report Group) and Pain Category (Pain Reporting) are
ordinary reports now: a card on the page, the rows on screen, CSV, Excel and
their designed PDFs, each gated on its group's right. Before, they were PDFs
behind a sidebar entry each.
"""

from datetime import date, timedelta

import pytest

from .conftest import (
    BASE,
    PAIN_REPORTING,
    USER,
    VACCINATION_REPORT,
    _login,
    _make_role_user,
    make_species,
)

REPORTS = f"{BASE}/reports"


@pytest.fixture
def headers_for(client, db, tms_company):
    def make(*groups):
        return _login(
            client, _make_role_user(client, db, tms_company, groups=list(groups))
        )

    return make


def _animal(client, headers, species, **extra):
    payload = {"species_id": str(species.id), **extra}
    response = client.post(f"{BASE}/test-systems", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _vaccinate(client, headers, ts_id, *, days_ago):
    """A yearly vaccination given `days_ago`: due in 365 - days_ago days."""
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/vaccinations",
        headers=headers,
        json={
            "vaccine_type": "rabies",
            "given_on": (date.today() - timedelta(days=days_ago)).isoformat(),
            "interval_count": 365,
            "interval_unit": "days",
        },
    )
    assert response.status_code == 201, response.text


def _sheet(client, headers, key, **params):
    response = client.get(f"{REPORTS}/{key}", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()["sheets"][0]


# ── The cards ────────────────────────────────────────────────────────────────


def test_both_are_listed_after_the_users_reports_and_open_only_to_their_groups(
    client, headers_for
):
    listed = client.get(REPORTS, headers=headers_for(USER)).json()
    assert [r["key"] for r in listed][-2:] == ["due-dates", "pain-category"]
    by_key = {r["key"]: r for r in listed}
    assert by_key["due-dates"]["allowed"] is False
    assert by_key["due-dates"]["group"] == "Vaccination Report Group"
    assert by_key["due-dates"]["section"] == "group"
    assert by_key["due-dates"]["filters"] == {
        "species": True,
        "dates": False,
        "window": True,
    }
    assert by_key["pain-category"]["allowed"] is False
    assert by_key["body-weight"]["allowed"] is True

    holder = client.get(REPORTS, headers=headers_for(USER, PAIN_REPORTING)).json()
    allowed = {r["key"]: r["allowed"] for r in holder}
    assert allowed["pain-category"] is True
    assert allowed["due-dates"] is False


def test_opening_one_without_the_group_names_it(client, headers_for):
    response = client.get(f"{REPORTS}/due-dates", headers=headers_for(USER))
    assert response.status_code == 403, response.text
    assert (
        response.json()["message"] == "Due Dates is for the Vaccination Report Group."
    )
    response = client.get(
        f"{REPORTS}/pain-category",
        headers=headers_for(USER),
        params={"format": "pdf"},
    )
    assert response.status_code == 403, response.text


# ── Due Dates ────────────────────────────────────────────────────────────────


def test_due_dates_rows_are_the_pdf_s_items(
    client, admin_headers, headers_for, species
):
    animal = _animal(client, admin_headers, species, name="B-1")
    _vaccinate(client, admin_headers, animal["id"], days_ago=400)

    sheet = _sheet(client, headers_for(VACCINATION_REPORT), "due-dates")
    assert sheet["headers"] == ["ID Number", "Species", "Due", "Date", "Days", "Status"]
    [row] = sheet["rows"]
    assert row[0] == "B-1"
    assert row[1] == "Beagle Dog"
    assert row[3] == (date.today() - timedelta(days=35)).isoformat()
    assert row[4] == -35
    assert row[5] == "Overdue"
    assert sheet["preamble"] == [
        "Species: all",
        "Looking ahead: 14 days, and anything overdue",
    ]


def test_due_dates_look_as_far_ahead_as_asked(client, admin_headers, species):
    animal = _animal(client, admin_headers, species)
    _vaccinate(client, admin_headers, animal["id"], days_ago=355)  # due in 10 days

    assert _sheet(client, admin_headers, "due-dates", within_days=5)["rows"] == []
    assert len(_sheet(client, admin_headers, "due-dates", within_days=30)["rows"]) == 1
    response = client.get(
        f"{REPORTS}/due-dates", headers=admin_headers, params={"within_days": 400}
    )
    assert response.status_code == 422, response.text


def test_due_dates_narrow_to_a_species(db, client, admin_headers, tms_company, species):
    rats = make_species(db, tms_company.id, name="Sprague Rat")
    _vaccinate(
        client,
        admin_headers,
        _animal(client, admin_headers, species)["id"],
        days_ago=400,
    )
    _vaccinate(
        client, admin_headers, _animal(client, admin_headers, rats)["id"], days_ago=400
    )

    assert len(_sheet(client, admin_headers, "due-dates")["rows"]) == 2
    sheet = _sheet(client, admin_headers, "due-dates", species_id=str(rats.id))
    assert [row[1] for row in sheet["rows"]] == ["Sprague Rat"]
    assert sheet["preamble"][0] == "Species: Sprague Rat"

    pdf = client.get(
        f"{REPORTS}/due-dates",
        headers=admin_headers,
        params={"format": "pdf", "species_id": str(rats.id)},
    )
    assert pdf.status_code == 200, pdf.text
    assert pdf.content[:4] == b"%PDF"


# ── Pain Category ────────────────────────────────────────────────────────────


def test_pain_category_rows_add_up_across_species(
    db, client, admin_headers, headers_for, tms_company, species
):
    rats = make_species(db, tms_company.id, name="Sprague Rat")
    dog = _animal(client, admin_headers, species)
    _animal(client, admin_headers, rats)
    response = client.post(
        f"{BASE}/test-systems/{dog['id']}/study-assignments",
        headers=admin_headers,
        json={"study_number": "S-1", "pain_category": "e", "closed_on": "2026-06-01"},
    )
    assert response.status_code == 201, response.text

    sheet = _sheet(client, headers_for(PAIN_REPORTING), "pain-category")
    assert sheet["headers"][:2] == ["Species", "Category B"]
    rows = {row[0]: row for row in sheet["rows"]}
    assert rows["Beagle Dog"][4] == 1  # Category E
    assert rows["Sprague Rat"][6] == 1  # Not used
    assert rows["All species"][7] == 2  # Total

    one = _sheet(client, admin_headers, "pain-category", species_id=str(rats.id))
    assert [row[0] for row in one["rows"]] == ["Sprague Rat"]


@pytest.mark.parametrize("fmt", ["csv", "xlsx", "pdf"])
def test_both_take_away_in_every_format(client, admin_headers, species, fmt):
    _animal(client, admin_headers, species)
    for key in ("due-dates", "pain-category"):
        response = client.get(
            f"{REPORTS}/{key}", headers=admin_headers, params={"format": fmt}
        )
        assert response.status_code == 200, (key, response.text)
        assert response.content
