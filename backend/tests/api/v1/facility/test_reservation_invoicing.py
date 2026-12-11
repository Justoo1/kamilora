"""Reservation → Invoice (Accounting integration, ERP-507)."""

from .conftest import (
    _make_account,
    _make_journal,
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_reservation_service_link,
    _make_room,
    _make_room_type,
    _make_service,
)


def _confirm(client, headers, reservation_id):
    client.post(
        f"/facility/reservations/{reservation_id}/set-tentative", headers=headers
    )
    return client.post(
        f"/facility/reservations/{reservation_id}/confirm", headers=headers
    )


def _invoice_payload(journal_id, account_id, **overrides):
    payload = {
        "journal_id": str(journal_id),
        "account_id": str(account_id),
        "invoice_date": "2026-06-10",
    }
    payload.update(overrides)
    return payload


def test_generate_invoice_from_confirmed_reservation(
    client,
    db,
    seeded_company,
    facility_coordinator_headers,
    facility_manager_headers,
    facility_accountant_headers,
):
    partner = _make_partner(db, seeded_company)
    room_type = _make_room_type(db, seeded_company, default_rate="150.00")
    room = _make_room(db, seeded_company, room_type=room_type)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date="2026-06-01",
        checkout_date="2026-06-03",
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation,
        room,
        check_in="2026-06-01",
        check_out="2026-06-03",
    )
    assert (
        _confirm(client, facility_coordinator_headers, reservation.id).status_code
        == 200
    )

    journal = _make_journal(db, seeded_company)
    account = _make_account(db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/generate-invoice",
        json=_invoice_payload(journal.id, account.id),
        headers=facility_accountant_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["invoice_id"] is not None
    assert body["invoice_number"] is not None
    assert body["invoice_status"] == "draft"


def test_generate_invoice_from_done_reservation(
    client,
    db,
    seeded_company,
    facility_coordinator_headers,
    facility_manager_headers,
    facility_accountant_headers,
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)
    _confirm(client, facility_coordinator_headers, reservation.id)
    client.post(
        f"/facility/reservations/{reservation.id}/complete",
        headers=facility_coordinator_headers,
    )

    journal = _make_journal(db, seeded_company)
    account = _make_account(db, seeded_company)
    resp = client.post(
        f"/facility/reservations/{reservation.id}/generate-invoice",
        json=_invoice_payload(journal.id, account.id),
        headers=facility_accountant_headers,
    )
    assert resp.status_code == 201, resp.text


def test_generate_invoice_rejected_from_draft(
    client, db, seeded_company, facility_manager_headers, facility_accountant_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    journal = _make_journal(db, seeded_company)
    account = _make_account(db, seeded_company)
    resp = client.post(
        f"/facility/reservations/{reservation.id}/generate-invoice",
        json=_invoice_payload(journal.id, account.id),
        headers=facility_accountant_headers,
    )
    assert resp.status_code == 409, resp.text


def test_generate_invoice_rejected_when_already_invoiced(
    client,
    db,
    seeded_company,
    facility_coordinator_headers,
    facility_manager_headers,
    facility_accountant_headers,
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)
    _confirm(client, facility_coordinator_headers, reservation.id)

    journal = _make_journal(db, seeded_company)
    account = _make_account(db, seeded_company)
    payload = _invoice_payload(journal.id, account.id)

    first = client.post(
        f"/facility/reservations/{reservation.id}/generate-invoice",
        json=payload,
        headers=facility_accountant_headers,
    )
    assert first.status_code == 201, first.text

    second = client.post(
        f"/facility/reservations/{reservation.id}/generate-invoice",
        json=payload,
        headers=facility_accountant_headers,
    )
    assert second.status_code == 409, second.text


def test_generate_invoice_with_no_default_rate_uses_zero_price(
    client,
    db,
    seeded_company,
    facility_coordinator_headers,
    facility_manager_headers,
    facility_accountant_headers,
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)  # no room_type -> default_rate is None
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)
    _confirm(client, facility_coordinator_headers, reservation.id)

    journal = _make_journal(db, seeded_company)
    account = _make_account(db, seeded_company)
    resp = client.post(
        f"/facility/reservations/{reservation.id}/generate-invoice",
        json=_invoice_payload(journal.id, account.id),
        headers=facility_accountant_headers,
    )
    assert resp.status_code == 201, resp.text


def test_attached_service_produces_extra_invoice_line(
    client,
    db,
    seeded_company,
    facility_coordinator_headers,
    facility_manager_headers,
    facility_accountant_headers,
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)
    service = _make_service(db, seeded_company, price="25.00")
    _make_reservation_service_link(db, seeded_company, reservation, service, quantity=2)
    _confirm(client, facility_coordinator_headers, reservation.id)

    journal = _make_journal(db, seeded_company)
    account = _make_account(db, seeded_company)
    resp = client.post(
        f"/facility/reservations/{reservation.id}/generate-invoice",
        json=_invoice_payload(journal.id, account.id),
        headers=facility_accountant_headers,
    )
    assert resp.status_code == 201, resp.text

    from api.v1.accounting.models import InvoiceLine

    lines = (
        db.query(InvoiceLine)
        .filter(InvoiceLine.invoice_id == resp.json()["invoice_id"])
        .all()
    )
    assert len(lines) == 2  # one room line + one service line


def test_generate_invoice_permission_gating(
    client,
    db,
    seeded_company,
    facility_coordinator_headers,
    facility_manager_headers,
    facility_admin_headers,
    facility_accountant_headers,
):
    """Only accountants invoice: no Facility role grants it on its own, not
    even Facility Manager/Admin — Accounting's create right does."""
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)
    _confirm(client, facility_coordinator_headers, reservation.id)

    journal = _make_journal(db, seeded_company)
    account = _make_account(db, seeded_company)

    for headers in (
        facility_coordinator_headers,
        facility_manager_headers,
        facility_admin_headers,
    ):
        resp = client.post(
            f"/facility/reservations/{reservation.id}/generate-invoice",
            json=_invoice_payload(journal.id, account.id),
            headers=headers,
        )
        assert resp.status_code == 403, resp.text

    resp = client.post(
        f"/facility/reservations/{reservation.id}/generate-invoice",
        json=_invoice_payload(journal.id, account.id),
        headers=facility_accountant_headers,
    )
    assert resp.status_code == 201, resp.text
