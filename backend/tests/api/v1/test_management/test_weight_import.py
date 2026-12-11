"""Bulk weight import from a spreadsheet."""

import io
from decimal import Decimal

import pytest

from .conftest import BASE


def _csv(rows: list[list[str]]) -> bytes:
    return "\n".join(",".join(str(c) for c in row) for row in rows).encode("utf-8")


def _xlsx(rows: list[list]) -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _upload(client, headers, content, filename, *, path="import", **form):
    payload = {"match_by": "chip_id", "unit": "kilograms"}
    payload.update(form)
    return client.post(
        f"{BASE}/weights/{path}",
        headers=headers,
        files={"file": (filename, content, "application/octet-stream")},
        data=payload,
    )


@pytest.fixture
def chipped(client, admin_headers, species):
    """Three animals with chip IDs, so a sheet has something to match against."""
    created = []
    for chip in ("985141000000001", "985141000000002", "985141000000003"):
        response = client.post(
            f"{BASE}/test-systems",
            headers=admin_headers,
            json={"species_id": str(species.id), "chip_id": chip},
        )
        assert response.status_code == 201, response.text
        created.append(response.json())
    return created


def _weights(client, headers, ts_id):
    response = client.get(f"{BASE}/test-systems/{ts_id}/weights", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_csv_of_three_weighings_lands(client, admin_headers, chipped):
    content = _csv(
        [
            ["id", "weight", "Weighing Date"],
            ["985141000000001", "12.5", "2026-09-01"],
            ["985141000000002", "13.0", "2026-09-01"],
            ["985141000000003", "11.25", "2026-09-01"],
        ]
    )
    response = _upload(client, admin_headers, content, "weights.csv")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["to_create"] == 3
    assert body["errors"] == 0

    rows = _weights(client, admin_headers, chipped[0]["id"])
    assert len(rows) == 1
    assert Decimal(rows[0]["grams"]) == Decimal("12500")


def test_an_xlsx_lands_too(client, admin_headers, chipped):
    """The addon used xlrd, which since 2.0 opens only the legacy .xls format —
    so it rejected every sheet a current Excel exports."""
    content = _xlsx(
        [
            ["id", "weight", "Weighing Date"],
            [985141000000001, 12.5, "2026-09-01"],
        ]
    )
    response = _upload(client, admin_headers, content, "weights.xlsx")
    assert response.status_code == 200, response.text
    assert response.json()["to_create"] == 1


def test_a_legacy_xls_says_what_to_do_about_it(client, admin_headers, chipped):
    """ "Could not read file" leaves the reader nowhere. The fix is a re-save,
    and the person holding the file is the only one who can do it."""
    response = _upload(client, admin_headers, b"\xd0\xcf\x11\xe0", "weights.xls")
    assert response.status_code == 422, response.text
    assert "save as .xlsx" in response.json()["message"]


def test_the_preview_writes_nothing(client, admin_headers, chipped):
    content = _csv(
        [
            ["id", "weight", "Weighing Date"],
            ["985141000000001", "12.5", "2026-09-01"],
        ]
    )
    preview = _upload(client, admin_headers, content, "w.csv", path="import/preview")
    assert preview.status_code == 200, preview.text
    assert preview.json()["to_create"] == 1

    assert _weights(client, admin_headers, chipped[0]["id"]) == []


def test_re_running_the_same_sheet_changes_nothing(client, admin_headers, chipped):
    """The single most useful property of the feature: the answer to "did that
    go through?" is to run it again."""
    content = _csv(
        [
            ["id", "weight", "Weighing Date"],
            ["985141000000001", "12.5", "2026-09-01"],
            ["985141000000002", "13.0", "2026-09-01"],
        ]
    )
    first = _upload(client, admin_headers, content, "w.csv")
    assert first.json()["to_create"] == 2

    second = _upload(client, admin_headers, content, "w.csv")
    assert second.status_code == 200, second.text
    assert second.json()["to_create"] == 0
    assert second.json()["to_update"] == 2

    for ts in chipped[:2]:
        assert len(_weights(client, admin_headers, ts["id"])) == 1


def test_a_corrected_weight_updates_rather_than_duplicating(
    client, admin_headers, chipped
):
    _upload(
        client,
        admin_headers,
        _csv(
            [
                ["id", "weight", "Weighing Date"],
                ["985141000000001", "12.5", "2026-09-01"],
            ]
        ),
        "w.csv",
    )
    _upload(
        client,
        admin_headers,
        _csv(
            [
                ["id", "weight", "Weighing Date"],
                ["985141000000001", "13.5", "2026-09-01"],
            ]
        ),
        "w.csv",
    )
    rows = _weights(client, admin_headers, chipped[0]["id"])
    assert len(rows) == 1
    assert Decimal(rows[0]["grams"]) == Decimal("13500")


def test_bad_rows_do_not_stop_the_good_ones(client, admin_headers, chipped):
    """The addon reported failures in a text blob. Every row comes back
    structured so the screen can list the ones that failed beside the ones
    that landed."""
    content = _csv(
        [
            ["id", "weight", "Weighing Date"],
            ["985141000000001", "12.5", "2026-09-01"],
            ["999999999999999", "9.0", "2026-09-01"],
            ["985141000000002", "not a number", "2026-09-01"],
            ["985141000000003", "11.0", "the fourteenth"],
            ["985141000000003", "11.0", "2026-09-02"],
        ]
    )
    response = _upload(client, admin_headers, content, "w.csv")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["to_create"] == 2
    assert body["errors"] == 3

    errors = {
        r["row_number"]: r["error"] for r in body["rows"] if r["action"] == "error"
    }
    assert "No test system matches" in errors[3]
    assert "Could not read a weight" in errors[4]
    assert "Could not read a date" in errors[5]

    # And the two good rows actually landed.
    assert len(_weights(client, admin_headers, chipped[0]["id"])) == 1
    assert len(_weights(client, admin_headers, chipped[2]["id"])) == 1


def test_grams_and_kilograms_both_convert(client, admin_headers, chipped):
    _upload(
        client,
        admin_headers,
        _csv(
            [
                ["id", "weight", "Weighing Date"],
                ["985141000000001", "340", "2026-09-01"],
            ]
        ),
        "w.csv",
        unit="grams",
    )
    rows = _weights(client, admin_headers, chipped[0]["id"])
    assert Decimal(rows[0]["grams"]) == Decimal("340")


def test_matching_by_number_instead_of_chip(client, admin_headers, chipped):
    content = _csv(
        [
            ["number", "weight", "Weighing Date"],
            [chipped[0]["name"], "12.5", "2026-09-01"],
        ]
    )
    response = _upload(client, admin_headers, content, "w.csv", match_by="number")
    assert response.status_code == 200, response.text
    assert response.json()["to_create"] == 1


def test_a_missing_column_names_what_is_missing_and_what_was_found(
    client, admin_headers, chipped
):
    content = _csv(
        [["id", "mass in kg", "when"], ["985141000000001", "12.5", "2026-09-01"]]
    )
    response = _upload(client, admin_headers, content, "w.csv")
    assert response.status_code == 422, response.text
    message = response.json()["message"]
    assert "weight" in message and "weighing date" in message
    # Naming what it DID find is what turns the error into an instruction.
    assert "mass in kg" in message


def test_an_ambiguous_chip_id_is_reported_not_guessed(
    client, admin_headers, species, chipped
):
    """Chip IDs are unique (QA, 2026-10-12), but a sheet drops leading
    zeros, so "001234" and "1234" both read as 1234. Resolving to whichever row
    came back first would file the weighing against an arbitrary one."""
    for chip in ("001234", "1234"):
        made = client.post(
            f"{BASE}/test-systems",
            headers=admin_headers,
            json={"species_id": str(species.id), "chip_id": chip},
        )
        assert made.status_code == 201, made.text

    content = _csv([["id", "weight", "Weighing Date"], ["1234", "12.5", "2026-09-01"]])
    response = _upload(client, admin_headers, content, "w.csv")
    assert response.status_code == 200, response.text
    assert response.json()["errors"] == 1
    assert "matches 2 test systems" in response.json()["rows"][0]["error"]


def test_a_number_whose_leading_zeros_the_sheet_dropped_still_matches(
    client, admin_headers, species
):
    """An animal numbered "0012" reaches here from a spreadsheet as the
    integer 12 — Excel drops leading zeros from anything that looks numeric.
    Both sides are normalised so the two still meet.

    Asserted through the xlsx path specifically, because that is where the
    number stops being a string.
    """
    created = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "name": "0012"},
    )
    assert created.status_code == 201, created.text

    content = _xlsx([["number", "weight", "Weighing Date"], [12, 12.5, "2026-09-01"]])
    response = _upload(client, admin_headers, content, "w.xlsx", match_by="number")
    assert response.status_code == 200, response.text
    assert response.json()["errors"] == 0, response.json()["rows"]
    assert response.json()["to_create"] == 1


def test_a_viewer_cannot_import(client, viewer_headers, chipped):
    content = _csv(
        [["id", "weight", "Weighing Date"], ["985141000000001", "12.5", "2026-09-01"]]
    )
    response = _upload(client, viewer_headers, content, "w.csv")
    assert response.status_code == 403, response.text


def test_a_technician_can_import(client, user_headers, chipped):
    """`import_weights` sits with User because the people who weigh the animals
    are the people who upload the sheet."""
    content = _csv(
        [["id", "weight", "Weighing Date"], ["985141000000001", "12.5", "2026-09-01"]]
    )
    response = _upload(client, user_headers, content, "w.csv")
    assert response.status_code == 200, response.text
    assert response.json()["to_create"] == 1


def test_another_tenants_animals_are_not_matched(
    client, admin_headers, other_tenant_headers, chipped
):
    """The lookup is built per tenant. A foreign sheet quoting a real chip ID
    must find nothing rather than weigh somebody else's animal."""
    content = _csv(
        [["id", "weight", "Weighing Date"], ["985141000000001", "12.5", "2026-09-01"]]
    )
    response = _upload(client, other_tenant_headers, content, "w.csv")
    assert response.status_code == 200, response.text
    assert response.json()["errors"] == 1
    assert response.json()["to_create"] == 0
