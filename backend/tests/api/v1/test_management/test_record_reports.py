"""The record reports (the users' UPDATES list, 2026-09-14): Body weight, Deaths, Births.

Each report is asserted on its rows — the thing that can be wrong — and once
through each file format, so a renderer that stops compiling fails here.
"""

import csv
import io

from openpyxl import load_workbook

from .conftest import BASE, make_species

REPORTS = f"{BASE}/reports"


def _create(client, headers, species, **extra):
    payload = {"species_id": str(species.id)}
    payload.update(extra)
    response = client.post(f"{BASE}/test-systems", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _weigh(client, headers, ts_id, day, value, unit="grams", **extra):
    payload = {"weighed_on": day, "value": value, "unit": unit}
    payload.update(extra)
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/weights", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


def _report(client, headers, key, **params):
    response = client.get(f"{REPORTS}/{key}", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _sheet(data, name):
    return next(s for s in data["sheets"] if s["name"] == name)


def _column(sheet, header):
    index = sheet["headers"].index(header)
    return [row[index] for row in sheet["rows"]]


# ── The catalogue ────────────────────────────────────────────────────────────


def test_the_reports_are_listed_in_the_users_order(client, user_headers):
    response = client.get(REPORTS, headers=user_headers)
    assert response.status_code == 200, response.text
    assert [r["key"] for r in response.json()] == [
        "body-weight",
        "deaths",
        "births",
        "blood-collection",
        "worming",
        "tb-testing",
        "fecal",
        "procedures",
        "veterinary-treatment",
        "physical",
        "census",
        # Odoo's two group reports, listed to everyone so their address can
        # name the group; a User may not open them (test_group_reports).
        "due-dates",
        "pain-category",
    ]
    by_key = {r["key"]: r for r in response.json()}
    assert by_key["body-weight"]["filters"] == {
        "species": True,
        "dates": True,
        "window": False,
    }
    # A snapshot of today: no date range to pick.
    assert by_key["census"]["filters"] == {
        "species": True,
        "dates": False,
        "window": False,
    }
    assert response.json()[0]["title"] == "Body Weight Report"
    # The Reports page's sections.
    colony = ("body-weight", "deaths", "births", "census")
    assert {by_key[k]["section"] for k in colony} == {"colony"}
    assert by_key["physical"]["section"] == "health"
    assert [r["key"] for r in response.json() if r["allowed"]][-1] == "census"


def test_an_unknown_report_is_a_404(client, user_headers):
    response = client.get(f"{REPORTS}/no-such-report", headers=user_headers)
    assert response.status_code == 404, response.text


def test_a_viewer_can_read_the_reports(client, viewer_headers):
    assert client.get(REPORTS, headers=viewer_headers).status_code == 200
    assert client.get(f"{REPORTS}/deaths", headers=viewer_headers).status_code == 200


def test_reports_stay_within_the_tenant(client, other_tenant_headers, species):
    """A species id from another company is not found, not filtered on."""
    response = client.get(
        f"{REPORTS}/deaths",
        headers=other_tenant_headers,
        params={"species_id": str(species.id)},
    )
    assert response.status_code == 404, response.text


def test_an_end_date_before_the_start_is_refused(client, user_headers):
    response = client.get(
        f"{REPORTS}/deaths",
        headers=user_headers,
        params={"date_from": "2026-06-01", "date_to": "2026-01-01"},
    )
    assert response.status_code == 422, response.text


# ── Body weight ──────────────────────────────────────────────────────────────


def test_body_weight_lists_each_weighing_with_the_change_from_the_one_before(
    client, admin_headers, species
):
    animal = _create(client, admin_headers, species, name="M-1", sex="male")
    _weigh(client, admin_headers, animal["id"], "2026-01-10", 400)
    _weigh(client, admin_headers, animal["id"], "2026-02-10", 440, bcs_score=3.5)
    _weigh(client, admin_headers, animal["id"], "2026-03-10", 418)

    data = _report(client, admin_headers, "body-weight")
    sheet = _sheet(data, "Weighings")
    assert sheet["headers"][:8] == [
        "Date",
        "ID Number",
        "Species",
        "Sex",
        "Weight (g)",
        "Weight (kg)",
        "Change (g)",
        "Change %",
    ]
    assert _column(sheet, "Date") == ["2026-01-10", "2026-02-10", "2026-03-10"]
    assert _column(sheet, "Weight (g)") == [400, 440, 418]
    assert _column(sheet, "Weight (kg)") == [0.4, 0.44, 0.418]
    assert _column(sheet, "Change (g)") == [None, 40, -22]
    assert _column(sheet, "Change %") == [None, 10, -5]
    assert _column(sheet, "BCS") == [None, 3.5, None]
    assert _column(sheet, "Sex") == ["Male"] * 3
    assert data["row_count"] == 3


def test_the_change_is_against_the_weighing_before_the_date_range(
    client, admin_headers, species
):
    """A report for March must not show March's first weighing as if the
    animal had never been weighed."""
    animal = _create(client, admin_headers, species)
    _weigh(client, admin_headers, animal["id"], "2026-02-10", 400)
    _weigh(client, admin_headers, animal["id"], "2026-03-10", 440)

    data = _report(
        client,
        admin_headers,
        "body-weight",
        date_from="2026-03-01",
        date_to="2026-03-31",
    )
    sheet = _sheet(data, "Weighings")
    assert _column(sheet, "Date") == ["2026-03-10"]
    assert _column(sheet, "Change (g)") == [40]
    assert sheet["preamble"] == ["Species: all", "Dates: 2026-03-01 to 2026-03-31"]


def test_body_weight_by_date_is_animals_down_and_days_across_in_the_species_unit(
    client, admin_headers, species, db, tms_company
):
    marmoset = make_species(db, tms_company.id, name="Callithrix jacchus")
    put = client.put(
        f"{BASE}/species-policies",
        headers=admin_headers,
        json={
            "species_id": str(marmoset.id),
            "display_name": "Marmoset",
            "weight_unit": "grams",
        },
    )
    assert put.status_code == 200, put.text

    dog = _create(client, admin_headers, species, name="D-1")
    monkey = _create(client, admin_headers, marmoset, name="M-1")
    _weigh(client, admin_headers, dog["id"], "2026-01-10", 12.5, unit="kilograms")
    _weigh(client, admin_headers, dog["id"], "2026-02-10", 12.75, unit="kilograms")
    _weigh(client, admin_headers, monkey["id"], "2026-02-10", 345)
    # Two on one day: the later entry is the cell.
    _weigh(client, admin_headers, monkey["id"], "2026-02-10", 350)

    sheet = _sheet(_report(client, admin_headers, "body-weight"), "By date")
    assert sheet["headers"] == [
        "ID Number",
        "Species",
        "Unit",
        "2026-01-10",
        "2026-02-10",
    ]
    assert sheet["rows"] == [
        ["D-1", "Beagle Dog", "kg", 12.5, 12.75],
        ["M-1", "Marmoset", "g", None, 350],
    ]


def test_body_weight_can_be_narrowed_to_one_species(
    client, admin_headers, species, db, tms_company
):
    other = make_species(db, tms_company.id, name="Rabbit")
    dog = _create(client, admin_headers, species, name="D-1")
    rabbit = _create(client, admin_headers, other, name="R-1")
    _weigh(client, admin_headers, dog["id"], "2026-01-10", 12, unit="kilograms")
    _weigh(client, admin_headers, rabbit["id"], "2026-01-10", 2, unit="kilograms")

    data = _report(client, admin_headers, "body-weight", species_id=str(other.id))
    sheet = _sheet(data, "Weighings")
    assert _column(sheet, "ID Number") == ["R-1"]
    assert sheet["preamble"][0] == "Species: Rabbit"


def test_another_tenants_species_is_not_found(client, admin_headers, other_species):
    response = client.get(
        f"{REPORTS}/body-weight",
        headers=admin_headers,
        params={"species_id": str(other_species.id)},
    )
    assert response.status_code == 404, response.text


# ── Deaths ───────────────────────────────────────────────────────────────────


def test_deaths_lists_animals_that_died_in_the_period_with_their_age(
    client, admin_headers, species
):
    _create(
        client,
        admin_headers,
        species,
        name="OLD",
        date_of_birth="2020-01-15",
        date_of_death="2026-03-20",
        chip_id="CHIP-1",
        additional_notes="Found at morning check",
    )
    _create(client, admin_headers, species, name="EARLIER", date_of_death="2025-12-31")
    _create(client, admin_headers, species, name="ALIVE")

    data = _report(
        client, admin_headers, "deaths", date_from="2026-01-01", date_to="2026-12-31"
    )
    sheet = _sheet(data, "Deaths")
    assert sheet["headers"] == [
        "Date of Death",
        "ID Number",
        "Species",
        "Strain",
        "Sex",
        "Date of Birth",
        "Age at Death",
        "Chip ID",
        "Location",
        "Status",
        "Additional Notes",
    ]
    assert sheet["rows"] == [
        [
            "2026-03-20",
            "OLD",
            "Beagle Dog",
            None,
            "",
            "2020-01-15",
            "6 yrs 2 mths",
            "CHIP-1",
            None,
            None,
            "Found at morning check",
        ]
    ]


def test_an_archived_dead_animal_is_still_on_the_death_report(
    client, admin_headers, species
):
    """Dead animals get archived; leaving archived ones out would empty the
    report."""
    animal = _create(
        client, admin_headers, species, name="GONE", date_of_death="2026-03-20"
    )
    archived = client.patch(
        f"{BASE}/test-systems/{animal['id']}",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert archived.status_code == 200, archived.text

    sheet = _sheet(_report(client, admin_headers, "deaths"), "Deaths")
    assert _column(sheet, "ID Number") == ["GONE"]


# ── Births ───────────────────────────────────────────────────────────────────


def test_births_lists_each_record_under_the_dam(client, admin_headers, species):
    dam = _create(client, admin_headers, species, name="F-1", sex="female")
    created = client.post(
        f"{BASE}/test-systems/{dam['id']}/birth-records",
        headers=admin_headers,
        json={
            "born_on": "2026-04-02",
            "sire": "M-9",
            "total_birth": 3,
            "number": 2,
            "born_stillborn": True,
            "found_dead": 0,
            "euthanized": 0,
            "comment": "Triplets",
        },
    )
    assert created.status_code == 201, created.text

    sheet = _sheet(_report(client, admin_headers, "births"), "Births")
    assert sheet["headers"] == [
        "Date",
        "Dam",
        "Species",
        "Sire",
        "Total Birth",
        "Number",
        "Born Stillborn",
        "Found Dead",
        "Euthanized",
        "Comment",
    ]
    assert sheet["rows"] == [
        ["2026-04-02", "F-1", "Beagle Dog", "M-9", 3, 2, "Yes", 0, 0, "Triplets"]
    ]

    outside = _report(
        client, admin_headers, "births", date_from="2026-05-01", date_to="2026-05-31"
    )
    assert _sheet(outside, "Births")["rows"] == []


# ── Files ────────────────────────────────────────────────────────────────────


def test_csv_is_the_first_sheet_with_the_same_rows(client, admin_headers, species):
    animal = _create(client, admin_headers, species, name="M-1")
    _weigh(client, admin_headers, animal["id"], "2026-01-10", 400)

    response = client.get(
        f"{REPORTS}/body-weight", headers=admin_headers, params={"format": "csv"}
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert 'filename="body-weight.csv"' in response.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0][:5] == ["Date", "ID Number", "Species", "Sex", "Weight (g)"]
    assert rows[1][:5] == ["2026-01-10", "M-1", "Beagle Dog", "", "400.0"]


def test_xlsx_carries_both_sheets_and_the_filters(client, admin_headers, species):
    animal = _create(client, admin_headers, species, name="M-1")
    _weigh(client, admin_headers, animal["id"], "2026-01-10", 400)

    response = client.get(
        f"{REPORTS}/body-weight",
        headers=admin_headers,
        params={"format": "xlsx", "date_from": "2026-01-01"},
    )
    assert response.status_code == 200, response.text
    workbook = load_workbook(io.BytesIO(response.content))
    assert workbook.sheetnames == ["Weighings", "By date"]
    weighings = workbook["Weighings"]
    assert weighings["A1"].value == "Species: all"
    assert weighings["A2"].value == "Dates: from 2026-01-01"
    assert weighings["A4"].value == "Date"
    assert weighings["B5"].value == "M-1"


def test_pdf_renders_inline_with_no_filename(client, admin_headers, species):
    """Inline PDFs name no file: a download manager that sees a filename
    takes the fetch over and the Print button fails with no status."""
    animal = _create(client, admin_headers, species, name="M-1")
    _weigh(client, admin_headers, animal["id"], "2026-01-10", 400)

    response = client.get(
        f"{REPORTS}/body-weight",
        headers=admin_headers,
        params={"format": "pdf", "inline": "true"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert "content-disposition" not in response.headers
    assert response.content[:4] == b"%PDF"

    empty = client.get(
        f"{REPORTS}/deaths", headers=admin_headers, params={"format": "pdf"}
    )
    assert empty.status_code == 200
    assert 'filename="deaths.pdf"' in empty.headers["content-disposition"]


# ── Colony census ────────────────────────────────────────────────────────────


def test_the_census_is_the_board_and_the_animals_behind_it(
    client, admin_headers, species
):
    """The Overview's figures, filed as a sheet. It used to be a page of its
    own with two buttons and nothing else; it is a report in the picker now,
    and keeps its designed PDF."""
    _create(client, admin_headers, species, name="D-1", sex="male", chip_id="C-001")
    _create(client, admin_headers, species, name="D-2", sex="female")

    data = _report(client, admin_headers, "census")
    board = _sheet(data, "By species")
    assert board["headers"][:5] == ["Species", "Alive", "Male", "Female", "Available"]
    assert board["rows"][0][:4] == ["Beagle Dog", 2, 1, 1]
    assert board["preamble"] == ["Species: all"]

    animals = _sheet(data, "Animals")
    assert animals["headers"] == [
        "ID Number",
        "Species",
        "Strain",
        "Sex",
        "Chip ID",
        "Age",
        "Weight (kg)",
        "Status",
    ]
    assert [r[0] for r in animals["rows"]] == ["D-1", "D-2"]
    assert animals["rows"][0][3:5] == ["Male", "C-001"]

    pdf = client.get(
        f"{REPORTS}/census", headers=admin_headers, params={"format": "pdf"}
    )
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    sheet = client.get(
        f"{REPORTS}/census", headers=admin_headers, params={"format": "xlsx"}
    )
    assert sheet.status_code == 200
    assert load_workbook(io.BytesIO(sheet.content)).sheetnames == [
        "By species",
        "Animals",
    ]
