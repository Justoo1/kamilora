"""A reservation logs its booking terms — dates, staff, species — to Chatter,
with the species shown by name."""

from api.v1.chatter.models import Message, MessageType

from .conftest import _make_partner, _make_reservation, _make_species


def test_reservation_edit_tracks_booking_terms(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    species = _make_species(db, seeded_company, name="Sprague Dawley rat")

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        headers=facility_coordinator_headers,
        json={
            "checkout_date": "2026-01-09",
            "coordinator": "J. Mensah",
            "species_id": str(species.id),
        },
    )
    assert resp.status_code == 200, resp.text

    db.expire_all()
    messages = (
        db.query(Message)
        .filter(
            Message.res_model == "facility.reservation",
            Message.res_id == reservation.id,
            Message.message_type == MessageType.tracking,
        )
        .all()
    )
    values = {tv.field_name: tv for m in messages for tv in m.tracking_values}
    assert values["checkout_date"].old_value == "2026-01-05"
    assert values["checkout_date"].new_value == "2026-01-09"
    assert values["coordinator"].new_value == "J. Mensah"
    assert values["species_id"].field_label == "Species"
    assert values["species_id"].new_value == "Sprague Dawley rat"
