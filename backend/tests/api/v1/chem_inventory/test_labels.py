"""Chemical barcode label PDFs — reuses Substance Tracker's own label-drawing
code directly (`labels.py` module docstring), so these tests only need to
confirm the chem_inventory-specific wiring: which ids render, which formats
are accepted, and who may call it.
"""

from __future__ import annotations


def _pick(client, headers, path: str) -> str:
    rows = client.get(f"/chem_inventory/{path}", headers=headers).json()
    assert rows, f"seed_chem_inventory_for_company should have populated {path}"
    return rows[0]["id"]


def _create(client, headers, *, storage_location_id, **overrides):
    payload = {
        "name": "Label Test Chemical",
        "fate_id": _pick(client, headers, "fates"),
        "storage_condition_id": _pick(client, headers, "storage-conditions"),
        "storage_location_id": storage_location_id,
        "storage_option_ids": [_pick(client, headers, "storage-options")],
        **overrides,
    }
    response = client.post("/chem_inventory/chemicals", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_label_pdf_renders_for_a4(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.post(
        "/chem_inventory/chemicals/barcode-labels",
        headers=chem_manager_headers,
        json={"ids": [chemical["id"]], "fmt": "a4"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")


def test_label_pdf_renders_for_ql800(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.post(
        "/chem_inventory/chemicals/barcode-labels",
        headers=chem_manager_headers,
        json={"ids": [chemical["id"]], "fmt": "ql800"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")


def test_label_pdf_renders_a_sheet_for_several_chemicals(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    a = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    b = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.post(
        "/chem_inventory/chemicals/barcode-labels",
        headers=chem_manager_headers,
        json={"ids": [a["id"], b["id"]], "fmt": "a4"},
    )
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF")


def test_fmt_defaults_to_a4_when_omitted(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.post(
        "/chem_inventory/chemicals/barcode-labels",
        headers=chem_manager_headers,
        json={"ids": [chemical["id"]]},
    )
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF")


def test_an_invalid_fmt_is_rejected(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.post(
        "/chem_inventory/chemicals/barcode-labels",
        headers=chem_manager_headers,
        json={"ids": [chemical["id"]], "fmt": "letter"},
    )
    assert response.status_code == 422, response.text


def test_an_empty_id_list_is_rejected(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    response = client.post(
        "/chem_inventory/chemicals/barcode-labels",
        headers=chem_manager_headers,
        json={"ids": []},
    )
    assert response.status_code == 422, response.text


def test_an_unknown_chemical_id_404s(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    """`render_chemical_labels_pdf` resolves each id through
    `services.get_chemical`, company-scoped — an id that does not belong to
    this company (never issued, or issued to another tenant) 404s exactly
    the way fetching that chemical directly would."""
    response = client.post(
        "/chem_inventory/chemicals/barcode-labels",
        headers=chem_manager_headers,
        json={"ids": ["00000000-0000-0000-0000-000000000000"]},
    )
    assert response.status_code == 404, response.text


def test_requires_read_permission_outsider_is_denied(
    client,
    seeded_chem_inventory_config,
    chem_outsider_headers,
    chem_manager_headers,
    chem_storage_location_id,
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.post(
        "/chem_inventory/chemicals/barcode-labels",
        headers=chem_outsider_headers,
        json={"ids": [chemical["id"]], "fmt": "a4"},
    )
    assert response.status_code == 403, response.text


def test_a_plain_user_with_only_read_may_print_labels(
    client, seeded_chem_inventory_config, chem_user_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_user_headers, storage_location_id=chem_storage_location_id
    )
    response = client.post(
        "/chem_inventory/chemicals/barcode-labels",
        headers=chem_user_headers,
        json={"ids": [chemical["id"]], "fmt": "a4"},
    )
    assert response.status_code == 200, response.text
