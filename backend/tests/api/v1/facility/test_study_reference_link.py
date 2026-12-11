"""Study Radar linkage — FacilityReservation.study_reference_id is a real FK
into sr_study (facility/models.py), validated the same way species_id is
(services._validate_study_reference_id), and the reservation form's study
picker (GET /facility/reservations/studies) never requires a study_radar
permission — only facility:read, mirroring substance_tracker's one-way
dependency on Study Radar.
"""

import uuid

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_room,
    _required_reservation_fields,
)


def _make_study(db, company, **overrides):
    from api.v1.study_radar.models import Study

    defaults = {"title": f"Study {uuid.uuid4().hex[:6]}"}
    defaults.update(overrides)
    study = Study(company_id=company.id, **defaults)
    db.add(study)
    db.commit()
    db.refresh(study)
    return study


def _payload(room, **overrides):
    payload = {
        **_required_reservation_fields(room),
        "checkin_date": "2026-06-01",
        "checkout_date": "2026-06-05",
        "is_study_related": True,
        "study_type": "in_life",
        "lines": [
            {
                "room_id": str(room.id),
                "check_in": "2026-06-01",
                "check_out": "2026-06-05",
            }
        ],
    }
    payload.update(overrides)
    return payload


# ── create/update validate study_reference_id ───────────────────────────────


def test_create_with_a_real_study_reference_round_trips(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    study = _make_study(db, seeded_company)
    resp = client.post(
        "/facility/reservations",
        json=_payload(
            room,
            partner_id=str(partner.id),
            study_number="STU-300",
            study_reference_id=str(study.id),
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["study_reference_id"] == str(study.id)
    assert body["study_title"] == study.title


def test_create_with_an_unknown_study_reference_is_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = client.post(
        "/facility/reservations",
        json=_payload(
            room,
            partner_id=str(partner.id),
            study_number="STU-301",
            study_reference_id=str(uuid.uuid4()),
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "study_reference_id" in resp.json()["message"]


def test_create_with_another_companys_study_reference_is_rejected(
    client, db, seeded_company, fresh_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    foreign_study = _make_study(db, fresh_company)
    resp = client.post(
        "/facility/reservations",
        json=_payload(
            room,
            partner_id=str(partner.id),
            study_number="STU-302",
            study_reference_id=str(foreign_study.id),
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "study_reference_id" in resp.json()["message"]


def test_update_with_an_unknown_study_reference_is_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db, seeded_company, partner, study_number="STU-303", study_type="in_life"
    )
    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"study_reference_id": str(uuid.uuid4())},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "study_reference_id" in resp.json()["message"]


def test_deleting_the_referenced_study_sets_the_reservation_column_null(
    client, db, seeded_company, facility_coordinator_headers
):
    """ON DELETE SET NULL: a booking record must outlive a deleted study."""
    partner = _make_partner(db, seeded_company)
    study = _make_study(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        study_number="STU-304",
        study_type="in_life",
        study_reference_id=study.id,
    )

    from api.v1.study_radar.models import Study

    db.query(Study).filter(Study.id == study.id).delete()
    db.commit()
    db.refresh(reservation)
    assert reservation.study_reference_id is None

    resp = client.get(
        f"/facility/reservations/{reservation.id}", headers=facility_coordinator_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["study_reference_id"] is None


# ── study picker: no study_radar permission required ────────────────────────


def test_study_search_matches_by_title_and_needs_no_study_radar_permission(
    client, db, seeded_company, facility_user_headers
):
    """facility_user_headers holds ONLY facility's "read" verb -- no
    study_radar group at all. The picker must still work for them."""
    study = _make_study(db, seeded_company, title="Acute Oral Toxicity in Rats")
    resp = client.get(
        "/facility/reservations/studies",
        params={"q": "Acute Oral"},
        headers=facility_user_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = [item["id"] for item in resp.json()]
    assert str(study.id) in ids


def test_study_search_is_scoped_to_the_caller_s_company(
    client, db, seeded_company, fresh_company, facility_user_headers
):
    _make_study(db, seeded_company, title="Home Tenant Study XYZ")
    _make_study(db, fresh_company, title="Other Tenant Study XYZ")
    resp = client.get(
        "/facility/reservations/studies",
        params={"q": "XYZ"},
        headers=facility_user_headers,
    )
    assert resp.status_code == 200, resp.text
    titles = [item["title"] for item in resp.json()]
    assert "Home Tenant Study XYZ" in titles
    assert "Other Tenant Study XYZ" not in titles


def test_study_search_narrows_to_the_selected_sponsor(
    client, db, seeded_company, facility_user_headers
):
    """The form picks the sponsor first; the picker then offers only that
    sponsor's studies — matched on the study's sponsor or, failing that, its
    client — and lists them without needing a search term."""
    sponsor = _make_partner(db, seeded_company)
    other = _make_partner(db, seeded_company)
    by_sponsor = _make_study(db, seeded_company, sponsor_id=sponsor.id)
    by_client = _make_study(db, seeded_company, client_id=sponsor.id)
    elsewhere = _make_study(db, seeded_company, sponsor_id=other.id)

    resp = client.get(
        "/facility/reservations/studies",
        params={"partner_id": str(sponsor.id)},
        headers=facility_user_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()}
    assert {str(by_sponsor.id), str(by_client.id)} <= ids
    assert str(elsewhere.id) not in ids


def test_study_search_maps_the_study_species_to_the_hr_species(
    client, db, seeded_company, facility_user_headers
):
    """Study Radar names a study's species in its own reference list; the
    reservation stores HR's species. The picker hands back the HR species of
    the same name so the form can fill it in, and None when HR has no match."""
    from api.v1.study_radar.models import ReferenceValue, StudyDesign

    from .conftest import _make_species

    tag = uuid.uuid4().hex[:6]
    hr_species = _make_species(db, seeded_company, name=f"Beagle {tag}")

    def study_with_species(label):
        value = ReferenceValue(
            company_id=seeded_company.id,
            domain="species",
            code=f"sp_{uuid.uuid4().hex[:8]}",
            label=label,
        )
        db.add(value)
        db.flush()
        study = _make_study(db, seeded_company, title=f"Species study {label}")
        db.add(
            StudyDesign(
                company_id=seeded_company.id, study_id=study.id, species_id=value.id
            )
        )
        db.commit()
        return study

    matched = study_with_species(f"beagle {tag}")
    unmatched = study_with_species(f"Axolotl {tag}")

    resp = client.get(
        "/facility/reservations/studies",
        params={"q": "Species study"},
        headers=facility_user_headers,
    )
    assert resp.status_code == 200, resp.text
    by_id = {item["id"]: item for item in resp.json()}

    assert by_id[str(matched.id)]["species_id"] == str(hr_species.id)
    assert by_id[str(matched.id)]["species_name"] == hr_species.name
    assert by_id[str(unmatched.id)]["species_id"] is None
    assert by_id[str(unmatched.id)]["study_species_name"] == f"Axolotl {tag}"
