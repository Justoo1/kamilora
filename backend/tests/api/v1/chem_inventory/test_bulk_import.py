"""CSV bulk import: template, preview (writes nothing), confirm (creates the
good rows, per-row commit so one bad row does not roll back the others).

Every row from ``bulk_import.py`` is either ``action="create"`` or
``action="error"`` — a chemical's number and barcode are both server-assigned
when left blank, so there is no "skip"/"update" case the way Products' own
import has.
"""

from __future__ import annotations

import csv
import io

#: Column order `bulk_import.py::COLUMNS` expects, by header text.
COLUMN_ORDER = (
    "name",
    "fate",
    "storage_condition",
    "storage_location",
    "storage_options",
    "batch_lot_number",
    "manufacturer",
    "department",
    "date_received",
    "expiration_date",
    "amount_received",
    "amount_received_unit",
    "barcode",
    "comments",
)

HEADER = (
    "Chemical Name,Fate,Storage Condition,Storage Location,Storage Options,"
    "Batch/Lot Number,Manufacturer,Department,Date Received,Expiration Date,"
    "Amount Received,Amount Unit,Barcode,Comments"
)

#: A row with every chem-inventory-owned lookup resolvable against the seed
#: data (`seed.py`'s "Return"/"Room Temp"/"Light Protect") and a storage
#: location resolvable against substance_tracker's own seed ("Pharmacy").
GOOD_DEFAULTS = {
    "name": "Imported Chemical",
    "fate": "Return",
    "storage_condition": "Room Temp",
    "storage_location": "Pharmacy",
    "storage_options": "Light Protect",
}


def _row(**overrides) -> str:
    values = {**GOOD_DEFAULTS, **overrides}
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="")
    writer.writerow([values.get(key, "") for key in COLUMN_ORDER])
    return out.getvalue()


def _csv(rows: list[str]) -> io.BytesIO:
    return io.BytesIO(("\n".join(rows)).encode("utf-8"))


def _count_chemicals(client, headers) -> int:
    """Total active chemicals — none of this file's rows are ever archived,
    so the default `active=true` filter is a safe proxy for "how many exist
    now"."""
    return client.get("/chem_inventory/chemicals?size=1", headers=headers).json()[
        "total"
    ]


# ── Template ──────────────────────────────────────────────────────────────────


def test_import_template_downloads_a_workbook(
    client, seeded_chem_inventory_config, chem_user_headers
):
    response = client.get(
        "/chem_inventory/chemicals/import/template", headers=chem_user_headers
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert len(response.content) > 0


def test_import_template_requires_create_permission(
    client, seeded_chem_inventory_config, chem_outsider_headers
):
    response = client.get(
        "/chem_inventory/chemicals/import/template", headers=chem_outsider_headers
    )
    assert response.status_code == 403, response.text


# ── Preview vs confirm ──────────────────────────────────────────────────────────


def test_preview_and_confirm_both_need_create_permission(
    client, seeded_chem_inventory_config, chem_outsider_headers
):
    preview = client.post(
        "/chem_inventory/chemicals/import/preview",
        headers=chem_outsider_headers,
        files={"file": ("rows.csv", _csv([HEADER, _row()]), "text/csv")},
    )
    assert preview.status_code == 403, preview.text

    confirm = client.post(
        "/chem_inventory/chemicals/import/confirm",
        headers=chem_outsider_headers,
        files={"file": ("rows.csv", _csv([HEADER, _row()]), "text/csv")},
    )
    assert confirm.status_code == 403, confirm.text


def test_a_well_formed_row_previews_as_create_and_confirm_creates_it(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    before = _count_chemicals(client, chem_manager_headers)

    row = _row(
        name="Imported Acetone",
        batch_lot_number="LOT-1",
        department="QC",
        date_received="2026-01-10",
        expiration_date="2027-01-10",
        amount_received="500",
        amount_received_unit="g",
        comments="Looks fine",
    )

    preview = client.post(
        "/chem_inventory/chemicals/import/preview",
        headers=chem_manager_headers,
        files={"file": ("rows.csv", _csv([HEADER, row]), "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    preview_result = preview.json()
    assert preview_result["imported"] is False
    assert preview_result["to_create"] == 1
    assert preview_result["errors"] == 0
    assert preview_result["rows"][0]["action"] == "create"

    # Preview wrote nothing.
    assert _count_chemicals(client, chem_manager_headers) == before

    confirm = client.post(
        "/chem_inventory/chemicals/import/confirm",
        headers=chem_manager_headers,
        files={"file": ("rows.csv", _csv([HEADER, row]), "text/csv")},
    )
    assert confirm.status_code == 200, confirm.text
    confirm_result = confirm.json()
    assert confirm_result["imported"] is True
    assert confirm_result["to_create"] == 1
    assert confirm_result["errors"] == 0
    chemical_id = confirm_result["rows"][0]["chemical_id"]
    assert chemical_id is not None

    assert _count_chemicals(client, chem_manager_headers) == before + 1
    created = client.get(
        f"/chem_inventory/chemicals/{chemical_id}", headers=chem_manager_headers
    ).json()
    assert created["name"] == "Imported Acetone"
    assert created["batch_lot_number"] == "LOT-1"


# ── Unresolved reference values ─────────────────────────────────────────────────


def test_an_unresolved_amount_unit_leaves_it_blank_and_is_reported_as_unknown(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    """The one column `_check_row` actually treats the way the port spec
    describes for both storage location and unit: resolve-or-leave-blank,
    reported in `unknown_lookup_values`, not a row error. (Storage location
    is NOT handled this way by the shipped code — see
    `test_an_unresolved_storage_location_is_in_fact_a_row_error` below, which
    pins the actual, differing behavior and is flagged in the test report.)
    """
    row = _row(
        name="Imported Benzene",
        amount_received="500",
        amount_received_unit="Nonexistent Unit XYZ",
    )
    response = client.post(
        "/chem_inventory/chemicals/import/confirm",
        headers=chem_manager_headers,
        files={"file": ("rows.csv", _csv([HEADER, row]), "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["to_create"] == 1, result
    assert result["errors"] == 0
    assert "Nonexistent Unit XYZ" in result["unknown_lookup_values"]

    chemical_id = result["rows"][0]["chemical_id"]
    created = client.get(
        f"/chem_inventory/chemicals/{chemical_id}", headers=chem_manager_headers
    ).json()
    assert created["amount_received_unit_id"] is None
    assert float(created["amount_received"]) == 500.0


def test_an_unresolved_storage_location_is_in_fact_a_row_error(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    """Pins the module's ACTUAL behavior, which differs from the documented
    intent (that storage location, like unit, should resolve-or-blank
    instead of erroring): `bulk_import.py::_check_row`'s storage-location
    branch appends to `errors` whenever the label does not resolve —

        storage_location, unknown = lookups.one(...)
        if storage_location is None:
            errors.append(... "is not on the list." / "is required.")

    — unlike the unit branch a few lines below it, which only records the
    label in `unknowns` and never adds to `errors` for an unresolved (but
    present) value. This test documents the row-error outcome the shipped
    code actually produces; see the test-suite report for the discrepancy
    against the documented spec.
    """
    row = _row(name="Imported Toluene", storage_location="Nonexistent Shelf XYZ")
    response = client.post(
        "/chem_inventory/chemicals/import/confirm",
        headers=chem_manager_headers,
        files={"file": ("rows.csv", _csv([HEADER, row]), "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["to_create"] == 0, result
    assert result["errors"] == 1
    assert result["rows"][0]["action"] == "error"
    assert any(
        "Storage Location" in m and "Nonexistent Shelf XYZ" in m
        for m in result["rows"][0]["messages"]
    )


# ── Chem-inventory-owned lookups: unresolved is always a row error ────────────


def test_an_unresolved_fate_is_a_row_error(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    before = _count_chemicals(client, chem_manager_headers)
    row = _row(name="Imported Xylene", fate="Nonexistent Fate XYZ")
    response = client.post(
        "/chem_inventory/chemicals/import/confirm",
        headers=chem_manager_headers,
        files={"file": ("rows.csv", _csv([HEADER, row]), "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["errors"] == 1
    assert result["rows"][0]["action"] == "error"
    assert _count_chemicals(client, chem_manager_headers) == before


def test_a_blank_fate_is_accepted_not_an_error(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    before = _count_chemicals(client, chem_manager_headers)
    row = _row(name="Imported Toluene", fate="")
    response = client.post(
        "/chem_inventory/chemicals/import/confirm",
        headers=chem_manager_headers,
        files={"file": ("rows.csv", _csv([HEADER, row]), "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["errors"] == 0
    assert result["rows"][0]["action"] == "create"
    assert _count_chemicals(client, chem_manager_headers) == before + 1


def test_an_unresolved_storage_option_is_a_row_error(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    row = _row(name="Imported Methanol", storage_options="Nonexistent Option XYZ")
    response = client.post(
        "/chem_inventory/chemicals/import/confirm",
        headers=chem_manager_headers,
        files={"file": ("rows.csv", _csv([HEADER, row]), "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["errors"] == 1
    assert result["rows"][0]["action"] == "error"


def test_an_unresolved_manufacturer_is_a_row_error(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    row = _row(name="Imported Ethanol", manufacturer="Nonexistent Manufacturer Inc")
    response = client.post(
        "/chem_inventory/chemicals/import/confirm",
        headers=chem_manager_headers,
        files={"file": ("rows.csv", _csv([HEADER, row]), "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["errors"] == 1
    assert result["rows"][0]["action"] == "error"
    assert any("Manufacturer" in m for m in result["rows"][0]["messages"])


def test_a_row_missing_the_required_chemical_name_is_an_error(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    row = _row(name="")
    response = client.post(
        "/chem_inventory/chemicals/import/confirm",
        headers=chem_manager_headers,
        files={"file": ("rows.csv", _csv([HEADER, row]), "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["errors"] == 1
    assert result["rows"][0]["action"] == "error"
    assert any("Chemical Name" in m for m in result["rows"][0]["messages"])


# ── No full-file rollback ────────────────────────────────────────────────────


def test_confirm_commits_earlier_good_rows_even_when_a_later_row_errors(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    """Each row is its own commit through `create_chemical` — a row the
    database refuses (here: two rows sharing a barcode, which `_check_row`
    does not pre-validate) rolls back only itself, not the whole file."""
    before = _count_chemicals(client, chem_manager_headers)

    shared_barcode = "CHEM-IMPORT-DUP-0001"
    row_one = _row(name="Imported Row One", barcode=shared_barcode)
    row_two = _row(name="Imported Row Two", barcode=shared_barcode)

    response = client.post(
        "/chem_inventory/chemicals/import/confirm",
        headers=chem_manager_headers,
        files={"file": ("rows.csv", _csv([HEADER, row_one, row_two]), "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["to_create"] == 1, result
    assert result["errors"] == 1, result
    assert result["rows"][0]["action"] == "create"
    assert result["rows"][1]["action"] == "error"

    assert _count_chemicals(client, chem_manager_headers) == before + 1

    survivors = client.get(
        "/chem_inventory/chemicals?q=Imported+Row+One", headers=chem_manager_headers
    ).json()["items"]
    assert any(r["name"] == "Imported Row One" for r in survivors)
    missing = client.get(
        "/chem_inventory/chemicals?q=Imported+Row+Two", headers=chem_manager_headers
    ).json()["items"]
    assert not any(r["name"] == "Imported Row Two" for r in missing)
