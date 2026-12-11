"""The "Is Study Related" toggle — legacy Odoo's `is_study`, simplified.

is_study_related=True  → partner_id + study_number + study_type all required
is_study_related=False → none_study_number required; the three above optional

Requiredness is conditional, so it is enforced in the service layer against the
values about to be persisted — for a PATCH that means the *merged* state (the
stored row overlaid with the patch), not the patch body on its own.
"""

from .conftest import (
    _make_account,
    _make_journal,
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _required_reservation_fields,
)


def _payload(**overrides):
    payload = {
        "checkin_date": "2026-06-01",
        "checkout_date": "2026-06-05",
        "lines": [
            {
                "room_id": None,  # filled by the caller
                "check_in": "2026-06-01",
                "check_out": "2026-06-05",
            }
        ],
    }
    payload.update(overrides)
    return payload


def _create(client, headers, room, **overrides):
    payload = {**_required_reservation_fields(room), **_payload(**overrides)}
    payload["lines"][0]["room_id"] = str(room.id)
    return client.post("/facility/reservations", json=payload, headers=headers)


# ── create: is_study_related=True (the default) ────────────────────────────────


def test_create_study_related_happy_path_defaults_the_flag_true(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = _create(
        client,
        facility_coordinator_headers,
        room,
        partner_id=str(partner.id),
        study_number="STU-100",
        study_type="in_life",
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    # Omitted from the payload entirely — the default is study-related.
    assert body["is_study_related"] is True
    assert body["none_study_number"] is None


def test_create_study_related_without_partner_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    room = _make_room(db, seeded_company)
    resp = _create(
        client,
        facility_coordinator_headers,
        room,
        is_study_related=True,
        study_number="STU-101",
        study_type="in_life",
    )
    assert resp.status_code == 422, resp.text
    assert "partner_id" in resp.json()["message"]


def test_create_study_related_without_study_number_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = _create(
        client,
        facility_coordinator_headers,
        room,
        partner_id=str(partner.id),
        is_study_related=True,
        study_type="in_life",
    )
    assert resp.status_code == 422, resp.text
    assert "study_number" in resp.json()["message"]


def test_create_study_related_with_blank_study_number_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    """Whitespace is not a study number."""
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = _create(
        client,
        facility_coordinator_headers,
        room,
        partner_id=str(partner.id),
        is_study_related=True,
        study_number="   ",
        study_type="in_life",
    )
    assert resp.status_code == 422, resp.text
    assert "study_number" in resp.json()["message"]


def test_create_study_related_without_study_type_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = _create(
        client,
        facility_coordinator_headers,
        room,
        partner_id=str(partner.id),
        is_study_related=True,
        study_number="STU-102",
    )
    assert resp.status_code == 422, resp.text
    assert "study_type" in resp.json()["message"]


# ── create: is_study_related=False ────────────────────────────────────────────


def test_create_non_study_related_without_reference_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = _create(
        client,
        facility_coordinator_headers,
        room,
        partner_id=str(partner.id),
        is_study_related=False,
    )
    assert resp.status_code == 422, resp.text
    assert "none_study_number" in resp.json()["message"]


def test_create_non_study_related_without_partner_succeeds(
    client, db, seeded_company, facility_coordinator_headers
):
    """The whole point of the toggle: no sponsor, no study number, no type."""
    room = _make_room(db, seeded_company)
    resp = _create(
        client,
        facility_coordinator_headers,
        room,
        is_study_related=False,
        none_study_number="REF-2026-014",
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["is_study_related"] is False
    assert body["partner_id"] is None
    assert body["none_study_number"] == "REF-2026-014"
    assert body["study_number"] is None
    assert body["study_type"] is None


def test_non_study_related_reservation_lists_with_no_sponsor(
    client, db, seeded_company, facility_coordinator_headers
):
    """ReservationListItem.partner_id is nullable and partner_name falls back to
    the empty string — the list must not 500 on a sponsor-less row."""
    room = _make_room(db, seeded_company)
    created = _create(
        client,
        facility_coordinator_headers,
        room,
        is_study_related=False,
        none_study_number="REF-LIST",
    )
    assert created.status_code == 201, created.text

    resp = client.get(
        f"/facility/reservations?room_id={room.id}",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    item = next(i for i in resp.json()["items"] if i["id"] == created.json()["id"])
    assert item["partner_id"] is None
    assert item["partner_name"] == ""


def test_create_non_study_related_keeps_a_supplied_sponsor(
    client, db, seeded_company, facility_coordinator_headers
):
    """Sponsor/study fields are *optional* when not study-related, not forbidden
    — anything sent is stored as-is, never implicitly nulled."""
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = _create(
        client,
        facility_coordinator_headers,
        room,
        partner_id=str(partner.id),
        is_study_related=False,
        none_study_number="REF-2026-015",
        study_number="STU-KEPT",
        study_type="histo",
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["partner_id"] == str(partner.id)
    assert body["study_number"] == "STU-KEPT"
    assert body["study_type"] == "histo"


# ── update: validated against the merged state ────────────────────────────────


def test_patch_flag_to_false_with_a_reference_succeeds(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db, seeded_company, partner, study_number="STU-200", study_type="in_life"
    )
    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"is_study_related": False, "none_study_number": "REF-200"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["is_study_related"] is False
    # No forced clearing — the sponsor and study fields stay on record.
    assert body["partner_id"] == str(partner.id)
    assert body["study_number"] == "STU-200"


def test_patch_flag_to_false_alone_succeeds_when_reference_already_stored(
    client, db, seeded_company, facility_coordinator_headers
):
    """The merged state is what matters: none_study_number is absent from the
    patch but already on the row, so the flip needs nothing else."""
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        study_number="STU-201",
        study_type="in_life",
        none_study_number="REF-201",
    )
    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"is_study_related": False},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_study_related"] is False


def test_patch_flag_to_false_alone_rejected_without_a_stored_reference(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db, seeded_company, partner, study_number="STU-202", study_type="in_life"
    )
    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"is_study_related": False},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "none_study_number" in resp.json()["message"]


def test_patch_flag_to_true_rejected_when_row_has_no_study_type(
    client, db, seeded_company, facility_coordinator_headers
):
    """A schema validator could not catch this — study_type is not in the patch
    body at all, only on the stored row."""
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        is_study_related=False,
        none_study_number="REF-203",
        study_number="STU-203",
    )
    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"is_study_related": True},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "study_type" in resp.json()["message"]
    assert "study_number" not in resp.json()["message"]


def test_patch_flag_to_true_succeeds_when_patch_completes_the_study_fields(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        is_study_related=False,
        none_study_number="REF-204",
    )
    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={
            "is_study_related": True,
            "study_number": "STU-204",
            "study_type": "histo",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["is_study_related"] is True
    assert body["study_number"] == "STU-204"


def test_patch_cannot_clear_the_sponsor_of_a_study_related_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    """is_study_related is not in the patch body — the stored true is what makes
    partner_id mandatory here."""
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db, seeded_company, partner, study_number="STU-205", study_type="in_life"
    )
    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"partner_id": None},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "partner_id" in resp.json()["message"]


def test_patch_can_clear_the_sponsor_of_a_non_study_related_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        is_study_related=False,
        none_study_number="REF-206",
    )
    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"partner_id": None},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["partner_id"] is None


def test_patch_of_an_unrelated_field_skips_the_study_check(
    client, db, seeded_company, facility_coordinator_headers
):
    """A reservation predating the toggle (study-related, no study_number) must
    stay editable in every respect the toggle does not govern — the check only
    runs for patches that actually touch a conditional field."""
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    assert reservation.study_number is None

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"notes": "Rebooked by phone"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["notes"] == "Rebooked by phone"


# ── invoicing needs a bill-to party ───────────────────────────────────────────


def test_generate_invoice_without_a_sponsor_rejected(
    client, db, seeded_company, facility_manager_headers, facility_accountant_headers
):
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        _make_partner(db, seeded_company),
        state="confirm",
        is_study_related=False,
        none_study_number="REF-INV",
    )
    _make_reservation_line(db, seeded_company, reservation, room)
    reservation.partner_id = None
    db.commit()

    journal = _make_journal(db, seeded_company)
    account = _make_account(db, seeded_company)
    resp = client.post(
        f"/facility/reservations/{reservation.id}/generate-invoice",
        json={
            "journal_id": str(journal.id),
            "account_id": str(account.id),
            "invoice_date": "2026-06-10",
        },
        headers=facility_accountant_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "sponsor" in resp.json()["message"].lower()
