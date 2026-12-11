"""A chemical's Chatter thread.

Creation is not a column change, so the automatic ``__chatter_track__``
listener can't see it — without an explicit note the thread's first line
would be whatever gets edited later, with no record of when (or by whom) the
chemical was first booked in.
"""

from __future__ import annotations

from datetime import date

from .test_chemicals import _create


def _history(client, headers, chemical_id) -> str:
    response = client.get(
        f"/chatter/chem_chemical/{chemical_id}/messages?limit=200", headers=headers
    )
    assert response.status_code == 200, response.text
    return "\n".join(
        message["body"] for message in response.json() if message.get("body")
    )


def test_creating_a_chemical_is_recorded_with_its_date(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )

    text = _history(client, chem_manager_headers, chemical["id"])
    assert "created" in text.lower()
    assert chemical["chemical_number"] in text
    # The date is spelled out in the body itself — the message's own
    # timestamp is only ever shown relative ("3 days ago") in the UI, and a
    # printed or exported audit trail would otherwise lose it entirely.
    assert date.today().isoformat() in text


def _tracking_values(client, headers, chemical_id) -> list[dict]:
    response = client.get(
        f"/chatter/chem_chemical/{chemical_id}/messages?limit=200", headers=headers
    )
    assert response.status_code == 200, response.text
    return [
        tv for message in response.json() for tv in message.get("tracking_values", [])
    ]


def test_editing_a_plain_field_is_tracked_with_old_and_new_value(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    """Every column on `ChemicalUpdate` is listed in `Chemical.__chatter_track__`
    now, so an edit to an ordinary field — not just the four that used to be
    tracked — is picked up by the platform's own automatic listener."""
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )

    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"department": "Toxicology", "toxic": True},
    )
    assert response.status_code == 200, response.text

    values = _tracking_values(client, chem_manager_headers, chemical["id"])
    by_field = {tv["field_name"]: tv for tv in values}
    assert by_field["department"]["old_value"] in (None, "")
    assert by_field["department"]["new_value"] == "Toxicology"
    assert by_field["toxic"]["old_value"] == "No"
    assert by_field["toxic"]["new_value"] == "Yes"


def test_editing_a_lookup_field_names_the_referenced_row(
    client,
    seeded_chem_inventory_config,
    chem_super_user_headers,
    chem_storage_location_id,
):
    chemical = _create(
        client, chem_super_user_headers, storage_location_id=chem_storage_location_id
    )
    other_fate = client.post(
        "/chem_inventory/fates",
        headers=chem_super_user_headers,
        json={"name": f"Disposed-{chemical['chemical_number']}"},
    )
    assert other_fate.status_code == 201, other_fate.text
    other_fate_id = other_fate.json()["id"]

    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_super_user_headers,
        json={"fate_id": other_fate_id},
    )
    assert response.status_code == 200, response.text

    values = _tracking_values(client, chem_super_user_headers, chemical["id"])
    fate_change = next(tv for tv in values if tv["field_name"] == "fate_id")
    # A row's name, not its UUID.
    assert fate_change["new_value"] != other_fate_id
    assert fate_change["field_label"] == "Fate"


def test_changing_storage_options_is_logged_by_name(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    """The listener can't see a many-to-many collection, so `update_chemical`
    logs this one itself."""
    options = client.get(
        "/chem_inventory/storage-options", headers=chem_manager_headers
    ).json()
    assert len(options) >= 2, "seed_chem_inventory_for_company seeds 3 storage options"
    first_option, second_option = options[0], options[1]

    chemical = _create(
        client,
        chem_manager_headers,
        storage_location_id=chem_storage_location_id,
        storage_option_ids=[first_option["id"]],
    )

    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"storage_option_ids": [second_option["id"]]},
    )
    assert response.status_code == 200, response.text

    text = _history(client, chem_manager_headers, chemical["id"])
    assert "Storage Options updated" in text
    assert first_option["name"] in text
    assert second_option["name"] in text


def test_deleting_a_chemical_is_logged(
    client,
    db,
    seeded_chem_inventory_config,
    chem_manager_headers,
    chem_storage_location_id,
):
    from api.v1.chatter.models import Message

    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )

    response = client.delete(
        f"/chem_inventory/chemicals/{chemical['id']}", headers=chem_manager_headers
    )
    assert response.status_code == 204, response.text

    # The chemical itself is gone, so its own thread 404s through the normal
    # Chatter read endpoint now (`chatter/services.py::require_record` checks
    # the record exists before listing messages for it, for every module) --
    # the deletion note is only reachable by querying chatter_messages
    # directly, which is still enough to account for the record afterwards.
    deletion_note = (
        db.query(Message)
        .filter(
            Message.res_model == "chem_chemical",
            Message.res_id == chemical["id"],
            Message.body.ilike("%deleted%"),
        )
        .first()
    )
    assert deletion_note is not None
    assert chemical["chemical_number"] in deletion_note.body
