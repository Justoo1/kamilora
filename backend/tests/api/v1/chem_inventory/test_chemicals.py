"""The chemical register itself: creation, numbering, barcode, update,
archive/unarchive, deletion, and the register's own listing/search.
"""

from __future__ import annotations

import re

NUMBER_RE = re.compile(r"^C(\d{6}) - (\d{2})$")


def _pick(client, headers, path: str) -> str:
    """The id of whichever seeded row comes back first for a lookup list —
    the exact value never matters to these tests, only that it belongs to
    its own list."""
    rows = client.get(f"/chem_inventory/{path}", headers=headers).json()
    assert rows, f"seed_chem_inventory_for_company should have populated {path}"
    return rows[0]["id"]


def _create(client, headers, *, storage_location_id, **overrides):
    payload = {
        "name": "Acetone",
        "fate_id": _pick(client, headers, "fates"),
        "storage_condition_id": _pick(client, headers, "storage-conditions"),
        "storage_location_id": storage_location_id,
        "storage_option_ids": [_pick(client, headers, "storage-options")],
        **overrides,
    }
    response = client.post("/chem_inventory/chemicals", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# ── Required fields on create ──────────────────────────────────────────────────


def test_create_requires_storage_condition_storage_location_and_options(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    fate_id = _pick(client, chem_manager_headers, "fates")
    storage_condition_id = _pick(client, chem_manager_headers, "storage-conditions")
    option_id = _pick(client, chem_manager_headers, "storage-options")

    full_payload = {
        "name": "Acetone",
        "fate_id": fate_id,
        "storage_condition_id": storage_condition_id,
        "storage_location_id": chem_storage_location_id,
        "storage_option_ids": [option_id],
    }

    for missing_field in (
        "storage_condition_id",
        "storage_location_id",
        "storage_option_ids",
    ):
        payload = {k: v for k, v in full_payload.items() if k != missing_field}
        response = client.post(
            "/chem_inventory/chemicals", headers=chem_manager_headers, json=payload
        )
        assert response.status_code == 422, (missing_field, response.text)

    # An explicit empty list for storage_option_ids is just as missing as
    # omitting the key.
    empty_options = {**full_payload, "storage_option_ids": []}
    response = client.post(
        "/chem_inventory/chemicals", headers=chem_manager_headers, json=empty_options
    )
    assert response.status_code == 422, response.text

    # All fields present succeeds.
    ok = client.post(
        "/chem_inventory/chemicals", headers=chem_manager_headers, json=full_payload
    )
    assert ok.status_code == 201, ok.text


def test_fate_is_optional_on_create(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    storage_condition_id = _pick(client, chem_manager_headers, "storage-conditions")
    option_id = _pick(client, chem_manager_headers, "storage-options")

    response = client.post(
        "/chem_inventory/chemicals",
        headers=chem_manager_headers,
        json={
            "name": "Acetone",
            "storage_condition_id": storage_condition_id,
            "storage_location_id": chem_storage_location_id,
            "storage_option_ids": [option_id],
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["fate_id"] is None


def test_create_requires_a_name(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    response = client.post(
        "/chem_inventory/chemicals",
        headers=chem_manager_headers,
        json={
            "fate_id": _pick(client, chem_manager_headers, "fates"),
            "storage_condition_id": _pick(
                client, chem_manager_headers, "storage-conditions"
            ),
            "storage_location_id": chem_storage_location_id,
            "storage_option_ids": [
                _pick(client, chem_manager_headers, "storage-options")
            ],
        },
    )
    assert response.status_code == 422, response.text


def test_amount_unit_points_at_the_real_uom_table_not_the_local_pick_list(
    client,
    db,
    seeded_chem_inventory_config,
    chem_manager_headers,
    chem_storage_location_id,
):
    """`amount_received_unit_id`/`chemical_and_container_weight_unit_id` FK
    into `products.uoms` now (CLAUDE.md's `chem_inventory` dependency notes)
    -- a real UoM id is accepted, and the OLD local `st_reference_value` id
    for the same label is refused as not found, proving the FK boundary
    actually moved."""
    from api.v1.products.models import UoM
    from api.v1.substance_tracker.models import ReferenceDomain, SubstanceReferenceValue

    real_uom = (
        db.query(UoM)
        .filter(UoM.company_id == seeded_chem_inventory_config.id, UoM.name == "g")
        .first()
    )
    assert real_uom is not None, "products' own seed should have created a 'g' UoM"

    old_style = (
        db.query(SubstanceReferenceValue)
        .filter(
            SubstanceReferenceValue.company_id == seeded_chem_inventory_config.id,
            SubstanceReferenceValue.domain == ReferenceDomain.unit.value,
            SubstanceReferenceValue.code == "g",
        )
        .first()
    )
    assert old_style is not None
    assert str(real_uom.id) != str(old_style.id)

    accepted = _create(
        client,
        chem_manager_headers,
        storage_location_id=chem_storage_location_id,
        amount_received_unit_id=str(real_uom.id),
    )
    assert accepted["amount_received_unit_id"] == str(real_uom.id)

    refused = client.post(
        "/chem_inventory/chemicals",
        headers=chem_manager_headers,
        json={
            "name": "Toluene",
            "fate_id": _pick(client, chem_manager_headers, "fates"),
            "storage_condition_id": _pick(
                client, chem_manager_headers, "storage-conditions"
            ),
            "storage_location_id": chem_storage_location_id,
            "storage_option_ids": [
                _pick(client, chem_manager_headers, "storage-options")
            ],
            "amount_received_unit_id": str(old_style.id),
        },
    )
    assert refused.status_code == 404, refused.text


# ── Chemical number ──────────────────────────────────────────────────────────


def test_chemical_number_format_and_uniqueness(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    """``C{YYMMDD} - {NN}`` — a true per-company, per-day counter
    (``ChemNumberCounter``), not a same-day row count compared against
    ``datetime.now()`` the way the legacy Odoo numbering worked."""
    numbers = [
        _create(
            client, chem_manager_headers, storage_location_id=chem_storage_location_id
        )["chemical_number"]
        for _ in range(5)
    ]

    assert len(set(numbers)) == 5, numbers
    matches = [NUMBER_RE.match(n) for n in numbers]
    assert all(matches), numbers

    days = {m.group(1) for m in matches}
    assert len(days) == 1, "all five were created today — same day stamp expected"

    suffixes = sorted(int(m.group(2)) for m in matches)
    # Drawn back-to-back with nothing else touching this company's counter in
    # between, five consecutive draws from a locked per-day counter must be
    # consecutive integers.
    assert suffixes == list(range(suffixes[0], suffixes[0] + 5))


# ── Barcode ──────────────────────────────────────────────────────────────────


def test_barcode_is_auto_generated_and_unique(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    barcodes = [
        _create(
            client, chem_manager_headers, storage_location_id=chem_storage_location_id
        )["barcode"]
        for _ in range(5)
    ]
    assert len(set(barcodes)) == 5
    assert all(barcodes)


def test_a_caller_chosen_barcode_is_honored(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client,
        chem_manager_headers,
        storage_location_id=chem_storage_location_id,
        barcode="CHEM-CUSTOM-0001",
    )
    assert chemical["barcode"] == "CHEM-CUSTOM-0001"


def test_a_duplicate_caller_chosen_barcode_is_refused_on_create(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    _create(
        client,
        chem_manager_headers,
        storage_location_id=chem_storage_location_id,
        barcode="CHEM-CUSTOM-0002",
    )
    fate_id = _pick(client, chem_manager_headers, "fates")
    storage_condition_id = _pick(client, chem_manager_headers, "storage-conditions")
    option_id = _pick(client, chem_manager_headers, "storage-options")

    response = client.post(
        "/chem_inventory/chemicals",
        headers=chem_manager_headers,
        json={
            "name": "Benzene",
            "fate_id": fate_id,
            "storage_condition_id": storage_condition_id,
            "storage_location_id": chem_storage_location_id,
            "storage_option_ids": [option_id],
            "barcode": "CHEM-CUSTOM-0002",
        },
    )
    assert response.status_code == 409, response.text


# ── Update ────────────────────────────────────────────────────────────────────


def test_update_cannot_null_the_required_fk_fields(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    for field in ("storage_condition_id", "storage_location_id"):
        response = client.patch(
            f"/chem_inventory/chemicals/{chemical['id']}",
            headers=chem_manager_headers,
            json={field: None},
        )
        assert response.status_code == 422, (field, response.text)


def test_update_can_null_fate(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    assert chemical["fate_id"] is not None

    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"fate_id": None},
    )
    assert response.status_code == 200, response.text
    assert response.json()["fate_id"] is None


def test_update_cannot_send_an_empty_storage_option_list(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"storage_option_ids": []},
    )
    assert response.status_code == 422, response.text


def test_update_may_omit_required_fields_entirely_and_leave_them_unchanged(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"department": "QC Lab"},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["department"] == "QC Lab"
    assert updated["fate_id"] == chemical["fate_id"]
    assert updated["storage_condition_id"] == chemical["storage_condition_id"]
    assert updated["storage_location_id"] == chemical["storage_location_id"]
    assert set(updated["storage_option_ids"]) == set(chemical["storage_option_ids"])


def test_update_rejects_a_stale_expected_version(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"department": "Toxicology", "expected_version": chemical["version"] + 1},
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "chemical.version_conflict"


def test_update_accepts_a_correct_expected_version(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"department": "Toxicology", "expected_version": chemical["version"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["version"] == chemical["version"] + 1


def test_a_duplicate_caller_chosen_barcode_is_refused_on_update(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    other = _create(
        client,
        chem_manager_headers,
        storage_location_id=chem_storage_location_id,
        barcode="CHEM-TAKEN-0001",
    )
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"barcode": other["barcode"]},
    )
    assert response.status_code == 409, response.text


def test_changing_the_barcode_to_blank_is_refused(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"barcode": "   "},
    )
    assert response.status_code == 422, response.text


# ── Archive / unarchive ────────────────────────────────────────────────────────


def test_archive_then_unarchive_round_trips(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )

    archived = client.post(
        f"/chem_inventory/chemicals/{chemical['id']}/archive",
        headers=chem_manager_headers,
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["active"] is False

    unarchived = client.post(
        f"/chem_inventory/chemicals/{chemical['id']}/unarchive",
        headers=chem_manager_headers,
    )
    assert unarchived.status_code == 200, unarchived.text
    assert unarchived.json()["active"] is True


def test_archive_rides_on_update_not_a_separate_verb(
    client, seeded_chem_inventory_config, chem_user_headers, chem_storage_location_id
):
    """A plain User (read/create/update, no delete) can archive and
    unarchive — controllers.py is explicit that Odoo gates this toggle to no
    group at all, so it shares `update` rather than getting its own verb."""
    chemical = _create(
        client, chem_user_headers, storage_location_id=chem_storage_location_id
    )

    archived = client.post(
        f"/chem_inventory/chemicals/{chemical['id']}/archive", headers=chem_user_headers
    )
    assert archived.status_code == 200, archived.text

    unarchived = client.post(
        f"/chem_inventory/chemicals/{chemical['id']}/unarchive",
        headers=chem_user_headers,
    )
    assert unarchived.status_code == 200, unarchived.text


# ── Delete / bulk delete ────────────────────────────────────────────────────────


def test_delete_requires_manager_a_plain_user_is_denied(
    client,
    seeded_chem_inventory_config,
    chem_manager_headers,
    chem_user_headers,
    chem_storage_location_id,
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    denied = client.delete(
        f"/chem_inventory/chemicals/{chemical['id']}", headers=chem_user_headers
    )
    assert denied.status_code == 403, denied.text

    allowed = client.delete(
        f"/chem_inventory/chemicals/{chemical['id']}", headers=chem_manager_headers
    )
    assert allowed.status_code == 204, allowed.text


def test_bulk_delete_requires_manager_a_plain_user_is_denied(
    client,
    seeded_chem_inventory_config,
    chem_manager_headers,
    chem_user_headers,
    chem_storage_location_id,
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.post(
        "/chem_inventory/chemicals/bulk-delete",
        headers=chem_user_headers,
        json={"ids": [chemical["id"]]},
    )
    assert response.status_code == 403, response.text


def test_bulk_delete_removes_every_selected_row(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    a = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    b = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )

    response = client.post(
        "/chem_inventory/chemicals/bulk-delete",
        headers=chem_manager_headers,
        json={"ids": [a["id"], b["id"]]},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"deleted": 2}

    for chemical_id in (a["id"], b["id"]):
        assert (
            client.get(
                f"/chem_inventory/chemicals/{chemical_id}", headers=chem_manager_headers
            ).status_code
            == 404
        )


def test_bulk_delete_is_all_or_nothing_on_an_unknown_id(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    a = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.post(
        "/chem_inventory/chemicals/bulk-delete",
        headers=chem_manager_headers,
        json={"ids": [a["id"], "00000000-0000-0000-0000-000000000000"]},
    )
    assert response.status_code == 404, response.text
    # Nothing was deleted, including the valid id.
    assert (
        client.get(
            f"/chem_inventory/chemicals/{a['id']}", headers=chem_manager_headers
        ).status_code
        == 200
    )


# ── Listing / search ─────────────────────────────────────────────────────────


def test_list_is_paginated(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    _create(client, chem_manager_headers, storage_location_id=chem_storage_location_id)
    response = client.get("/chem_inventory/chemicals", headers=chem_manager_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(("items", "total", "page", "size")).issubset(body.keys())
    assert isinstance(body["items"], list)
    assert body["total"] >= 1


def test_active_filter_narrows_true_or_false_and_omitted_shows_both(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    """Filtered by a unique name rather than scanning a page of the whole
    register — the shared test tenant accumulates chemicals across every
    test in this module, so asserting against an unbounded page risks the
    one this test cares about falling off the end.

    ``active`` left off the query string means no filter — both rows come
    back. Hiding archived rows by default is the frontend's own choice (its
    "Active only" view sends ``active=true`` explicitly), not something the
    bare endpoint decides on the caller's behalf — a caller that wants
    "both" has no value it could otherwise send for that.
    """
    chemical = _create(
        client,
        chem_manager_headers,
        storage_location_id=chem_storage_location_id,
        name="Archive Filter Probe Chemical",
    )
    client.post(
        f"/chem_inventory/chemicals/{chemical['id']}/archive",
        headers=chem_manager_headers,
    )

    def ids(qs: str) -> set[str]:
        return {
            r["id"]
            for r in client.get(
                f"/chem_inventory/chemicals?q=Archive+Filter+Probe{qs}",
                headers=chem_manager_headers,
            ).json()["items"]
        }

    assert chemical["id"] not in ids("&active=true")
    assert chemical["id"] in ids("&active=false")
    assert chemical["id"] in ids("")


def test_list_filters_by_q_against_name_number_and_barcode(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client,
        chem_manager_headers,
        storage_location_id=chem_storage_location_id,
        name="Unobtainium Chloride",
        barcode="CHEM-SEARCHME-0001",
    )

    by_name = client.get(
        "/chem_inventory/chemicals?q=Unobtainium", headers=chem_manager_headers
    ).json()["items"]
    assert any(r["id"] == chemical["id"] for r in by_name)

    by_number = client.get(
        f"/chem_inventory/chemicals?q={chemical['chemical_number'][:6]}",
        headers=chem_manager_headers,
    ).json()["items"]
    assert any(r["id"] == chemical["id"] for r in by_number)

    by_barcode = client.get(
        "/chem_inventory/chemicals?q=SEARCHME", headers=chem_manager_headers
    ).json()["items"]
    assert any(r["id"] == chemical["id"] for r in by_barcode)


# ── Sorting ───────────────────────────────────────────────────────────────────


def _sorted_names(client, headers, *, sort: str) -> list[str]:
    """Names, in response order, restricted to this test's own probe rows —
    the shared tenant's register carries chemicals from every other test in
    this module, so sorting the whole thing would make the assertion depend
    on what else happened to run first."""
    items = client.get(
        f"/chem_inventory/chemicals?q=Sort+Probe&sort={sort}&size=50",
        headers=headers,
    ).json()["items"]
    return [r["name"] for r in items]


def test_sort_by_name_ascending_and_descending(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    for name in ("Sort Probe Charlie", "Sort Probe Alpha", "Sort Probe Bravo"):
        _create(
            client,
            chem_manager_headers,
            storage_location_id=chem_storage_location_id,
            name=name,
        )

    assert _sorted_names(client, chem_manager_headers, sort="name") == [
        "Sort Probe Alpha",
        "Sort Probe Bravo",
        "Sort Probe Charlie",
    ]
    assert _sorted_names(client, chem_manager_headers, sort="-name") == [
        "Sort Probe Charlie",
        "Sort Probe Bravo",
        "Sort Probe Alpha",
    ]


def test_sort_by_department(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    _create(
        client,
        chem_manager_headers,
        storage_location_id=chem_storage_location_id,
        name="Sort Probe Dept Z",
        department="Zoology",
    )
    _create(
        client,
        chem_manager_headers,
        storage_location_id=chem_storage_location_id,
        name="Sort Probe Dept A",
        department="Analytical",
    )

    items = client.get(
        "/chem_inventory/chemicals?q=Sort+Probe+Dept&sort=department&size=50",
        headers=chem_manager_headers,
    ).json()["items"]
    departments = [r["department"] for r in items]
    assert departments == sorted(departments)


def test_an_unrecognized_sort_key_falls_back_to_the_default_instead_of_erroring(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    _create(client, chem_manager_headers, storage_location_id=chem_storage_location_id)
    response = client.get(
        "/chem_inventory/chemicals?sort=not_a_real_column", headers=chem_manager_headers
    )
    assert response.status_code == 200, response.text


# ── Permissions ───────────────────────────────────────────────────────────────


def test_outsider_is_denied_on_every_chemical_route(
    client,
    seeded_chem_inventory_config,
    chem_outsider_headers,
    chem_manager_headers,
    chem_storage_location_id,
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )

    assert (
        client.get(
            "/chem_inventory/chemicals", headers=chem_outsider_headers
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/chem_inventory/chemicals/{chemical['id']}", headers=chem_outsider_headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/chem_inventory/chemicals",
            headers=chem_outsider_headers,
            json={"name": "X"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/chem_inventory/chemicals/{chemical['id']}",
            headers=chem_outsider_headers,
            json={"department": "Nope"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/chem_inventory/chemicals/{chemical['id']}", headers=chem_outsider_headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/chem_inventory/chemicals/{chemical['id']}/archive",
            headers=chem_outsider_headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/chem_inventory/chemicals/bulk-delete",
            headers=chem_outsider_headers,
            json={"ids": [chemical["id"]]},
        ).status_code
        == 403
    )
