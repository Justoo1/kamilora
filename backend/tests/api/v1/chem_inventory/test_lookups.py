"""The five pick-lists behind the chemical form's dropdowns.

Four of the five (fates, storage conditions, storage options, receipt
conditions) are plain ``name``-only tables with identical CRUD shape — those
are parametrized together. Containers carry two extra text fields and get
their own tests. A lookup's delete is also checked against both FK shapes a
chemical can point at it with: RESTRICT (fate, storage condition — delete is
blocked while a chemical still references the row) and SET NULL (receipt
condition, container — delete succeeds and quietly clears the reference).
"""

from __future__ import annotations

import pytest

#: (url path segment, display name) for the four identical-shape lookups.
LOOKUPS = [
    ("fates", "Fate"),
    ("storage-conditions", "Storage Condition"),
    ("storage-options", "Storage Option"),
    ("receipt-conditions", "Receipt Condition"),
]


def _create_chemical(
    client,
    headers,
    *,
    storage_location_id,
    fate_id,
    storage_condition_id,
    storage_option_ids,
    **overrides,
):
    payload = {
        "name": "Lookup-FK Test Chemical",
        "fate_id": fate_id,
        "storage_condition_id": storage_condition_id,
        "storage_location_id": storage_location_id,
        "storage_option_ids": storage_option_ids,
        **overrides,
    }
    response = client.post("/chem_inventory/chemicals", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# ── CRUD, parametrized across the four identical-shape lookups ────────────────


@pytest.mark.parametrize("path,label", LOOKUPS)
def test_lookup_crud_round_trip(
    client, seeded_chem_inventory_config, chem_super_user_headers, path, label
):
    created = client.post(
        f"/chem_inventory/{path}",
        headers=chem_super_user_headers,
        json={"name": f"{label} A {id(path)}"},
    )
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["name"] == f"{label} A {id(path)}"

    listed = client.get(f"/chem_inventory/{path}", headers=chem_super_user_headers)
    assert listed.status_code == 200, listed.text
    assert any(r["id"] == record["id"] for r in listed.json())

    updated = client.patch(
        f"/chem_inventory/{path}/{record['id']}",
        headers=chem_super_user_headers,
        json={"name": f"{label} A renamed {id(path)}"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == f"{label} A renamed {id(path)}"

    deleted = client.delete(
        f"/chem_inventory/{path}/{record['id']}", headers=chem_super_user_headers
    )
    assert deleted.status_code == 204, deleted.text

    listed_after = client.get(
        f"/chem_inventory/{path}", headers=chem_super_user_headers
    ).json()
    assert not any(r["id"] == record["id"] for r in listed_after)


@pytest.mark.parametrize("path,label", LOOKUPS)
def test_lookup_bulk_delete(
    client, seeded_chem_inventory_config, chem_super_user_headers, path, label
):
    a = client.post(
        f"/chem_inventory/{path}",
        headers=chem_super_user_headers,
        json={"name": f"{label} Bulk A {id((path, 1))}"},
    ).json()
    b = client.post(
        f"/chem_inventory/{path}",
        headers=chem_super_user_headers,
        json={"name": f"{label} Bulk B {id((path, 2))}"},
    ).json()

    response = client.post(
        f"/chem_inventory/{path}/bulk-delete",
        headers=chem_super_user_headers,
        json={"ids": [a["id"], b["id"]]},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"deleted": 2}

    remaining = {
        r["id"]
        for r in client.get(
            f"/chem_inventory/{path}", headers=chem_super_user_headers
        ).json()
    }
    assert a["id"] not in remaining
    assert b["id"] not in remaining


@pytest.mark.parametrize("path,label", LOOKUPS)
def test_lookup_bulk_delete_is_all_or_nothing_on_an_unknown_id(
    client, seeded_chem_inventory_config, chem_super_user_headers, path, label
):
    a = client.post(
        f"/chem_inventory/{path}",
        headers=chem_super_user_headers,
        json={"name": f"{label} Survivor {id(path)}"},
    ).json()

    response = client.post(
        f"/chem_inventory/{path}/bulk-delete",
        headers=chem_super_user_headers,
        json={"ids": [a["id"], "00000000-0000-0000-0000-000000000000"]},
    )
    assert response.status_code == 404, response.text

    remaining = {
        r["id"]
        for r in client.get(
            f"/chem_inventory/{path}", headers=chem_super_user_headers
        ).json()
    }
    assert a["id"] in remaining


@pytest.mark.parametrize("path,label", LOOKUPS)
def test_lookup_name_is_unique_per_company(
    client, seeded_chem_inventory_config, chem_super_user_headers, path, label
):
    name = f"{label} Dup {id(path)}"
    first = client.post(
        f"/chem_inventory/{path}", headers=chem_super_user_headers, json={"name": name}
    )
    assert first.status_code == 201, first.text

    second = client.post(
        f"/chem_inventory/{path}", headers=chem_super_user_headers, json={"name": name}
    )
    assert second.status_code == 409, second.text


# ── Permission gating: read is open to any role, writes need `configure` ──────


@pytest.mark.parametrize("path,label", LOOKUPS)
def test_lookup_list_is_readable_by_a_plain_user(
    client, seeded_chem_inventory_config, chem_user_headers, path, label
):
    response = client.get(f"/chem_inventory/{path}", headers=chem_user_headers)
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("path,label", LOOKUPS)
def test_lookup_write_needs_configure_not_just_delete(
    client, seeded_chem_inventory_config, chem_manager_headers, path, label
):
    """A Manager has `delete` but not `configure` — writing a pick-list is
    Super-User-only, stricter than raw Odoo (no group at all on the list, but
    the Configurations *menu* was Super-User-only there) per the module's own
    permissions.py comment."""
    response = client.post(
        f"/chem_inventory/{path}",
        headers=chem_manager_headers,
        json={"name": f"{label} Denied {id(path)}"},
    )
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("path,label", LOOKUPS)
def test_lookup_write_denied_for_plain_user(
    client, seeded_chem_inventory_config, chem_user_headers, path, label
):
    response = client.post(
        f"/chem_inventory/{path}",
        headers=chem_user_headers,
        json={"name": f"{label} Denied User {id(path)}"},
    )
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("path,label", LOOKUPS)
def test_lookup_outsider_is_denied_even_read(
    client, seeded_chem_inventory_config, chem_outsider_headers, path, label
):
    response = client.get(f"/chem_inventory/{path}", headers=chem_outsider_headers)
    assert response.status_code == 403, response.text


# ── Containers: the one lookup with extra fields ───────────────────────────────


def _g_uom_id(db, seeded_chem_inventory_config) -> str:
    """A real `products.uoms` row -- `container_weight_unit_id` FKs there
    now, not a local pick-list (CLAUDE.md's `chem_inventory` dependency
    notes)."""
    from api.v1.products.models import UoM

    row = (
        db.query(UoM)
        .filter(UoM.company_id == seeded_chem_inventory_config.id, UoM.name == "g")
        .first()
    )
    assert row is not None, "products' own seed should have created a 'g' UoM"
    return str(row.id)


def test_container_create_round_trips_its_extra_fields(
    client, db, seeded_chem_inventory_config, chem_super_user_headers
):
    g_uom_id = _g_uom_id(db, seeded_chem_inventory_config)
    created = client.post(
        "/chem_inventory/containers",
        headers=chem_super_user_headers,
        json={
            "name": f"Amber Jar {id(client)}",
            "container_weight": "125.5",
            "container_weight_unit_id": g_uom_id,
        },
    )
    assert created.status_code == 201, created.text
    record = created.json()
    # Numeric(16, 4) -- the response is quantized to the column's own scale.
    assert record["container_weight"] == "125.5000"
    assert record["container_weight_unit_id"] == g_uom_id

    updated = client.patch(
        f"/chem_inventory/containers/{record['id']}",
        headers=chem_super_user_headers,
        json={"container_weight": "130"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["container_weight"] == "130.0000"
    # Untouched field survives a partial update.
    assert updated.json()["container_weight_unit_id"] == g_uom_id


def test_container_extra_fields_are_optional(
    client, seeded_chem_inventory_config, chem_super_user_headers
):
    created = client.post(
        "/chem_inventory/containers",
        headers=chem_super_user_headers,
        json={"name": f"Plain Jar {id(client)}"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["container_weight"] is None
    assert created.json()["container_weight_unit_id"] is None


def test_container_weight_unit_must_be_a_real_uom(
    client, seeded_chem_inventory_config, chem_super_user_headers
):
    """A random id is refused -- `create_container`/`update_container` check
    this before the generic write, where the old free-text column never
    checked anything at all."""
    import uuid

    response = client.post(
        "/chem_inventory/containers",
        headers=chem_super_user_headers,
        json={
            "name": f"Bad Unit Jar {id(client)}",
            "container_weight_unit_id": str(uuid.uuid4()),
        },
    )
    assert response.status_code == 404, response.text


def test_container_name_is_unique_per_company(
    client, seeded_chem_inventory_config, chem_super_user_headers
):
    name = f"Dup Jar {id(client)}"
    first = client.post(
        "/chem_inventory/containers",
        headers=chem_super_user_headers,
        json={"name": name},
    )
    assert first.status_code == 201, first.text
    second = client.post(
        "/chem_inventory/containers",
        headers=chem_super_user_headers,
        json={"name": name},
    )
    assert second.status_code == 409, second.text


def test_container_write_needs_configure(
    client, seeded_chem_inventory_config, chem_manager_headers
):
    response = client.post(
        "/chem_inventory/containers",
        headers=chem_manager_headers,
        json={"name": f"Denied Jar {id(client)}"},
    )
    assert response.status_code == 403, response.text


# ── Delete semantics: RESTRICT (fate, storage condition) vs SET NULL
#    (receipt condition, container) ────────────────────────────────────────────


def test_deleting_a_fate_still_used_by_a_chemical_is_blocked(
    client,
    seeded_chem_inventory_config,
    chem_super_user_headers,
    chem_storage_location_id,
):
    """`fate_id` is a RESTRICT FK (models.py) — deleting a fate a chemical
    still points at must fail, not silently orphan the reference."""
    fate = client.post(
        "/chem_inventory/fates",
        headers=chem_super_user_headers,
        json={"name": f"In-Use Fate {id(client)}"},
    ).json()
    storage_condition = client.post(
        "/chem_inventory/storage-conditions",
        headers=chem_super_user_headers,
        json={"name": f"SC for fate test {id(client)}"},
    ).json()
    option = client.post(
        "/chem_inventory/storage-options",
        headers=chem_super_user_headers,
        json={"name": f"Option for fate test {id(client)}"},
    ).json()

    _create_chemical(
        client,
        chem_super_user_headers,
        storage_location_id=chem_storage_location_id,
        fate_id=fate["id"],
        storage_condition_id=storage_condition["id"],
        storage_option_ids=[option["id"]],
    )

    response = client.delete(
        f"/chem_inventory/fates/{fate['id']}", headers=chem_super_user_headers
    )
    assert response.status_code == 409, response.text


def test_deleting_a_storage_condition_still_used_by_a_chemical_is_blocked(
    client,
    seeded_chem_inventory_config,
    chem_super_user_headers,
    chem_storage_location_id,
):
    """`storage_condition_id` is also RESTRICT."""
    fate = client.post(
        "/chem_inventory/fates",
        headers=chem_super_user_headers,
        json={"name": f"Fate for sc test {id(client)}"},
    ).json()
    storage_condition = client.post(
        "/chem_inventory/storage-conditions",
        headers=chem_super_user_headers,
        json={"name": f"In-Use SC {id(client)}"},
    ).json()
    option = client.post(
        "/chem_inventory/storage-options",
        headers=chem_super_user_headers,
        json={"name": f"Option for sc test {id(client)}"},
    ).json()

    _create_chemical(
        client,
        chem_super_user_headers,
        storage_location_id=chem_storage_location_id,
        fate_id=fate["id"],
        storage_condition_id=storage_condition["id"],
        storage_option_ids=[option["id"]],
    )

    response = client.delete(
        f"/chem_inventory/storage-conditions/{storage_condition['id']}",
        headers=chem_super_user_headers,
    )
    assert response.status_code == 409, response.text


def test_deleting_a_receipt_condition_still_used_by_a_chemical_clears_it(
    client,
    seeded_chem_inventory_config,
    chem_super_user_headers,
    chem_storage_location_id,
):
    """`receipt_condition_id` is a SET NULL FK (models.py) — unlike fate and
    storage condition, deleting it succeeds and the chemical's reference is
    quietly cleared, matching Substance Tracker's own lookup-delete
    behaviour."""
    fate = client.post(
        "/chem_inventory/fates",
        headers=chem_super_user_headers,
        json={"name": f"Fate for rc test {id(client)}"},
    ).json()
    storage_condition = client.post(
        "/chem_inventory/storage-conditions",
        headers=chem_super_user_headers,
        json={"name": f"SC for rc test {id(client)}"},
    ).json()
    option = client.post(
        "/chem_inventory/storage-options",
        headers=chem_super_user_headers,
        json={"name": f"Option for rc test {id(client)}"},
    ).json()
    receipt_condition = client.post(
        "/chem_inventory/receipt-conditions",
        headers=chem_super_user_headers,
        json={"name": f"In-Use RC {id(client)}"},
    ).json()

    chemical = _create_chemical(
        client,
        chem_super_user_headers,
        storage_location_id=chem_storage_location_id,
        fate_id=fate["id"],
        storage_condition_id=storage_condition["id"],
        storage_option_ids=[option["id"]],
        receipt_condition_id=receipt_condition["id"],
    )
    assert chemical["receipt_condition_id"] == receipt_condition["id"]

    response = client.delete(
        f"/chem_inventory/receipt-conditions/{receipt_condition['id']}",
        headers=chem_super_user_headers,
    )
    assert response.status_code == 204, response.text

    refreshed = client.get(
        f"/chem_inventory/chemicals/{chemical['id']}", headers=chem_super_user_headers
    ).json()
    assert refreshed["receipt_condition_id"] is None


def test_deleting_a_container_still_used_by_a_chemical_clears_it(
    client,
    seeded_chem_inventory_config,
    chem_super_user_headers,
    chem_storage_location_id,
):
    """`container_id` is also SET NULL."""
    fate = client.post(
        "/chem_inventory/fates",
        headers=chem_super_user_headers,
        json={"name": f"Fate for container test {id(client)}"},
    ).json()
    storage_condition = client.post(
        "/chem_inventory/storage-conditions",
        headers=chem_super_user_headers,
        json={"name": f"SC for container test {id(client)}"},
    ).json()
    option = client.post(
        "/chem_inventory/storage-options",
        headers=chem_super_user_headers,
        json={"name": f"Option for container test {id(client)}"},
    ).json()
    container = client.post(
        "/chem_inventory/containers",
        headers=chem_super_user_headers,
        json={"name": f"In-Use Container {id(client)}"},
    ).json()

    chemical = _create_chemical(
        client,
        chem_super_user_headers,
        storage_location_id=chem_storage_location_id,
        fate_id=fate["id"],
        storage_condition_id=storage_condition["id"],
        storage_option_ids=[option["id"]],
        container_id=container["id"],
    )
    assert chemical["container_id"] == container["id"]

    response = client.delete(
        f"/chem_inventory/containers/{container['id']}", headers=chem_super_user_headers
    )
    assert response.status_code == 204, response.text

    refreshed = client.get(
        f"/chem_inventory/chemicals/{chemical['id']}", headers=chem_super_user_headers
    ).json()
    assert refreshed["container_id"] is None
