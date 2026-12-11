"""QA round, forms and modals (2026-10-12): nothing is dated before the animal
was born, and Import Weights hands out the sheet it reads.

The pickers grey earlier days out; these are the same rules for anything that
reaches the API another way.
"""

import io

import pytest

from .conftest import BASE

BORN = "2024-03-06"


@pytest.fixture
def born(client, admin_headers, species):
    response = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={
            "species_id": str(species.id),
            "name": "M2519",
            "sex": "male",
            "date_of_birth": BORN,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _refused(response):
    assert response.status_code == 422, response.text
    return response.json()["message"]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("weights", {"weighed_on": "2024-03-01", "value": "45", "unit": "grams"}),
        ("temperatures", {"taken_on": "2024-03-01", "degrees_c": "38.5"}),
        ("study-assignments", {"study_number": "S-1", "initiated_on": "2024-03-01"}),
        (
            "vaccinations",
            {"given_on": "2024-03-01", "interval_count": 12, "interval_unit": "months"},
        ),
        ("physical-exams", {"examined_on": "2024-03-01"}),
        ("wormings", {"wormed_on": "2024-03-01", "medication": "Panacur"}),
    ],
)
def test_a_line_dated_before_birth_is_refused(client, user_headers, born, path, body):
    response = client.post(
        f"{BASE}/test-systems/{born['id']}/{path}", headers=user_headers, json=body
    )
    assert _refused(response) == "The date is before M2519's date of birth, 03/06/2024."


def test_a_line_on_the_day_of_birth_is_taken(client, user_headers, born):
    response = client.post(
        f"{BASE}/test-systems/{born['id']}/weights",
        headers=user_headers,
        json={"weighed_on": BORN, "value": "45", "unit": "grams"},
    )
    assert response.status_code == 201, response.text


def test_moving_a_line_before_birth_is_refused(client, user_headers, born):
    url = f"{BASE}/test-systems/{born['id']}/weights"
    created = client.post(
        url,
        headers=user_headers,
        json={"weighed_on": "2024-04-01", "value": "45", "unit": "grams"},
    ).json()
    response = client.patch(
        f"{url}/{created['id']}",
        headers=user_headers,
        json={"weighed_on": "2024-01-01"},
    )
    assert "before M2519's date of birth" in _refused(response)


def test_a_study_cannot_close_before_birth_either(client, user_headers, born):
    url = f"{BASE}/test-systems/{born['id']}/study-assignments"
    created = client.post(
        url,
        headers=user_headers,
        json={"study_number": "S-1", "initiated_on": "2024-04-01"},
    )
    assert created.status_code == 201, created.text
    response = client.patch(
        f"{url}/{created.json()['id']}",
        headers=user_headers,
        json={"initiated_on": "2024-01-01"},
    )
    assert "before M2519's date of birth" in _refused(response)


def test_an_animal_with_no_birth_date_has_no_limit(client, user_headers, test_system):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/weights",
        headers=user_headers,
        json={"weighed_on": "2001-01-01", "value": "4", "unit": "kilograms"},
    )
    assert response.status_code == 201, response.text


def test_a_death_before_birth_is_refused(
    client, admin_headers, user_headers, species, born
):
    created = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={
            "species_id": str(species.id),
            "date_of_birth": BORN,
            "date_of_death": "2024-01-01",
        },
    )
    assert _refused(created) == "The date of death is before the date of birth."
    edited = client.patch(
        f"{BASE}/test-systems/{born['id']}",
        headers=user_headers,
        json={"date_of_death": "2024-01-01"},
    )
    assert _refused(edited) == "The date of death is before the date of birth."


def test_an_imported_row_dated_before_birth_is_a_problem(client, user_headers, born):
    content = b"ID number,Weight,Date\nM2519,45,2024-03-01\nM2519,46,2024-04-01\n"
    response = client.post(
        f"{BASE}/weights/import/preview",
        headers=user_headers,
        files={"file": ("weights.csv", content, "text/csv")},
        data={"match_by": "number", "unit": "grams"},
    )
    assert response.status_code == 200, response.text
    rows = response.json()["rows"]
    assert rows[0]["action"] == "error"
    assert rows[0]["error"] == "The date is before M2519's date of birth, 03/06/2024."
    assert rows[1]["action"] == "create"


def test_the_import_template_has_the_headings_it_reads(client, user_headers):
    from openpyxl import load_workbook

    response = client.get(f"{BASE}/weights/import/template", headers=user_headers)
    assert response.status_code == 200, response.text
    assert "weight-import-template.xlsx" in response.headers["content-disposition"]
    sheet = load_workbook(io.BytesIO(response.content)).active
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[0] == ("Chip ID", "ID number", "Weight", "Weighing Date")
    assert rows[1][:3] == ("956000016208358", "M2519", 473.5)
    assert sheet["D2"].number_format == "mm/dd/yyyy"


def test_the_template_reads_back_through_the_import(client, user_headers, born):
    """The example row is a real row: filled with a real animal, it imports."""
    template = client.get(f"{BASE}/weights/import/template", headers=user_headers)
    response = client.post(
        f"{BASE}/weights/import/preview",
        headers=user_headers,
        files={
            "file": (
                "weight-import-template.xlsx",
                template.content,
                "application/octet-stream",
            )
        },
        data={"match_by": "number", "unit": "grams"},
    )
    assert response.status_code == 200, response.text
    row = response.json()["rows"][0]
    assert row["test_system_name"] == "M2519"
    assert row["weighed_on"] == "2026-10-05"
    assert row["action"] == "create"


def test_the_template_needs_the_import_right(client, viewer_headers):
    response = client.get(f"{BASE}/weights/import/template", headers=viewer_headers)
    assert response.status_code == 403
